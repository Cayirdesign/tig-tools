#!/usr/bin/env python3
"""TIG Daten Waechter: Handgepaeck Angaben gegen die offiziellen Airline Seiten pruefen.

EINZIGE Aufgabe: Korrektheit unserer Angaben pruefen. Aendert nie etwas an einer Website.

Ablauf je Airline (Quellen: airlines.json):
  1. Hoeflich abrufen: eigener User Agent, robots.txt beachten, Pausen, hoechstens
     1 Abruf pro Stunde und Airline, bei Bot Schutz automatisch seltener (6 h, 12 h, 24 h).
  2. Weiterleitungen folgen. Seite weg (404/410 oder Umleitung auf Startseite):
     Ersatz auf der Airline Domain SUCHEN und nur MELDEN, nie selbst uebernehmen.
  3. Gepaeck Abschnitt bestimmen (CSS Selektor aus der Kalibrierung, sonst Ankerwoerter),
     Hash des Abschnitts merken (stand.json).
  4. Werte auslesen (Regeln: Masse in cm/inch, kg, Summe L+B+H) und mit unseren Angaben
     vergleichen. Neue oder geaenderte Abweichung: Bericht + ntfy Push (Airline, alt, neu, Quelle).

Aufruf:
  python handgepaeck_check.py                 normaler Lauf (nur faellige Airlines)
  python handgepaeck_check.py --erzwingen     alle sofort (Intervall ignorieren, robots bleibt)
  python handgepaeck_check.py --nur "KLM"     einzelne Airline
  python handgepaeck_check.py --ohne-push     kein ntfy Push
  python handgepaeck_check.py --zusammenfassung-push   ein Sammelpush statt Einzelpushs
Ausgabe auf stdout nur, wenn es etwas Neues gibt (fuer stille Cron Laeufe).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse

from tig_angaben import hole, lade_handgepaeck
import zentrale_daten as zd
import protokoll
import zustand
from melden import push as _melden_push

HIER = os.path.dirname(os.path.abspath(__file__))
AIRLINES = os.path.join(HIER, "airlines.json")
STAND = os.path.join(HIER, "stand.json")
BERICHTE = os.path.join(HIER, "berichte")
LOG = os.path.join(HIER, "verlauf.log")

UA_TOKEN = "TIG-Daten-Waechter"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36 TIG-Daten-Waechter/1.0 (+https://tigreisen.de; Pruefung "
      "Handgepaeck Angaben, max 1 Abruf/Stunde; info@cayirdesign.de)")
MIN_INTERVALL = 3600
BOT_STUFEN = [6 * 3600, 12 * 3600, 24 * 3600]
TOL_CM, TOL_IN = 1.0, 1.6

BOT_WORTE = ["access denied", "captcha", "just a moment", "pardon our interruption", "request unsuccessful",
             "are you a robot", "verify you are human", "attention required", "unusual traffic",
             "you have been blocked", "zugriff verweigert", "bot detection", "checking your browser",
             "enable javascript and cookies", "request blocked", "incapsula", "akamai reference"]

DIM_RE = re.compile(r"(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:cm|in\.?|inches|\")?\s*[x×X*+]\s*(\d{2,3}(?:[.,]\d{1,2})?)\s*"
                    r"(?:cm|in\.?|inches|\")?\s*[x×X*+]\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*(cm|in\b|inch|inches|\"|”)?")
# "56cm (l) 36cm (w) 23cm (h)" oder "Laenge 55 cm, Breite 40 cm, Hoehe 23 cm"
DIM2_RE = re.compile(r"(?:l\w{0,6}\s*:?\s*)?(\d{2,3})\s*cm\s*(?:\([a-z]\))?\s*[,/;]?\s*(?:(?:breite|width|w)\w*\s*:?\s*)?(\d{2,3})\s*cm\s*(?:\([a-z]\))?\s*[,/;]?\s*(?:(?:und|and)\s*)?(?:(?:h\w{0,5}|depth|tiefe)\s*:?\s*)?(\d{1,3})\s*cm", re.I)
KG_RE = re.compile(r"(\d{1,2}(?:[.,]\d)?)\s*(?:kg|kilo)", re.I)
SUMME_RE = re.compile(r"(\d{2,3})\s*cm", re.I)


def jetzt():
    return dt.datetime.now().astimezone()


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s %s\n" % (jetzt().strftime("%Y-%m-%d %H:%M:%S"), msg))


def zahl(s):
    return float(s.replace(",", "."))


def dims_key(d):
    return "x".join(("%g" % v) for v in sorted(d, reverse=True))


# ------------------------------------------------------------ Werte lesen
def lies_werte(text):
    """Alle Masse (cm, inch umgerechnet), kg Angaben und cm Einzelwerte aus einem Text."""
    dims = []
    for m in DIM_RE.finditer(text):
        v = [zahl(m.group(i)) for i in (1, 2, 3)]
        nach = text[m.end(): m.end() + 14].lower()
        einheit = (m.group(4) or "").lower()
        inch = einheit in ("in", "inch", "inches", "\"", "”") or nach.strip().startswith(("in ", "inch", "in)", "in.", "\""))
        if inch or max(v) <= 30:
            if max(v) <= 30:  # 22 x 14 x 9 ist sicher inch
                v = [round(x * 2.54, 1) for x in v]
                dims.append({"cm": sorted(v, reverse=True), "roh": m.group(0).strip(), "inch": True})
                continue
        if max(v) > 200:
            continue
        dims.append({"cm": sorted(v, reverse=True), "roh": m.group(0).strip(), "inch": False})
    for m in DIM2_RE.finditer(text):
        v = sorted([zahl(m.group(i)) for i in (1, 2, 3)], reverse=True)
        if v[0] <= 120 and not any(abs(a - b) < 0.1 for d in dims for a, b in zip(v, d["cm"]) if d["cm"] == v):
            dims.append({"cm": v, "roh": m.group(0).strip(), "inch": False})
    kg = sorted({zahl(m.group(1)) for m in KG_RE.finditer(text) if 1 <= zahl(m.group(1)) <= 40})
    cm = sorted({int(m.group(1)) for m in SUMME_RE.finditer(text)})
    return {"dims": dims, "kg": kg, "cm_einzel": cm}


def passt_dims(unser, gefunden):
    u = sorted(unser, reverse=True)
    for g in gefunden:
        tol = TOL_IN if g["inch"] else TOL_CM
        if all(abs(a - b) <= tol for a, b in zip(u, g["cm"])):
            return g["roh"]
    return None


def vergleiche(unsere, abschnitt, ganz):
    """Pruefpunkte: ok | ok_ausserhalb | abweichend (Seite zeigt einen ANDEREN plausiblen Wert
    fuer genau dieses Stueck) | nicht_gefunden (unser Wert steht nicht auf der Seite, aber auch
    kein anderer plausibler Wert: Seite deckt das Feld nicht ab, manuell pruefen)."""
    from zentrale_daten import BEREICH
    wa, wg = lies_werte(abschnitt), lies_werte(ganz)
    punkte = []
    t, p = (unsere or {}).get("trolley") or {}, (unsere or {}).get("tasche")
    p = p if isinstance(p, dict) else {}
    alle_unsere_d = [sorted(x["d"], reverse=True) for x in (t, p) if x.get("d")]
    alle_unsere_kg = [x.get("kg") for x in (t, p) if x.get("kg")]

    def kandidaten_dims(teil, werte):
        out = set()
        for g in werte["dims"]:
            d = [round(x) for x in g["cm"]]
            if not all(lo <= v <= hi for v, (lo, hi) in zip(d, BEREICH[teil]["d"])):
                continue
            tol = TOL_IN if g["inch"] else TOL_CM
            if any(all(abs(a - b) <= tol for a, b in zip(u, g["cm"])) for u in alle_unsere_d):
                continue
            out.add(dims_key(d))
        return sorted(out)

    def pruef_dims(feld, teil, d):
        f = passt_dims(d, wa["dims"])
        if f:
            punkte.append({"feld": feld, "alt": dims_key(d) + " cm", "status": "ok", "fund": f})
            return
        f = passt_dims(d, wg["dims"])
        if f:
            punkte.append({"feld": feld, "alt": dims_key(d) + " cm", "status": "ok_ausserhalb", "fund": f})
            return
        k = kandidaten_dims(teil, wa) or kandidaten_dims(teil, wg)
        if k:
            punkte.append({"feld": feld, "alt": dims_key(d) + " cm", "status": "abweichend", "neu": [x + " cm" for x in k[:4]]})
        else:
            alle = sorted({dims_key(g["cm"]) for g in (wa["dims"] or wg["dims"])})
            punkte.append({"feld": feld, "alt": dims_key(d) + " cm", "status": "nicht_gefunden", "gesehen": alle[:6]})

    def pruef_kg(feld, teil, kg):
        if kg in wa["kg"]:
            punkte.append({"feld": feld, "alt": "%g kg" % kg, "status": "ok"})
        elif kg in wg["kg"]:
            punkte.append({"feld": feld, "alt": "%g kg" % kg, "status": "ok_ausserhalb"})
        else:
            lo, hi = BEREICH[teil]["kg"]
            k = [x for x in (wa["kg"] or wg["kg"]) if lo <= x <= hi and x not in alle_unsere_kg]
            if k:
                punkte.append({"feld": feld, "alt": "%g kg" % kg, "status": "abweichend", "neu": ["%g kg" % x for x in k[:4]]})
            else:
                punkte.append({"feld": feld, "alt": "%g kg" % kg, "status": "nicht_gefunden",
                               "gesehen": ["%g kg" % x for x in (wa["kg"] or wg["kg"])][:6]})

    def pruef_summe(feld, s):
        if s in wa["cm_einzel"] or s in wg["cm_einzel"]:
            punkte.append({"feld": feld, "alt": "%d cm Summe" % s, "status": "ok"})
            return
        k = [x for x in (wa["cm_einzel"] or wg["cm_einzel"]) if 100 <= x <= 130]
        punkte.append({"feld": feld, "alt": "%d cm Summe" % s, "status": "abweichend" if k else "nicht_gefunden",
                       "neu": ["%d cm" % x for x in k[:4]]})

    if t.get("d"):
        pruef_dims("Trolley Masse", "trolley", t["d"])
    if t.get("s"):
        pruef_summe("Trolley Summe", t["s"])
    if t.get("kg"):
        pruef_kg("Trolley Gewicht" + (" (beide Stuecke zusammen)" if t.get("kgT") else ""), "trolley", t["kg"])
    if p.get("d"):
        pruef_dims("Kleine Tasche Masse", "tasche", p["d"])
    if p.get("kg"):
        pruef_kg("Kleine Tasche Gewicht", "tasche", p["kg"])
    return punkte, wa


# ------------------------------------------------------------ hoeflich abrufen
def robots_erlaubt(url, stand):
    host = urllib.parse.urlparse(url).scheme + "://" + urllib.parse.urlparse(url).netloc
    cache = stand.setdefault("_robots", {})
    c = cache.get(host)
    if not c or time.time() - c["zeit"] > 86400:
        st, _, txt = hole(host + "/robots.txt", timeout=20, ua=UA)
        c = {"zeit": time.time(), "status": st, "txt": txt if st == 200 else ""}
        cache[host] = c
    if c["status"] != 200:
        return True  # RFC 9309: robots.txt nicht abrufbar (4xx) = keine Einschraenkung
    pfad = urllib.parse.urlparse(url).path or "/"
    gruppen, aktuell, regeln = {}, [], []
    for zeile in c["txt"].splitlines():
        zeile = zeile.split("#")[0].strip()
        if ":" not in zeile:
            continue
        k, v = [x.strip() for x in zeile.split(":", 1)]
        k = k.lower()
        if k == "user-agent":
            if regeln:
                aktuell, regeln = [], []
            aktuell.append(v.lower())
            gruppen.setdefault(v.lower(), [])
            regeln_ref = gruppen[v.lower()]
        elif k in ("allow", "disallow") and aktuell:
            for ua in aktuell:
                gruppen[ua].append((k, v))
            regeln.append(1)
    regel = gruppen.get(UA_TOKEN.lower()) or gruppen.get("*") or []
    best = ("allow", "")
    for art, muster in regel:
        if not muster:
            continue
        rx = "^" + re.escape(muster).replace(r"\*", ".*").replace(r"\$", "$")
        if re.match(rx, pfad) and len(muster) >= len(best[1]):
            best = (art, muster)
    return best[0] == "allow"


JS_ABSCHNITT = r"""
(args) => {
  const re=/(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:cm|in\.?|inches|")?\s*[x×X*]\s*(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:cm|in\.?|inches|")?\s*[x×X*]\s*(\d{1,3}(?:[.,]\d{1,2})?)/g;
  const dimsIn=t=>{const o=[];let m;re.lastIndex=0;while((m=re.exec(t))){let v=[m[1],m[2],m[3]].map(x=>parseFloat(x.replace(',','.')));if(Math.max(...v)<=30)v=v.map(x=>Math.round(x*25.4)/10);o.push(v.sort((a,b)=>b-a))}return o};
  const near=(a,b)=>a.every((x,i)=>Math.abs(x-b[i])<=1.6);
  const TX=e=>{ if(!e) return ''; const c=e.cloneNode(true); c.querySelectorAll('script,style,noscript,template,svg').forEach(x=>x.remove()); c.querySelectorAll('br,p,li,div,tr,td,th,h1,h2,h3,h4,h5,dt,dd').forEach(x=>x.append(' ')); return c.textContent.replace(/\s+/g,' ').trim(); };
  const want=args.want;
  const anker=args.anker;
  if (args.selektor) {
    const e=document.querySelector(args.selektor);
    if (e && TX(e).length>40) return {selektor:args.selektor, quelle:'selektor', text:TX(e).slice(0,12000)};
  }
  if (!want.length) return null;
  let best=null, bl=1e9;
  for (const e of document.body.querySelectorAll('*')) {
    if (['SCRIPT','STYLE','NOSCRIPT','svg','path'].includes(e.tagName)) continue;
    const t=e.textContent||''; if (t.length>40000 || t.length>=bl) continue;
    if (dimsIn(t).some(d=>want.some(w=>near(w,d)))) { best=e; bl=t.length; }
  }
  if (!best) return null;
  let el=best;
  while (el.parentElement && el!==document.body) {
    const t=TX(el).toLowerCase();
    if (t.length>=150 && anker.some(a=>t.includes(a))) break;
    el=el.parentElement;
  }
  let c=el;
  while (c.parentElement && c!==document.body) {
    if (c.id || ['SECTION','ARTICLE','DETAILS','MAIN'].includes(c.tagName)) break;
    if (TX(c.parentElement).length>8000) break;
    c=c.parentElement;
  }
  if (TX(c).length<=8000) el=c;
  const esc=s=>CSS.escape(s);
  const sel=e=>{
    const parts=[]; let x=e;
    while (x && x!==document.body) {
      if (x.id && !/\d{4,}/.test(x.id) && document.querySelectorAll('#'+esc(x.id)).length===1) { parts.unshift('#'+esc(x.id)); break; }
      let s=x.tagName.toLowerCase();
      const sib=[...x.parentElement.children].filter(y=>y.tagName===x.tagName);
      if (sib.length>1) s+=':nth-of-type('+(sib.indexOf(x)+1)+')';
      parts.unshift(s); x=x.parentElement;
    }
    if (!parts.length || !parts[0].startsWith('#')) parts.unshift('body');
    return parts.join(' > ');
  };
  const s=sel(el);
  return {selektor:s, quelle:'kalibriert', passt:document.querySelector(s)===el, text:TX(el).slice(0,12000)};
}
"""


def anker_fenster(text, anker):
    low = text.lower()
    spannen = []
    for a in anker:
        for m in re.finditer(re.escape(a), low):
            spannen.append((max(0, m.start() - 300), min(len(text), m.end() + 1500)))
    if not spannen:
        return ""
    spannen.sort()
    zus = [list(spannen[0])]
    for s, e in spannen[1:]:
        if s <= zus[-1][1]:
            zus[-1][1] = max(zus[-1][1], e)
        else:
            zus.append([s, e])
    return "\n".join(text[s:e] for s, e in zus)[:20000]


def _pdf_zu_text(pfad):
    """PDF Text per pypdf (GitHub Fassung, ersetzt macOS PDFKit)."""
    from pypdf import PdfReader
    try:
        return "\n".join((s.extract_text() or "") for s in PdfReader(pfad).pages)
    except Exception:
        return ""


def pdf_text(url):
    """PDF laden und Text lesen."""
    import urllib.request
    pfad = os.path.join(HIER, "roh", "_pdf.pdf")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r, open(pfad, "wb") as f:
        f.write(r.read())
        st, end = r.status, r.geturl()
    return st, end, _pdf_zu_text(pfad)


def _starte(pw, args=None):
    """Echtes Google Chrome (wie auf dem Mac), sonst Playwright Chromium."""
    kanal = os.environ.get("PW_CHANNEL", "chrome")
    try:
        return pw.chromium.launch(channel=kanal or None, headless=True, args=args or [])
    except Exception:
        return pw.chromium.launch(headless=True, args=args or [])


class Browser:
    def __init__(self):
        self.pw = self.b = self.ctx = None
        self.b2 = self.ctx2 = None  # zweiter Browser ohne HTTP/2 (manche Server brechen HTTP/2 ab)

    def start(self):
        if self.b:
            return
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.b = _starte(self.pw)
        self.ctx = self.b.new_context(user_agent=UA, locale="de-DE", viewport={"width": 1366, "height": 900})

    def ctx_ohne_http2(self):
        self.start()
        if not self.b2:
            self.b2 = _starte(self.pw, ["--disable-http2"])
            self.ctx2 = self.b2.new_context(user_agent=UA, locale="de-DE", viewport={"width": 1366, "height": 900})
        return self.ctx2

    def pdf(self, url):
        """PDF ueber den Netzwerkstapel des Browsers laden (Zertifikate wie im echten Chrome)."""
        self.start()
        r = self.ctx.request.get(url, timeout=60000)
        pfad = os.path.join(HIER, "roh", "_pdf.pdf")
        open(pfad, "wb").write(r.body())
        return r.status, r.url, _pdf_zu_text(pfad)

    def lade(self, url, want, anker, selektor, _zweiter=False):
        self.start()
        pg = (self.ctx_ohne_http2() if _zweiter else self.ctx).new_page()
        try:
            resp = pg.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                pg.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            pg.wait_for_timeout(2500)
            status = resp.status if resp else 0
            # Umleitungskette
            kette, r = [], resp.request if resp else None
            while r is not None and r.redirected_from is not None:
                r = r.redirected_from
                kette.insert(0, r.url)
            text = pg.evaluate("""() => { if(!document.body) return ''; const c=document.body.cloneNode(true); c.querySelectorAll('script,style,noscript,template,svg').forEach(x=>x.remove()); c.querySelectorAll('br,p,li,div,tr,td,th,h1,h2,h3,h4,h5,dt,dd').forEach(x=>x.append(' ')); return c.textContent.replace(/\\s+/g,' ').trim(); }""")
            titel = pg.title()
            abschnitt = None
            try:
                abschnitt = pg.evaluate(JS_ABSCHNITT, {"want": want, "anker": anker, "selektor": selektor})
            except Exception as e:
                abschnitt = {"fehler": str(e)[:200]}
            return {"status": status, "end_url": pg.url, "kette": kette, "titel": titel, "text": text,
                    "abschnitt": abschnitt}
        except Exception as e:
            if "ERR_HTTP2" in str(e) and not _zweiter:
                pg.close()
                return self.lade(url, want, anker, selektor, _zweiter=True)
            return {"status": 0, "end_url": url, "fehler": str(e).split("\n")[0][:300], "text": "", "titel": ""}
        finally:
            try:
                pg.close()
            except Exception:
                pass

    def stop(self):
        try:
            if self.b2:
                self.b2.close()
            if self.b:
                self.b.close()
            if self.pw:
                self.pw.stop()
        except Exception:
            pass


def ist_bot(seite):
    t = (seite.get("titel", "") + " " + seite.get("text", "")[:3000]).lower()
    if seite.get("status") in (403, 429, 503) or (seite.get("status") or 200) >= 240 and seite.get("status") < 300 and seite.get("status") != 200:
        return True
    if len(seite.get("text", "")) < 1200 and seite.get("titel") != "PDF":
        return True  # fast leere Seite: Bot Schutz Huelle oder reine App ohne lesbaren Inhalt
    return any(w in t for w in BOT_WORTE) and len(seite.get("text", "")) < 4000


def ist_wartung(seite):
    t = (seite.get("titel", "") + " " + seite.get("text", "")[:600]).lower()
    return any(w in t for w in ["maintenance", "wartung", "temporarily unavailable", "vorübergehend nicht"])


def ist_weg(url, seite):
    if ist_wartung(seite):
        return False
    if seite.get("status") in (404, 410):
        return True
    alt = urllib.parse.urlparse(url)
    neu = urllib.parse.urlparse(seite.get("end_url", url))
    neu_pfad = neu.path.strip("/")
    if alt.path.strip("/") and neu_pfad in ("", "en", "de", "us", "gb", "en-gb", "de-de", "en-us") :
        return True
    t = (seite.get("titel", "") + " " + seite.get("text", "")[:1500]).lower()
    return any(w in t for w in ["page not found", "seite nicht gefunden", "404", "page you requested cannot",
                                "nicht mehr verfügbar", "no longer available"]) and len(seite.get("text", "")) < 6000


def suche_ersatz(domain, alt_url=None):
    """Sucht Kandidaten auf der Airline Domain. Ergebnis wird nur GEMELDET, nie uebernommen."""
    out = []
    if alt_url:
        u = urllib.parse.urlparse(alt_url)
        h = u.netloc[4:] if u.netloc.startswith("www.") else "www." + u.netloc
        out.append(urllib.parse.urlunparse(u._replace(netloc=h)))
    q = urllib.parse.quote("site:%s hand baggage OR carry-on OR handgepäck" % domain)
    st, _, html = hole("https://html.duckduckgo.com/html/?q=" + q, timeout=25, ua=UA)
    if st != 200:
        return out
    links = re.findall(r'uddg=([^&"]+)', html)
    for l in links:
        u = urllib.parse.unquote(l)
        h = urllib.parse.urlparse(u).hostname or ""
        if (h == domain or h.endswith("." + domain)) and u not in out:
            out.append(u)
    return out[:5]


# ------------------------------------------------------------ Hauptlauf
def pruefe_airline(a, stand, br, args):
    name, url = a["name"], a["url"]
    st = stand.setdefault(name, {})
    unsere = a.get("unsere_werte") or {}
    want = []
    for teil in ("trolley", "tasche"):
        r = unsere.get(teil)
        if isinstance(r, dict) and r.get("d"):
            want.append(sorted(r["d"], reverse=True))
    anker = a["abschnitt"]["anker"]
    erg = {"name": name, "url": url, "zeit": jetzt().isoformat(timespec="seconds")}

    if not robots_erlaubt(url, stand):
        erg.update(status="ROBOTS_VERBOTEN", info="robots.txt erlaubt den Abruf nicht, Seite wird nicht abgerufen")
        return erg

    if url.lower().endswith(".pdf") or "/content/dam/" in url:
        try:
            code, end, text = br.pdf(url)
            seite = {"status": code, "end_url": end, "text": text, "titel": "PDF", "kette": []}
            abschnitt = anker_fenster(text, anker) or text[:20000]
            sel_q = "pdf_anker"
        except Exception as e:
            seite = {"status": getattr(e, "code", 0), "end_url": url, "text": "", "titel": "", "fehler": str(e)[:200]}
            abschnitt, sel_q = "", "pdf"
    else:
        seite = br.lade(url, want, [x.lower() for x in anker], a["abschnitt"].get("selektor"))
        ab = seite.get("abschnitt") or {}
        if ab.get("text"):
            abschnitt, sel_q = ab["text"], ab.get("quelle")
            if ab.get("quelle") == "kalibriert" and ab.get("passt"):
                a["abschnitt"]["selektor"] = ab["selektor"]
                a["abschnitt"]["selektor_text"] = ab["text"][:160]
                a["kalibriert"] = erg["zeit"]
        else:
            abschnitt, sel_q = anker_fenster(seite.get("text", ""), [x.lower() for x in anker]), "anker"
            if a["abschnitt"].get("selektor"):
                erg["selektor_verloren"] = a["abschnitt"]["selektor"]
                a["abschnitt"]["selektor"] = None  # beim naechsten Lauf neu kalibrieren

    erg.update(http=seite.get("status"), end_url=seite.get("end_url"), weiterleitung=seite.get("kette") or [],
               titel=(seite.get("titel") or "")[:120], abschnitt_quelle=sel_q)
    if seite.get("fehler") and not seite.get("text"):
        if re.search(r"Timeout|ERR_TIMED_OUT|ERR_CONNECTION_RESET|ERR_EMPTY_RESPONSE", seite["fehler"]):
            erg.update(status="BLOCKIERT", info="keine Antwort in 45 s (typisch fuer Akamai Bot Schutz): " + seite["fehler"][:80])
        else:
            erg.update(status="FEHLER", info=seite["fehler"])
        return erg
    if ist_bot(seite):
        erg.update(status="BLOCKIERT", info="Bot Schutz oder HTTP %s" % seite.get("status"))
        return erg
    if ist_wartung(seite):
        erg.update(status="FEHLER", info="Wartungsseite der Airline (HTTP %s), naechster Lauf prueft erneut" % seite.get("status"))
        return erg
    if ist_weg(url, seite):
        erg.update(status="WEG", info="Seite nicht mehr vorhanden oder auf Startseite umgeleitet",
                   ersatz_kandidaten=suche_ersatz(a["domain"], url) if a.get("domain") else [])
        return erg

    try:
        os.makedirs(os.path.join(HIER, "roh", "seiten"), exist_ok=True)
        open(os.path.join(HIER, "roh", "seiten", re.sub(r"\W+", "_", name) + ("_kandidat" if a.get("_kandidat") else "") + ".txt"), "w", encoding="utf-8").write(
            "URL %s\nABSCHNITT (%s):\n%s\n\nGANZE SEITE:\n%s\n" % (seite.get("end_url"), sel_q, abschnitt, seite.get("text", "")[:60000]))
    except Exception:
        pass
    norm = re.sub(r"\s+", " ", abschnitt).strip().lower()
    erg["hash"] = hashlib.sha256(norm.encode()).hexdigest()[:16]
    erg["hash_geaendert"] = bool(st.get("hash")) and st.get("hash") != erg["hash"]
    erg["auszug"] = re.sub(r"\s+", " ", abschnitt)[:600]
    if not a.get("unsere_werte"):
        werte = lies_werte(abschnitt)
        erg.update(status="BEOBACHTET", info="nicht im Checker",
                   gefunden=[d["roh"] for d in werte["dims"]][:6] + ["%g kg" % k for k in werte["kg"]][:4])
        return erg
    punkte, werte = vergleiche(unsere, abschnitt, seite.get("text", ""))
    erg["punkte"] = punkte
    erg["_werte"] = werte
    erg["gefunden"] = sorted({d["roh"] for d in werte["dims"]})[:8] + ["%g kg" % k for k in werte["kg"]][:5]
    if not norm or (not werte["dims"] and not werte["kg"] and not lies_werte(seite.get("text", ""))["dims"]):
        erg.update(status="NICHT_LESBAR", info="Seite geladen, aber keine Masse oder Gewichte gefunden")
    elif any(p["status"] == "abweichend" for p in punkte):
        erg["status"] = "ABWEICHUNG"
    elif any(p["status"] == "nicht_gefunden" for p in punkte):
        erg["status"] = "TEILWEISE" if any(p["status"].startswith("ok") for p in punkte) else "UNBESTAETIGT"
        erg["info"] = "Seite zeigt keinen abweichenden Wert, aber nicht alle unsere Werte: " + ", ".join(
            p["feld"] for p in punkte if p["status"] == "nicht_gefunden")
    else:
        erg["status"] = "OK"
    return erg


def kandidat_testen(a, br, stand):
    """Wenn die Quelle schwach ist: offizielle Kandidaten pruefen, Ergebnis nur melden."""
    out = []
    for k in a.get("kandidaten") or []:
        b = dict(a, url=k, abschnitt=dict(a["abschnitt"], selektor=None), _kandidat=True)
        time.sleep(random.uniform(3, 6))
        r = pruefe_airline(b, stand, br, None)
        out.append({"url": k, "status": r.get("status"), "http": r.get("http"), "end_url": r.get("end_url"),
                    "punkte": r.get("punkte")})
    return out


def signatur(e):
    """Was eine Meldung ausloest: Status plus fehlende Felder plus neue Werte."""
    fehlt = sorted("%s|%s" % (p["feld"], ",".join(p.get("neu", []))) for p in e.get("punkte", []) if p["status"] == "abweichend")
    return e.get("status", "") + "#" + ";".join(fehlt)


def push(titel, text, prio=4, link=None):
    """GitHub Fassung: ntfy (Secret NTFY_TOPIC) und GitHub Issue, siehe melden.py."""
    return _melden_push(titel, text, prio, link)


def korrektur_meldung(k):
    """Titel und Text fuer den Push einer automatischen Korrektur (alt -> neu)."""
    alt, neu = k.get("alt_anzeige") or k["alt"], k.get("neu_anzeige") or k["neu"]
    titel = "TIG Handgepaeck korrigiert: %s" % k["name"]
    text = "%s %s: %s -> %s. Zwei gleiche Lesungen (mind. 50 Min Abstand), handgepaeck.json automatisch " \
           "aktualisiert, Widget zeigt den neuen Wert. Quelle %s" % (k["name"], k["feld"], alt, neu, k.get("quelle") or "-")
    return titel, text


def zeile(e):
    if e["status"] == "ABWEICHUNG":
        f = [p for p in e["punkte"] if p["status"] == "abweichend"]
        teile = ["%s alt %s, neu %s" % (p["feld"], p["alt"], ", ".join(p.get("neu") or ["kein Wert gefunden"])) for p in f]
        return "%s: %s. Quelle %s" % (e["name"], "; ".join(teile), e.get("end_url") or e["url"])
    if e["status"] == "WEG":
        k = e.get("ersatz_kandidaten") or []
        return "%s: Gepaeck Seite weg (%s). Ersatz Kandidaten: %s. Bitte pruefen, nicht automatisch uebernommen." % (
            e["name"], e["url"], ", ".join(k) or "keine gefunden")
    return "%s: %s (%s)" % (e["name"], e["status"], e.get("info", ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--erzwingen", action="store_true")
    ap.add_argument("--nur", action="append")
    ap.add_argument("--ohne-push", action="store_true")
    ap.add_argument("--zusammenfassung-push", action="store_true")
    ap.add_argument("--kandidaten", action="store_true", help="schwache Quellen: offizielle Kandidaten mitpruefen")
    args = ap.parse_args()

    os.makedirs(BERICHTE, exist_ok=True)
    os.makedirs(os.path.join(HIER, "roh"), exist_ok=True)
    config = zd.lade_config()
    intervall = max(MIN_INTERVALL, int(config.get("min_intervall_std", 6) * 3600))

    # Nur ein Lauf gleichzeitig
    sperre = os.path.join(HIER, ".handgepaeck.lock")
    if os.path.exists(sperre):
        try:
            os.kill(int(open(sperre).read().strip()), 0)
            log("Lauf uebersprungen: anderer Lauf aktiv")
            return
        except Exception:
            pass
    # Mac mini Grenzen: bei Ueberlast spaeter
    if not args.erzwingen and not args.nur:
        try:
            if not os.path.exists("/Users/cayirdesign/Agentur/tools/helfer_waechter.py"):
                raise FileNotFoundError("kein Mac")
            r = subprocess.run(["/usr/bin/python3", "/Users/cayirdesign/Agentur/tools/helfer_waechter.py", "--darf-starten"],
                               capture_output=True, text=True, timeout=60,
                               env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
            if r.returncode == 1:
                log("Lauf verschoben: helfer_waechter meldet Warteschlange")
                return
        except Exception:
            pass
    open(sperre, "w").write(str(os.getpid()))

    daten = json.load(open(AIRLINES, encoding="utf-8"))
    stand = zustand.lade(STAND)

    # Unsere Angaben: zentrale Datei handgepaeck.json ist die Wahrheit (beim ersten Lauf aus der Seite angelegt).
    hg = lade_handgepaeck()
    zentral = zd.lade_zentral(hg)
    werte_zentral = zd.als_unsere_werte(zentral)
    for a in daten["airlines"]:
        if a["name"] in werte_zentral:
            a["unsere_werte"] = werte_zentral[a["name"]]
    daten["stand_unsere_angaben"], daten["quelle_unsere_angaben"] = hg.get("stand"), hg.get("quelle")
    # Synchron Check: weicht die veroeffentlichte Seite von der zentralen Datei ab?
    seite_werte = {x["name"]: {"trolley": x["trolley"], "tasche": x["tasche"]} for x in hg.get("airlines", [])}
    nicht_synchron = [n for n, w in werte_zentral.items() if n in seite_werte and seite_werte[n] != w]

    # Faellige Airlines, aelteste zuerst, hoechstens N pro Lauf
    now = time.time()
    faellige = []
    for a in daten["airlines"]:
        if args.nur and a["name"] not in args.nur:
            continue
        st = stand.get(a["name"], {})
        if not args.erzwingen:
            if now < st.get("naechster_abruf", 0) or now - st.get("letzter_abruf", 0) < MIN_INTERVALL:
                continue
        faellige.append(a)
    faellige.sort(key=lambda a: stand.get(a["name"], {}).get("letzter_abruf", 0))
    if not args.erzwingen and not args.nur:
        faellige = faellige[: int(config.get("max_airlines_pro_lauf", 20))]

    br = Browser()
    ergebnisse, meldungen, korrekturen, bestaetigt = [], [], [], []
    try:
        for a in faellige:
            st = stand.setdefault(a["name"], {})
            e = pruefe_airline(a, stand, br, args)
            if args.kandidaten and (a.get("hinweis") or e["status"] != "OK") and a.get("kandidaten"):
                e["kandidaten_test"] = kandidat_testen(a, br, stand)
            st["letzter_abruf"] = time.time()
            if e["status"] == "BLOCKIERT":
                stufe = min(st.get("bot_stufe", -1) + 1, len(BOT_STUFEN) - 1)
                st["bot_stufe"] = stufe
                st["naechster_abruf"] = time.time() + BOT_STUFEN[stufe]
            else:
                st["bot_stufe"] = -1
                st["naechster_abruf"] = time.time() + intervall
            _ein = next((x for x in zentral["airlines"] if x["name"] == a["name"]), None)
            _alt_status = _ein.get("pruef_status") if _ein else None
            ev = zd.aktualisiere(zentral, e, st, config)
            # Aenderungsprotokoll (seit 10.12.2026)
            try:
                if _ein is not None:
                    _ein["pruef_art"] = "voll"
                if _ein is not None and _alt_status != e["status"]:
                    protokoll.eintrag("status", a["name"], "%s -> %s%s" % (
                        _alt_status, e["status"], (" (" + e["info"] + ")") if e.get("info") else ""),
                        quelle=e.get("end_url") or e.get("url"))
                # Nur echte Zahlen Aenderungen protokollieren (Abschnitt Hash aendert sich oft durch Banner o. ae.)
                if e.get("_werte"):
                    _w = e["_werte"]
                    _teile = sorted({"x".join("%g" % round(v) for v in d["cm"]) for d in _w.get("dims", [])}) + \
                        ["%gkg" % k for k in _w.get("kg", [])]
                    _fp = hashlib.sha256("|".join(_teile).encode()).hexdigest()[:12]
                    if st.get("werte_fp") and st["werte_fp"] != _fp:
                        protokoll.eintrag("werte_seite", a["name"], "Zahlen im Gepaeck Abschnitt der Airline Seite "
                                          "geaendert, Ergebnis der Pruefung: %s" % e["status"],
                                          quelle=e.get("end_url") or e.get("url"), werte_neu=_teile,
                                          werte_alt=st.get("werte_teile"))
                    st["werte_fp"], st["werte_teile"] = _fp, _teile
                for x in ev or []:
                    if x["art"] == "korrigiert":
                        protokoll.eintrag("korrektur", a["name"], "%s: %s -> %s (zwei gleiche Lesungen, mind. 50 Min "
                                          "Abstand, handgepaeck.json automatisch aktualisiert)" % (
                            x["feld"], x.get("alt_anzeige") or x["alt"], x.get("neu_anzeige") or x["neu"]),
                            quelle=e.get("end_url") or e.get("url"), alt=x.get("alt_anzeige") or x["alt"],
                            neu=x.get("neu_anzeige") or x["neu"])
                    elif x["art"] == "abweichung_bestaetigt":
                        protokoll.eintrag("alarm", a["name"], "%s: alt %s, Seite zeigt %s, zwei gleiche Lesungen im Abstand "
                                          "von mindestens 50 Min. NICHT automatisch korrigiert%s, bitte von Hand pruefen "
                                          "und in handgepaeck.json uebernehmen." % (
                                              x["feld"], x["alt"], x["neu"],
                                              (" (Schutz: %s)" % x["grund"]) if x.get("grund") else ""),
                                          quelle=e.get("end_url") or e.get("url"))
                    elif x["art"] in ("unsicher", "erste_lesung", "warte_zweite_lesung"):
                        protokoll.eintrag("unsicher", a["name"], "%s: alt %s, Seite zeigt %s (%s), nichts geaendert" % (
                            x["feld"], x["alt"], x.get("neu", x.get("grund", "?")), {
                                "erste_lesung": "erste Lesung, Alarm erst nach zweiter gleicher Lesung in mind. 50 Min",
                                "warte_zweite_lesung": "warte auf zweite Lesung",
                                "unsicher": "kein eindeutiger Wert, bitte von Hand pruefen"}[x["art"]]),
                            quelle=e.get("end_url") or e.get("url"))
            except Exception as _pe:
                log("Protokoll Fehler %s" % _pe)
            if ev:
                e["ereignisse"] = ev
                korrekturen += [dict(x, name=a["name"], quelle=e.get("end_url")) for x in ev if x["art"] == "korrigiert"]
                bestaetigt += [dict(x, name=a["name"], quelle=e.get("end_url") or e.get("url")) for x in ev
                               if x["art"] == "abweichung_bestaetigt"]
            if e.get("hash"):
                st["hash"] = e["hash"]
            sig = signatur(e)
            neu_meldung = e["status"] in ("ABWEICHUNG", "WEG", "ROBOTS_VERBOTEN") and sig != st.get("signatur")
            if e.get("hash_geaendert"):
                log("%s: Abschnitt geaendert (Hash %s), Status %s" % (a["name"], e["hash"], e["status"]))
            st["signatur"], st["status"], st["zeit"] = sig, e["status"], e["zeit"]
            ergebnisse.append(e)
            if neu_meldung:
                meldungen.append(e)
            log("%s: %s %s" % (a["name"], e["status"], e.get("http")))
            zustand.speichere(stand, STAND)  # Zwischenstand
            zd.speichere_zentral(zentral)
            time.sleep(random.uniform(4, 8))
    finally:
        br.stop()
        json.dump(daten, open(AIRLINES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        zustand.speichere(stand, STAND)
        zd.speichere_zentral(zentral)
        try:
            protokoll.schreibe_md()
        except Exception:
            pass
        try:
            os.remove(sperre)
        except Exception:
            pass

    if not ergebnisse:
        return
    stempel = jetzt().strftime("%Y-%m-%d_%H%M%S")
    json.dump(ergebnisse, open(os.path.join(BERICHTE, "handgepaeck_%s.json" % stempel), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    zaehl = {}
    for e in ergebnisse:
        zaehl[e["status"]] = zaehl.get(e["status"], 0) + 1
    md = ["# Handgepaeck Pruefung %s" % jetzt().strftime("%d.%m.%Y %H:%M"), "",
          "Unsere Angaben: handgepaeck.json (angelegt aus %s, Stand Seite %s)" % (
              zentral.get("angelegt_aus"), zentral.get("stand_seite")),
          "Ergebnis: " + ", ".join("%s %d" % kv for kv in sorted(zaehl.items())), ""]
    if nicht_synchron:
        md += ["Seite weicht von handgepaeck.json ab (Seite noch nicht aktualisiert): " + ", ".join(nicht_synchron), ""]
    for e in ergebnisse:
        md.append("- " + zeile(e) if e["status"] != "OK" else "- %s: OK (%s)" % (
            e["name"], ", ".join("%s %s" % (p["feld"], p["alt"]) for p in e.get("punkte", []))))
        for ev in e.get("ereignisse", []):
            md.append("  - %s: %s, alt %s, neu %s" % (ev["art"], ev["feld"], ev["alt"], ev.get("neu", ev.get("grund"))))
    open(os.path.join(BERICHTE, "handgepaeck_%s.md" % stempel), "w", encoding="utf-8").write("\n".join(md) + "\n")
    open(os.path.join(BERICHTE, "handgepaeck_LETZTER.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")

    # Selbstkorrektur: jede Korrektur bekommt einen eigenen Push "alt -> neu" (nie im Sammelpush versteckt).
    for k in korrekturen:
        titel, text = korrektur_meldung(k)
        if not args.ohne_push:
            log("Push Korrektur: %s" % push(titel, text, 4, k.get("quelle")))
        print(text)
    for k in bestaetigt:
        meldungen.append({"name": k["name"], "status": "ABWEICHUNG BESTAETIGT", "url": k.get("quelle") or "",
                          "end_url": k.get("quelle") or "",
                          "info": "zwei gleiche Lesungen (mind. 50 Min Abstand): %s alt %s, Seite zeigt %s. "
                                  "Nicht automatisch korrigiert%s, bitte von Hand pruefen." % (
                                      k["feld"], k["alt"], k["neu"],
                                      (" (Schutz: %s)" % k["grund"]) if k.get("grund") else "")})
    if meldungen:
        text = "\n".join(zeile(e) for e in meldungen)
        if not args.ohne_push:
            if args.zusammenfassung_push or len(meldungen) > 3:
                r = push("TIG Handgepaeck: %d Abweichungen/Meldungen" % len(meldungen),
                         "; ".join(e["name"] for e in meldungen)[:300] + ". Bericht: daten-waechter/berichte/handgepaeck_%s.md" % stempel)
            else:
                for e in meldungen:
                    r = push("TIG Handgepaeck: %s" % e["name"], zeile(e)[:900], 4, e.get("end_url") or e["url"])
            log("Push: %s" % r)
        print("TIG Handgepaeck Waechter: %d neue Meldung(en)\n%s\nBericht: %s" % (
            len(meldungen), text, os.path.join(BERICHTE, "handgepaeck_%s.md" % stempel)))


if __name__ == "__main__":
    main()
