"""Meldungen des Waechters (GitHub Fassung).

Ersetzt den Mac Push (/Users/.../push.sh). Drei Wege, alle optional, kein Geheimnis im Code:
  1. ntfy Push aufs Handy, wenn das GitHub Secret NTFY_TOPIC gesetzt ist (wie bisher bei Jarvis).
  2. GitHub Issue (Label "alarm"), wenn der Lauf in GitHub Actions laeuft (GITHUB_TOKEN).
     GitHub schickt dem Repo Besitzer dazu automatisch eine E-Mail.
     Gleiche Meldung (gleicher Titel) wird nicht doppelt angelegt, sondern als Kommentar ergaenzt.
  3. Immer: Zeile in meldungen.log (Artefakt des Laufs).
Auf dem Mac (lokaler Test) ohne NTFY_TOPIC und ohne GITHUB_ACTIONS passiert nur 3.
Die Funktion push(titel, text, prio, link) hat dieselbe Form wie im Mac Waechter.
"""
import datetime as dt
import json
import os
import subprocess
import urllib.request

HIER = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HIER, "meldungen.log")


def _ntfy(titel, text, prio, link):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return "ntfy aus"
    d = {"topic": topic, "title": titel, "message": text or titel, "priority": int(prio or 4),
         "tags": ["airplane", "warning"]}
    if link:
        d["click"] = link
    req = urllib.request.Request(os.environ.get("NTFY_SERVER", "https://ntfy.sh/"), data=json.dumps(d).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return "ntfy %s" % r.status
    except Exception as e:
        return "ntfy Fehler %s" % str(e)[:80]


def _issue(titel, text, link):
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("WAECHTER_KEINE_ISSUES") == "1":
        return "issue aus"
    lauf = "%s/%s/actions/runs/%s" % (os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
                                      os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_RUN_ID", ""))
    body = "%s\n\n%sLauf: %s" % (text, ("Quelle: %s\n\n" % link) if link else "", lauf)
    try:
        r = subprocess.run(["gh", "issue", "list", "--state", "open", "--label", "alarm", "--search", titel,
                            "--json", "number,title", "--limit", "20"], capture_output=True, text=True, timeout=60)
        vorhanden = [i for i in json.loads(r.stdout or "[]") if i.get("title") == titel]
        if vorhanden:
            subprocess.run(["gh", "issue", "comment", str(vorhanden[0]["number"]), "--body", body],
                           capture_output=True, text=True, timeout=60)
            return "issue #%s kommentiert" % vorhanden[0]["number"]
        subprocess.run(["gh", "label", "create", "alarm", "--color", "B60205", "--force"],
                       capture_output=True, text=True, timeout=60)
        r = subprocess.run(["gh", "issue", "create", "--title", titel, "--body", body, "--label", "alarm"],
                           capture_output=True, text=True, timeout=60)
        return "issue %s" % (r.stdout.strip() or r.stderr.strip()[:120])
    except Exception as e:
        return "issue Fehler %s" % str(e)[:80]


def push(titel, text, prio=4, link=None):
    zeit = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    a = _ntfy(titel, text, prio, link)
    b = _issue(titel, text, link)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s | %s | %s | %s | %s\n" % (zeit, titel, (text or "").replace("\n", " ")[:900], a, b))
    return "%s, %s" % (a, b)
