#!/usr/bin/env python3
"""TIG Daten Waechter: Schnellpruefung alle 30 Minuten (ohne Browser, schont den Mac).

Ablauf je Airline (Quellen: airlines.json, unsere Werte: handgepaeck.json):
  1. Einfacher Abruf der offiziellen Seite (Zeitlimit 15 s, eigener User Agent, ETag und
     If-Modified-Since, damit unveraenderte Seiten kaum Last erzeugen).
  2. Stehen ALLE unsere Werte auf der Seite: Angabe bestaetigt, `zuletzt_geprueft` und
     `zuletzt_bestaetigt` = jetzt (pruef_art "schnell"). Die volle Browser Pruefung fuer diese
     Airline wird auf 6 Stunden geschoben.
  3. Fehlt ein Wert oder haben sich die Zahlen auf der Seite geaendert: NICHTS wird geaendert,
     die Airline wird sofort fuer die volle Browser Pruefung (handgepaeck_check.py) vorgemerkt.
     Nur die volle Pruefung darf korrigieren (zwei gleiche Lesungen, plausibler Bereich).
  4. Seite blockt einfache Abrufe (403, leere Huelle) oder ist ein PDF: Schnellpruefung fuer diese
     Airline 24 Stunden aussetzen, die volle Browser Pruefung uebernimmt (stuendlich, bei Sperre
     6 bis 24 Stunden).
  5. Unsicherheits Alarm: Airlines, deren Angaben seit mehr als 72 Stunden nicht bestaetigt sind
     oder die einen Problemstatus haben, werden in handgepaeck.json markiert (Widget zeigt dann
     "zuletzt bestaetigt am ...") und per Push gemeldet, sobald die Liste neue Eintraege bekommt
     (sonst montags eine Erinnerung). Es wird nie geraten.

Aufruf:  python schnellcheck.py [--ohne-push] [--nur NAME]
Ausgabe auf stdout nur bei neuen Meldungen.
"""
import argparse
import datetime as dt
import hashlib
import html as H
import json
import os
import random
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
from handgepaeck_check import lies_werte, vergleiche, UA, push, ist_wartung  # noqa: E402
import protokoll  # noqa: E402
import zustand  # noqa: E402
import zentrale_daten as zd  # noqa: E402

AIRLINES = os.path.join(HIER, "airlines.json")
STAND = os.path.join(HIER, "stand.json")
SPERRE = os.path.join(HIER, ".handgepaeck.lock")
LOG = os.path.join(HIER, "verlauf.log")
VOLL_NACH_OK = 6 * 3600          # volle Browser Pruefung spaetestens alle 6 Std
SCHNELL_SPERRE = 24 * 3600       # Seite blockt einfache Abrufe: 24 Std aussetzen
UNSICHER_NACH_STD = 72           # (alt, nicht mehr benutzt) frueher 72 Std fuer automatische Bestaetigung
HAND_GUELTIG_TAGE = 7            # Handpruefung gilt wie jede echte Bestaetigung 7 Tage (Audit 21.12.2026)
ECHT_GUELTIG_TAGE = 7            # aelter als 7 Tage ohne echte Bestaetigung = Hinweis "bitte bei der Airline pruefen"
MAC_DATEI = os.path.join(HIER, "mac_bestaetigungen.json")
HAND_DATEI = os.path.join(HIER, "hand_bestaetigungen.json")   # belegte Handpruefungen (manuell_bestaetigen.py)
PROBLEM = ("ABWEICHUNG", "WEG", "NICHT_LESBAR", "UNBESTAETIGT", "FEHLER", "ROBOTS_VERBOTEN")


def jetzt():
    return dt.datetime.now().astimezone()


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s SCHNELL %s\n" % (jetzt().strftime("%Y-%m-%d %H:%M:%S"), msg))


def text_aus_html(h):
    h = re.sub(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<(br|/p|/li|/div|/tr|/td|/th|/h\d|/dt|/dd)[^>]*>", " ", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", H.unescape(h)).strip()


def abrufen(url, sch):
    """Gibt (status, text, etag, last_modified) zurueck. status 304 = unveraendert."""
    kopf = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"}
    if sch.get("etag"):
        kopf["If-None-Match"] = sch["etag"]
    if sch.get("last_modified"):
        kopf["If-Modified-Since"] = sch["last_modified"]
    req = urllib.request.Request(url, headers=kopf)
    try:
        with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:
            roh = r.read(3_000_000)
            cs = r.headers.get_content_charset() or "utf-8"
            return r.status, roh.decode(cs, "replace"), r.headers.get("ETag"), r.headers.get("Last-Modified")
    except urllib.error.HTTPError as e:
        return e.code, "", None, None
    except Exception as e:
        return 0, "FEHLER %s" % str(e)[:120], None, None


def fingerabdruck(werte):
    teile = sorted({"x".join("%g" % round(v) for v in d["cm"]) for d in werte["dims"]}) + \
        ["%gkg" % k for k in werte["kg"]]
    return hashlib.sha256("|".join(teile).encode()).hexdigest()[:12], teile


def anzeige(ts):
    return dt.datetime.fromisoformat(ts).strftime("%d.%m.%Y, %H:%M Uhr") if ts else None


def _iso(ts):
    try:
        return dt.datetime.fromisoformat(ts) if ts else None
    except Exception:
        return None


def lade_mac_bestaetigungen():
    """Bestaetigungen des Mac Waechters (Heimanschluss, gleiche Pruefung, andere IP).
    Schreibt der Mac per mac_bruecke.py ins Repo. Nur Eintraege mit exakt unseren Werten zaehlen."""
    try:
        return json.load(open(MAC_DATEI, encoding="utf-8")).get("airlines", {})
    except Exception:
        return {}


def unsicherheit(zentral, stand, ohne_push):
    """Ehrlichkeits Regel (Audit 21.12.2026): Eine Airline gilt nur als aktuell bestaetigt, wenn ihre
    letzte ECHTE Bestaetigung hoechstens ECHT_GUELTIG_TAGE alt ist. Echt = automatische Pruefung
    (GitHub oder Mac) mit allen Werten auf der offiziellen Seite, oder dokumentierte Handpruefung
    (manuell_bestaetigen.py). Aelter: aktuell_bestaetigt false, Hinweis 'zuletzt bestaetigt am ...,
    bitte bei der Airline pruefen'. Werte werden dabei nie geaendert. Neue unsichere Airlines per Push."""
    grenze = jetzt() - dt.timedelta(days=ECHT_GUELTIG_TAGE)
    mac = lade_mac_bestaetigungen()
    try:
        hand_datei = json.load(open(HAND_DATEI, encoding="utf-8")).get("airlines", {})
    except Exception:
        hand_datei = {}
    unsicher = []
    zaehl = {"automatisch": 0, "von Hand": 0, "offen": 0}
    for e in zentral["airlines"]:
        status = e.get("pruef_status")
        h = hand_datei.get(e["name"])
        if (h and h.get("werte") == {"trolley": e.get("trolley"), "tasche": e.get("tasche")} and _iso(h.get("bestaetigt"))
                and (not _iso(e.get("manuell_bestaetigt")) or _iso(h["bestaetigt"]) > _iso(e["manuell_bestaetigt"]))):
            e["manuell_bestaetigt"], e["manuell_von"] = h["bestaetigt"], h.get("von")
            e["manuell_beleg"] = h.get("beleg")
        hand = e.get("manuell_bestaetigt")
        m = mac.get(e["name"])
        if m and m.get("werte") == {"trolley": e.get("trolley"), "tasche": e.get("tasche")} and _iso(m.get("bestaetigt")):
            e["mac_bestaetigt"] = m["bestaetigt"]
            e["mac_quelle"] = m.get("quelle")
        else:
            e.pop("mac_bestaetigt", None)
            e.pop("mac_quelle", None)
        e["manuell_bestaetigt_anzeige"] = dt.datetime.fromisoformat(hand).strftime("%d.%m.%Y") if hand else None
        kand = []  # (zeit, art, ort)
        if _iso(e.get("zuletzt_bestaetigt")) and status not in PROBLEM:
            kand.append((_iso(e["zuletzt_bestaetigt"]), "automatisch", e.get("bestaetigt_ort") or "github"))
        if _iso(e.get("mac_bestaetigt")) and status not in ("ABWEICHUNG", "WEG"):
            kand.append((_iso(e["mac_bestaetigt"]), "automatisch", "mac"))
        if _iso(hand) and status in ("BLOCKIERT", "TEILWEISE", "neu", None):
            kand.append((_iso(hand), "von Hand", "hand"))
        # letzte echte Bestaetigung ueberhaupt (fuer den Hinweis), unabhaengig vom aktuellen Status
        alle = [x for x in (_iso(e.get("zuletzt_bestaetigt")), _iso(e.get("mac_bestaetigt")), _iso(hand)) if x]
        letzte = max(alle) if alle else None
        e["letzte_echte_bestaetigung"] = letzte.isoformat(timespec="seconds") if letzte else None
        bester = max(kand, key=lambda k: k[0]) if kand else None
        if bester and bester[0] >= grenze:
            e["aktuell_bestaetigt"], e["bestaetigt_art"] = True, bester[1]
            if bester[2] == "mac":
                # Mac Lesung ist neuer: als letzte automatische Bestaetigung anzeigen (Widget nutzt zuletzt_bestaetigt)
                e["zuletzt_bestaetigt"] = e["mac_bestaetigt"]
                e["bestaetigt_ort"] = "mac"
            elif bester[1] == "automatisch":
                e["bestaetigt_ort"] = "mac" if e.get("zuletzt_bestaetigt") == e.get("mac_bestaetigt") else "github"
            e["zuletzt_bestaetigt_anzeige"] = anzeige(e.get("zuletzt_bestaetigt"))
            e.pop("hinweis_anzeige", None)
            zaehl[bester[1]] += 1
            continue
        e["zuletzt_bestaetigt_anzeige"] = anzeige(e.get("zuletzt_bestaetigt"))
        e["aktuell_bestaetigt"], e["bestaetigt_art"] = False, None
        e["hinweis_anzeige"] = ("Zuletzt bestätigt am %s, bitte bei der Airline prüfen" % letzte.strftime("%d.%m.%Y")
                                if letzte else "Noch nicht bestätigt, bitte bei der Airline prüfen")
        zaehl["offen"] += 1
        if status in ("ABWEICHUNG", "WEG", "NICHT_LESBAR", "UNBESTAETIGT", "FEHLER", "ROBOTS_VERBOTEN"):
            grund = "Status %s" % status
        elif letzte:
            grund = "letzte echte Bestaetigung %s, aelter als %d Tage (Status %s)" % (
                letzte.strftime("%d.%m.%Y"), ECHT_GUELTIG_TAGE, status)
        else:
            grund = "noch nie echt bestaetigt (Status %s)" % status
        unsicher.append((e["name"], grund))
    zentral["bestaetigung_regel"] = {"frist_tage": ECHT_GUELTIG_TAGE, "automatisch": zaehl["automatisch"],
                                     "von_hand": zaehl["von Hand"], "offen": zaehl["offen"],
                                     "berechnet": jetzt().isoformat(timespec="seconds")}
    al = stand.setdefault("_alarm", {})
    vorher = set(al.get("liste", []))
    jetzt_namen = {n for n, _ in unsicher}
    neu = sorted(jetzt_namen - vorher)
    weg = sorted(vorher - jetzt_namen)
    heute = jetzt().strftime("%Y-%m-%d")
    montag = jetzt().weekday() == 0 and al.get("erinnert") != heute and jetzt().hour >= 8
    if neu:
        for n, g in unsicher:
            if n in neu:
                protokoll.eintrag("alarm", n, "unsicher: %s. Wird im Checker mit 'zuletzt bestaetigt am' angezeigt, "
                                             "nicht geraten. Bitte von Hand pruefen." % g)
    for n in weg:
        protokoll.eintrag("alarm", n, "wieder bestaetigt, Alarm aufgehoben")
    if (neu or montag) and unsicher and not ohne_push:
        text = ("Neu unsicher: %s. " % ", ".join(neu) if neu else "Wochen Erinnerung. ") + \
            "Insgesamt %d Airlines ohne aktuelle Bestaetigung. Liste: tools/handgepaeck/AENDERUNGSPROTOKOLL.md" % len(unsicher)
        r = push("TIG Handgepaeck: bitte von Hand pruefen", text[:900], 3)
        log("Alarm Push: %s" % r)
        if montag:
            al["erinnert"] = heute
    al["liste"] = sorted(jetzt_namen)
    al["stand"] = jetzt().isoformat(timespec="seconds")
    return unsicher, neu


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ohne-push", action="store_true")
    ap.add_argument("--nur", action="append")
    ap.add_argument("--ohne-lastpruefung", action="store_true")
    ap.add_argument("--nur-abschluss", action="store_true", help="nur Zeitstempel und Unsicherheit neu berechnen")
    args = ap.parse_args()

    if os.path.exists(SPERRE):
        try:
            os.kill(int(open(SPERRE).read().strip()), 0)
            log("uebersprungen: anderer Lauf aktiv")
            return
        except Exception:
            pass
    if not args.ohne_lastpruefung and not args.nur and not args.nur_abschluss:
        try:
            if not os.path.exists("/Users/cayirdesign/Agentur/tools/helfer_waechter.py"):
                raise FileNotFoundError("kein Mac")
            r = subprocess.run(["/usr/bin/python3", "/Users/cayirdesign/Agentur/tools/helfer_waechter.py", "--darf-starten"],
                               capture_output=True, text=True, timeout=60,
                               env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
            if r.returncode == 1:
                log("verschoben: helfer_waechter meldet Warteschlange")
                return
        except Exception:
            pass
    open(SPERRE, "w").write(str(os.getpid()))
    meldungen = []
    try:
        daten = json.load(open(AIRLINES, encoding="utf-8"))
        stand = zustand.lade(STAND)
        zentral = json.load(open(zd.ZENTRAL, encoding="utf-8"))
        eintraege = {e["name"]: e for e in zentral["airlines"]}
        now = time.time()
        zaehl = {"bestaetigt": 0, "voll_vorgemerkt": 0, "ausgesetzt": 0, "uebersprungen": 0}
        for a in ([] if args.nur_abschluss else daten["airlines"]):
            name = a["name"]
            if args.nur and name not in args.nur:
                continue
            e = eintraege.get(name)
            st = stand.setdefault(name, {})
            sch = st.setdefault("schnell", {})
            if e is None or a["url"].lower().endswith(".pdf") or "/content/dam/" in a["url"]:
                zaehl["uebersprungen"] += 1
                continue
            if now < sch.get("gesperrt_bis", 0) or st.get("status") == "BLOCKIERT":
                zaehl["uebersprungen"] += 1
                continue
            werte_unser = {"trolley": e["trolley"], "tasche": e["tasche"]}
            code, roh, etag, lm = abrufen(a["url"], sch)
            zeit = jetzt().isoformat(timespec="seconds")
            sch["letzter"] = zeit
            if code == 304 and sch.get("letztes_ergebnis") == "ok":
                ergebnis, fp, teile = "ok", sch.get("fingerabdruck"), None
            elif code == 200 and len(roh) > 800:
                text = text_aus_html(roh)
                seite = {"titel": "", "text": text}
                if ist_wartung(seite) and len(text) < 3000:
                    log("%s: Wartungsseite, naechster Lauf" % name)
                    continue
                punkte, _ = vergleiche(werte_unser, text, text)
                fp, teile = fingerabdruck(lies_werte(text))
                ergebnis = "ok" if punkte and all(p["status"].startswith("ok") for p in punkte) else "unklar"
                if len(text) < 1500 and ergebnis != "ok":
                    ergebnis = "huelle"
                sch["etag"], sch["last_modified"] = etag, lm
            else:
                ergebnis, fp, teile = "huelle", None, None

            if ergebnis == "huelle":
                sch["gesperrt_bis"] = now + SCHNELL_SPERRE
                sch["grund"] = "HTTP %s, einfacher Abruf geblockt oder leere Seite" % code
                zaehl["ausgesetzt"] += 1
                log("%s: Schnellpruefung 24 Std ausgesetzt (HTTP %s), Browser Pruefung uebernimmt" % (name, code))
                continue
            sch.pop("gesperrt_bis", None)
            fp_alt = sch.get("fingerabdruck")
            if fp and fp_alt and fp != fp_alt:
                protokoll.eintrag("werte_seite", name, "Zahlen auf der Airline Seite haben sich geaendert "
                                  "(unsere Werte %s). Volle Pruefung vorgemerkt." % (
                                      "weiter vorhanden" if ergebnis == "ok" else "NICHT mehr alle vorhanden"),
                                  quelle=a["url"], werte_neu=teile)
                st["naechster_abruf"] = 0
                zaehl["voll_vorgemerkt"] += 1
            if fp:
                sch["fingerabdruck"] = fp
            sch["letztes_ergebnis"] = ergebnis
            if ergebnis == "ok":
                alt_status = e.get("pruef_status")
                e["zuletzt_geprueft"] = e["zuletzt_bestaetigt"] = zeit
                e["pruef_art"] = "schnell"
                if alt_status != "OK":
                    # Schnellpruefung sieht alle Werte, die volle Pruefung bestaetigt den Status
                    st["naechster_abruf"] = 0
                    zaehl["voll_vorgemerkt"] += 1
                else:
                    if st.get("naechster_abruf", 0) != 0:
                        st["naechster_abruf"] = max(st.get("naechster_abruf", 0), now + VOLL_NACH_OK)
                zaehl["bestaetigt"] += 1
            else:
                st["naechster_abruf"] = 0
                zaehl["voll_vorgemerkt"] += 1
                protokoll.eintrag("unsicher", name, "Schnellpruefung findet nicht alle unsere Werte, nichts geaendert, "
                                  "volle Browser Pruefung vorgemerkt", quelle=a["url"])
            time.sleep(random.uniform(1.0, 2.5))

        unsicher, neu = unsicherheit(zentral, stand, args.ohne_push)
        letzte = max((e.get("zuletzt_geprueft") or "" for e in zentral["airlines"]), default="")
        zentral["zuletzt_geprueft_gesamt"] = letzte or None
        zentral["stand_anzeige"] = anzeige(letzte) if letzte else zentral.get("stand_anzeige")
        zentral["unsicher_anzahl"] = len(unsicher)
        zd.speichere_zentral(zentral)
        zustand.speichere(stand, STAND)
        protokoll.schreibe_md()
        log("fertig: %s, unsicher %d" % (", ".join("%s %d" % kv for kv in zaehl.items()), len(unsicher)))
        if neu:
            meldungen.append("Neu unsicher: " + ", ".join(neu))
    finally:
        try:
            os.remove(SPERRE)
        except Exception:
            pass
    if meldungen:
        print("TIG Handgepaeck Schnellpruefung: " + "; ".join(meldungen))


if __name__ == "__main__":
    main()
