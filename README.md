# Web Tools mit Daten Wächter

Dieses Repo prüft die Daten unserer Web Tools automatisch und stellt sie öffentlich bereit.
Alles läuft auf GitHub (Actions + Pages), kein eigener Server, kein Mac nötig.

## Tools

| Tool | Prüfung | Daten (öffentlich, CORS offen) | Prüfstand |
|---|---|---|---|
| Handgepäck Checker (tigreisen.de) | alle 30 Min | `https://<konto>.github.io/<repo>/handgepaeck/handgepaeck.json` | `https://<konto>.github.io/<repo>/handgepaeck/` |

Einbau Code für das CMS: `https://<konto>.github.io/<repo>/handgepaeck/code.html` (Knopf „Code kopieren“).

## So funktioniert der Handgepäck Wächter (tools/handgepaeck/)

1. Alle 30 Minuten startet GitHub Actions den Lauf (`.github/workflows/handgepaeck.yml`).
2. Schnellprüfung ohne Browser für alle lesbaren Airline Seiten. Stehen alle unsere Werte auf der Seite: bestätigt.
3. Browser Prüfung (echtes Chrome, Playwright) für fällige Airlines, höchstens 8 je Lauf, je Airline höchstens 1 Mal pro Stunde. Gesperrte Seiten bekommen 6, 12, 24 Std Pause. Kein Umgehen von Bot Schutz, robots.txt wird beachtet.
4. Zeigt eine Airline Seite einen anderen Wert: erste Lesung merken. Zeigt sie denselben anderen Wert noch einmal nach mindestens 50 Minuten: **Selbstkorrektur** (seit 12.12.2026, wie der Mac Wächter). handgepaeck.json wird automatisch aktualisiert, das Änderungsprotokoll bekommt einen Eintrag und es kommt ein Handy Push „alt -> neu“ (Secret `NTFY_TOPIC`). Das Widget holt die Datei live und zeigt den neuen Wert ohne Codeänderung.
   Schutz: Maße unter 10 cm oder über 80 cm, Gewicht außerhalb des üblichen Bereichs oder Sprünge über 30 % werden **nicht** automatisch übernommen, nur Alarm (GitHub Issue mit E-Mail und Push). Grenzen in config.json (`schutz_cm_min`, `schutz_cm_max`, `schutz_sprung_max`), ausschalten mit `"auto_korrektur": false`.
   Selbsttest: `python tools/handgepaeck/test_selbstkorrektur.py` (künstliche Abweichung in einer Temp Kopie, läuft bei jedem Push und Handstart mit).
5. Jede Änderung landet in `aenderungsprotokoll.jsonl` (wird nie gelöscht) und lesbar in `AENDERUNGSPROTOKOLL.md`.
6. Danach werden `handgepaeck.json`, Prüfstand Seite und Einbau Code auf GitHub Pages veröffentlicht.
7. Der Checker auf der Website lädt `handgepaeck.json` bei jedem Aufruf. Klappt das nicht (Zeitlimit 4 s), zeigt er den im Code eingebetteten letzten Stand samt Datum. Die Seite ist also nie leer.

## Von Hand

* Lauf sofort starten: Reiter **Actions** > **Handgepaeck Waechter** > **Run workflow**.
* Airline von Hand bestätigen (wenn die Seite automatische Abrufe blockt): lokal `python tools/handgepaeck/manuell_bestaetigen.py "KLM"`, dann committen. Liste: `--liste`.
* Bestätigte Abweichung übernehmen: Wert in `tools/handgepaeck/handgepaeck.json` ändern, Eintrag unter `offene_abweichungen` entfernen, committen, Issue schließen.

## Geheimnisse

Keine Zugangsdaten im Code. Optional: Secret `NTFY_TOPIC` (Handy Push über ntfy.sh). Ohne Secret gibt es Alarme per GitHub Issue und E-Mail.

## Neues Tool anlegen

Siehe `tools/_vorlage/README.md`.
