"""What people.sh does. It runs on the computer the app runs on; whoever can use it can already reach the database."""
from getpass import getpass
import os
import sys

from . import briefing, people
from .database import record

SITE = os.environ.get('WEB_URL', 'http://localhost:8790').rstrip('/')
PROVIDER = os.environ.get('OIDC_NAME') or 'Authelia'


def arguments(parser):
    commands = parser.add_subparsers(dest='action')
    add = commands.add_parser('add', help='Add a person and set their password')
    add.add_argument('username', nargs='?')
    add.add_argument('name', nargs='?', help='What the app calls them. They can change it.')
    add.add_argument('--color', choices=people.COLORS)
    password = commands.add_parser('password', help='Set a new password, for example when someone forgot theirs')
    password.add_argument('username')
    for command in (add, password):
        command.add_argument('--link', action='store_true', help='Print a one-time link instead, so they choose the password themselves')
    add.add_argument('--oidc', action='store_true', help=f'No password: they sign in through {PROVIDER}, where they have the same username')
    provider = commands.add_parser('oidc', help=f'Let someone sign in through {PROVIDER}, where they have the same username')
    provider.add_argument('username')
    provider.add_argument('--off', action='store_true', help='Stop that, and sign them out')
    key = commands.add_parser('briefing-key', help='Make the key another program needs to read the daily briefing numbers. It replaces the last one')
    key.add_argument('username')
    key.add_argument('--off', action='store_true', help='Stop the key instead')
    commands.add_parser('lock', help='Stop someone from signing in. Their records stay').add_argument('username')
    group = commands.add_parser('group', help='Put people in a group. A new name makes a new group')
    group.add_argument('group')
    group.add_argument('usernames', nargs='+')
    rename = commands.add_parser('rename-group', help='Give a group another name')
    rename.add_argument('group')
    rename.add_argument('name')
    remove = commands.add_parser('leave-group', help='Take someone out of a group. They keep the categories they used')
    remove.add_argument('group')
    remove.add_argument('username')


def new_password(username):
    """Typed twice and never shown. Without a keyboard, for example from another program, it is one line of input."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip('\n')
    while True:
        first = getpass(f'New password for {username} (at least {people.SHORTEST} characters, nothing shows while you type): ')
        if len(first) < people.SHORTEST:
            print('That is too short.')
        elif first == getpass('The same again: '):
            return first
        else:
            print('The two were different.')


def ways(row):
    if row['connected'] or row['oidc_open']:
        return ('can sign in, also' if row['ready'] else 'can sign in') + f' through {PROVIDER}' + ('' if row['connected'] else ' (not used yet)')
    return 'can sign in' if row['ready'] else 'has no password yet'


def show(db):
    rows = db.execute('SELECT username,name,password_hash IS NOT NULL AS ready,oidc_subject IS NOT NULL AS connected,oidc_open FROM ledger.people ORDER BY created_at,username').fetchall()
    if not rows:
        print('Nobody yet. Add the first person with: people.sh add')
        return
    wide = max(len(r['username']) for r in rows)
    print('People')
    for r in rows:
        print(f"  {r['username']:<{wide}}  {r['name']}, {ways(r)}")
    print('Groups')
    for g in people.groups(db):
        print(f"  {g['name']}: {', '.join(g['people'] or ['nobody yet'])}")


def give_access(db, person, args):
    if getattr(args, 'oidc', False):
        people.expect_provider(db, person['id'])
        print(f"{person['name']} can sign in at {SITE} through {PROVIDER}, where the username has to be {person['username']} too.")
    elif args.link:
        print(f"Send this link to {person['name']}. It works once, for seven days, and only where the app can be reached:")
        print(SITE + people.link(db, person['id']))
    else:
        people.set_password(db, person['id'], new_password(person['username']), 'setup', 'password_set')
        print(f"{person['name']} can sign in at {SITE} with the username {person['username']}.")


def briefing_key(db, person, off):
    with db.transaction():
        if off:
            db.execute('DELETE FROM ledger.briefing_keys WHERE person_id=%s', (person['id'],))
            token = None
        else:
            token = briefing.make_key(db, person['id'])
        record(db, person['id'], 'setup', 'briefing_key_stopped' if off else 'briefing_key_made', person['id'])
    if off:
        print(f"{person['name']} has no briefing key any more.")
    else:
        print(f"This key reads {person['name']}'s briefing numbers and nothing else. It is shown once, and any earlier key has stopped working:")
        print(token)


def add(db, args):
    asking = sys.stdin.isatty()
    if not args.username and not asking:
        raise people.Problem('Give a username.')
    username = people.username(args.username or input('Username to sign in with, such as a first name: '))
    if db.execute('SELECT 1 FROM ledger.people WHERE username=%s', (username,)).fetchone():
        raise people.Problem(f'The username {username} is taken.')
    name = args.name or (asking and input(f'Name to show in the app [{username.capitalize()}]: ').strip()) or None
    # One step: if the password is not given after all, nobody is added.
    with db.transaction():
        people.add(db, username, name, args.color)
        give_access(db, people.find(db, username), args)


def group(db, args):
    members = [people.find(db, u)['id'] for u in args.usernames]
    known = people.group(db, args.group)
    if known:
        for person in members:
            people.put_in(db, known['id'], person)
    else:
        people.make_group(db, args.group, members)


def the_group(db, name):
    known = people.group(db, name)
    if not known:
        raise people.Problem(f'There is no group called {name}.')
    return known['id']


def run(db, args):
    try:
        if args.action == 'add':
            add(db, args)
        elif args.action == 'password':
            give_access(db, people.find(db, args.username), args)
        elif args.action == 'oidc':
            people.expect_provider(db, people.find(db, args.username)['id'], not args.off)
        elif args.action == 'briefing-key':
            briefing_key(db, people.find(db, args.username), args.off)
        elif args.action == 'lock':
            people.lock(db, people.find(db, args.username)['id'])
        elif args.action == 'group':
            group(db, args)
        elif args.action == 'rename-group':
            people.rename_group(db, the_group(db, args.group), args.name)
        elif args.action == 'leave-group':
            people.take_out(db, the_group(db, args.group), people.find(db, args.username)['id'])
        if args.action not in ('add', 'password', 'briefing-key'):
            show(db)
    except people.Problem as problem:
        print(problem, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nNothing was changed.', file=sys.stderr)
        return 1
    return 0
