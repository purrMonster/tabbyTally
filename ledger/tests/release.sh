#!/bin/sh
# release.sh IMAGE   starts IMAGE with the files of a release and nothing else, the way someone new would
# Signs in, saves a copy, and restores it on an empty installation. Has its own project name and port, and cleans up after itself.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd) folder=$(mktemp -d)
export COMPOSE_PROJECT_NAME=tabbytally-trial LEDGER_PORT=8792 TABBYTALLY_IMAGE="$1" DOCKER_CLI_HINTS=false
cp "$here/compose.yaml" "$here/people.sh" "$here/backup.sh" "$folder"
cd "$folder"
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
signs_in() {
  curl -fsS -c cookies -o /dev/null -H "Origin: $site" -H 'Content-Type: application/json' -d "{\"username\":\"asha\",\"password\":\"$word\"}" "$site/api/sign-in"
  curl -fsS -b cookies "$site/api/hello" | grep -q '"name":"Asha"'
  curl -fsS -b cookies -o /dev/null "$site/api/today"
}
start
echo "$word" | sh people.sh add asha Asha > /dev/null
signs_in && echo 'Started from the image, and signed in'
sh backup.sh . | tail -1
docker compose --progress quiet down -v
start
if signs_in 2> /dev/null; then echo 'The new installation is not empty.'; exit 1; fi
docker compose --progress quiet stop web worker reader
docker compose exec -T postgres pg_restore -U postgres -d tabbytally --clean --if-exists < "$(ls ledger-*.dump)"
start
signs_in && echo 'Restored on an empty installation, and signed in'
for service in reader worker web; do
  docker compose ps --status running --services | grep -qx $service || { echo "$service is not running."; exit 1; }
done
echo 'All services are running'
