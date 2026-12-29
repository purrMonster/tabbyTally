"""People and groups. Nothing here knows who uses the app: people are added with people.sh, and groups get the names people give them."""
import re

from . import auth, books, oidc, senders, shops
from .database import acting_as, record

# Each has a light and a dark shade in web/src/style.css.
COLORS = ('blue', 'plum', 'green', 'rust', 'teal', 'gold', 'rose', 'slate')
USERNAME = re.compile(r'[a-z0-9][a-z0-9._-]{0,39}')
SHORTEST, LONGEST = 10, 200
# Without a category of their own, everything a person spends stays in To sort. One for each kind of shop in shops.KINDS,
# one that books.loans finds, and bills.
STARTING = ('Eating out', 'Groceries', 'Getting around', 'Shopping', 'Health', 'Pets', 'Entertainment', 'Travel', 'Bills', 'Loans and EMIs')


class Problem(ValueError):
    """Safe to show to the person."""


def username(text):
    text = text.strip().lower()
    if not USERNAME.fullmatch(text):
        raise Problem('A username has 1 to 40 small letters, digits, dots, dashes or underscores, and starts with a letter or digit.')
    return text


def from_name(name):
    """A username made from a name, as the upgrade from the first version does."""
    return re.sub('[^a-z0-9]+', '-', name.lower())[:30].strip('-') or 'person'


def find(db, text):
    row = db.execute('SELECT id,username,name,color,password_hash IS NOT NULL AS ready FROM ledger.people WHERE username=%s',
                     (text.strip().lower(),)).fetchone()
    if not row:
        raise Problem(f'Nobody here has the username {text}.')
    return row


def free_color(db):
    used = {r['color']: r['n'] for r in db.execute('SELECT color,count(*) AS n FROM ledger.people GROUP BY color').fetchall()}
    return min(COLORS, key=lambda c: used.get(c, 0))


def add(db, user, name=None, color=None, ref=None, start=True):
    """A person with the usual banks already on their sender list. Without a colour, they get the one used least.
    `start` is off for somebody whose own categories are about to be read from a file."""
    user = username(user)
    name = (name or user.capitalize()).strip()
    if not 1 <= len(name) <= 60:
        raise Problem('A name has 1 to 60 letters.')
    if color and color not in COLORS:
        raise Problem('Choose one of these colours: ' + ', '.join(COLORS) + '.')
    with db.transaction():
        color = color or free_color(db)
        row = db.execute('INSERT INTO ledger.people(username,name,color,ref) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id',
                         (user, name, color, ref)).fetchone()
        if not row:
            raise Problem(f'The username {user} is taken.')
        for pattern, label in senders.BANKS + shops.SENDERS:
            db.execute('INSERT INTO mailroom.senders(person_id,pattern,name) VALUES (%s,%s,%s)', (row['id'], pattern, label))
        record(db, row['id'], 'setup', 'person_added', row['id'])
        if start:
            give_categories(db, row['id'], 'setup')
        return row['id']


def give_categories(db, person_id, actor):
    for name in STARTING:
        db.execute("INSERT INTO ledger.categories(name,kind,person_id) VALUES (%s,'spending',%s) ON CONFLICT DO NOTHING", (name, person_id))
    record(db, person_id, actor, 'categories_started', person_id)


def start_categories(db):
    """For everybody who has nothing to sort their spending into, alone or through a group. Somebody with a list of their own keeps it as it is."""
    with db.transaction():
        for row in db.execute("""SELECT p.id FROM ledger.people p WHERE NOT EXISTS (SELECT 1 FROM ledger.categories c WHERE c.kind='spending' AND (c.person_id=p.id
                OR c.group_id IN (SELECT group_id FROM ledger.group_members WHERE person_id=p.id AND joined_at IS NOT NULL)))""").fetchall():
            give_categories(db, row['id'], 'setup')


def add_new_senders(db):
    """Shops a new version knows, for people who were here before it. Their mailboxes are asked for the earlier emails.
    A sender somebody has already allowed or refused stays as they chose."""
    with db.transaction():
        for pattern, label in shops.SENDERS:
            db.execute("""WITH added AS (INSERT INTO mailroom.senders(person_id,pattern,name) SELECT id,%s,%s FROM ledger.people
                ON CONFLICT (person_id,pattern) DO NOTHING RETURNING id,person_id)
                INSERT INTO mailroom.look_backs(mailbox_id,sender_id) SELECT m.mailbox_id,a.id FROM added a JOIN mailroom.mailboxes m ON m.person_id=a.person_id""",
                       (pattern, label))
            db.execute("""DELETE FROM mailroom.unlisted_senders WHERE split_part(address,'@',2)=%s OR right(split_part(address,'@',2),length(%s)+1)='.'||%s""",
                       (pattern, pattern, pattern))


def tidy(db):
    """What this version adds for everybody, on a new installation and an old one. Not a migration, so that the version before still starts."""
    with db.transaction():
        db.execute("""INSERT INTO ledger.categories(name,kind) SELECT %s,'move' WHERE NOT EXISTS
            (SELECT 1 FROM ledger.categories WHERE name=%s AND person_id IS NULL AND group_id IS NULL)""", (books.INVESTED, books.INVESTED))
        # The bank's full wording stays with the email.
        db.execute("""UPDATE ledger.entries SET payee_text=regexp_replace(payee_text,'\\s*\\(VPA: [^)]*\\)$','') WHERE payee_text ~ '\\S\\s*\\(VPA: [^)]*\\)$'""")


def set_password(db, person_id, password, actor, action):
    """Every other browser is signed out, and a link that was still waiting stops working."""
    if not SHORTEST <= len(password) <= LONGEST:
        raise Problem(f'A password has {SHORTEST} to {LONGEST} characters.')
    hashed = auth.hash_password(password)
    with db.transaction():
        db.execute('UPDATE ledger.people SET password_hash=%s WHERE id=%s', (hashed, person_id))
        auth.end_all(db, person_id)
        db.execute('DELETE FROM ledger.invites WHERE person_id=%s AND used_at IS NULL', (person_id,))
        record(db, person_id, actor, action, person_id)


def link(db, person_id):
    """A page address where the person chooses a password. It works once."""
    with db.transaction():
        token = auth.invite(db, person_id)
        record(db, person_id, 'setup', 'invited', person_id)
        return '/#/join/' + token


def lock(db, person_id):
    """They cannot sign in, in any way, until the script lets them again. Their records stay."""
    with db.transaction():
        db.execute('UPDATE ledger.people SET password_hash=NULL,oidc_issuer=NULL,oidc_subject=NULL,oidc_open=false WHERE id=%s', (person_id,))
        auth.end_all(db, person_id)
        db.execute('DELETE FROM ledger.invites WHERE person_id=%s AND used_at IS NULL', (person_id,))
        db.execute('DELETE FROM ledger.briefing_keys WHERE person_id=%s', (person_id,))
        record(db, person_id, 'setup', 'locked', person_id)


def expect_provider(db, person_id, allow=True):
    """The next sign-in through the provider under this username is theirs, and from then on only that account there. Or never again."""
    with db.transaction():
        db.execute('UPDATE ledger.people SET oidc_issuer=NULL,oidc_subject=NULL,oidc_open=%s WHERE id=%s', (allow, person_id))
        if not allow:
            auth.end_all(db, person_id)
        record(db, person_id, 'setup', 'oidc_allowed' if allow else 'oidc_removed', person_id)


def from_provider(db, provider, subject, user, name):
    """The person behind an account at the provider. A username alone never opens an existing person's records."""
    user = user.strip().lower()
    with db.transaction():
        row = db.execute('SELECT id FROM ledger.people WHERE oidc_issuer=%s AND oidc_subject=%s', (provider.issuer, subject)).fetchone()
        if row:
            return row['id']
        row = db.execute('UPDATE ledger.people SET oidc_issuer=%s,oidc_subject=%s,oidc_open=false WHERE username=%s AND oidc_open RETURNING id',
                         (provider.issuer, subject, user)).fetchone()
        if row:
            record(db, row['id'], 'person', 'oidc_connected', row['id'])
            return row['id']
        if not provider.signup or not USERNAME.fullmatch(user):
            raise oidc.Trouble('unknown')
        made = db.execute('SELECT ledger.open_account(%s,%s,%s) AS id', (user, name.strip()[:60] or user.capitalize(), free_color(db))).fetchone()['id']
        if not made:
            raise oidc.Trouble('taken')
        db.execute('UPDATE ledger.people SET oidc_issuer=%s,oidc_subject=%s WHERE id=%s', (provider.issuer, subject, made))
        with acting_as(db, made):
            for pattern, label in senders.BANKS + shops.SENDERS:
                db.execute('SELECT mailroom.set_sender(%s,%s,true)', (pattern, label))
            give_categories(db, made, 'person')
        record(db, made, 'person', 'person_added', made)
        return made


def groups(db):
    return db.execute("""SELECT g.id,g.name,array_agg(p.username ORDER BY p.username) FILTER (WHERE m.joined_at IS NOT NULL) AS people
        FROM ledger.groups g JOIN ledger.group_members m ON m.group_id=g.id JOIN ledger.people p ON p.id=m.person_id
        GROUP BY g.id ORDER BY g.name,g.id""").fetchall()


def group(db, name):
    """One group by its name, or by its number where two groups share a name."""
    rows = [g for g in groups(db) if name.strip().lower() in (g['name'].lower(), str(g['id']))]
    if len(rows) > 1:
        raise Problem('More than one group has that name. Use the number instead: ' + ', '.join(f"{g['id']} ({', '.join(g['people'] or ())})" for g in rows))
    return rows[0] if rows else None


def make_group(db, name, members, ref=None):
    name = name.strip()
    if not 1 <= len(name) <= 60:
        raise Problem('A group name has 1 to 60 letters.')
    with db.transaction():
        made = db.execute('INSERT INTO ledger.groups(name,ref) VALUES (%s,%s) RETURNING id', (name, ref)).fetchone()['id']
        for person_id in members:
            put_in(db, made, person_id)
        return made


def put_in(db, group_id, person_id):
    with db.transaction():
        db.execute("""INSERT INTO ledger.group_members(group_id,person_id,joined_at) VALUES (%s,%s,now())
            ON CONFLICT (group_id,person_id) DO UPDATE SET joined_at=coalesce(group_members.joined_at,now())""", (group_id, person_id))
        record(db, person_id, 'setup', 'group_joined', group_id)


def take_out(db, group_id, person_id):
    with db.transaction():
        copied = db.execute('SELECT ledger.take_out(%s,%s) AS n', (group_id, person_id)).fetchone()['n']
        if copied is None:
            raise Problem('They are not in that group.')
        record(db, person_id, 'setup', 'group_left', group_id, categories_kept=copied)
        return copied


def rename_group(db, group_id, name):
    if not 1 <= len(name.strip()) <= 60:
        raise Problem('A group name has 1 to 60 letters.')
    with db.transaction():
        db.execute('UPDATE ledger.groups SET name=%s WHERE id=%s', (name.strip(), group_id))
        record(db, None, 'setup', 'group_renamed', group_id, name=name.strip())
