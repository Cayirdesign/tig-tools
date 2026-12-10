"""Zentrale, immer aktuelle Datendatei handgepaeck.json (Wert, Quelle, zuletzt geprueft).

Die TIG Seite soll spaeter ihre Werte direkt aus dieser Datei lesen. Der Waechter
pflegt sie: jede Pruefung setzt `zuletzt_geprueft` und `pruef_status`.
Automatische Korrektur NUR wenn
  1. die offizielle Seite fuer das Feld genau EINEN plausiblen neuen Wert zeigt,
  2. der Wert im ueblichen Bereich liegt (siehe BEREICH),
  3. zwei Lesungen in getrennten Laeufen (mindestens 50 Minuten Abstand) gleich sind.
Sonst: kein Eingriff, nur Meldung (Push).
Veroeffentlichen (Upload) ist AUS, bis Alpay freigibt (config.json "veroeffentlichen").
"""
import datetime as dt
import json
import os
import shutil

HIER = os.path.dirname(os.path.abspath(__file__))
ZENTRAL = os.path.join(HIER, "handgepaeck.json")
CONFIG = os.path.join(HIER, "config.json")

BEREICH = {
    "trolley": {"d": [(45, 60), (30, 45), (15, 30)], "kg": (5, 15)},
    "tasche": {"d": [(25, 46), (20, 36), (10, 25)], "kg": (2, 10)},
}
STANDARD_CONFIG = {
    "min_intervall_std": 6,
    "max_airlines_pro_lauf": 20,
    "auto_korrektur": False,
    "zweite_lesung_alarm": True,
    "zweite_lesung_min_abstand_min": 50,
    "veroeffentlichen": False,
    "veroeffentlichen_hinweis": "Upload nach cayirdesign.de/tig-daten/ erst nach Alpays Freigabe einschalten",
}


def jetzt_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def lade_config():
    if not os.path.exists(CONFIG):
        json.dump(STANDARD_CONFIG, open(CONFIG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    c = dict(STANDARD_CONFIG)
    c.update(json.load(open(CONFIG, encoding="utf-8")))
    return c


def lade_zentral(seiten_daten):
    """handgepaeck.json laden; fehlt sie, aus unseren Seitenangaben anlegen."""
    if os.path.exists(ZENTRAL):
        z = json.load(open(ZENTRAL, encoding="utf-8"))
    else:
        z = {"beschreibung": "TIG Handgepaeck Daten. Einzige Wahrheit fuer den Checker. Gepflegt vom Daten Waechter.",
             "angelegt": jetzt_iso(), "angelegt_aus": seiten_daten.get("quelle"),
             "stand_seite": seiten_daten.get("stand"), "airlines": []}
        for a in seiten_daten.get("airlines", []):
            z["airlines"].append({
                "name": a["name"], "kategorie": a["kategorie"], "trolley": a["trolley"], "tasche": a["tasche"],
                "quelle": a["quelle"], "zuletzt_geprueft": None, "pruef_status": "neu",
                "zuletzt_bestaetigt": None, "korrekturen": []})
    return z


def speichere_zentral(z):
    z["aktualisiert"] = jetzt_iso()
    tmp = ZENTRAL + ".tmp"
    json.dump(z, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    shutil.move(tmp, ZENTRAL)


def _im_bereich(werte, bereich):
    return all(lo <= v <= hi for v, (lo, hi) in zip(sorted(werte, reverse=True), bereich))


def _kandidat(feld, eintrag, werte):
    """Genau ein plausibler neuer Wert fuer ein Feld, sonst None."""
    teil = "trolley" if feld.startswith("Trolley") else "tasche"
    anderer = eintrag.get("tasche" if teil == "trolley" else "trolley") or {}
    if "Masse" in feld:
        anders_d = sorted(anderer.get("d") or [], reverse=True)
        k = set()
        for g in werte.get("dims", []):
            d = [round(x) for x in g["cm"]]
            if not _im_bereich(d, BEREICH[teil]["d"]):
                continue
            if anders_d and all(abs(a - b) <= 1.6 for a, b in zip(d, anders_d)):
                continue
            k.add(tuple(d))
        return list(k)[0] if len(k) == 1 else None
    if "Gewicht" in feld:
        lo, hi = BEREICH[teil]["kg"]
        anders_kg = anderer.get("kg")
        k = {x for x in werte.get("kg", []) if lo <= x <= hi and x != anders_kg}
        return list(k)[0] if len(k) == 1 else None
    return None


def aktualisiere(z, e, stand_airline, config):
    """Pflegt den Eintrag nach einer Pruefung. Gibt Ereignisse zurueck."""
    ereignisse = []
    eintrag = next((x for x in z["airlines"] if x["name"] == e["name"]), None)
    if eintrag is None:
        return ereignisse
    eintrag["zuletzt_geprueft"] = e["zeit"]
    eintrag["pruef_status"] = e["status"]
    eintrag["pruef_quelle"] = e.get("end_url") or e.get("url")
    if e["status"] == "OK":
        eintrag["zuletzt_bestaetigt"] = e["zeit"]
        stand_airline.pop("vorschlag", None)
        return ereignisse
    alarm_modus = not config.get("auto_korrektur") and config.get("zweite_lesung_alarm")
    if e["status"] != "ABWEICHUNG" or not (config.get("auto_korrektur") or alarm_modus):
        return ereignisse
    vorschlaege = stand_airline.setdefault("vorschlag", {})
    for p in e.get("punkte", []):
        if p["status"] != "abweichend":
            continue
        feld = p["feld"]
        kand = _kandidat(feld, eintrag, e.get("_werte") or {})
        if kand is None:
            vorschlaege.pop(feld, None)
            ereignisse.append({"art": "unsicher", "feld": feld, "alt": p["alt"],
                               "grund": "kein eindeutiger plausibler Wert, bitte manuell pruefen"})
            continue
        alt_v = vorschlaege.get(feld)
        jetzt = dt.datetime.now().astimezone()
        kand_json = list(kand) if isinstance(kand, tuple) else kand
        if alt_v and alt_v["wert"] == kand_json:
            abstand = (jetzt - dt.datetime.fromisoformat(alt_v["zeit"])).total_seconds() / 60
            if abstand >= config.get("zweite_lesung_min_abstand_min", 50) and alarm_modus:
                # GitHub Fassung: Alarm statt Korrektur. Werte bleiben, Abweichung wird vermerkt und gemeldet.
                offen = eintrag.setdefault("offene_abweichungen", [])
                if not any(o["feld"] == feld and o["neu"] == kand_json for o in offen):
                    offen.append({"feld": feld, "alt": p["alt"], "neu": kand_json, "seit": alt_v["zeit"],
                                  "bestaetigt": e["zeit"], "quelle": e.get("end_url") or e.get("url")})
                    ereignisse.append({"art": "abweichung_bestaetigt", "feld": feld, "alt": p["alt"], "neu": kand})
                # schon gemeldet: kein neues Ereignis, Alarm steht in offene_abweichungen
                continue
            if abstand >= config.get("zweite_lesung_min_abstand_min", 50):
                teil = "trolley" if feld.startswith("Trolley") else "tasche"
                ziel = eintrag.get(teil)
                if not isinstance(ziel, dict):
                    ziel = {}
                vorher = json.dumps(ziel, ensure_ascii=False)
                if "Masse" in feld:
                    ziel["d"] = list(kand)
                    ziel.pop("u", None)
                else:
                    ziel["kg"] = kand
                eintrag[teil] = ziel
                eintrag["korrekturen"].append({"zeit": jetzt_iso(), "feld": feld, "alt": p["alt"],
                                               "neu": kand, "quelle": e.get("end_url") or e.get("url"),
                                               "vorher": vorher, "lesungen": [alt_v["zeit"], e["zeit"]]})
                vorschlaege.pop(feld, None)
                ereignisse.append({"art": "korrigiert", "feld": feld, "alt": p["alt"], "neu": kand})
                continue
            ereignisse.append({"art": "warte_zweite_lesung", "feld": feld, "alt": p["alt"], "neu": kand})
        else:
            vorschlaege[feld] = {"wert": list(kand) if isinstance(kand, tuple) else kand, "zeit": e["zeit"]}
            ereignisse.append({"art": "erste_lesung", "feld": feld, "alt": p["alt"], "neu": kand})
    return ereignisse


def als_unsere_werte(z):
    return {x["name"]: {"trolley": x["trolley"], "tasche": x["tasche"]} for x in z["airlines"]}
