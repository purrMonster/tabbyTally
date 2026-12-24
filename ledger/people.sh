#!/bin/sh
# Adds people to the app, sets their passwords and puts them in groups. The app must be running.
#   people.sh                              who can sign in, and the groups
#   people.sh add                          asks for a username, a name and a password
#   people.sh add asha "Asha K"            the same, asks only for the password
#   people.sh add asha --link              prints a one-time link, so they choose the password themselves
#   people.sh add asha --oidc              no password: they sign in through Authelia, with the same username there
#   people.sh oidc asha [--off]            the same for someone who is already here, next to their password
#   people.sh password asha [--link]       a new password, for example when it was forgotten
#   people.sh briefing-key asha [--off]    a key for another program, for the daily briefing numbers only
#   people.sh lock asha                    stops them from signing in; their records stay
#   people.sh group "Our home" asha ravi   puts them in a group, and makes it if it is new
#   people.sh rename-group "Our home" "Flat 4"
#   people.sh leave-group "Flat 4" ravi
cd "$(dirname "$0")" || exit 1
docker compose ps --status running --quiet postgres 2> /dev/null | grep -q . || { echo 'The app is not running. Start it first, then try again.'; exit 1; }
[ -t 0 ] && screen= || screen=-T
export DOCKER_CLI_HINTS=false
exec docker compose --progress quiet run --rm --no-deps $screen setup people "$@"
