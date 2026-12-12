#!/usr/bin/env python3
"""Selbsttest der Selbstkorrektur mit KUENSTLICHER Abweichung (Alpay 12.12.2026).

Verfaelscht keine Live Daten: handgepaeck.json, stand.json und Protokoll werden in einen
Temp Ordner kopiert, alle Schreibpfade dorthin umgebogen, ntfy und Issues sind aus.
Am Ende wird per Hash geprueft, dass die echten Dateien unveraendert sind.

Faelle:
  A  plausible Abweichung, 2 gleiche Lesungen im Abstand 60 Min  -> automatisch korrigiert, Protokoll, Push alt -> neu
  B  gleiche Lesung erst nach 20 Min                              -> nur warten, nichts geaendert
  C  Sprung ueber 30 Prozent (Gewicht 8 -> 12 kg)                 -> nur Alarm, nichts geaendert
  D  Wert ueber 80 cm / unter 10 cm (Schutzfunktion direkt)       -> unplausibel
  E  Wert ausserhalb Bereich auf der Seite (90 cm)                -> kein Kandidat, nichts geaendert
Aufruf: python test_selbstkorrektur.py   (Exit 0 = alles gruen)
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import tempfile

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
os.environ.pop("NTFY_TOPIC", None)
os.environ["WAECHTER_KEINE_ISSUES"] = "1"

import zentrale_daten as zd  # noqa: E402
import protokoll  # noqa: E402
import melden  # noqa: E402
import handgepaeck_check as hc  # noqa: E402

LIVE = [os.path.join(HIER, f) for f in ("handgepaeck.json", "stand.json", "aenderungsprotokoll.jsonl",
                                        "AENDERUNGSPROTOKOLL.md", "config.json")]


def h(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None


vorher = {p: h(p) for p in LIVE}
tmp = tempfile.mkdtemp(prefix="tig_selbsttest_")
shutil.copy(os.path.join(HIER, "handgepaeck.json"), tmp)
zd.ZENTRAL = os.path.join(tmp, "handgepaeck.json")
protokoll.JSONL, protokoll.MD = os.path.join(tmp, "protokoll.jsonl"), os.path.join(tmp, "PROTOKOLL.md")
melden.LOG = os.path.join(tmp, "meldungen.log")

config = zd.lade_config()
assert config.get("auto_korrektur") is True, "auto_korrektur ist nicht an"
z = zd.lade_zentral({})
fehler = []


def ok(bed, text):
    print(("OK    " if bed else "FEHLER ") + text)
    if not bed:
        fehler.append(text)


def eintrag(name):
    return next(x for x in z["airlines"] if x["name"] == name)


def lesung(name, feld, alt, dims=None, kg=None, vor_min=0):
    zeit = (dt.datetime.now().astimezone() - dt.timedelta(minutes=vor_min)).isoformat(timespec="seconds")
    return {"name": name, "zeit": zeit, "status": "ABWEICHUNG", "url": "https://test.invalid/" + name,
            "punkte": [{"feld": feld, "alt": alt, "status": "abweichend"}],
            "_werte": {"dims": [{"cm": d} for d in (dims or [])], "kg": kg or []}}


# Testairlines: erste mit Trolley Massen und kg
kandidaten = [x for x in z["airlines"] if isinstance(x.get("trolley"), dict) and x["trolley"].get("d")
              and isinstance(x["trolley"].get("kg"), (int, float))]
A, C = kandidaten[0], kandidaten[1]

# Fall A: plausibel, kuenstliche Abweichung +2/+3/+2 cm, zwei Lesungen 60 Min auseinander
alt_d = sorted(A["trolley"]["d"], reverse=True)
neu_d = [alt_d[0] + 2, alt_d[1] + 3, alt_d[2] + 2]
st = {}
ev1 = zd.aktualisiere(z, lesung(A["name"], "Trolley Masse", "%s cm" % alt_d, [neu_d], vor_min=60), st, config)
st["vorschlag"]["Trolley Masse"]["zeit"] = (dt.datetime.now().astimezone() - dt.timedelta(minutes=60)).isoformat(
    timespec="seconds")
ok(ev1 and ev1[0]["art"] == "erste_lesung", "A erste Lesung erkannt, noch nichts geaendert")
ev2 = zd.aktualisiere(z, lesung(A["name"], "Trolley Masse", "%s cm" % alt_d, [neu_d]), st, config)
ok(ev2 and ev2[0]["art"] == "korrigiert", "A zweite gleiche Lesung nach 60 Min: korrigiert")
ok(sorted(eintrag(A["name"])["trolley"]["d"], reverse=True) == neu_d, "A neuer Wert %s in handgepaeck.json (Kopie)" % neu_d)
ok(eintrag(A["name"])["korrekturen"][-1]["neu"] == tuple(neu_d) or list(eintrag(A["name"])["korrekturen"][-1]["neu"]) == neu_d,
   "A Korrektur im Eintrag vermerkt")
k = dict(ev2[0], name=A["name"], quelle="https://test.invalid")
titel, text = hc.korrektur_meldung(k)
ok(" -> " in text and ev2[0]["alt_anzeige"] in text and ev2[0]["neu_anzeige"] in text, "A Push Text: " + text[:110])
protokoll.eintrag("korrektur", A["name"], "%s: %s -> %s (TEST)" % ("Trolley Masse", ev2[0]["alt_anzeige"], ev2[0]["neu_anzeige"]))
ok(" -> " in open(protokoll.JSONL, encoding="utf-8").read(), "A Aenderungsprotokoll Eintrag geschrieben (Kopie)")
r = melden.push(titel, text)
ok("ntfy aus" in r and "issue aus" in r, "A Push Weg aufgerufen, im Test stumm (%s)" % r)

# Fall B: gleiche Lesung nach nur 20 Min
stb = {}
B = kandidaten[2]
b_d = sorted(B["trolley"]["d"], reverse=True)
b_neu = [b_d[0] + 1, b_d[1] + 2, b_d[2] + 1]
zd.aktualisiere(z, lesung(B["name"], "Trolley Masse", "x", [b_neu]), stb, config)
stb["vorschlag"]["Trolley Masse"]["zeit"] = (dt.datetime.now().astimezone() - dt.timedelta(minutes=20)).isoformat(
    timespec="seconds")
ev = zd.aktualisiere(z, lesung(B["name"], "Trolley Masse", "x", [b_neu]), stb, config)
ok(ev[0]["art"] == "warte_zweite_lesung" and sorted(eintrag(B["name"])["trolley"]["d"], reverse=True) == b_d,
   "B Abstand 20 Min: wartet, Wert unveraendert")

# Fall C: Sprung > 30 Prozent beim Gewicht
stc = {}
c_kg = C["trolley"]["kg"]
c_neu = round(c_kg * 1.5)
lo, hi = zd.BEREICH["trolley"]["kg"]
if not lo <= c_neu <= hi:
    c_neu = hi if c_kg * 1.3 < hi else lo
zd.aktualisiere(z, lesung(C["name"], "Trolley Gewicht", "%g kg" % c_kg, kg=[c_neu]), stc, config)
stc["vorschlag"]["Trolley Gewicht"]["zeit"] = (dt.datetime.now().astimezone() - dt.timedelta(minutes=60)).isoformat(
    timespec="seconds")
ev = zd.aktualisiere(z, lesung(C["name"], "Trolley Gewicht", "%g kg" % c_kg, kg=[c_neu]), stc, config)
ok(ev and ev[0]["art"] == "abweichung_bestaetigt" and "Sprung" in ev[0].get("grund", "")
   and eintrag(C["name"])["trolley"]["kg"] == c_kg,
   "C Sprung %g -> %g kg: nur Alarm (%s), Wert unveraendert" % (c_kg, c_neu, ev[0].get("grund") if ev else "-"))
ev = zd.aktualisiere(z, lesung(C["name"], "Trolley Gewicht", "%g kg" % c_kg, kg=[c_neu]), stc, config)
ok(ev == [], "C dritte Lesung: kein doppelter Alarm")

# Fall D: Schutzfunktion direkt
ok(not zd.pruefe_plausibel("Trolley Masse", {"d": [55, 40, 23]}, (85, 40, 23), config)[0], "D 85 cm wird abgelehnt")
ok(not zd.pruefe_plausibel("Kleine Tasche Masse", {"d": [40, 30, 15]}, (40, 30, 8), config)[0], "D 8 cm wird abgelehnt")
ok(not zd.pruefe_plausibel("Trolley Masse", {"d": [55, 40, 23]}, (56, 40, 35), config)[0], "D Sprung 23 -> 35 cm abgelehnt")
ok(zd.pruefe_plausibel("Trolley Masse", {"d": [55, 40, 23]}, (56, 45, 25), config)[0], "D 55x40x23 -> 56x45x25 erlaubt")

# Fall E: Seite zeigt 90 cm
D = kandidaten[3]
d_vorher = json.dumps(D["trolley"])
ev = zd.aktualisiere(z, lesung(D["name"], "Trolley Masse", "x", [[90, 40, 23]]), {}, config)
ok(ev[0]["art"] == "unsicher" and json.dumps(D["trolley"]) == d_vorher, "E 90 cm auf der Seite: kein Kandidat, unveraendert")

zd.speichere_zentral(z)  # schreibt nur in die Temp Kopie
nachher = {p: h(p) for p in LIVE}
ok(vorher == nachher, "Live Dateien unveraendert (Hash Vergleich von %d Dateien)" % len(LIVE))
ok(zd.ZENTRAL.startswith(tmp), "Test schrieb nur nach %s" % tmp)

print("\nERGEBNIS: %s" % ("ALLES GRUEN" if not fehler else "%d FEHLER" % len(fehler)))
sys.exit(1 if fehler else 0)
