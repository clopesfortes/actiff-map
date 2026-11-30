"""Collecte des événements OpenAgenda (jeu de données public Opendatasoft, Licence Ouverte).

Une seule requête d'export par nuit, sans clé. Si cette source échoue, le reste du site n'est pas touché.
"""
import gzip
import json
import zlib
from collections import Counter
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import regions
from normalize import categorize, clean_html, http_url, parse_day

BASE = "https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/evenements-publics-openagenda"
HORIZON_DAYS = 365      # on ne prend pas les événements qui commencent dans plus d'un an
MAX_SLOTS = 5           # comme DATAtourisme : 5 dates maximum par événement

# Champs utiles, dans leurs noms habituels. Seuls ceux qui existent vraiment sont demandés.
WANTED = ("uid", "title_fr", "title", "description_fr", "description", "keywords_fr", "keywords", "image",
          "timings", "firstdate_begin", "firstdate_end", "lastdate_begin", "lastdate_end",
          "location_name", "location_city", "location_postalcode", "location_countrycode",
          "location_coordinates", "location_latitude", "location_longitude", "canonicalurl")


class OpenAgendaError(Exception):
    pass


def decode_body(raw):
    """Texte de la réponse. Décompresse si le serveur a envoyé du gzip, qu'il l'ait annoncé ou non."""
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw.decode("utf-8")


def _get(url, timeout):
    request = Request(url, headers={"Accept": "application/json", "Accept-Encoding": "gzip",
                                    "User-Agent": "ACTIFF-collector/1.0"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(decode_body(response.read()))
    except HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        raise OpenAgendaError(f"OpenAgenda a refusé la requête (HTTP {error.code}) : {detail}") from error
    except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, OSError, zlib.error) as error:
        raise OpenAgendaError(f"Échange avec OpenAgenda impossible : {error}") from error


def discover_fields():
    """Lit un enregistrement pour connaître les noms de champs réellement disponibles."""
    data = _get(f"{BASE}/records?limit=1", 60)
    results = data.get("results") or []
    if not results:
        raise OpenAgendaError("le jeu de données OpenAgenda n'a renvoyé aucun enregistrement")
    return set(results[0].keys())


def first(rec, *names):
    for name in names:
        value = rec.get(name)
        if value not in (None, "", [], {}):
            return value
    return None


def to_text(value):
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, str) and v.strip()), "")
    return clean_html(value) if isinstance(value, str) else ""


def coordinates(rec):
    c = rec.get("location_coordinates")
    try:
        if isinstance(c, dict):
            lat, lon = float(c.get("lat")), float(c.get("lon"))
        elif isinstance(c, (list, tuple)) and len(c) == 2:
            lon, lat = float(c[0]), float(c[1])
        elif isinstance(c, str) and "," in c:
            lat, lon = (float(x) for x in c.split(",", 1))
        else:
            lat, lon = float(rec.get("location_latitude")), float(rec.get("location_longitude"))
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return lat, lon


def department_of(postal):
    """Code département déduit du code postal (None si inconnu)."""
    pc = "".join(ch for ch in str(postal or "") if ch.isdigit())
    if len(pc) != 5:
        return None
    if pc.startswith("20"):
        code = "2A" if int(pc) < 20200 else "2B"
    elif pc.startswith("97"):
        code = pc[:3]
    else:
        code = pc[:2]
    return code if code in regions.DEPARTMENT_REGION else None


def slots(rec, today):
    """Liste de créneaux {start, end, time} à venir, du plus proche au plus lointain."""
    out = []
    timings = rec.get("timings")
    if isinstance(timings, str):
        try:
            timings = json.loads(timings)
        except json.JSONDecodeError:
            timings = None
    for t in timings if isinstance(timings, list) else []:
        if not isinstance(t, dict):
            continue
        begin, end = str(t.get("begin") or ""), str(t.get("end") or t.get("begin") or "")
        start, stop = parse_day(begin), parse_day(end)
        if not start:
            continue
        stop = stop or start
        if stop > start and end[11:16] == "00:00":      # fin à minuit : c'est la veille qui compte
            stop -= timedelta(days=1)
        if stop < today:
            continue
        hour = begin[11:16] if len(begin) >= 16 and begin[11:16] != "00:00" else ""
        out.append({"start": start.isoformat(), "end": stop.isoformat(), "time": hour})
    if not out:
        begin_raw = str(first(rec, "firstdate_begin") or "")
        start = parse_day(begin_raw)
        stop = parse_day(first(rec, "lastdate_end", "firstdate_end"))
        if start:
            stop = stop or start
            if stop >= today:
                hour = begin_raw[11:16] if start == stop and len(begin_raw) >= 16 and begin_raw[11:16] != "00:00" else ""
                out.append({"start": start.isoformat(), "end": stop.isoformat(), "time": hour})
    out.sort(key=lambda d: (d["start"], d["end"]))
    return out[:MAX_SLOTS]


def normalize_record(rec, today, wanted_departments):
    """Retourne (fiche, None) ou (None, motif_de_rejet)."""
    title = to_text(first(rec, "title_fr", "title"))
    if not title:
        return None, "sans_titre"
    if "annul" in title.lower():
        return None, "annule"
    uid = first(rec, "uid")
    if uid is None:
        return None, "sans_identifiant"
    pos = coordinates(rec)
    if not pos:
        return None, "sans_position"
    dep = department_of(rec.get("location_postalcode"))
    if not dep:
        return None, "sans_departement"
    if dep not in wanted_departments:
        return None, "hors_perimetre"
    dates = slots(rec, today)
    if not dates:
        return None, "sans_date_a_venir"
    kw = first(rec, "keywords_fr", "keywords") or []
    kw = [kw] if isinstance(kw, str) else [k for k in kw if isinstance(k, str)]
    category = categorize(kw)
    if category == "Autre":
        category = categorize([title])
    return {
        "id": f"oa-{uid}",
        "title": title[:200],
        "locality": to_text(rec.get("location_city")),
        "dates": dates,
        "description": to_text(first(rec, "description_fr", "description"))[:300],
        "image": http_url(rec.get("image")),
        "url": http_url(rec.get("canonicalurl")),
        "category": category,
        "lat": pos[0], "lon": pos[1], "department": dep,
    }, None


def collect(wanted_departments, today=None):
    """Télécharge et normalise les événements à venir. Retourne (événements, statistiques)."""
    today = today or date.today()
    fields = discover_fields()
    select = [f for f in WANTED if f in fields]
    if not (set(select) & {"title_fr", "title"}) or not (set(select) & {"location_coordinates", "location_latitude"}) \
            or not (set(select) & {"timings", "firstdate_begin"}):
        raise OpenAgendaError("champs attendus introuvables. Champs disponibles : " + ", ".join(sorted(fields)))
    date_end = "lastdate_end" if "lastdate_end" in fields else "firstdate_end"
    where = [f"{date_end} >= date'{(today - timedelta(days=1)).isoformat()}'"]
    if "firstdate_begin" in fields:
        where.append(f"firstdate_begin <= date'{(today + timedelta(days=HORIZON_DAYS)).isoformat()}'")
    if "location_countrycode" in fields:
        where.append('location_countrycode = "FR"')
    query = urlencode({"select": ",".join(select), "where": " AND ".join(where), "timezone": "Europe/Paris"})
    print(f"  OpenAgenda : champs utilisés : {', '.join(select)}")
    raw = _get(f"{BASE}/exports/json?{query}", 900)
    if not isinstance(raw, list):
        raise OpenAgendaError("réponse d'export inattendue")
    wanted, events, rejected, seen = set(wanted_departments), [], Counter(), set()
    for rec in raw:
        if not isinstance(rec, dict):
            continue
        event, reason = normalize_record(rec, today, wanted)
        if reason:
            rejected[reason] += 1
        elif event["id"] not in seen:
            seen.add(event["id"])
            events.append(event)
    return events, {"recus": len(raw), "retenus": len(events), "ecartes": dict(rejected)}
