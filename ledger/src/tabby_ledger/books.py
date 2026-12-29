"""Writing entries. Amounts are whole paise; money leaving an account is negative."""
import re

from psycopg.types.json import Jsonb

from . import reading
from .database import record

TO_SORT, IN_TO_SORT, MOVES, BETWEEN, INVESTED = 'To sort', 'Money in, to sort', 'Moves to match', 'Between people', 'Investments'


class Refused(ValueError):
    """Safe to show to the person."""


def category(db, name):
    """One of the app's own categories. People may have their own of the same name."""
    return db.execute('SELECT id,name,kind,to_sort FROM ledger.categories WHERE name=%s AND person_id IS NULL AND group_id IS NULL', (name,)).fetchone()


def investments(db, person_id):
    """Where money goes that was put into funds or shares: the person's own category for it, or the app's."""
    return db.execute("""SELECT id,name,kind,to_sort FROM ledger.categories WHERE kind='move' AND lower(name)=lower(%s) AND (person_id=%s OR person_id IS NULL AND group_id IS NULL
        OR group_id IN (SELECT group_id FROM ledger.group_members WHERE person_id=%s AND joined_at IS NOT NULL)) ORDER BY person_id IS NULL,group_id IS NULL LIMIT 1""",
                      (INVESTED, person_id, person_id)).fetchone()


def sorted_lines(db, entry_id):
    """The lines that say what a payment was for. The part of a split payment that others owe is a line too, and is left out here,
    unless it is all there is."""
    rows = db.execute("""SELECT p.id,p.paise,c.id AS category_id,c.name,c.kind,c.to_sort,c.name=%s AND c.person_id IS NULL AND c.group_id IS NULL AS between
        FROM ledger.postings p JOIN ledger.categories c ON c.id=p.category_id WHERE p.entry_id=%s ORDER BY 7,p.id""", (BETWEEN, entry_id)).fetchall()
    return [r for r in rows if not r['between']] or rows


def loans(db, person_id):
    """The person's category for loans, if the names leave no doubt which one it is."""
    rows = db.execute(r"""SELECT id,name,kind,to_sort FROM ledger.categories WHERE kind='spending' AND name ~* '\m(loans?|emis?)\M'
        AND (person_id=%s OR group_id IN (SELECT group_id FROM ledger.group_members WHERE person_id=%s AND joined_at IS NOT NULL)) LIMIT 2""",
                      (person_id, person_id)).fetchall()
    return rows[0] if len(rows) == 1 else None


def find_account(db, person_id, bank, product, last4):
    if last4:
        row = db.execute("""SELECT account_id FROM ledger.account_numbers
            WHERE person_id=%s AND bank=%s AND product=%s AND last4=%s""", (person_id, bank, product, last4)).fetchone()
        return (row['account_id'], None) if row else (None, None)
    kind = {'account': 'bank', 'card': 'card', 'loan': 'loan'}[product]
    rows = db.execute('SELECT id FROM ledger.accounts WHERE person_id=%s AND bank=%s AND kind=%s AND NOT closed',
                      (person_id, bank, kind)).fetchall()
    return (rows[0]['id'], f'account: the only open {bank} one') if len(rows) == 1 else (None, None)


def account_from_email(db, person_id, bank, product, last4):
    """Adds the account a bank alert names. None if the person deleted it before, or the number is not four digits."""
    if not re.fullmatch('[0-9]{4}', last4 or '') or db.execute(
            'SELECT 1 FROM ledger.deleted_numbers WHERE person_id=%s AND bank=%s AND product=%s AND last4=%s',
            (person_id, bank, product, last4)).fetchone():
        return None
    for name in (f'{bank} {product} {last4}', f'{bank} {product} {last4}, from email'):
        row = db.execute("""INSERT INTO ledger.accounts(person_id,name,bank,kind,added_by) VALUES (%s,%s,%s,%s,'email')
            ON CONFLICT (person_id,name) DO NOTHING RETURNING id""", (person_id, name, bank, 'bank' if product == 'account' else product)).fetchone()
        if row:
            db.execute('INSERT INTO ledger.account_numbers(person_id,account_id,bank,product,last4) VALUES (%s,%s,%s,%s,%s)',
                       (person_id, row['id'], bank, product, last4))
            record(db, person_id, 'rules', 'account_added', row['id'], name=name)
            return row['id']
    return None


def find_payee(db, person_id, text):
    keys = reading.payee_keys(text)
    for key in keys:
        row = db.execute("""SELECT p.id,p.name,p.category_id FROM ledger.payee_keys k JOIN ledger.payees p ON p.id=k.payee_id
            WHERE k.person_id=%s AND k.key=%s""", (person_id, key)).fetchone()
        if row:
            return row
    # Banks cut long names short, so one name may be the start of the other.
    name = next((key for key in keys if key.startswith('name:')), '')
    if len(name) >= 13:
        rows = db.execute("""SELECT DISTINCT p.id,p.name,p.category_id FROM ledger.payee_keys k JOIN ledger.payees p ON p.id=k.payee_id
            WHERE k.person_id=%s AND length(k.key)>=13 AND (starts_with(k.key,%s) OR starts_with(%s,k.key)) LIMIT 2""",
                          (person_id, name, name)).fetchall()
        if len(rows) == 1:
            return rows[0]
    return None


def other_side(db, person_id, kind, direction, payee):
    """The category that balances the account line."""
    if kind in ('card_payment', 'cash'):
        return category(db, MOVES)
    if kind == 'loan_payment' and direction == 'credit':
        return category(db, MOVES)
    known = db.execute('SELECT id,name,kind,to_sort FROM ledger.categories WHERE id=%s',
                       (payee['category_id'],)).fetchone() if payee and payee['category_id'] else None
    if kind == 'loan_payment':
        return known or loans(db, person_id) or category(db, TO_SORT)
    if direction == 'credit' and kind != 'refund':
        # Money from a shop may be a refund, but only a person can say so. A person or own account is certain.
        return known if known and known['kind'] in ('income', 'move') else category(db, IN_TO_SORT)
    return known if known and known['kind'] != 'income' else category(db, TO_SORT)


def same_event(db, account_id, event, email_id):
    """An entry this email repeats. Equal amounts alone never join two payments, and neither does a number that comes back:
    a loan or fund that is paid every month has the same one each time."""
    amount = event['minor'] if event['direction'] == 'credit' else -event['minor']
    rows = db.execute("""SELECT DISTINCT v.entry_id FROM ledger.evidence v JOIN ledger.entries e ON e.id=v.entry_id
        WHERE v.account_id=%s AND v.currency=%s AND v.minor=%s AND v.email_id<>%s AND e.state<>'removed' AND abs(e.happened_on-%s::date)<=3
        AND ((v.reference IS NOT NULL AND v.reference=%s) OR (v.happened_at IS NOT NULL AND v.happened_at=%s
             AND (v.reference IS NULL OR %s::text IS NULL)))""",
                      (account_id, event['currency'], amount, email_id, event['day'], event['reference'], event['moment'],
                       event['reference'])).fetchall()
    return rows[0]['entry_id'] if len(rows) == 1 else None


def on_statement(db, account_id, event):
    """A payment that a statement added before its email was read. The nearest day wins, and two different references are two payments."""
    amount, number = event['minor'] if event['direction'] == 'credit' else -event['minor'], (event['reference'] or '').lstrip('0') or None
    row = event['currency'] == 'INR' and db.execute("""SELECT e.id FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id
        WHERE e.source='statement' AND e.state<>'removed' AND p.account_id=%(a)s AND p.paise=%(p)s AND abs(e.happened_on-%(d)s::date)<=3
        AND NOT EXISTS (SELECT 1 FROM ledger.evidence v WHERE v.entry_id=e.id)
        AND (%(r)s::text IS NULL OR e.reference IS NULL OR ltrim(e.reference,'0')=%(r)s OR NOT (%(r)s ~ '^[0-9]{11,12}$' AND ltrim(e.reference,'0') ~ '^[0-9]{11,12}$'))
        ORDER BY ltrim(e.reference,'0') IS NOT DISTINCT FROM %(r)s DESC,abs(e.happened_on-%(d)s::date),abs(extract(epoch FROM e.happened_at-%(m)s::timestamptz)) NULLS LAST,e.id LIMIT 1""",
                      dict(a=account_id, p=amount, d=event['day'], r=number, m=event['moment'])).fetchone()
    return row['id'] if row else None


def write(db, person_id, event, account_id, *, source, actor, payee=None, balance=None, note=''):
    """One entry with its lines. Returns its id."""
    payee = payee or find_payee(db, person_id, event['payee'])
    amount = event['minor'] if event['direction'] == 'credit' else -event['minor']
    foreign = event['currency'] != 'INR'
    entry = db.execute("""INSERT INTO ledger.entries(person_id,happened_on,happened_at,kind,payee_id,payee_text,reference,note,
        foreign_minor,foreign_currency,foreign_account_id,source) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                       (person_id, event['day'], event['moment'], event['kind'], payee['id'] if payee else None,
                        reading.payee_name(event['payee']), event['reference'], note,
                        event['minor'] if foreign else None, event['currency'] if foreign else None,
                        account_id if foreign else None, source)).fetchone()['id']
    balance = balance or other_side(db, person_id, event['kind'], event['direction'], payee)
    if not foreign:
        db.execute("""INSERT INTO ledger.postings(entry_id,person_id,account_id,category_id,paise)
            VALUES (%s,%s,%s,NULL,%s),(%s,%s,NULL,%s,%s)""",
                   (entry, person_id, account_id, amount, entry, person_id, balance['id'], -amount))
    record(db, person_id, actor, 'entry_added', entry, source=source, paise=None if foreign else amount,
           category=None if foreign else balance['name'])
    return entry


def add_evidence(db, person_id, entry_id, email_id, account_id, event, rule, inferred=()):
    amount = event['minor'] if event['direction'] == 'credit' else -event['minor']
    db.execute("""INSERT INTO ledger.evidence(person_id,entry_id,email_id,rule,facts,account_id,minor,currency,reference,happened_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
               (person_id, entry_id, email_id, rule, Jsonb(dict(payee=event['payee'], day=str(event['day']), bank=event['bank'],
                                                               last4=event['last4'], inferred=list(inferred))),
                account_id, amount, event['currency'], event['reference'], event['moment']))


def change(db, person_id, actor, entry_id, *, payee=None, category_id=None, note=None, remember=False):
    """Edits by a person. The amount, day and account come from the bank and cannot be edited here."""
    entry = db.execute('SELECT * FROM ledger.entries WHERE id=%s FOR UPDATE', (entry_id,)).fetchone()
    if not entry:
        raise Refused('That entry is not in your ledger.')
    if entry['state'] in ('closed', 'removed'):
        raise Refused('This entry is closed. Add a correction instead.' if entry['state'] == 'closed' else 'This entry was removed.')
    before = sorted_lines(db, entry_id)
    changes = {}
    if payee is not None:
        name = re.sub(r'\s+', ' ', payee).strip()
        if not 1 <= len(name) <= 120:
            raise Refused('A name needs 1 to 120 characters.')
        row = db.execute("""INSERT INTO ledger.payees(person_id,name) VALUES (%s,%s)
            ON CONFLICT (person_id,name) DO UPDATE SET name=excluded.name RETURNING id,name""", (person_id, name)).fetchone()
        if row['id'] != entry['payee_id']:
            db.execute('UPDATE ledger.entries SET payee_id=%s,updated_at=now() WHERE id=%s', (row['id'], entry_id))
            changes['payee'] = name
            entry['payee_id'] = row['id']
    if category_id is not None:
        chosen = db.execute('SELECT id,name,kind,to_sort FROM ledger.categories WHERE id=%s', (category_id,)).fetchone()
        if not chosen:
            raise Refused('That category does not exist.')
        if len(before) > 1:
            raise Refused('This payment is split between categories.')
        if before and before[0]['category_id'] != chosen['id']:
            if db.execute('SELECT 1 FROM ledger.splits WHERE entry_id=%s', (entry_id,)).fetchone():
                if before[0]['between']:
                    raise Refused('You paid this only for others, so it is not in your spending. Change the split first.')
                if chosen['kind'] != 'spending':
                    raise Refused('A split payment needs a spending category. Take the split off first.')
            old = db.execute('DELETE FROM ledger.postings WHERE id=%s RETURNING paise', (before[0]['id'],)).fetchone()
            db.execute('INSERT INTO ledger.postings(entry_id,person_id,category_id,paise) VALUES (%s,%s,%s,%s)',
                       (entry_id, person_id, chosen['id'], old['paise']))
            db.execute('UPDATE ledger.entries SET updated_at=now() WHERE id=%s', (entry_id,))
            changes['category'] = [before[0]['name'], chosen['name']]
    if note is not None and note.strip() != entry['note']:
        if len(note) > 2000:
            raise Refused('A note can have up to 2,000 characters.')
        db.execute('UPDATE ledger.entries SET note=%s,updated_at=now() WHERE id=%s', (note.strip(), entry_id))
        changes['note'] = [entry['note'], note.strip()]
    if remember and entry['payee_id']:
        # A statement may have given the name that the alert hid.
        keys = reading.payee_keys(entry['payee_text']) + [k for row in db.execute("SELECT facts->>'payee' AS payee FROM ledger.evidence WHERE entry_id=%s",
                                        (entry_id,)).fetchall() for k in reading.payee_keys(row['payee'])]
        for key in dict.fromkeys(keys):
            db.execute("""INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s)
                ON CONFLICT (person_id,key) DO UPDATE SET payee_id=excluded.payee_id""", (person_id, key, entry['payee_id']))
        # The same address as the card alerts write it. Weaker than what the person said themself, so it replaces nothing.
        for key in {m for k in keys if k.startswith('upi:') for m in reading.masks(k[4:])}:
            db.execute('INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (person_id, key, entry['payee_id']))
        # "To sort" is not a choice, and would hide what a note or a shop's name says.
        if category_id is not None and not chosen['to_sort']:
            db.execute('UPDATE ledger.payees SET category_id=%s WHERE id=%s', (category_id, entry['payee_id']))
        changes['remembered'] = True
    if changes:
        record(db, person_id, actor, 'entry_changed', entry_id, **changes)
    return changes


def remove(db, person_id, actor, entry_id, reason):
    reason = reason.strip()
    if not 1 <= len(reason) <= 300:
        raise Refused('Say in a few words why this is not a payment.')
    row = db.execute("""UPDATE ledger.entries SET state='removed',removed_reason=%s,updated_at=now()
        WHERE id=%s AND state='seen' RETURNING id""", (reason, entry_id)).fetchone()
    if not row:
        raise Refused('Only an entry that no statement has confirmed can be removed.')
    record(db, person_id, actor, 'entry_removed', entry_id, reason=reason)


def put_back(db, person_id, actor, entry_id):
    if not db.execute("""UPDATE ledger.entries SET state='seen',removed_reason=NULL,updated_at=now()
            WHERE id=%s AND state='removed' RETURNING id""", (entry_id,)).fetchone():
        raise Refused('That entry was not removed.')
    record(db, person_id, actor, 'entry_put_back', entry_id)
