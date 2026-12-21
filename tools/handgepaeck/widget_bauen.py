#!/usr/bin/env python3
"""Baut aus Christophs CMS Snippet ein Widget, das handgepaeck.json per fetch laedt.

Nachtrag Alpay 05.12.2026: tigreisen.de ist Travcom24 CMS, Inhalte kommen als HTML Widget.
Das Widget laedt beim Seitenaufruf DATEN_URL (cayirdesign.de, CORS fuer tigreisen.de).
Klappt das nicht (Server weg, Zeitlimit 4 s, kaputte Daten), bleiben die fest eingebauten
Fallback Werte aktiv. Christoph setzt das Widget nur einmal ein.

GitHub Fassung: Daten kommen von GitHub Pages (CORS fuer alle Seiten offen).
Aufruf: python widget_bauen.py --daten-url https://<konto>.github.io/<repo>/handgepaeck/handgepaeck.json --ziel <datei>
        (ohne --daten-url: Umgebung DATEN_URL, sonst relativ "handgepaeck.json" fuer die Testseite)
Die Fallback Werte stammen immer aus der aktuellen handgepaeck.json.
"""
import json
import os
import re

HIER = os.path.dirname(os.path.abspath(__file__))
QUELLE = os.path.join(HIER, "widget", "vorlage.html")
ZENTRAL = os.path.join(HIER, "handgepaeck.json")
ZIEL_ORDNER = os.path.join(HIER, "widget")
DATEN_URL = os.environ.get("DATEN_URL", "handgepaeck.json")

NACHLADEN = r"""
  /* Daten Waechter: aktuelle Werte von DATEN_URL laden, sonst Fallback behalten */
  (function(){
    var URL_DATEN = '__DATEN_URL__';
    if (!window.fetch) return;
    var fertig = false, timer = setTimeout(function(){ fertig = true; }, 4000);
    fetch(URL_DATEN, {cache: 'no-cache', credentials: 'omit'}).then(function(r){
      if (!r.ok) throw new Error('HTTP ' + r.status); return r.json();
    }).then(function(j){
      if (fertig) return; clearTimeout(timer);
      if (!j || !j.airlines || j.airlines.length < 20) return;
      var neu = [];
      for (var i = 0; i < j.airlines.length; i++){
        var x = j.airlines[i];
        if (!x || !x.name || !CAT[x.kategorie] || !x.trolley || !((x.trolley.d && x.trolley.d.length === 3) || x.trolley.s)) return;
        neu.push([x.name, x.kategorie, x.trolley, x.tasche || null, x.quelle || '']);
      }
      var g2 = {};
      for (var k = 0; k < j.airlines.length; k++){ var y = j.airlines[k]; g2[y.name] = gpEintrag(y); }
      G = g2;
      A.length = 0; Array.prototype.push.apply(A, neu);
      if (j.stand_anzeige) STAND = j.stand_anzeige;
      if (j.zuletzt_geprueft_gesamt) root.setAttribute('data-geprueft', j.zuletzt_geprueft_gesamt);
      $('cmp').querySelector('tbody').innerHTML = A.map(function(x){var t=x[2],p=x[3];return '<tr><td><strong>'+x[0]+'</strong><br><small>'+CAT[x[1]]+'</small></td><td>'+ruleTxt(t)+(t.inc?'':'<br><small>'+(t.n||'nicht in jedem Tarif')+'</small>')+'</td><td>'+ruleTxt(p)+'</td><td>'+(t.kg?f(t.kg)+' kg'+(t.kgT?' gesamt':''):'keine Angabe')+(p&&p.kg?'<br><small>Tasche '+f(p.kg)+' kg</small>':'')+'</td></tr>'}).join('');
      $('stand').textContent = STAND;
      root.setAttribute('data-daten', 'live');
      render();
    }).catch(function(){ root.setAttribute('data-daten', 'fallback'); });
  })();
"""

GP_JS = r"""
  /* Daten Waechter: Pruefstand je Airline (zuletzt geprueft, automatisch oder von Hand) */
  function gpKurz(iso){ if(!iso) return ''; var d=new Date(iso); if(isNaN(d)) return '';
    function z(n){return (n<10?'0':'')+n}
    return z(d.getDate())+'.'+z(d.getMonth()+1)+'.'+d.getFullYear()+', '+z(d.getHours())+':'+z(d.getMinutes())+' Uhr'; }
  function gpEintrag(y){
    if (y.aktuell_bestaetigt && y.bestaetigt_art === 'automatisch') return {s:'ok', t:'Automatisch geprüft am '+gpKurz(y.zuletzt_bestaetigt)};
    if (y.aktuell_bestaetigt) return {s:'hand', t:'Von Hand geprüft am '+(y.manuell_bestaetigt_anzeige||'')};
    // Ehrlichkeits Regel (Audit 21.12.2026): aelter als 7 Tage ohne echte Bestaetigung = Hinweis mit Datum
    if (y.hinweis_anzeige) return {s:'pruef', t:String(y.hinweis_anzeige).replace(/[<>&"]/g,'')};
    return {s:'pruef', t:'Angabe wird nachgeprüft, bitte zusätzlich die Airline Seite beachten'};
  }
  var G = __G__;
  function gp(name){ var g=G[name]; if(!g) return ''; return ' · <span class="gp gp-'+g.s+'">'+g.t+'</span>'; }
"""
CSS_GP = "#tighg .gp{white-space:nowrap}#tighg .gp-ok{color:#1d7a46}#tighg .gp-hand{color:inherit}#tighg .gp-pruef{color:#a15c00;white-space:normal}"


NEU_DATENSTAND = (
    '<p>Alle Airline Angaben stammen von den offiziellen Seiten der Airlines (Economy Class, günstigster Tarif). '
    'Unser Daten Wächter ruft die offiziellen Airline Seiten alle 30 Minuten ab und übernimmt eine Änderung erst nach einer zweiten Kontrolle. '
    'Manche Airlines sperren automatische Abrufe, diese Angaben prüfen wir zusätzlich von Hand. '
    'Bei jeder Airline steht, wann ihre Angabe zuletzt bestätigt wurde. Liegt das länger als 7 Tage zurück, steht dort „bitte bei der Airline prüfen“.'
    '<span id="tighgStand2" style="display:none"> Zuletzt geprüft: <span></span>.</span> '
    'Wo eine Airline einen Wert nicht nennt, steht im Checker „keine geprüfte Angabe“ oder „Gewicht nicht geprüft“.</p>\n'
    '<script>(function(){function go(){var a=document.getElementById(\'stand\'),b=document.getElementById(\'tighgStand2\');'
    'if(!a||!b)return false;function s(){var t=(a.textContent||\'\').trim();if(t){b.firstElementChild.textContent=t;b.style.display=\'\';}}'
    's();if(window.MutationObserver)new MutationObserver(s).observe(a,{childList:true,characterData:true,subtree:true});return true;}'
    'if(!go())document.addEventListener(\'DOMContentLoaded\',go);})();</script>'
)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--daten-url", default=DATEN_URL)
    ap.add_argument("--ziel", default=os.path.join(ZIEL_ORDNER, "handgepaeck-checker_widget.html"))
    args = ap.parse_args()
    daten_url = args.daten_url
    html = open(QUELLE, encoding="utf-8").read()
    import datetime as _dt
    kopf = ("<!-- Handgepäck Checker für tigreisen.de (Einbau Code vom %s). Komplett in ein HTML Element der Seite "
            "/handgepaeck-checker einfügen. Die Airline Angaben lädt der Checker bei jedem Aufruf automatisch neu, "
            "am Code muss nie wieder etwas geändert werden. -->" % _dt.datetime.now().strftime("%d.%m.%Y"))
    html, n0 = re.subn(r"\A<!--.*?-->", lambda m: kopf, html, count=1, flags=re.S)
    assert n0 == 1, "Kopfkommentar nicht gefunden"
    z = json.load(open(ZENTRAL, encoding="utf-8"))
    zeilen = []
    for a in z["airlines"]:
        zeilen.append("    " + json.dumps([a["name"], a["kategorie"], a["trolley"], a["tasche"], a["quelle"]],
                                          ensure_ascii=False, separators=(",", ":")))
    a_block = "var A = [\n" + ",\n".join(zeilen) + "\n  ];"
    html, n = re.subn(r"var A = \[\n.*?\n  \];", lambda m: a_block, html, count=1, flags=re.S)
    assert n == 1, "Datenblock var A nicht gefunden"
    if "var STAND = '" not in html:
        raise SystemExit("STAND nicht gefunden")
    # Pruefstand je Airline einbauen (seit 10.12.2026)
    g = {}
    for a in z["airlines"]:
        if a.get("aktuell_bestaetigt") and a.get("bestaetigt_art") == "automatisch":
            g[a["name"]] = {"s": "ok", "t": "Automatisch geprüft am " + (a.get("zuletzt_bestaetigt_anzeige") or "")}
        elif a.get("aktuell_bestaetigt"):
            g[a["name"]] = {"s": "hand", "t": "Von Hand geprüft am " + (a.get("manuell_bestaetigt_anzeige") or "")}
        else:
            g[a["name"]] = {"s": "pruef", "t": a.get("hinweis_anzeige") or
                            "Angabe wird nachgeprüft, bitte zusätzlich die Airline Seite beachten"}
    alt_q = "rel=\"noopener nofollow\">Quelle</a></div></div>"
    assert html.count(alt_q) == 1, "Quelle Link in der Karte nicht gefunden"
    html = html.replace(alt_q, "rel=\"noopener nofollow\">Quelle</a>'+gp(x.name)+'</div></div>")
    alt_stand = 'Datenstand: <span id="stand"></span>, jede Angabe'
    assert alt_stand in html, "Datenstand Satz nicht gefunden"
    html = html.replace(alt_stand, 'Zuletzt geprüft: <span id="stand"></span>. Unser Daten Wächter vergleicht die Angaben '
                        'regelmäßig mit den offiziellen Airline Seiten, jede Angabe')
    # Datenstand Absatz (seit 14.12.2026): kein festes Datum mehr, "Zuletzt geprueft" kommt live aus #stand
    alt_p = ('<p>Stand 29.11.2026: Alle 55 Airline Angaben wurden einzeln auf der offiziellen Seite der Airline geprüft '
             '(Economy Class, günstigster Tarif). Wo eine Airline einen Wert nicht nennt, steht im Checker „keine geprüfte Angabe“ '
             'oder „Gewicht nicht geprüft“. Wir prüfen die Angaben zweimal im Jahr.</p>')
    assert html.count(alt_p) == 1, "Datenstand Absatz nicht gefunden"
    html = html.replace(alt_p, NEU_DATENSTAND)
    html = html.replace("var STAND = '", GP_JS.replace("__G__", json.dumps(g, ensure_ascii=False)) + "  var STAND = '", 1)
    if z.get("stand_anzeige"):
        html = re.sub(r"var STAND = '[^']*';", "var STAND = '%s';" % z["stand_anzeige"], html, count=1)
    html = html.replace("</style>", CSS_GP + "</style>", 1)
    ende = html.rstrip().rfind("})();")
    assert ende > 0, "Ende des Skripts nicht gefunden"
    html = html[:ende] + NACHLADEN.replace("__DATEN_URL__", daten_url) + html[ende:]
    ziel = args.ziel
    os.makedirs(os.path.dirname(os.path.abspath(ziel)), exist_ok=True)
    assert len(html) > 50000 and "var A = [" in html and daten_url in html
    open(ziel, "w", encoding="utf-8").write(html)
    print(ziel, len(html), "Bytes,", len(zeilen), "Airlines als Fallback")


if __name__ == "__main__":
    main()
