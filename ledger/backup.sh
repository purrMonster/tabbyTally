#!/bin/sh
# backup.sh FOLDER
# Saves everything the app has recorded, then opens the copy in a throwaway database and counts what is in it.
# Ends with 0 when the copy is good, 1 when there is no copy, 2 when there is one that could not be checked.
# The file holds private data. Mailbox passwords in it are sealed and their key stays in Docker, so after a
# restore on another computer they are typed in again.
[ -d "$1" ] || { echo 'Give the folder to save into.'; exit 1; }
umask 077
name=ledger-$(date +%Y-%m-%d-%H%M).dump file=$(cd "$1" && pwd)/$name
find_one() { docker ps -q -f "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME:-tabbytally}" -f label=com.docker.compose.service=postgres; }
box=$(find_one 2> /dev/null)
[ -n "$box" ] || { echo 'The app is not running, so nothing was saved.'; exit 1; }
counts="SELECT (SELECT count(*) FROM ledger.audit),(SELECT count(*) FROM ledger.entries),(SELECT count(*) FROM imap_receiver.emails),
 (SELECT count(*) FROM ledger.accounts),coalesce(ledger.audit_break(),0)"
ask() { docker exec "$box" psql -U postgres -d tabbytally -v ON_ERROR_STOP=1 -Atc "$1"; }
before=$(ask "$counts") || { echo 'The records could not be read, so nothing was saved.'; exit 1; }
docker exec "$box" pg_dump -U postgres -Fc tabbytally > "$file.part" && [ -s "$file.part" ] && mv "$file.part" "$file" \
  || { rm -f "$file.part"; echo 'The copy could not be made.'; exit 1; }
# No network and nothing shared: the copy goes in through the pipe, and the container is gone afterwards.
after=$(docker run --rm -i --network none --user postgres --entrypoint sh "$(docker inspect -f '{{.Image}}' "$box")" -c '
  set -e
  initdb -D /tmp/check -U postgres --auth=trust > /dev/null
  pg_ctl -D /tmp/check -o "-c listen_addresses= -c unix_socket_directories=/tmp -c fsync=off" -w -l /tmp/log start > /dev/null
  export PGHOST=/tmp PGUSER=postgres
  psql -qc "CREATE ROLE imap_receiver_runtime" -c "CREATE ROLE tabby_worker" -c "CREATE ROLE tabby_web" postgres
  createdb tabbytally
  pg_restore --exit-on-error --no-owner --no-privileges -d tabbytally
  psql -d tabbytally -Atc "$1"' check "$counts" < "$file") || after=
good=false
# Records may have been added while the copy was made, never taken away.
echo "$before|${after:-none}" | awk -F'|' '{ exit !(NF == 10 && $6 >= $1 && $7 >= $2 && $8 >= $3 && $9 >= $4 && $10 == $5) }' && good=true
ask "INSERT INTO ledger.backups(file,bytes,checked) VALUES ('$name',$(wc -c < "$file" | tr -d ' '),$good)" > /dev/null || echo 'The app could not be told about this copy.'
if $good; then echo "Saved and checked $file"; else echo "Saved $file, but it could not be opened again. Do not rely on it."; exit 2; fi
