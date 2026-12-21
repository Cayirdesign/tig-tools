#!/usr/bin/env python3
"""Handpruefung eintragen, wenn eine Airline automatische Abrufe blockt.

Aufruf:
  python manuell_bestaetigen.py "KLM"                       Werte unveraendert bestaetigt (heute)
  python manuell_bestaetigen.py "KLM" --datum 2026-11-29     mit Datum der Pruefung
  python manuell_bestaetigen.py --liste                      zeigt alle Airlines, die von Hand dran sind
Wer pruefen soll: Seite unter "quelle" oeffnen, Masse, Gewicht und kleine Tasche vergleichen.
Weicht etwas ab, NICHT hier bestaetigen, sondern Jarvis Bescheid geben (Wert, Quelle).
Gilt 7 Tage (Audit 21.12.2026), danach zeigt der Checker "Zuletzt bestaetigt am ..., bitte bei der Airline pruefen".
Nur mit echtem Beleg benutzen (Airline Seite selbst gelesen, Werte verglichen), --von mit Name und Beleg Pfad.
"""
import argparse
import datetime as dt
import json
import os
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
import protokoll  # noqa: E402
import zentrale_daten as zd  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("name", nargs="*")
ap.add_argument("--datum")
ap.add_argument("--von", default="Jarvis")
ap.add_argument("--liste", action="store_true")
ap.add_argument("--beleg", help="Pfad oder Kurztext des Belegs (Pflicht fuer neue Eintraege)")
args = ap.parse_args()
z = json.load(open(zd.ZENTRAL, encoding="utf-8"))
if args.liste:
    for e in z["airlines"]:
        if not e.get("aktuell_bestaetigt"):
            print("%-24s %-11s Hand: %-10s %s" % (e["name"], e.get("pruef_status"), e.get("manuell_bestaetigt_anzeige") or "-", e["quelle"]))
    sys.exit(0)
datum = (dt.datetime.fromisoformat(args.datum) if args.datum else dt.datetime.now()).astimezone()
# Seit Audit 21.12.2026: Handpruefungen in hand_bestaetigungen.json (nicht in handgepaeck.json), damit
# gleichzeitige Workflow Laeufe sie nie ueberschreiben. schnellcheck.py uebernimmt sie nur bei gleichen Werten.
HAND = os.path.join(HIER, "hand_bestaetigungen.json")
try:
    hb = json.load(open(HAND, encoding="utf-8"))
except Exception:
    hb = {"beschreibung": "Belegte Handpruefungen (Werte auf offizieller Airline Seite gelesen und verglichen)", "airlines": {}}
for n in args.name:
    e = next((x for x in z["airlines"] if x["name"].lower() == n.lower()), None)
    if not e:
        sys.exit("unbekannt: %s" % n)
    hb["airlines"][e["name"]] = {"bestaetigt": datum.isoformat(timespec="seconds"), "von": args.von, "beleg": args.beleg,
                                 "quelle": e["quelle"], "werte": {"trolley": e["trolley"], "tasche": e["tasche"]}}
    protokoll.eintrag("quelle", e["name"], "von Hand bestaetigt am %s durch %s (Quelle %s, Beleg %s)" % (
        datum.strftime("%d.%m.%Y"), args.von, e["quelle"], args.beleg or "-"))
    print("OK", e["name"], datum.strftime("%d.%m.%Y"))
tmp = HAND + ".tmp"
json.dump(hb, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
os.replace(tmp, HAND)
