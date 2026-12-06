"""Pages « thèmes » (marchés de Noël, réveillon, carnavals…) : générées chaque nuit à partir de la base,
pour toute la France. Une page n'existe que s'il y a assez d'événements à venir (donc elle suit la saison)."""
import shutil
from collections import Counter, defaultdict
from datetime import date

import pages
import regions
import supabase_client as sb
from pages import BRAND, MIN_EVENTS, SITE_URL, dep_label, esc, key, next_start, region_prefix, render

MIN_DEP = 4        # nombre minimal d'événements pour la page « thème × département »
MIN_COMMUNE = 3    # … et « thème × commune »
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


def _slug(text):
    return key(text).replace(" ", "-")


def generate(url, api_key, today, seen_since, site, to_feature):
    """Écrit site/theme/*.html. Retourne {'urls', 'links', 'counts', 'by_commune', 'by_dep'}."""
    folder = site / "theme"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    today_iso = today.isoformat()
    built = []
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
        built.append((th, feats))

    urls, links, counts = [], [], {}
    by_commune_links, by_dep_links = defaultdict(list), defaultdict(list)
    others = lambda th: " · ".join(f'<a href="{o["slug"]}.html">{esc(o["name"])}</a>' for o, _ in built if o is not th)

    def write(fname, title, desc, h1, intro, feats, extra, map_href=None):
        (folder / fname).write_text(render(f"theme/{fname}", "../", title, desc, h1, intro, feats, extra, map_href=map_href), encoding="utf-8")
        urls.append(f"{SITE_URL}/theme/{fname}")

    for th, feats in built:
        slug, name, q = th["slug"], th["name"], sb.quote(th["q"])
        by_reg, by_dep, by_com = defaultdict(list), defaultdict(list), defaultdict(list)
        names = defaultdict(Counter)
        for f in feats:
            p = f["properties"]
            if p.get("region"):
                by_reg[p["region"]].append(f)
            if p.get("department"):
                by_dep[p["department"]].append(f)
                ck = (key(p["locality"]), p["department"])
                if ck[0]:
                    by_com[ck].append(f)
                    names[ck][p["locality"]] += 1
        by_reg = {r: fs for r, fs in by_reg.items() if len(fs) >= MIN_EVENTS}
        by_dep = {d: fs for d, fs in by_dep.items() if len(fs) >= MIN_DEP}
        by_com = {c: fs for c, fs in by_com.items() if len(fs) >= MIN_COMMUNE}
        homonyms = Counter(c[0] for c in by_com)
        dep_reg = {d: Counter(f["properties"].get("region") for f in fs).most_common(1)[0][0] for d, fs in by_dep.items()}
        com_slug = {c: _slug(c[0]) + (f"-{c[1].lower()}" if homonyms[c[0]] > 1 else "") for c in by_com}
        reg_file = lambda r: f"{slug}-{_slug(r)}.html"
        dep_file = lambda d: f"{slug}-{_slug(regions.DEPARTMENT_NAMES.get(d, d))}.html"
        com_file = lambda c: f"{slug}-{com_slug[c]}.html"
        n = len(feats)

        # France
        reg_links = " · ".join(f'<a href="{reg_file(r)}">{esc(r)} ({len(fs)})</a>' for r, fs in sorted(by_reg.items()))
        extra = (f"<h2>Par région</h2><p class=\"m\">{reg_links}</p>" if reg_links else "") + \
                (f"<h2>Autres thèmes</h2><p class=\"m\">{others(th)}</p>" if len(built) > 1 else "")
        write(f"{slug}.html", f"{name} : {n} événements à venir en France – {BRAND}",
              f"{n} événements à venir : {name.lower()} partout en France. Dates, lieux et carte interactive {BRAND}.",
              f"{name} en France", f"{n} événements à venir. {th['intro']}{NOTE}", feats, extra)
        links.append(f'<a href="theme/{slug}.html">{esc(name)} ({n})</a>')

        crumb = lambda *parts: '<p class="m">' + " › ".join(parts) + "</p>"
        nat = f'<a href="{slug}.html">{esc(name)} : France</a>'
        # Régions
        for r, fs in by_reg.items():
            deps = [d for d in by_dep if dep_reg[d] == r]
            kids = " · ".join(f'<a href="{dep_file(d)}">{esc(dep_label(d))} ({len(by_dep[d])})</a>' for d in sorted(deps))
            extra = crumb(nat) + (f"<h2>Départements</h2><p class=\"m\">{kids}</p>" if kids else "") + \
                    (f"<h2>Autres thèmes</h2><p class=\"m\">{others(th)}</p>" if len(built) > 1 else "")
            pre = region_prefix(r)
            write(reg_file(r), f"{name} {pre} {r} : {len(fs)} événements à venir – {BRAND}",
                  f"{len(fs)} événements à venir {pre} {r} : {name.lower()}. Dates, lieux et carte interactive {BRAND}.",
                  f"{name} {pre} {r}", f"{len(fs)} événements à venir {pre} {r}. {th['intro']}{NOTE}", fs, extra,
                  map_href=f"../#r={_slug(r)}&q={q}")
        # Départements
        for d, fs in by_dep.items():
            r = dep_reg[d]
            up = [nat] + ([f'<a href="{reg_file(r)}">{esc(r)}</a>'] if r in by_reg else [])
            coms = [c for c in by_com if c[1] == d]
            kids = " · ".join(f'<a href="{com_file(c)}">{esc(names[c].most_common(1)[0][0])} ({len(by_com[c])})</a>'
                              for c in sorted(coms, key=lambda c: names[c].most_common(1)[0][0]))
            extra = crumb(*up) + (f"<h2>Communes</h2><p class=\"m\">{kids}</p>" if kids else "")
            lab = dep_label(d)
            write(dep_file(d), f"{name} : {lab} ({d}) – {len(fs)} événements à venir – {BRAND}",
                  f"{len(fs)} événements à venir ({lab}, {d}) : {name.lower()}. Dates, lieux et carte interactive {BRAND}.",
                  f"{name} : {lab} ({d})", f"{len(fs)} événements à venir. {th['intro']}{NOTE}", fs, extra,
                  map_href=f"../#r={_slug(r)}&q={q}" if r else None)
            by_dep_links[d].append((name, dep_file(d)))
        # Communes
        for c, fs in by_com.items():
            d, cname = c[1], names[c].most_common(1)[0][0]
            r = dep_reg.get(d)
            up = [nat] + ([f'<a href="{reg_file(r)}">{esc(r)}</a>'] if r in by_reg else []) + \
                 ([f'<a href="{dep_file(d)}">{esc(dep_label(d))}</a>'] if d in by_dep else [])
            write(com_file(c), f"{name} : {cname} ({regions.DEPARTMENT_NAMES.get(d, d)}) – {len(fs)} événements à venir – {BRAND}",
                  f"{len(fs)} événements à venir à {cname} : {name.lower()}. Dates, lieux et carte interactive {BRAND}.",
                  f"{name} : {cname}", f"{len(fs)} événements à venir à {cname}. {th['intro']}{NOTE}", fs, crumb(*up),
                  map_href=f"../#c={_slug(cname)}")
            by_commune_links[c].append((name, com_file(c)))
        counts[name] = {"événements": n, "régions": len(by_reg), "départements": len(by_dep), "communes": len(by_com)}
    return {"urls": urls, "links": links, "counts": counts, "by_commune": dict(by_commune_links), "by_dep": dict(by_dep_links)}
