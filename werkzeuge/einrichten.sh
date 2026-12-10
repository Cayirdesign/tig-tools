#!/bin/bash
# Einrichtung des Repos auf GitHub (einmalig, ca. 2 Minuten). Nur ausfuehren, wenn:
#   1. ein GitHub Konto besteht und am Mac angemeldet ist (gh auth login),
#   2. GitHub unsere IP NICHT mehr sperrt (sonst verlaengert jeder Abruf die Sperre).
# Aufruf: bash werkzeuge/einrichten.sh [repo_name]   (Standard: tig-tools)
# Was passiert: oeffentliches Repo anlegen, Code hochladen, GitHub Pages einschalten (Quelle: Actions),
# Secret NTFY_TOPIC setzen (Alarm aufs Handy), Repo als Vorlage markieren, ersten Lauf starten.
# Was NICHT passiert: nichts wird geloescht, nichts an Christoph gesendet, nichts auf tigreisen.de geaendert.
set -euo pipefail
cd "$(dirname "$0")/.."
GH=${GH:-$(command -v gh || echo /Users/cayirdesign/Hermes-Migration-Bundle/tools/gh-2.97.0-darwin-arm64/bin/gh)}
NAME=${1:-tig-tools}

echo "1/7 Anmeldung pruefen"
$GH auth status >/dev/null 2>&1 || { echo "Nicht angemeldet. Erst: $GH auth login  (GitHub.com, HTTPS, Login mit Browser)"; exit 1; }
OWNER=$($GH api user -q .login)
echo "    Konto: $OWNER"

echo "2/7 Neuesten Datenstand vom Mac Waechter uebernehmen (damit GitHub nahtlos weitermacht)"
MAC=/Users/cayirdesign/Agentur/Kunden/tig-reisecenter/daten-waechter
if [ -f "$MAC/handgepaeck.json" ]; then
  cp "$MAC/handgepaeck.json" "$MAC/airlines.json" "$MAC/aenderungsprotokoll.jsonl" "$MAC/AENDERUNGSPROTOKOLL.md" tools/handgepaeck/
  /usr/bin/python3 -c "import json,sys;s=json.load(open('$MAC/stand.json'));s.pop('_robots',None);json.dump(s,open('tools/handgepaeck/stand.json','w'),ensure_ascii=False,indent=1)"
fi
[ -d .git ] || git init -q -b main
git add -A
git -c user.name="cayirdesign" -c user.email="info@cayirdesign.de" commit -q -m "Einrichtung Handgepaeck Waechter" || true

echo "3/7 Oeffentliches Repo anlegen und hochladen (oeffentlich = Actions Minuten kostenlos)"
if $GH repo view "$OWNER/$NAME" >/dev/null 2>&1; then
  echo "    Repo gibt es schon, lade nur hoch"
  git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$OWNER/$NAME.git"
  git push -u origin main
else
  $GH repo create "$OWNER/$NAME" --public --source . --push \
     --description "Daten Waechter fuer Web Tools (Handgepaeck Checker TIG). Prueft alle 30 Min, Daten per GitHub Pages."
fi

echo "4/7 GitHub Pages einschalten (Quelle: GitHub Actions)"
$GH api -X POST "repos/$OWNER/$NAME/pages" -f build_type=workflow >/dev/null 2>&1 \
  || $GH api -X PUT "repos/$OWNER/$NAME/pages" -f build_type=workflow >/dev/null 2>&1 || echo "    Pages schon an"

echo "5/7 Secret fuer Handy Alarm (ntfy) setzen, falls vorhanden"
if [ -f /Users/cayirdesign/Agentur/tools/.ntfy_topic ]; then
  $GH secret set NTFY_TOPIC --repo "$OWNER/$NAME" < /Users/cayirdesign/Agentur/tools/.ntfy_topic && echo "    NTFY_TOPIC gesetzt"
else
  echo "    kein ntfy Topic gefunden, Alarm nur per GitHub Issue und E-Mail"
fi

echo "6/7 Repo als Vorlage markieren (fuer weitere Tools) und Actions erlauben"
$GH api -X PATCH "repos/$OWNER/$NAME" -F is_template=true >/dev/null
$GH api -X PUT "repos/$OWNER/$NAME/actions/permissions/workflow" -f default_workflow_permissions=write >/dev/null 2>&1 || true

echo "7/7 Ersten Lauf starten"
sleep 5
$GH workflow run handgepaeck.yml --repo "$OWNER/$NAME" || echo "    Start per Hand: https://github.com/$OWNER/$NAME/actions"

echo
echo "FERTIG"
echo "Repo:        https://github.com/$OWNER/$NAME"
echo "Laeufe:      https://github.com/$OWNER/$NAME/actions"
echo "Daten:       https://$OWNER.github.io/$NAME/handgepaeck/handgepaeck.json   (nach dem ersten Lauf, ca. 5 Min)"
echo "Pruefstand:  https://$OWNER.github.io/$NAME/handgepaeck/"
echo "Einbau Code: https://$OWNER.github.io/$NAME/handgepaeck/code.html"
