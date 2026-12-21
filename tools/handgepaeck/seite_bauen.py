#!/usr/bin/env python3
"""Baut die oeffentliche GitHub Pages Seite fuer den Handgepaeck Checker.

Schreibt nach <site>/handgepaeck/:
  handgepaeck.json            die Daten, die das Widget auf tigreisen.de laedt (CORS: GitHub Pages erlaubt alle)
  aenderungsprotokoll.json    die letzten 300 Eintraege (vollstaendig: aenderungsprotokoll.jsonl im Repo)
  einbau-code.html            der fertige Einbau Code als reine Textdatei zum Kopieren (nur Code)
  code.html                   Seite mit Knopf "Code kopieren" (fuer Christoph)
  index.html                  Status Seite: Waechter Stand, Pruefstand je Airline, Protokoll, Checker Vorschau
                              (noindex, damit Google sie nicht als doppelten Inhalt sieht)
Aufruf: python seite_bauen.py --site ../../site --basis https://<konto>.github.io/<repo>
"""
import argparse
import html
import json
import os
import shutil
import subprocess
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
import protokoll  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=os.path.join(HIER, "..", "..", "site"))
    ap.add_argument("--basis", default=os.environ.get("PAGES_BASIS", ""), help="z. B. https://cayirdesign.github.io/tig-tools")
    args = ap.parse_args()
    basis = args.basis.rstrip("/")
    ziel = os.path.join(args.site, "handgepaeck")
    os.makedirs(ziel, exist_ok=True)
    daten_url = (basis + "/handgepaeck/handgepaeck.json") if basis else "handgepaeck.json"

    # 1. Daten
    # Ehrlichkeits Regel (Audit 21.12.2026): config "ueber_frist" = "hinweis" (Standard, Airline bleibt mit Hinweis
    # sichtbar) oder "ausblenden" (Airlines ohne echte Bestaetigung in 7 Tagen fehlen in der veroeffentlichten Datei).
    try:
        ueber_frist = json.load(open(os.path.join(HIER, "config.json"), encoding="utf-8")).get("ueber_frist", "hinweis")
    except Exception:
        ueber_frist = "hinweis"
    daten = json.load(open(os.path.join(HIER, "handgepaeck.json"), encoding="utf-8"))
    if ueber_frist == "ausblenden":
        vorher = len(daten["airlines"])
        daten["airlines"] = [a for a in daten["airlines"] if a.get("aktuell_bestaetigt")]
        daten["ausgeblendet_anzahl"] = vorher - len(daten["airlines"])
        if len(daten["airlines"]) < 20:  # Widget verlangt mindestens 20, sonst lieber alle mit Hinweis zeigen
            daten = json.load(open(os.path.join(HIER, "handgepaeck.json"), encoding="utf-8"))
    json.dump(daten, open(os.path.join(ziel, "handgepaeck.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(protokoll.lies(300), open(os.path.join(ziel, "aenderungsprotokoll.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    # 2. Einbau Code (Daten von Pages, Fallback = aktueller Stand eingebettet)
    code = os.path.join(ziel, "einbau-code.html")
    subprocess.run([sys.executable, os.path.join(HIER, "widget_bauen.py"), "--daten-url", daten_url, "--ziel", code],
                   check=True, capture_output=True)
    widget = open(code, encoding="utf-8").read()
    z = json.load(open(os.path.join(HIER, "handgepaeck.json"), encoding="utf-8"))

    # 3. Seite mit Kopierknopf
    code_seite = """<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Handgepäck Checker: Einbau Code</title>
<style>body{margin:0;background:#151a24;color:#fff;font:16px/1.6 -apple-system,Segoe UI,Roboto,sans-serif}
.w{max-width:860px;margin:0 auto;padding:28px 20px}h1{color:#eac77e;font-size:26px;margin:0 0 10px}
ol{padding-left:22px}li{margin:6px 0}button{background:#eac77e;color:#151a24;border:0;border-radius:10px;
padding:14px 22px;font-size:18px;font-weight:700;cursor:pointer}pre{background:#202838;border-radius:10px;padding:14px;
max-height:240px;overflow:auto;font-size:12px;white-space:pre-wrap;word-break:break-all}#ok{margin-left:12px;color:#7fd99a}
a{color:#eac77e}</style></head><body><div class="w"><h1>Handgepäck Checker: Einbau Code</h1>
<ol><li>Auf den goldenen Knopf klicken. Der komplette Code liegt dann in der Zwischenablage.</li>
<li>Im CMS die Seite <b>handgepaeck-checker</b> öffnen, ins HTML Element klicken, alten Inhalt komplett markieren (Strg+A) und den Code einfügen (Strg+V).</li>
<li>Speichern. Fertig. Die Airline Angaben aktualisieren sich ab jetzt von selbst.</li></ol>
<p><button id="b">Code kopieren</button><span id="ok"></span></p>
<p style="font-size:14px;opacity:.8">Stand des Codes: %(stand)s · %(n)d Airlines · <a href="index.html">Prüfstand ansehen</a></p>
<pre id="c">%(code)s</pre></div>
<script>document.getElementById('b').onclick=function(){var t=document.getElementById('c').textContent;
function ok(){document.getElementById('ok').textContent='Kopiert ('+t.length+' Zeichen)';}
if(navigator.clipboard){navigator.clipboard.writeText(t).then(ok,function(){fb()});}else fb();
function fb(){var r=document.createRange();r.selectNodeContents(document.getElementById('c'));var s=getSelection();
s.removeAllRanges();s.addRange(r);document.execCommand('copy');ok();}};</script></body></html>""" % {
        "stand": html.escape(z.get("stand_anzeige") or ""), "n": len(z["airlines"]), "code": html.escape(widget)}
    open(os.path.join(ziel, "code.html"), "w", encoding="utf-8").write(code_seite)

    # 4. Status Seite (wie die Staging Seite auf dem Mac)
    proto = protokoll.lies(60)
    auto = [a for a in z["airlines"] if a.get("bestaetigt_art") == "automatisch"]
    hand = [a for a in z["airlines"] if a.get("bestaetigt_art") == "von Hand"]
    offen = [a for a in z["airlines"] if not a.get("aktuell_bestaetigt")]
    abw = [a for a in z["airlines"] if a.get("offene_abweichungen")]
    zeilen = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><a href=\"%s\" target=\"_blank\" rel=\"noopener\">Quelle</a></td></tr>" % (
            html.escape(a["name"]), html.escape(str(a.get("pruef_status"))),
            html.escape(a.get("bestaetigt_art") or "offen"),
            html.escape((a.get("zuletzt_bestaetigt_anzeige") if a.get("bestaetigt_art") == "automatisch"
                         else a.get("manuell_bestaetigt_anzeige")) or "-"),
            html.escape(a.get("pruef_quelle") or a["quelle"]))
        for a in sorted(z["airlines"], key=lambda a: (a.get("bestaetigt_art") != "automatisch", a["name"])))
    proto_html = "".join("<li><b>%s</b> · %s · %s</li>" % (
        html.escape(p["zeit"][:16].replace("T", " ")), html.escape(p.get("airline") or "System"), html.escape(p["text"]))
        for p in reversed(proto[-25:]))
    abw_html = "".join("<li><b>%s</b>: %s</li>" % (html.escape(a["name"]), html.escape("; ".join(
        "%s alt %s, Seite zeigt %s" % (o["feld"], o["alt"], o["neu"]) for o in a["offene_abweichungen"])))
        for a in abw) or "<li>keine</li>"
    seite = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="robots" content="noindex,nofollow"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Daten Wächter: Handgepäck Checker</title>
<style>body{margin:0;font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f4f6f8;color:#1b2430}
.stg{background:#1b2430;color:#fff;padding:10px 18px;font-size:14px}.stg b{color:#ffd166}
.box{max-width:1180px;margin:18px auto;background:#fff;border-radius:14px;padding:18px 22px;box-shadow:0 2px 10px rgba(0,0,0,.06)}
.kpi{display:flex;gap:14px;flex-wrap:wrap}.kpi div{flex:1;min-width:150px;background:#f4f6f8;border-radius:10px;padding:10px 14px}
.kpi b{display:block;font-size:24px}table{width:100%%;border-collapse:collapse;font-size:13px}td,th{padding:5px 8px;border-bottom:1px solid #eee;text-align:left}
details summary{cursor:pointer;font-weight:600;margin:8px 0}ul{font-size:13px}</style></head><body>
<div class="stg"><b>Daten Wächter</b> für den Handgepäck Checker. Daten: <a style="color:#ffd166" href="handgepaeck.json">handgepaeck.json</a> · <a style="color:#ffd166" href="code.html">Einbau Code</a></div>
<div class="box"><h2 style="margin-top:0">Prüfstand</h2>
<div class="kpi"><div><b>%(auto)d</b>automatisch bestätigt (letzte 7 Tage)</div><div><b>%(hand)d</b>von Hand bestätigt (letzte 7 Tage)</div>
<div><b>%(offen)d</b>älter als 7 Tage: Hinweis „bitte bei der Airline prüfen“</div><div><b>%(stand)s</b>zuletzt geprüft</div></div>
<p style="font-size:13px">Takt: alle 30 Minuten Schnellprüfung ohne Browser, Browser Prüfung höchstens 8 Airlines je Lauf (je Airline höchstens 1 Mal pro Stunde), gesperrte Seiten 6 bis 24 Std Pause. Zeigt eine Airline Seite zwei Mal im Abstand von mindestens 50 Minuten denselben anderen Wert, gibt es einen Alarm. Die Daten werden nicht automatisch geändert.</p>
<h3>Bestätigte Abweichungen (Alarm)</h3><ul>%(abw)s</ul>
<details><summary>Alle Airlines und Prüfstand</summary><table><tr><th>Airline</th><th>Status</th><th>Bestätigt</th><th>Am</th><th></th></tr>%(zeilen)s</table></details>
<details open><summary>Änderungsprotokoll (neueste 25)</summary><ul>%(proto)s</ul></details></div>
<div class="box"><h2 style="margin-top:0">Vorschau Checker</h2>%(widget)s</div></body></html>""" % {
        "auto": len(auto), "hand": len(hand), "offen": len(offen), "stand": html.escape(z.get("stand_anzeige") or "-"),
        "zeilen": zeilen, "proto": proto_html, "abw": abw_html, "widget": widget}
    open(os.path.join(ziel, "index.html"), "w", encoding="utf-8").write(seite)

    # 5. Startseite des Repos auf Pages (Liste der Tools) und .nojekyll
    os.makedirs(args.site, exist_ok=True)
    open(os.path.join(args.site, ".nojekyll"), "w").write("")
    start = os.path.join(args.site, "index.html")
    tools = sorted(d for d in os.listdir(args.site) if os.path.isdir(os.path.join(args.site, d)))
    open(start, "w", encoding="utf-8").write(
        "<!doctype html><meta charset='utf-8'><meta name='robots' content='noindex,nofollow'><title>Tools</title>"
        "<ul>" + "".join("<li><a href='%s/'>%s</a></li>" % (t, t) for t in tools) + "</ul>")
    print("Pages gebaut:", ziel, "Daten URL:", daten_url)


if __name__ == "__main__":
    main()
