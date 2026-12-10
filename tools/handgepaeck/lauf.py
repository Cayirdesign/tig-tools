#!/usr/bin/env python3
"""Ein Lauf des Handgepaeck Waechters (GitHub Fassung von lauf.sh handgepaeck).

Reihenfolge und Zeitlimits wie auf dem Mac:
  1) schnellcheck.py                  (max 7 Min)  Schnellpruefung ohne Browser
  2) handgepaeck_check.py             (max 15 Min) volle Browser Pruefung fuer faellige (max 8)
  3) schnellcheck.py --nur-abschluss  (max 1 Min)  Zeitstempel, Unsicherheits Alarm, Protokoll
Danach baut seite_bauen.py die GitHub Pages Dateien (im Workflow eigener Schritt).
Ein Fehler in einem Schritt stoppt die folgenden nicht (wie lauf.sh), der Exit Code meldet ihn aber.
"""
import os
import subprocess
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
SCHRITTE = [
    (["schnellcheck.py"], 420),
    (["handgepaeck_check.py"], 900),
    (["schnellcheck.py", "--nur-abschluss"], 60),
]


def main():
    extra = sys.argv[1:]  # z. B. --erzwingen fuer handgepaeck_check.py (nur Handstart)
    fehler = 0
    for cmd, limit in SCHRITTE:
        args = [sys.executable, os.path.join(HIER, cmd[0])] + cmd[1:]
        if cmd == ["handgepaeck_check.py"]:
            args += extra
        try:
            r = subprocess.run(args, cwd=HIER, timeout=limit)
            if r.returncode:
                print("Schritt %s endete mit Code %s" % (" ".join(cmd), r.returncode))
                fehler += 1
        except subprocess.TimeoutExpired:
            print("Schritt %s nach %d s abgebrochen (Zeitlimit wie auf dem Mac)" % (" ".join(cmd), limit))
            fehler += 1
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
