"""Pages « thèmes » (marchés de Noël, réveillon, carnavals…) : générées chaque nuit à partir de la base,
pour toute la France. Une page n'existe que s'il y a assez d'événements à venir (donc elle suit la saison)."""
import shutil
from collections import defaultdict
from datetime import date

import pages
import supabase_client as sb
from pages import BRAND, MIN_EVENTS, SITE_URL, esc, key, next_start, region_prefix, render

NOTE = " Liste établie à partir des sources ouvertes DATAtourisme et OpenAgenda ; elle n’est pas exhaustive."

THEMES = [
    {"slug": "marches-de-noel", "name": "Marchés de Noël", "q": "marché de noël",
     "kw": ["marché de noël", "marche de noel", "marchés de noël", "marches de noel", "village de noël", "village de noel"],
     "intro": "Marchés de Noël et villages de Noël : dates, lieux et horaires indiqués par les organisateurs."},
    {"slug": "reveillon-nouvel-an", "name": "Réveillon et Nouvel An", "q": "réveillon", "window": "nouvel-an",
     "kw": ["réveillon", "reveillon", "saint-sylvestre", "saint sylvestre", "nouvel an", "nouvelle année", "nouvelle annee"],
     "intro": "Soirées du réveillon de la Saint-Sylvestre et animations du Nouvel An (31 décembre et 1er janvier)."},
    {"slug": "noel-spectacles-animations", "name": "Noël : spectacles et animations", "q": "noël",
     "kw": ["noël", "noel"],
     "intro": "Concerts, spectacles, illuminations, animations et marchés : tout ce qui est proposé autour de Noël."},
    {"slug": "carnavals", "name": "Carnavals", "q": "carnaval", "kw": ["carnaval"],
     "intro": "Carnavals, défilés et bals masqués à venir."},
    {"slug": "vide-greniers-brocantes", "name": "Vide-greniers et brocantes", "q": "brocante",
     "kw": ["vide-grenier", "vide grenier", "vides-greniers", "brocante"],
     "intro": "Vide-greniers et brocantes à venir : dates, communes et lieux."},
    {"slug": "fete-de-la-musique", "name": "Fête de la musique", "q": "fête de la musique",
     "kw": ["fête de la musique", "fete de la musique"],
     "intro": "Concerts et animations de la Fête de la musique, partout en France."},
    {"slug": "feux-d-artifice", "name": "Feux d’artifice", "q": "feu d'artifice",
     "kw": ["feu d'artifice", "feux d'artifice", "feu d’artifice", "feux d’artifice"],
     "intro": "Feux d’artifice et spectacles pyrotechniques à venir : 14 juillet, fêtes locales, Nouvel An."},
    {"slug": "journees-du-patrimoine", "name": "Journées du patrimoine", "q": "patrimoine",
     "kw": ["journées du patrimoine", "journees du patrimoine", "journées européennes du patrimoine", "journees europeennes du patrimoine"],
     "intro": "Visites et animations des Journées européennes du patrimoine."},
    {"slug": "halloween", "name": "Halloween", "q": "halloween", "kw": ["halloween"],
     "intro": "Soirées, défilés et animations d’Halloween."},
    {"slug": "paques-chasses-aux-oeufs", "name": "Pâques : chasses aux œufs", "q": "chasse aux œufs",
     "kw": ["chasse aux œufs", "chasse aux oeufs", "pâques", "paques"],
     "intro": "Chasses aux œufs et animations de Pâques."},
]


def _new_year_window(today):
    """Fenêtre du 31 décembre au 1er janvier la plus proche encore à venir."""
    for y in (today.year - 1, today.year, today.year + 1):
        end = date(y + 1, 1, 1)
        if end >= today:
            return date(y, 12, 31).isoformat(), end.isoformat()
    return None


def _in_window(f, window):
    a, b = window
    return any(d["start"] <= b and d["end"] >= a for d in f["properties"]["dates"])


def generate(url, api_key, today, seen_since, site, to_feature):
    """Écrit site/theme/*.html. Retourne {'urls': [...], 'links': [...], 'counts': {...}}."""
    folder = site / "theme"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    today_iso = today.isoformat()
    built = []   # (theme, feats, par région)
    for th in THEMES:
        rows = sb.fetch_theme(url, api_key, today_iso, seen_since, th["kw"])
        feats = [to_feature(r) for r in rows]
        feats = [f for f in feats if any(d["end"] >= today_iso for d in f["properties"]["dates"])]   # sécurité : rien de terminé
        if th.get("window") == "nouvel-an":
            w = _new_year_window(today)
            feats = [f for f in feats if w and _in_window(f, w)]
        if len(feats) < MIN_EVENTS:
            continue
        feats.sort(key=lambda f: next_start(f, today_iso))
        by_reg = defaultdict(list)
        for f in feats:
            if f["properties"].get("region"):
                by_reg[f["properties"]["region"]].append(f)
        built.append((th, feats, {r: fs for r, fs in by_reg.items() if len(fs) >= MIN_EVENTS}))

    urls, links, counts = [], [], {}
    others = lambda th: " · ".join(f'<a href="{o["slug"]}.html">{esc(o["name"])}</a>' for o, _, _ in built if o is not th)
    for th, feats, by_reg in built:
        n, name = len(feats), th["name"]
        reg_links = " · ".join(f'<a href="{th["slug"]}-{key(r).replace(" ", "-")}.html">{esc(r)} ({len(fs)})</a>' for r, fs in sorted(by_reg.items()))
        extra = (f"<h2>Par région</h2><p class=\"m\">{reg_links}</p>" if reg_links else "") + \
                (f"<h2>Autres thèmes</h2><p class=\"m\">{others(th)}</p>" if len(built) > 1 else "")
        fname = f"theme/{th['slug']}.html"
        (folder / f"{th['slug']}.html").write_text(render(
            fname, "../", f"{name} : {n} événements à venir en France – {BRAND}",
            f"{n} événements à venir : {name.lower()} partout en France. Dates, lieux et carte interactive {BRAND}.",
            f"{name} en France", f"{n} événements à venir. {th['intro']}{NOTE}", feats, extra), encoding="utf-8")
        urls.append(f"{SITE_URL}/{fname}")
        links.append(f'<a href="theme/{th["slug"]}.html">{esc(name)} ({n})</a>')
        counts[name] = n
        for r, fs in by_reg.items():
            rs, pre = key(r).replace(" ", "-"), region_prefix(r)
            rname = f"theme/{th['slug']}-{rs}.html"
            more = f'<p class="m"><a href="{th["slug"]}.html">{esc(name)} : toute la France</a></p>' + \
                   (f"<h2>Autres thèmes</h2><p class=\"m\">{others(th)}</p>" if len(built) > 1 else "")
            (folder / f"{th['slug']}-{rs}.html").write_text(render(
                rname, "../", f"{name} {pre} {r} : {len(fs)} événements à venir – {BRAND}",
                f"{len(fs)} événements à venir {pre} {r} : {name.lower()}. Dates, lieux et carte interactive {BRAND}.",
                f"{name} {pre} {r}", f"{len(fs)} événements à venir {pre} {r}. {th['intro']}{NOTE}", fs, more,
                map_href=f"../#r={rs}&q={sb.quote(th['q'])}"), encoding="utf-8")
            urls.append(f"{SITE_URL}/{rname}")
    return {"urls": urls, "links": links, "counts": counts}
