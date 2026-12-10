#!/usr/bin/env python3
"""Parallelvergleich: Mac Waechter gegen GitHub Waechter (gleiche Airlines, gleiche Werte, gleicher Status?).

Aufruf:
  python werkzeuge/vergleich.py --mac <mac handgepaeck.json> --github <github handgepaeck.json oder URL> [--md datei]
Vergleicht je Airline: unsere Werte (trolley, tasche), pruef_status, bestaetigt ja/nein und Art.
Unterschiede im Status sind oft nur zeitlich (Airline zuletzt zu anderer Uhrzeit geprueft) oder
liegen an der Server IP (GitHub Rechenzentrum wird von manchen Airlines anders behandelt als ein Heimanschluss).
Deshalb wird die Zeit der letzten Pruefung mit ausgegeben.
"""
import argparse
import json
import urllib.request


def lade(q):
    if q.startswith("http"):
        with urllib.request.urlopen(q, timeout=30) as r:
            return json.loads(r.read().decode())
    return json.load(open(q, encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mac", required=True)
    ap.add_argument("--github", required=True)
    ap.add_argument("--md")
    ap.add_argument("--titel", default="Parallelvergleich Mac gegen GitHub")
    a = ap.parse_args()
    m, g = lade(a.mac), lade(a.github)
    mm = {x["name"]: x for x in m["airlines"]}
    gg = {x["name"]: x for x in g["airlines"]}
    zeilen, werte_diff, status_diff, best_diff = [], 0, 0, 0
    for n in sorted(set(mm) | set(gg)):
        x, y = mm.get(n), gg.get(n)
        if not x or not y:
            zeilen.append("| %s | nur %s | | | |" % (n, "Mac" if x else "GitHub"))
            werte_diff += 1
            continue
        w = "gleich" if (x["trolley"], x["tasche"]) == (y["trolley"], y["tasche"]) else "ANDERS"
        s = "gleich" if x.get("pruef_status") == y.get("pruef_status") else "%s / %s" % (x.get("pruef_status"), y.get("pruef_status"))
        b1 = "%s %s" % (x.get("aktuell_bestaetigt"), x.get("bestaetigt_art"))
        b2 = "%s %s" % (y.get("aktuell_bestaetigt"), y.get("bestaetigt_art"))
        b = "gleich" if b1 == b2 else "%s / %s" % (b1, b2)
        werte_diff += w != "gleich"
        status_diff += s != "gleich"
        best_diff += b != "gleich"
        zeilen.append("| %s | %s | %s | %s | %s / %s |" % (n, w, s, b, (x.get("zuletzt_geprueft") or "-")[:16],
                                                       (y.get("zuletzt_geprueft") or "-")[:16]))
    kopf = ["# %s" % a.titel, "",
            "Airlines: Mac %d, GitHub %d" % (len(mm), len(gg)),
            "Unsere Werte unterschiedlich: %d" % werte_diff,
            "Pruefstatus unterschiedlich: %d" % status_diff,
            "Bestaetigung unterschiedlich: %d" % best_diff, "",
            "| Airline | Werte | Status (Mac / GitHub) | Bestaetigt (Mac / GitHub) | zuletzt geprueft Mac / GitHub |",
            "|---|---|---|---|---|"]
    text = "\n".join(kopf + zeilen) + "\n"
    if a.md:
        open(a.md, "w", encoding="utf-8").write(text)
    print("\n".join(kopf[:6]))


if __name__ == "__main__":
    main()
