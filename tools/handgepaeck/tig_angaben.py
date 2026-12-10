"""Liest UNSERE Angaben von den TIG Unterseiten aus (nur lesen, nie schreiben).

Handgepaeck Checker: Datenblock `var A = [...]` im Seitenquelltext.
  Reihenfolge der Quellen: 1. Livefassung tigreisen.de (sobald eingebaut),
  2. Uebergabefassung auf cayirdesign.de, 3. lokale Enddatei.
Brueckentage Planer: tigreisen.de/brueckentage-planer, gerendert mit Chrome
  (Feiertagstabelle #holTable, Plantabelle, Fliesstext), Rueckfall: Quelltext.
"""
import json
import os
import re
import ssl
import urllib.request

HIER = os.path.dirname(os.path.abspath(__file__))
UA = "TIG-Daten-Waechter/1.0 (+https://tigreisen.de; Korrektheitspruefung, max 1 Abruf pro Stunde; kontakt: info@cayirdesign.de)"

HG_QUELLEN = [
    ("live", "https://tigreisen.de/handgepaeck-checker"),
    ("uebergabe", "https://cayirdesign.de/uebergabe/tig-handgepaeck-701c3e1b/Checker_Vorschau.html"),
    ("lokal", os.path.join(HIER, "widget", "vorlage.html")),
]
PLANER_URL = "https://tigreisen.de/brueckentage-planer"


def hole(url, timeout=30, ua=UA):
    """Einfacher Abruf mit Weiterleitungen. Gibt (status, end_url, text) zurueck."""
    req = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    })
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            roh = r.read()
            cs = r.headers.get_content_charset() or "utf-8"
            return r.status, r.geturl(), roh.decode(cs, "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, url, body
    except Exception as e:  # Netzwerkfehler
        return 0, url, "FEHLER: %s" % e


def parse_checker(html):
    """Holt STAND und Airline Liste aus dem Checker Quelltext."""
    m = re.search(r"var A = (\[.*?\n\s*\]);", html, re.S)
    if not m:
        return None, None
    roh = json.loads(m.group(1))
    stand = re.search(r"var STAND = '([^']+)'", html)
    out = []
    for name, cat, t, p, q in roh:
        out.append({"name": name, "kategorie": cat, "trolley": t, "tasche": p, "quelle": q})
    return (stand.group(1) if stand else None), out


def lade_handgepaeck():
    """Erste Quelle, die einen gueltigen Datenblock liefert, gewinnt."""
    protokoll = []
    for art, ort in HG_QUELLEN:
        if ort.startswith("http"):
            st, end, html = hole(ort)
            # tigreisen.de liefert bei fehlenden Seiten 404 oder Soft 404 (200 mit leerer Huelle)
            stand, daten = parse_checker(html) if st == 200 else (None, None)
            protokoll.append({"art": art, "url": ort, "status": st, "end_url": end,
                              "datenblock": bool(daten)})
        else:
            if not os.path.exists(ort):
                protokoll.append({"art": art, "datei": ort, "vorhanden": False})
                continue
            stand, daten = parse_checker(open(ort, encoding="utf-8").read())
            protokoll.append({"art": art, "datei": os.path.normpath(ort), "datenblock": bool(daten)})
        if daten:
            return {"quelle_art": art, "quelle": ort, "stand": stand, "airlines": daten, "protokoll": protokoll}
    return {"quelle_art": None, "airlines": [], "protokoll": protokoll}


def lade_planer(bundesland="NW", jahr=2027):
    """Rendert den Planer und liest Feiertagstabelle, Plan und Text aus."""
    ergebnis = {"url": PLANER_URL, "bundesland": bundesland, "jahr": jahr}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            pg = b.new_page(user_agent=UA)
            resp = pg.goto(PLANER_URL, wait_until="networkidle", timeout=60000)
            ergebnis["status"] = resp.status if resp else None
            pg.wait_for_selector("#holTable", timeout=30000)
            pg.select_option("#state", bundesland)
            pg.select_option("#year", str(jahr))
            pg.wait_for_timeout(1500)
            daten = pg.evaluate("""() => {
              const zeilen = t => [...t.rows].map(r => [...r.cells].map(c => c.innerText.replace(/\\s+/g,' ').trim()));
              const ht = document.querySelector('#holTable');
              const pt = [...document.querySelectorAll('table')].find(t => t !== ht);
              return {feiertage: ht ? zeilen(ht) : [], plan: pt ? zeilen(pt) : [],
                      text: document.body.innerText, titel: document.title};
            }""")
            b.close()
        kopf, *rows = daten["feiertage"] or [[]]
        ergebnis["feiertage"] = [
            {"datum": r[0], "wochentag": r[1], "name": r[2], "gilt_in": r[3], "potenzial": r[4] if len(r) > 4 else ""}
            for r in rows if len(r) >= 4]
        ergebnis["plan"] = daten["plan"]
        ergebnis["text"] = daten["text"]
        ergebnis["titel"] = daten["titel"]
        ergebnis["methode"] = "chrome_headless"
    except Exception as e:
        st, end, html = hole(PLANER_URL)
        ergebnis.update({"status": st, "methode": "quelltext", "fehler_render": str(e)[:300],
                         "feiertage": [], "plan": [],
                         "text": re.sub(r"<[^>]+>", " ", html)})
    return ergebnis


if __name__ == "__main__":
    hg = lade_handgepaeck()
    pl = lade_planer()
    pl_kurz = {k: v for k, v in pl.items() if k != "text"}
    pl_kurz["text_zeichen"] = len(pl.get("text", ""))
    json.dump({"handgepaeck": hg, "brueckentage": pl_kurz}, open(os.path.join(HIER, "unsere_angaben.json"), "w"),
              ensure_ascii=False, indent=1)
    print("Handgepaeck:", hg["quelle_art"], len(hg["airlines"]), "Airlines, Stand", hg.get("stand"))
    for p_ in hg["protokoll"]:
        print("  ", p_)
    print("Planer:", pl.get("methode"), pl.get("status"), len(pl.get("feiertage", [])), "Feiertage")
