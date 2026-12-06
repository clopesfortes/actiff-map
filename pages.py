"""Pages statiques pour le référencement : une page par commune, « ce week-end » et plan du site.
La carte reste la page d'accueil ; ces pages sont des portes d'entrée lisibles par Google."""
import html
import json
import os
import re
import shutil
import unicodedata

import regions
from collections import Counter, defaultdict
from datetime import date, timedelta

SITE_URL = os.environ.get("SITE_URL", "https://clopesfortes.github.io/actiff-map").rstrip("/")
BRAND = "ACTIFF"
MIN_EVENTS = 8          # nombre minimal d'événements pour créer la page d'une commune (évite les pages trop minces)
MAX_PER_PAGE = 100
DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
esc = html.escape
ANALYTICS = '<!-- Cloudflare Web Analytics --><script type=\'module\' src=\'https://static.cloudflareinsights.com/beacon.min.js\' data-cf-beacon=\'{"token": "674e1cc977d34f559e044181c46bbfbe"}\'></script><!-- End Cloudflare Web Analytics -->'


def key(text):
    t = unicodedata.normalize("NFD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower().replace("œ", "oe")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return re.sub(r"\bste\b", "sainte", re.sub(r"\bst\b", "saint", t))


def long_date(iso):
    d = date.fromisoformat(iso)
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]} {d.year}"


def when(d):
    return long_date(d["start"]) if d["start"] == d["end"] else f"du {long_date(d['start'])} au {long_date(d['end'])}"


def card(f):
    p = f["properties"]
    d = current_slot(p)
    out = [f'<article><h2>{esc(p["title"])}</h2>',
           f'<p class="m">{esc(p.get("category") or "Autre")} · {esc(p["locality"])} · {esc(when(d))}'
           + (f' à {esc(d["time"])}' if d.get("time") else "") + "</p>"]
    if p.get("description"):
        out.append(f'<p>{esc(p["description"])}</p>')
    if p.get("url"):
        out.append(f'<p><a href="{esc(p["url"])}" target="_blank" rel="noopener nofollow">Plus d’informations</a></p>')
    return "".join(out) + "</article>"


def current_slot(p):
    """Premier créneau pas encore terminé (sinon le premier)."""
    today = date.today().isoformat()
    return next((d for d in sorted(p["dates"], key=lambda d: d["start"]) if d["end"] >= today), p["dates"][0])


def event_ld(f):
    p, (lon, lat) = f["properties"], f["geometry"]["coordinates"]
    d = current_slot(p)
    ld = {"@type": "Event", "name": p["title"], "startDate": d["start"], "endDate": d["end"],
          "eventStatus": "https://schema.org/EventScheduled",
          "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
          "location": {"@type": "Place", "name": p["locality"],
                       "address": {"@type": "PostalAddress", "addressLocality": p["locality"], "addressCountry": "FR"},
                       "geo": {"@type": "GeoCoordinates", "latitude": lat, "longitude": lon}}}
    if p.get("description"):
        ld["description"] = p["description"]
    if p.get("image"):
        ld["image"] = [p["image"]]
    if p.get("url"):
        ld["url"] = p["url"]
    return ld


def render(path, root, title, description, h1, intro, feats, extra="", map_href=None):
    feats = feats[:MAX_PER_PAGE]
    ld = json.dumps({"@context": "https://schema.org", "@graph": [event_ld(f) for f in feats]}, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(description)}">
<link rel="canonical" href="{SITE_URL}/{path}">
<script type="application/ld+json">{ld}</script>
<style>body{{max-width:46rem;margin:0 auto;padding:1rem 1.2rem 3rem;font:16px/1.6 system-ui,sans-serif;color:#1d2b2a;background:#f6f8f5}}
h1,h2{{font-family:Georgia,serif}}h2{{font-size:1.1rem;margin:0}}article{{padding:.8rem 0;border-bottom:1px solid #d4d9d0}}
.m{{color:#4b5b5a;font-size:.9rem;margin:.2rem 0}}a{{color:#1f6f78}}
.btn{{display:inline-block;padding:.5rem 1rem;background:#1f6f78;color:#fff;border-radius:4px;text-decoration:none}}</style></head>
<body><p><a class="btn" href="{esc(map_href) if map_href else root}">Voir sur la carte</a></p><h1>{esc(h1)}</h1><p>{esc(intro)}</p>
{extra}{''.join(card(f) for f in feats)}
<p><a href="{root}">← Retour à la carte {BRAND}</a> · <a href="{root}mentions.html">Mentions légales</a></p>{ANALYTICS}</body></html>"""


def territory(props):
    return regions.territory_of(props.get("department") or "") or props.get("region") or "France"


def next_start(f, today_iso):
    """Date du prochain créneau (sert à classer les événements du plus proche au plus lointain)."""
    ds = f["properties"]["dates"]
    return min((d["start"] for d in ds if d["end"] >= today_iso), default=ds[0]["start"] if ds else "9999")


def dep_label(dep):
    name = regions.DEPARTMENT_NAMES.get(dep, dep)
    terr = regions.TERRITORY_NAMES.get(dep)
    return f"{terr} – {name}" if terr else name


def region_prefix(name):
    return "à" if name in ("La Réunion", "Mayotte") else "en"


def link_list(title, items):
    if not items:
        return ""
    return f"<h2>{esc(title)}</h2><p class=\"m\">" + " · ".join(items) + "</p>"


def top_categories(feats, k=3):
    return ", ".join(f"{c} {t.lower()}" for t, c in Counter(f["properties"].get("category") or "Autre" for f in feats).most_common(k))


def generate(features, site, indexed=None, themes=None):
    today = date.today()
    pub = [f for f in features if indexed is None or f["properties"].get("region") in indexed]
    for folder in ("commune", "region", "departement"):
        shutil.rmtree(site / folder, ignore_errors=True)
        (site / folder).mkdir(parents=True, exist_ok=True)
    today_iso = today.isoformat()
    for old in site.glob("ce-week-end*.html"):
        old.unlink()

    groups, names = defaultdict(list), defaultdict(Counter)
    for f in pub:
        p = f["properties"]
        k = (key(p["locality"]), p.get("department") or "")
        if k[0]:
            groups[k].append(f)
            names[k][p["locality"]] += 1
    homonyms = Counter(k for k, _ in groups)

    urls, links, n_communes, commune_pages = [f"{SITE_URL}/", f"{SITE_URL}/mentions.html"] + list((themes or {}).get("urls", [])), [], 0, []
    for (k, dep), feats in sorted(groups.items()):
        if len(feats) < MIN_EVENTS:
            continue
        name = names[(k, dep)].most_common(1)[0][0]
        slug = k.replace(" ", "-") + (f"-{dep.lower()}" if homonyms[k] > 1 else "")
        terr, n = territory(feats[0]["properties"]), len(feats)
        cats = ", ".join(f"{c} {t.lower()}" for t, c in Counter(f["properties"].get("category") or "Autre" for f in feats).most_common(3))
        tl = (themes or {}).get("by_commune", {}).get((k, dep), [])
        text_extra = link_list("À la une", [f'<a href="../theme/{fn}">{esc(nm)}</a>' for nm, fn in tl])
        page = render(f"commune/{slug}.html", "../", f"Événements à {name} ({n} à venir) – {terr} – {BRAND}",
                      f"{n} événements à venir à {name} ({terr}) : dates, lieux et descriptions, avec la carte interactive {BRAND}.",
                      f"Événements à {name}", f"{n} événements à venir à {name} ({terr}). Au programme : {cats}.", feats, text_extra)
        (site / "commune" / f"{slug}.html").write_text(page, encoding="utf-8")
        urls.append(f"{SITE_URL}/commune/{slug}.html")
        links.append(f'<a href="commune/{slug}.html">{esc(name)}</a>')
        commune_pages.append({"name": name, "slug": slug, "dep": dep, "region": feats[0]["properties"].get("region") or ""})
        n_communes += 1

    # Pages de départements, puis de régions (points d'entrée qui relient les pages de communes)
    def commune_links(items):
        return [f'<a href="../commune/{c["slug"]}.html">{esc(c["name"])}</a>' for c in sorted(items, key=lambda c: c["name"])]

    by_dep, by_reg = defaultdict(list), defaultdict(list)
    for f in pub:
        p_ = f["properties"]
        if p_.get("department"):
            by_dep[p_["department"]].append(f)
        if p_.get("region"):
            by_reg[p_["region"]].append(f)
    dep_slug = lambda dep: key(regions.DEPARTMENT_NAMES.get(dep, dep)).replace(" ", "-")
    dep_pages, reg_pages = [], []
    for dep, feats in sorted(by_dep.items()):
        if len(feats) < MIN_EVENTS:
            continue
        feats = sorted(feats, key=lambda f: next_start(f, today_iso))
        label, n, slug = dep_label(dep), len(feats), dep_slug(dep)
        region = feats[0]["properties"].get("region") or ""
        back = f'<p class="m">Région : <a href="../region/{key(region).replace(" ", "-")}.html">{esc(region)}</a></p>' if region else ""
        extra = back + link_list("À la une", [f'<a href="../theme/{fn}">{esc(nm)}</a>' for nm, fn in (themes or {}).get("by_dep", {}).get(dep, [])]) + \
                link_list("Communes de ce département", commune_links([c for c in commune_pages if c["dep"] == dep]))
        fname = f"departement/{slug}.html"
        (site / "departement" / f"{slug}.html").write_text(render(
            fname, "../", f"Événements {label} ({dep}) : {n} à venir – {BRAND}",
            f"{n} événements à venir dans le département {label} ({dep}) : marchés, concerts, spectacles, sorties. Dates, lieux et carte interactive {BRAND}.",
            f"Événements : {label} ({dep})", f"{n} événements à venir. Au programme : {top_categories(feats)}. Les plus proches sont listés ci-dessous.",
            feats, extra), encoding="utf-8")
        urls.append(f"{SITE_URL}/{fname}")
        dep_pages.append({"dep": dep, "region": region, "label": label, "slug": slug})
    for region, feats in sorted(by_reg.items()):
        if len(feats) < MIN_EVENTS:
            continue
        feats = sorted(feats, key=lambda f: next_start(f, today_iso))
        n, slug, pre = len(feats), key(region).replace(" ", "-"), region_prefix(region)
        deps = [f'<a href="../departement/{d["slug"]}.html">{esc(d["label"])} ({d["dep"]})</a>' for d in dep_pages if d["region"] == region]
        extra = link_list("Départements", deps) + link_list("Communes", commune_links([c for c in commune_pages if c["region"] == region]))
        fname = f"region/{slug}.html"
        (site / "region" / f"{slug}.html").write_text(render(
            fname, "../", f"Événements {pre} {region} : {n} à venir – {BRAND}",
            f"{n} événements à venir {pre} {region} : marchés, concerts, spectacles, expositions, sorties. Dates, lieux et carte interactive {BRAND}.",
            f"Événements {pre} {region}", f"{n} événements à venir {pre} {region}. Au programme : {top_categories(feats)}. Les plus proches sont listés ci-dessous.",
            feats, extra), encoding="utf-8")
        urls.append(f"{SITE_URL}/{fname}")
        reg_pages.append({"region": region, "slug": slug})

    wd = today.weekday()
    start = today if wd >= 5 else today + timedelta(days=5 - wd)
    end = today if wd == 6 else start + timedelta(days=1)
    s0, e0 = start.isoformat(), end.isoformat()
    by_terr = defaultdict(list)
    for f in pub:
        if any(d["start"] <= e0 and d["end"] >= s0 for d in f["properties"]["dates"]):
            by_terr[territory(f["properties"])].append(f)
    week_links = []
    for terr, feats in sorted(by_terr.items()):
        fname = "ce-week-end.html" if terr == "Touraine" else f"ce-week-end-{key(terr).replace(' ', '-')}.html"
        when_txt = f"du {long_date(s0)} au {long_date(e0)}" if s0 != e0 else f"le {long_date(s0)}"
        (site / fname).write_text(render(fname, "./", f"Que faire ce week-end : {terr} – {BRAND}",
                                         f"{len(feats)} événements ce week-end ({terr}) : marchés, concerts, spectacles, sorties. Dates et lieux.",
                                         f"Ce week-end : {terr}", f"{len(feats)} événements {when_txt}.", feats), encoding="utf-8")
        urls.append(f"{SITE_URL}/{fname}")
        week_links.append(f'<a href="{fname}">Ce week-end : {esc(terr)}</a>')

    index = site / "index.html"
    if index.exists() and (links or week_links):
        hubs = [f'<a href="region/{r["slug"]}.html">{esc(r["region"])}</a>' for r in reg_pages] + \
               [f'<a href="departement/{d["slug"]}.html">{esc(d["label"])}</a>' for d in dep_pages]
        featured = ("<strong>À la une :</strong> " + " · ".join(themes["links"]) + "<br>") if themes and themes.get("links") else ""
        block = ('<!--COMMUNES--><details id="communes-seo"><summary>Parcourir par région, département ou commune</summary><p>'
                 + featured + " · ".join(hubs + week_links + links) + "</p></details><!--/COMMUNES-->")
        text = re.sub(r"<!--COMMUNES-->.*?<!--/COMMUNES-->", lambda m: block, index.read_text(encoding="utf-8"), flags=re.S)
        index.write_text(text, encoding="utf-8")

    sitemap = "".join(f"<url><loc>{u}</loc><lastmod>{today.isoformat()}</lastmod></url>" for u in urls)
    (site / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                      + sitemap + "</urlset>", encoding="utf-8")
    return {"themes": len((themes or {}).get("links", [])), "regions": len(reg_pages), "departements": len(dep_pages), "communes": n_communes, "week_end": len(week_links), "urls_sitemap": len(urls)}
