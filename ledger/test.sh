#!/bin/sh
# test.sh                   the ledger, the mail reader's sender rules and the web app
# test.sh older             the processing and receiver suites
# test.sh pictures FOLDER   uses the app in a browser on made-up mail, signs in through a real Authelia, and saves what it saw
# Everything runs inside a throwaway image build, so nothing here can touch a running app or its data.
# The app believes sender checks only from the person's own mail provider, so the test mail server borrows that name.
cd "$(dirname "$0")/.." || exit 1
set -- "${1:-tests}" "$2"
out= fresh=$1
[ "$1" = pictures ] && fresh=browser,authelia out="--output=$2"
[ "$1" = tests ] && fresh=part-web,part-ahead,part-worker,part-mail-0,part-mail-1,part-mail-2,part-mail-3
exec docker build --progress plain --add-host imap.purelymail.com:127.0.0.1 --add-host authelia.example.test:127.0.0.1 --add-host tabbytally.example.test:127.0.0.1 -f ledger/Dockerfile.test --target "$1" --no-cache-filter "$fresh" ${out:+"$out"} .
