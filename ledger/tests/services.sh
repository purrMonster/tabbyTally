#!/bin/sh
# Starts a throwaway database and mail server, then runs the command given.
set -e
export PGHOST=127.0.0.1 PGUSER=postgres PGPASSWORD=disposable-test-only PGDATABASE=scratch_test
export SSL_CERT_FILE=/shared/mail.crt MAIL_USERS=/shared/users
rm -rf /tmp/database
mkdir -p /shared /private /pictures && chmod 777 /shared
printf '%s' "$PGPASSWORD" > /tmp/pw && chmod 644 /tmp/pw
gosu postgres initdb -D /tmp/database --auth=scram-sha-256 --pwfile=/tmp/pw > /dev/null
gosu postgres pg_ctl -D /tmp/database -o "-c listen_addresses=127.0.0.1 -c fsync=off" -w -l /tmp/database.log start > /dev/null
gosu postgres createdb scratch_test
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -keyout /private/mail.key -out /shared/mail.crt \
  -subj /CN=imap.purelymail.com -addext subjectAltName=DNS:imap.purelymail.com,DNS:authelia.example.test,DNS:tabbytally.example.test 2> /dev/null
printf 'asha@example.test:made-up-one\nravi@example.test:made-up-two\n' > /shared/users
dovecot -c /app/ledger/tests/dovecot.conf
exec "$@"
