#!/bin/sh
# test.sh                   the ledger, the mail reader's sender rules and the web app
# test.sh older             the processing and receiver suites
# test.sh pictures FOLDER   uses the app in a browser on made-up mail, signs in through a real Authelia, and saves what it saw
# test.sh image             builds the image, starts it with compose.yaml alone, and restores a copy on an empty installation
# test.sh update 0.9.0       starts that release, updates it to the image built here, and goes back with a copy
# All but the last two run inside a throwaway image build. Those have their own project name and port. Nothing here can touch a running app or its data.
# The app believes sender checks only from the person's own mail provider, so the test mail server borrows that name.
cd "$(dirname "$0")/.." || exit 1
set -- "${1:-tests}" "$2"
if [ "$1" = image ]; then
  docker build -q -f ledger/Dockerfile -t tabbytally-trial . && exec sh ledger/tests/release.sh tabbytally-trial
  exit 1
fi
if [ "$1" = update ]; then
  docker build -q -f ledger/Dockerfile -t tabbytally-trial . && exec sh ledger/tests/update.sh "ghcr.io/purrmonster/tabbytally:${2:?the version to update from}" tabbytally-trial
  exit 1
fi
out= fresh=$1
[ "$1" = pictures ] && fresh=browser,authelia out="--output=$2"
[ "$1" = tests ] && fresh=part-web,part-ahead,part-sorting,part-assistants,part-worker,part-mail-0,part-mail-1,part-mail-2,part-mail-3
docker build --progress plain --add-host imap.purelymail.com:127.0.0.1 --add-host authelia.example.test:127.0.0.1 --add-host tabbytally.example.test:127.0.0.1 -f ledger/Dockerfile.test --target "$1" --no-cache-filter "$fresh" ${out:+"$out"} . || exit 1
[ -z "$out" ] || ! cat "$2/faults.txt" "$2/authelia-faults.txt" | grep .
