"""Aenderungsprotokoll des TIG Daten Waechters (seit 10.12.2026).

Jede Statusaenderung, jede geaenderte Gepaeckangabe auf einer Airline Seite, jede automatische
Korrektur und jeder Unsicherheits Alarm wird als eine Zeile in aenderungsprotokoll.jsonl
angehaengt (nie geloescht). AENDERUNGSPROTOKOLL.md zeigt die letzten 300 Eintraege lesbar.
"""
import datetime as dt
import json
import os

HIER = os.path.dirname(os.path.abspath(__file__))
JSONL = os.path.join(HIER, "aenderungsprotokoll.jsonl")
MD = os.path.join(HIER, "AENDERUNGSPROTOKOLL.md")

ARTEN = {
    "status": "Status geaendert",
    "werte_seite": "Gepaeckangaben auf der Airline Seite geaendert",
    "korrektur": "Unsere Angabe automatisch korrigiert",
    "unsicher": "Unsicher, nicht automatisch korrigiert",
    "alarm": "Alarm",
    "abweichung": "Abweichung bestaetigt (Alarm, nicht korrigiert)",
    "quelle": "Quelle",
    "system": "System",
}


def jetzt_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def eintrag(art, airline, text, **daten):
    z = {"zeit": jetzt_iso(), "art": art, "airline": airline, "text": text}
    z.update(daten)
    with open(JSONL, "a", encoding="utf-8") as f:
        f.write(json.dumps(z, ensure_ascii=False) + "\n")
    return z


def lies(n=300):
    if not os.path.exists(JSONL):
        return []
    zeilen = open(JSONL, encoding="utf-8").read().splitlines()
    out = []
    for z in zeilen[-n:]:
        try:
            out.append(json.loads(z))
        except Exception:
            pass
    return out


def schreibe_md():
    e = lies()
    md = ["# Aenderungsprotokoll TIG Handgepaeck Daten", "",
          "Neueste oben. Vollstaendig: aenderungsprotokoll.jsonl (wird nie geloescht).", ""]
    if not e:
        md.append("Noch keine Eintraege.")
    for z in reversed(e):
        md.append("- %s · %s · %s: %s" % (z["zeit"][:16].replace("T", " "), ARTEN.get(z["art"], z["art"]),
                                         z.get("airline") or "-", z["text"]))
    open(MD, "w", encoding="utf-8").write("\n".join(md) + "\n")
