# Vorlage für ein neues Tool

Jedes Tool bekommt einen eigenen Ordner `tools/<name>/` und einen eigenen Workflow `.github/workflows/<name>.yml`.

## Schritte

1. Ordner `tools/handgepaeck/` kopieren nach `tools/<name>/`.
2. Im neuen Ordner anpassen:
   * `airlines.json` (bzw. eigene Quellenliste): was geprüft wird und wo die offizielle Quelle steht.
   * `handgepaeck.json` umbenennen in `<name>.json`: die Daten, die das Widget lädt.
   * Prüfregeln in `handgepaeck_check.py` / `schnellcheck.py` (Werte lesen, vergleichen).
   * `widget/vorlage.html`: das Einbau Snippet des Tools (Datenblock `var A = [...]`, `var STAND = '...'`).
   * `seite_bauen.py`: Unterordner auf Pages (`site/<name>/`).
3. `.github/workflows/handgepaeck.yml` kopieren nach `<name>.yml`, darin Pfade und `concurrency.group` ändern.
   Wichtig: Nur **ein** Workflow darf Pages veröffentlichen. Bei mehreren Tools den Schritt „Pages bauen“
   so erweitern, dass alle `seite_bauen.py` laufen, oder alle Tools in einem gemeinsamen Workflow prüfen.
4. Committen. Der erste Lauf startet automatisch.

## Regeln (gelten für alle Tools)

* Nie automatisch korrigieren: zwei gleiche abweichende Lesungen im Abstand von mindestens 50 Minuten = Alarm.
* Protokoll (`*.jsonl`) nur anhängen, nie löschen.
* Höflich abrufen: eigener User Agent, robots.txt beachten, Pausen, Sperren nicht umgehen.
* Keine Geheimnisse im Repo, nur GitHub Secrets.
* Widget immer mit eingebettetem letzten Stand als Fallback und sichtbarem „Zuletzt geprüft“.
* Öffentliches Repo: Actions Minuten kostenlos.
