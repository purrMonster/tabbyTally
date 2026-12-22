#!/bin/sh
# Starts the app and opens it. Give a private JSON file to load people, accounts and payees: start.sh /path/to/seed.json
# Safe to run again: it updates the app, keeps everything already recorded, and adds only what is new in the file.
seed=$1
cd "$(dirname "$0")" || exit 1
fail() { echo; echo "$1"; exit 1; }
docker info > /dev/null 2>&1 || fail 'Docker Desktop is not running. Open it, wait until it says it is running, then try again.'
echo 'Starting the finance app. The first time takes a few minutes.'
docker compose --progress quiet up -d --build || fail 'The app did not start. If your Mac is showing a question about Docker, answer it and try again.'
tries=0
until curl -fs "http://localhost:${LEDGER_PORT:-8790}/api/health" > /dev/null; do
  tries=$((tries + 1)); [ $tries -gt 60 ] && fail 'The app started but does not answer. Open Docker Desktop and look at tabbytally, web.'
  sleep 1
done
if [ -n "$seed" ]; then
  docker compose --progress quiet run --rm -T --no-deps setup import < "$seed" || fail 'The private list could not be read. The app itself is running.'
fi
page=$(docker compose --progress quiet run --rm -T --no-deps setup first-link) || fail 'The app is running, but its address could not be read.'
address="http://localhost:${LEDGER_PORT:-8790}$page"
[ "$page" = / ] && echo "The app is open at $address" || echo 'Choose your password on the page that opens. The link works once.'
open "$address" 2> /dev/null || echo "$address"
