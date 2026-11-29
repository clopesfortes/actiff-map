"""Détection des doublons entre sources (DATAtourisme / OpenAgenda).

Principe : un événement OpenAgenda est masqué (hidden = true, hidden_reason = 'doublon') s'il ressemble à un
événement DATAtourisme, ou à un autre événement OpenAgenda mieux renseigné. Le contrôle est refait chaque nuit :
si l'original disparaît, la copie réapparaît. Les événements masqués à la main (hidden_reason vide) ne sont jamais touchés.
Un événement est un doublon quand les trois conditions sont réunies : même moment, même endroit, titre semblable.
"""
import math
import re
import unicodedata
from difflib import SequenceMatcher

import supabase_client as sb

REASON = "doublon"
NEAR_KM, NEAR_SIM = 0.5, 0.70      # tout proche : un titre assez semblable suffit
TOWN_KM, TOWN_SIM = 3.0, 0.85      # même commune, plus éloigné : le titre doit être très semblable
CELL_LAT, CELL_LON = 0.03, 0.045   # cases de recherche (environ 3 km)
STOP = set("de du des la le les l d et en au aux un une sur dans pour par a the of".split())


def norm_key(text):
    t = unicodedata.normalize("NFD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower().replace("œ", "oe")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return re.sub(r"\bste\b", "sainte", re.sub(r"\bst\b", "saint", t))


def tokens(title):
    return [w for w in norm_key(title).split() if w not in STOP and (len(w) > 1 or w.isdigit())]


def km(a, b):
    dy = (a["lat"] - b["lat"]) * 111.2
    dx = (a["lon"] - b["lon"]) * 111.2 * math.cos(math.radians((a["lat"] + b["lat"]) / 2))
    return math.hypot(dx, dy)


def similar(a, b):
    sa, sb_ = set(a["tok"]), set(b["tok"])
    if not sa or not sb_:
        return 0.0
    seq = SequenceMatcher(None, " ".join(a["tok"]), " ".join(b["tok"])).ratio()
    small = min(len(sa), len(sb_))
    contain = len(sa & sb_) / small if (small >= 2 or sa == sb_) else 0.0
    return max(seq, contain)


def overlap(a, b):
    return any(x["start"] <= y["end"] and y["start"] <= x["end"] for x in a["dates"] for y in b["dates"])


def prepare(row):
    return {**row, "tok": tokens(row.get("title")), "town": norm_key(row.get("locality")),
            "dates": [d for d in (row.get("dates") or []) if d.get("start") and d.get("end")]}


def is_duplicate(a, b):
    if not a["dates"] or not b["dates"]:
        return False
    d = km(a, b)
    if d > TOWN_KM:
        return False
    sim = similar(a, b)
    if d <= NEAR_KM:
        ok = sim >= NEAR_SIM
    else:
        ok = a["town"] == b["town"] and a["town"] != "" and sim >= TOWN_SIM
    return ok and overlap(a, b)


class Index:
    """Recherche rapide : cases géographiques × mots du titre."""

    def __init__(self):
        self.cells = {}

    @staticmethod
    def cell(r):
        return int(r["lat"] // CELL_LAT), int(r["lon"] // CELL_LON)

    def add(self, r):
        ci, cj = self.cell(r)
        bucket = self.cells.setdefault((ci, cj), {})
        for t in set(r["tok"]):
            bucket.setdefault(t, []).append(r)

    def find(self, r):
        ci, cj = self.cell(r)
        seen = set()
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                bucket = self.cells.get((i, j))
                if not bucket:
                    continue
                for t in set(r["tok"]):
                    for other in bucket.get(t, ()):
                        if other["id"] not in seen and other["id"] != r["id"]:
                            seen.add(other["id"])
                            if is_duplicate(r, other):
                                return other
        return None


def quality(r):
    """Plus c'est grand, plus la fiche est complète (sert à choisir laquelle garder entre deux OpenAgenda)."""
    return (1 if r.get("image") else 0, len(r.get("description") or ""))


def find_duplicates(refs, candidates):
    """refs : fiches prioritaires (DATAtourisme). candidates : fiches OpenAgenda.
    Retourne {id_openagenda: id_de_l_original} pour chaque doublon."""
    ref_index = Index()
    for r in map(prepare, refs):
        ref_index.add(r)
    result, kept = {}, Index()
    prepared = sorted(map(prepare, candidates), key=lambda r: (-quality(r)[0], -quality(r)[1], r["id"]))
    for r in prepared:
        twin = ref_index.find(r) or kept.find(r)
        if twin:
            result[r["id"]] = twin["id"]
        else:
            kept.add(r)
    return result


def run(url, key, today):
    """Compare les fiches en base et met à jour le masquage. Retourne un résumé chiffré."""
    refs = sb.fetch_all(url, key, f"events?select=id,title,locality,lat,lon,dates&source=eq.DATAtourisme"
                                  f"&hidden=eq.false&last_end=gte.{today}&order=id.asc")
    cands = sb.fetch_all(url, key, "events?select=id,title,locality,lat,lon,dates,image,description,hidden,hidden_reason"
                                   f"&source=eq.OpenAgenda&last_end=gte.{today}"
                                   "&or=(hidden.eq.false,hidden_reason.eq.doublon)&order=id.asc")
    dups = find_duplicates(refs, cands)
    to_hide = [r["id"] for r in cands if r["id"] in dups and not r.get("hidden")]
    to_show = [r["id"] for r in cands if r["id"] not in dups and r.get("hidden_reason") == REASON]
    sb.patch_events(url, key, to_hide, {"hidden": True, "hidden_reason": REASON})
    sb.patch_events(url, key, to_show, {"hidden": False, "hidden_reason": None})
    return {"datatourisme": len(refs), "openagenda": len(cands), "doublons": len(dups),
            "nouveaux_masques": len(to_hide), "reaffiches": len(to_show)}
