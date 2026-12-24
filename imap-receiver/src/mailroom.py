"""Per-person mailbox rules: sealed logins, start dates and the sender list.

The `mailroom` tables belong to the ledger application and are optional. Without them the
receiver behaves as before. With them, a mailbox that has no rules is refused, never read
in full.
"""

from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from .capture import capture_uids
from .database import connect

PREFIX = 'mailroom:'
LOCAL = ZoneInfo('Asia/Kolkata')
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
# Enough to notice a bank that is missing from the list, and nothing about personal mail.
MONEY = re.compile(r'bank|card|alert|pay|upi|loan|emi\b|wallet|insur|statement|txn|transact|credit|debit|nach', re.I)
PERSONAL = {'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'yahoo.com', 'yahoo.co.in',
            'icloud.com', 'me.com', 'proton.me', 'protonmail.com', 'rediffmail.com'}


def installed(db):
    return db.execute("SELECT to_regclass('mailroom.mailboxes') IS NOT NULL AS present").fetchone()['present']


def open_login(sealed, key_file):
    from nacl.public import PrivateKey, SealedBox
    key = PrivateKey(bytes.fromhex(Path(key_file).read_text().strip()))
    return SealedBox(key).decrypt(bytes(sealed)).decode('utf-8')


def password(reference):
    with connect() as db:
        row = db.execute('SELECT sealed FROM mailroom.logins WHERE account_id=%s',
                         (reference.removeprefix(PREFIX),)).fetchone()
    if not row:
        return None
    return open_login(row['sealed'], os.environ['MAILROOM_KEY_FILE'])


def matches(pattern, address):
    """A pattern with @ is one address. Without it, a domain and everything under it."""
    address, pattern = address.lower(), pattern.lower()
    if '@' in pattern:
        return address == pattern
    domain = address.rpartition('@')[2]
    return domain == pattern or domain.endswith('.' + pattern)


def sender_of(header):
    message = BytesHeaderParser(policy=policy.default).parsebytes(header)
    values = message.get_all('From', [])
    # Two From headers, or two addresses in one, is a known way to disguise a sender.
    addresses = getaddresses([str(value) for value in values])
    if len(values) != 1 or len(addresses) != 1 or '@' not in addresses[0][1]:
        return None, None
    return addresses[0][1].strip().lower(), addresses[0][0].strip()[:120]


class Rules:
    def __init__(self, db, mailbox_id):
        self.db = db
        row = db.execute('SELECT person_id,start_date FROM mailroom.mailboxes WHERE mailbox_id=%s',
                         (mailbox_id,)).fetchone()
        self.known = row is not None
        self.mailbox_id = mailbox_id
        self.person_id = row['person_id'] if row else None
        self.start_date = row['start_date'] if row else None
        self.senders = db.execute('SELECT id,pattern,allowed FROM mailroom.senders WHERE person_id=%s',
                                  (self.person_id,)).fetchall() if row else []

    def allowed(self, address):
        found = [s for s in self.senders if matches(s['pattern'], address)]
        # The most specific rule wins, so one address can be refused inside an allowed domain.
        found.sort(key=lambda s: ('@' in s['pattern'], len(s['pattern'])))
        return found[-1]['allowed'] if found else None

    def wanted(self, header, internal_date):
        if internal_date.astimezone(LOCAL).date() < self.start_date:
            return False
        address, name = sender_of(header)
        if not address:
            return False
        verdict = self.allowed(address)
        if verdict is None:
            self.notice(address, name)
        return verdict is True

    def progress(self, checked, waiting):
        """What the person sees while a mailbox is read: how many emails were looked at, and how many are left."""
        self.db.execute('UPDATE mailroom.mailboxes SET checked=coalesce(checked,0)+%s,waiting=%s WHERE mailbox_id=%s',
                        (checked, waiting, self.mailbox_id))

    def notice(self, address, name):
        domain = address.rpartition('@')[2]
        if domain in PERSONAL or not (MONEY.search(address) or MONEY.search(name)):
            return
        self.db.execute("""INSERT INTO mailroom.unlisted_senders(person_id,address,display_name)
            VALUES (%s,%s,%s) ON CONFLICT (person_id,address) DO UPDATE
            SET messages=mailroom.unlisted_senders.messages+1,last_seen=now()""",
                        (self.person_id, address[:320], name.replace('\x00', '')))


def rules_for(db, target, error):
    """The mailbox's rules, or None when this database has no mailroom at all."""
    if not installed(db):
        return None
    rules = Rules(db, target['id'])
    if not rules.known:
        raise error('Mailbox has no owner or sender list.')
    return rules


def search(client, error, *criteria):
    status, data = client.uid('SEARCH', None, *criteria)
    if status != 'OK':
        raise error('UID search failed.')
    return sorted({int(value) for value in (data[0] or b'').split()})


def imap_date(day):
    # strftime('%b') follows the locale; IMAP wants English month names.
    return f'{day.day}-{MONTHS[day.month - 1]}-{day.year}'


def prepare(db, client, target, rules, response_number, error):
    """Start, or restart after the server renumbers, from the person's own start date.

    Returns what was done, or None when the saved position is still good."""
    row = db.execute("""SELECT b.uid_validity,b.last_uid,b.initialized_at,r.checked FROM imap_receiver.mailboxes b
        JOIN mailroom.mailboxes r ON r.mailbox_id=b.id WHERE b.id=%s""", (target['id'],)).fetchone()
    if not row:
        raise error('Mailbox no longer exists.')
    validity, end = response_number(client, 'UIDVALIDITY'), response_number(client, 'UIDNEXT') - 1
    if row['initialized_at'] is not None and row['uid_validity'] == validity:
        if row['checked'] is None:
            # Read before the app kept count.
            uids = search(client, error, 'SINCE', imap_date(rules.start_date))
            done = sum(uid <= row['last_uid'] for uid in uids)
            rules.progress(done, len(uids) - done)
        return None
    uids = search(client, error, 'SINCE', imap_date(rules.start_date))
    last = min(uids) - 1 if uids else end
    with db.transaction():
        db.execute("""UPDATE imap_receiver.mailboxes SET uid_validity=%s,last_uid=%s,
            initialized_at=coalesce(initialized_at,now()),last_error_code=NULL WHERE id=%s""",
                   (validity, last, target['id']))
        db.execute('UPDATE mailroom.mailboxes SET checked=0,waiting=%s WHERE mailbox_id=%s', (len(uids), target['id']))
        # Everything since the start date is about to be read with today's list, which covers older requests.
        db.execute('UPDATE mailroom.look_backs SET done_at=now() WHERE mailbox_id=%s AND done_at IS NULL', (target['id'],))
    # After renumbering, mail already held is recognised by its fingerprint, so reading it twice is harmless.
    return dict(event='mailbox_started' if row['initialized_at'] is None else 'mailbox_renumbered', waiting=len(uids))


def look_back(db, client, target, rules, response_number, error, limit=50):
    """Fetch earlier mail from senders that were allowed after it had been passed over."""
    with db.transaction():
        row = db.execute("""SELECT b.id,b.after_uid,s.pattern FROM mailroom.look_backs b
            JOIN mailroom.senders s ON s.id=b.sender_id
            WHERE b.mailbox_id=%s AND b.done_at IS NULL AND s.allowed ORDER BY b.id LIMIT 1""",
                         (target['id'],)).fetchone()
        if not row:
            return None
        position = db.execute('SELECT uid_validity,last_uid FROM imap_receiver.mailboxes WHERE id=%s',
                              (target['id'],)).fetchone()
        validity = response_number(client, 'UIDVALIDITY')
        if validity != position['uid_validity']:
            raise error('UIDVALIDITY changed; reconnecting.')
        pattern = row['pattern'].replace('\\', '').replace('"', '')
        # The server matches this text anywhere in the header; the rules then check the address.
        uids = [uid for uid in search(client, error, 'SINCE', imap_date(rules.start_date), 'FROM', f'"{pattern}"')
                if row['after_uid'] < uid <= position['last_uid']]
        batch = uids[:limit]
        result = capture_uids(db, client, target['id'], validity, batch, error=error, rules=rules)
        db.execute('UPDATE mailroom.look_backs SET after_uid=%s,done_at=CASE WHEN %s THEN now() END WHERE id=%s',
                   (batch[-1] if batch else row['after_uid'], len(uids) <= limit, row['id']))
        return result
