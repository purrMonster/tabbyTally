#!/bin/sh
# update.sh FROM TO   starts the released image FROM, uses it, and updates it to the image TO, the way an installation is updated
# What was there must stay, the new version must start on it, and a copy made before must bring FROM back.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd) folder=$(mktemp -d)
export COMPOSE_PROJECT_NAME=tabbytally-update LEDGER_PORT=8793 TABBYTALLY_IMAGE="$1" DOCKER_CLI_HINTS=false
cp "$here/compose.yaml" "$here/people.sh" "$here/backup.sh" "$here/tests/older_mail.py" "$folder"
chmod 755 "$folder"; chmod 644 "$folder/older_mail.py"
cd "$folder"
# The app believes sender checks only from the person's own mail provider. The made-up mailbox borrows its name, and must never reach it.
printf 'services:\n  reader:\n    extra_hosts: ["imap.purelymail.com:127.0.0.1"]\n' > compose.override.yaml
word=$(od -An -tx1 -N12 /dev/urandom | tr -d ' \n') site=http://localhost:$LEDGER_PORT
end() {
  result=$?
  [ $result -eq 0 ] || docker compose logs --tail 40
  docker compose --progress quiet down -v
  rm -rf "$folder"
  exit $result
}
trap end EXIT
start() {
  docker compose --progress quiet up -d
  tries=0
  until curl -fs "$site/api/health" > /dev/null; do tries=$((tries + 1)); [ $tries -lt 120 ] || { echo 'The app does not answer.'; return 1; }; sleep 1; done
}
ask() { curl -fsS -b cookies "$site/api/$1"; }
send() { curl -fsS -b cookies -H "Origin: $site" -H 'Content-Type: application/json' -X "$1" -d "$3" "$site/api/$2"; }
sign_in() { curl -fsS -c cookies -o /dev/null -H "Origin: $site" -H 'Content-Type: application/json' -d "{\"username\":\"asha\",\"password\":\"$word\"}" "$site/api/sign-in"; }
sql() { docker compose exec -T postgres psql -U postgres -d tabbytally -tAc "$1"; }
until_is() {
  tries=0
  until [ "$(sql "$1")" = "$2" ]; do tries=$((tries + 1)); [ $tries -lt 90 ] || { echo "Expected $2 but there is $(sql "$1"): $1"; return 1; }; sleep 1; done
}
start
echo "$word" | sh people.sh add asha Asha > /dev/null
docker compose run --rm -T -v "$folder/older_mail.py:/older_mail.py:ro" -e PYTHONPATH=/app/imap-receiver --entrypoint python setup /older_mail.py
until_is "SELECT count(*) FROM ledger.email_results" 7
sign_in
entry=$(sql "SELECT e.id FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id WHERE p.paise=-9000")
pets=$(sql "SELECT c.id FROM ledger.categories c JOIN ledger.people p ON p.id=c.person_id WHERE c.name='Pets'")
send PATCH "entries/$entry" "{\"payee\":\"The cat shop\",\"category_id\":\"$pets\",\"note\":\"cat food\",\"remember\":true}" > /dev/null
before=$(sql "SELECT count(*) FROM ledger.entries") kept="SELECT p.name||'|'||e.note||'|'||c.name FROM ledger.entries e JOIN ledger.payees p ON p.id=e.payee_id JOIN ledger.postings l ON l.entry_id=e.id JOIN ledger.categories c ON c.id=l.category_id WHERE e.id='$entry'"
sh backup.sh . | tail -1
echo "In $1 there are $before payments"

export TABBYTALLY_IMAGE="$2"
start
sign_in
until_is "$kept" 'The cat shop|cat food|Pets'
[ -z "$(sql 'SELECT ledger.audit_break()')" ] || { echo 'The history is broken.'; exit 1; }
[ "$(sql 'SELECT count(*) FROM ledger.entries')" -ge "$before" ] || { echo 'Payments are missing.'; exit 1; }
# Payments that older versions left out, or could not read.
until_is "SELECT count(*) FROM ledger.entries WHERE state<>'removed'" 7
for page in hello today lists statements starting 'entries?month=2026-12'; do ask "$page" > /dev/null; done
for service in reader worker web; do
  docker compose ps --status running --services | grep -qx $service || { echo "$service is not running."; exit 1; }
done
echo "Updated to $2: everything is there, with $(sql "SELECT count(*) FROM ledger.entries WHERE state<>'removed'") payments"

export TABBYTALLY_IMAGE="$1"
docker compose --progress quiet stop web worker reader
docker compose exec -T postgres psql -q -U postgres -d tabbytally -c 'DROP SCHEMA ledger,mailroom,imap_receiver CASCADE' 2> /dev/null
docker compose exec -T postgres pg_restore -U postgres -d tabbytally --clean --if-exists < "$(ls ledger-*.dump)"
start
sign_in
until_is "SELECT count(*) FROM ledger.entries" "$before"
echo "Back to $1 from the copy, with its $before payments"
