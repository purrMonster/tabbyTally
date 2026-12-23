import argparse
import json
import os
from pathlib import Path
import secrets
import signal
import sys
import threading

from . import auth, compare, database, private_import, setup, worker

KEYS = Path(os.environ.get('KEYS_FOLDER', '/keys'))


def make_keys():
    """Fills in what is missing. A key that exists is never replaced: a new one would lock out saved mail logins."""
    from nacl.public import PrivateKey

    def keep(path, value):
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)
            # Each folder is mounted only by the service that needs it.
            path.chmod(0o444)
        return path.read_text().strip()
    keep(KEYS / 'admin/postgres', secrets.token_hex(32))
    for role in ('reader', 'worker', 'web'):
        keep(KEYS / role / 'database', secrets.token_hex(32))
    key = PrivateKey(bytes.fromhex(keep(KEYS / 'reader/mail_key', bytes(PrivateKey.generate()).hex())))
    (KEYS / 'web/mail_key_public').write_text(bytes(key.public_key).hex())


def set_up(db):
    from src import admin as reader_admin, migrate as reader_migrate
    from . import admin
    reader_migrate.migrate(db)
    os.environ['RUNTIME_PASSWORD_FILE'] = str(KEYS / 'reader/database')
    reader_admin.provision()
    print(json.dumps(dict(event='ready', migrations_applied=database.migrate(db))))
    admin.provision(db, KEYS / 'worker/database', KEYS / 'web/database')


def first_link(db):
    """Where to go: the sign-in page, or a one-time link while the person whose computer this is has no password."""
    # People loaded from one file share a creation time, so the history says who was added first.
    first = db.execute("""SELECT p.name,p.password_hash IS NULL AS new FROM ledger.people p JOIN ledger.audit a ON a.person_id=p.id AND a.action='person_added'
        ORDER BY a.id LIMIT 1""").fetchone()
    return '/#/join/' + setup.invite(db, first['name']) if first and first['new'] else '/'


def main():
    parser = argparse.ArgumentParser(description='Household ledger')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('keys', 'Make missing passwords and keys'), ('setup', 'Create or upgrade the database'), ('worker', 'File emails as entries'),
                       ('web', 'Serve the web app'), ('import', 'Read people, accounts, categories and payees from JSON on standard input'),
                       ('first-link', 'Print the address to open'), ('read-again', 'Try unanswered emails again after an update')):
        commands.add_parser(name, help=text)
    person = commands.add_parser('person', help='Add a person')
    person.add_argument('name')
    person.add_argument('--color', choices=('blue', 'orange'), default='blue')
    commands.add_parser('invite', help='Print a one-time link for a person').add_argument('name')
    commands.add_parser('compare', help='Compare the ledger with a statement CSV on standard input').add_argument('person')
    args = parser.parse_args()
    if args.command == 'keys':
        return make_keys()
    if args.command == 'web':
        import uvicorn
        return uvicorn.run('tabby_ledger.api:app', host='0.0.0.0', port=8790, access_log=False, server_header=False)
    if args.command == 'worker':
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        return worker.loop(database.connect, stop)
    with database.connect() as db:
        if args.command == 'setup':
            set_up(db)
        elif args.command == 'import':
            print(json.dumps(private_import.load(db, json.load(sys.stdin))))
        elif args.command == 'person':
            setup.add_person(db, args.name, args.color)
        elif args.command == 'invite':
            print('/#/join/' + setup.invite(db, args.name))
        elif args.command == 'first-link':
            print(first_link(db))
        elif args.command == 'compare':
            print(compare.report(db, args.person, sys.stdin))
        elif args.command == 'read-again':
            print(json.dumps(dict(emails=worker.read_again(db))))


if __name__ == '__main__':
    main()
