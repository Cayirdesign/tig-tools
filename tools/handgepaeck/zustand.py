"""Laufzustand (stand.json) laden und speichern.

GitHub Fassung: Der robots.txt Zwischenspeicher (_robots, ca. 600 KB) liegt getrennt in
robots_cache.json. Die Datei wird NICHT ins Repo committet, sondern per actions/cache von Lauf
zu Lauf weitergegeben (fehlt sie, wird robots.txt einfach neu geladen). So bleibt stand.json klein
und das Repo waechst nicht bei jedem Lauf um 600 KB. Logik unveraendert.
"""
import json
import os
import shutil

HIER = os.path.dirname(os.path.abspath(__file__))
ROBOTS = os.path.join(HIER, "robots_cache.json")


def lade(pfad):
    stand = json.load(open(pfad, encoding="utf-8")) if os.path.exists(pfad) else {}
    if "_robots" not in stand and os.path.exists(ROBOTS):
        try:
            stand["_robots"] = json.load(open(ROBOTS, encoding="utf-8"))
        except Exception:
            stand["_robots"] = {}
    return stand


def _atomar(obj, pfad):
    tmp = pfad + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    shutil.move(tmp, pfad)


def speichere(stand, pfad):
    kopie = dict(stand)
    robots = kopie.pop("_robots", None)
    _atomar(kopie, pfad)
    if robots is not None:
        _atomar(robots, ROBOTS)
