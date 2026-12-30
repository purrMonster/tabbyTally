"""Explains payments by amount and time: with a shop's email, or as a move between a person's own accounts.
What is left is sorted by its name, if the person has chosen a category for it or the bank names a well-known shop.

A wrong match is worse than a missing one, so both sides must fit each other and nothing else."""
from datetime import timedelta
import re
import time
from uuid import UUID

from tabby_processing import normalize

from . import books, reading, senders, shops
from .database import record
from .words import PLACES, noted

# The bank names the shop: the email may come somewhat before, or days after when it is about a delivery.
NAMED = timedelta(hours=-3), timedelta(days=3)
# The bank names somebody else, such as a driver: only an email at the same moment counts, and only once
# there has been time for every bank alert to arrive.
UNNAMED = timedelta(minutes=-20), timedelta(minutes=60)
# A bill comes before its payment. Shorter than a month, so that the next payment of a monthly bill does not fit too.
BILL = timedelta(days=25)
SETTLED = timedelta(hours=3)
MOVE = timedelta(minutes=10)
GREETING = re.compile(r'\bDear[ \t]+(?:M(?:r|s|rs)\.?[ \t]*/[ \t]*M(?:r|s|rs)\.?[ \t]+)?([^\W\d_][^\n,!:\d]{4,60}?)[ \t]*(?:[,!:\n]|Greetings|$)', re.I)
PAYS_CARD = re.compile(r'\bcred\b|dreamplug|credit ?card|\bcc\b|card ?(?:bill|payment)|\b(?:axis|icici|hdfc|sbi|yes|indusind|federal) ?(?:bank|cards?)\b', re.I)

# The time of a payment is the bank's own, or that of the first alert when it came the same day.
PAYMENTS = """SELECT e.id,e.kind,e.note,e.happened_on,e.payee_id,e.payee_text,e.reference,p.name AS payee,a.id AS account_id,a.kind AS account_kind,l.paise,
  c.id AS category_id,c.name AS category,c.kind AS category_kind,c.to_sort,coalesce(e.happened_at,(SELECT min(coalesce(m.message_date,m.internal_date))
   FROM ledger.evidence v JOIN imap_receiver.emails m ON m.id=v.email_id WHERE v.entry_id=e.id
   AND (coalesce(m.message_date,m.internal_date) AT TIME ZONE 'Asia/Kolkata')::date=e.happened_on)) AS at,
  (SELECT min(r.shop) FROM ledger.receipts r WHERE r.entry_id=e.id) AS explained,
  EXISTS (SELECT 1 FROM ledger.own_moves o WHERE NOT o.refused AND e.id IN (o.out_id,o.in_id)) AS paired,n.lines>2 AS shared
 FROM ledger.entries e JOIN ledger.postings l ON l.entry_id=e.id AND l.account_id IS NOT NULL JOIN ledger.accounts a ON a.id=l.account_id
 JOIN ledger.postings o ON o.entry_id=e.id AND o.category_id IS NOT NULL JOIN ledger.categories c ON c.id=o.category_id
 LEFT JOIN ledger.payees p ON p.id=e.payee_id
 CROSS JOIN LATERAL (SELECT count(*) AS lines,count(*) FILTER (WHERE k.name='Between people' AND k.person_id IS NULL AND k.group_id IS NULL) AS others
  FROM ledger.postings n LEFT JOIN ledger.categories k ON k.id=n.category_id WHERE n.entry_id=e.id) n
 WHERE e.person_id=%s AND e.state IN ('seen','confirmed') AND e.happened_on>=%s
 -- A split payment has one line more, for the part that others owe.
 AND (n.lines=2 OR n.lines=3 AND n.others=1 AND NOT (c.name='Between people' AND c.person_id IS NULL AND c.group_id IS NULL))"""


def fitting_category(db, person_id, payee, kind):
    """What the person chose for this shop before, or their only category that fits the kind of shop."""
    if payee and payee['category_id'] and (chosen := db.execute('SELECT id,name,kind FROM ledger.categories WHERE id=%s AND NOT to_sort', (payee['category_id'],)).fetchone()):
        return chosen
    if kind not in shops.KINDS:
        return None
    rows = db.execute("""SELECT id,name,kind FROM ledger.categories WHERE kind='spending' AND NOT to_sort AND name ~* %s
        AND (person_id=%s OR group_id IN (SELECT group_id FROM ledger.group_members WHERE person_id=%s AND joined_at IS NOT NULL)) LIMIT 2""",
                      (shops.KINDS[kind], person_id, person_id)).fetchall()
    return rows[0] if len(rows) == 1 else None


def move_to(db, person_id, entry_id, category_id):
    old = db.execute('DELETE FROM ledger.postings WHERE id=%s RETURNING paise', (books.sorted_lines(db, entry_id)[0]['id'],)).fetchone()
    db.execute('INSERT INTO ledger.postings(entry_id,person_id,category_id,paise) VALUES (%s,%s,%s,%s)', (entry_id, person_id, category_id, old['paise']))
    db.execute('UPDATE ledger.entries SET updated_at=now() WHERE id=%s', (entry_id,))


def candidates(receipt, payments, now):
    """The payments this email could be about."""
    named, unnamed = [], []
    for p in payments:
        if p['paise'] >= 0 or -p['paise'] not in receipt['amounts'] or p['kind'] not in ('purchase', 'transfer') or p['paired']:
            continue
        said = f"{p['payee_text']} {p['payee'] or ''}"
        after = receipt['arrived'] - p['at'] if p['at'] else None
        if shops.names(receipt['shop'], said):
            days = (reading.local(receipt['arrived']).date() - p['happened_on']).days
            early = -BILL if receipt['due'] else NAMED[0]
            if early <= after <= NAMED[1] if after is not None else early.days < days <= 3:
                named.append(p)
        elif after is not None and UNNAMED[0] <= after <= UNNAMED[1] and not shops.other_shop(receipt['shop'], said):
            unnamed.append(p)
    return named or (unnamed if now - receipt['arrived'] >= SETTLED else [])


def explain(db, person_id, receipt, payment):
    """Links the email, and names and sorts the payment if nobody has done so."""
    category = None
    payee_id = payment['payee_id']
    payee = db.execute('SELECT id,category_id FROM ledger.payees WHERE person_id=%s AND name=%s', (person_id, receipt['shop'])).fetchone()
    if payment['to_sort']:
        category = fitting_category(db, person_id, payee, receipt['kind'])
        if not payee_id:
            payee_id = payee['id'] if payee else db.execute('INSERT INTO ledger.payees(person_id,name) VALUES (%s,%s) RETURNING id',
                                                            (person_id, receipt['shop'])).fetchone()['id']
            db.execute('UPDATE ledger.entries SET payee_id=%s,updated_at=now() WHERE id=%s', (payee_id, payment['id']))
        if category:
            move_to(db, person_id, payment['id'], category['id'])
    done = bool(category) or not payment['to_sort']
    db.execute('UPDATE ledger.receipts SET entry_id=%s,category_id=%s,sorted=%s WHERE email_id=%s',
               (payment['id'], category['id'] if category else None, done, receipt['email_id']))
    if not receipt['entry_id'] or category:
        record(db, person_id, 'rules', 'entry_matched', payment['id'], shop=receipt['shop'], email=str(receipt['email_id']),
               **(dict(category=[payment['category'], category['name']]) if category else {}))


def match_receipts(db, person_id, payments, now):
    open_ones = db.execute('SELECT * FROM ledger.receipts WHERE person_id=%s AND entry_id IS NULL AND NOT refused AND NOT hidden', (person_id,)).fetchall()
    fits, by_payment = {}, {}
    for r in open_ones:
        found = candidates(r, payments, now)
        if len(found) == 1:
            fits[r['email_id']] = found[0]
        for p in found:
            by_payment.setdefault(p['id'], []).append(r)
    count = 0
    for payment_id, rows in by_payment.items():
        # A payment service writes about the same order as the shop itself. The shop knows better.
        rows = [r for r in rows if r['kind'] != 'carrier'] or rows
        if len({r['shop'] for r in rows}) != 1:
            continue
        mine = [r for r in rows if r['email_id'] in fits]
        payment = fits[mine[0]['email_id']] if mine else None
        # An invoice often follows its order by a day or two. It joins the payment that the order explained.
        if not payment or payment['explained'] not in (None, mine[0]['shop']):
            continue
        # An order and its delivery are two emails about one payment. The first one sorts it.
        for i, r in enumerate(sorted(mine, key=lambda r: r['arrived'])):
            explain(db, person_id, r, payment if i == 0 and not payment['explained'] else payment | {'to_sort': False})
        count += 1
    return count


def sort_later(db, person_id, payments):
    """A payment whose shop was known but not its category, after the person has chosen one for that shop."""
    waiting = {p['id']: p for p in payments if p['to_sort'] and p['explained']}
    count = 0
    for r in db.execute('SELECT * FROM ledger.receipts WHERE person_id=%s AND entry_id=ANY(%s) AND NOT sorted ORDER BY arrived',
                        (person_id, list(waiting))).fetchall():
        payee = db.execute('SELECT id,category_id FROM ledger.payees WHERE person_id=%s AND name=%s', (person_id, r['shop'])).fetchone()
        if r['entry_id'] in waiting and fitting_category(db, person_id, payee, r['kind']):
            explain(db, person_id, r, waiting.pop(r['entry_id']))
            count += 1
    return count


def put_back(db, person_id, entry_ids):
    """Those a person put back in To sort. They stay there."""
    # Not if the app corrected its own mistake later, because then the choice was about the wrong name.
    return {UUID(r['target']) for r in db.execute("""SELECT target FROM ledger.audit WHERE person_id=%s AND target=ANY(%s)
        AND (action IN ('match_refused','entry_corrected') OR action='entry_changed' AND jsonb_exists(detail,'category'))
        GROUP BY target HAVING max(id) FILTER (WHERE action<>'entry_corrected')>coalesce(max(id) FILTER (WHERE action='entry_corrected'),0)""",
                                                 (person_id, [str(i) for i in entry_ids])).fetchall()}


def by_note(db, person_id, note):
    """The person's own category that a note names, or the only one that fits what it says."""
    mine = db.execute("""SELECT id,name,kind,name ~* %s AS fits FROM ledger.categories WHERE kind='spending' AND NOT to_sort
        AND (person_id=%s OR group_id IN (SELECT group_id FROM ledger.group_members WHERE person_id=%s AND joined_at IS NOT NULL))""",
                      (PLACES[place][1] if (place := noted(note)) else '$^x', person_id, person_id)).fetchall()
    named = [c for c in mine if re.search(rf"(?<!\w){re.escape(c['name'])}(?!\w)", note, re.I)]
    found = named or [c for c in mine if c['fits']]
    return found[0] if len(found) == 1 else None


def learn(db, person_id, payment, text, category_id):
    """From a note about one payment: later payments to this payee go to the same category. A choice made before stays."""
    keys = reading.payee_keys(text)
    payee = db.execute('SELECT id,category_id FROM ledger.payees WHERE id=%s', (payment['payee_id'],)).fetchone() if payment['payee_id'] else books.find_payee(db, person_id, text)
    if not payee:
        name = reading.payee_name(text)[:120]
        if not name or not keys:
            return None
        payee = (db.execute('SELECT id,category_id FROM ledger.payees WHERE person_id=%s AND name=%s', (person_id, name)).fetchone()
                 or db.execute('INSERT INTO ledger.payees(person_id,name) VALUES (%s,%s) RETURNING id,category_id', (person_id, name)).fetchone())
    if not payee['category_id'] or db.execute('SELECT to_sort FROM ledger.categories WHERE id=%s', (payee['category_id'],)).fetchone()['to_sort']:
        db.execute('UPDATE ledger.payees SET category_id=%s WHERE id=%s', (category_id, payee['id']))
    elif payee['category_id'] != category_id:
        return None
    # Only the surest way to know the payee again: the UPI address if there is one, since two people may share a name.
    for key in keys[:1]:
        db.execute('INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (person_id, key, payee['id']))
    return payee['id']


def sort_named(db, person_id, payments, now):
    """What no email explained, but whose note or name is enough."""
    waiting = {p['id']: p for p in payments if p['to_sort']}
    for entry_id in put_back(db, person_id, list(waiting)):
        del waiting[entry_id]
    # The bank's full wording has the UPI address too, which is the surest way to know a payee again.
    said = {r['entry_id']: r['payee'] for r in db.execute("""SELECT DISTINCT ON (entry_id) entry_id,facts->>'payee' AS payee FROM ledger.evidence
        WHERE person_id=%s AND entry_id=ANY(%s) ORDER BY entry_id,facts->>'payee' DESC""", (person_id, list(waiting))).fetchall()}
    count, names = 0, None
    # Notes first, from the newest payment, so that what they teach also sorts the other payments to that payee.
    for p in sorted((p for p in waiting.values() if p['note'] and p['paise'] < 0 and p['kind'] in ('purchase', 'transfer')), key=lambda p: p['happened_on'], reverse=True):
        if category := by_note(db, person_id, p['note']):
            payee_id = learn(db, person_id, p, reading.fuller(said.get(p['id']), p['payee_text']), category['id'])
            if payee_id and payee_id != p['payee_id']:
                db.execute('UPDATE ledger.entries SET payee_id=%s WHERE id=%s', (payee_id, p['id']))
            move_to(db, person_id, p['id'], category['id'])
            record(db, person_id, 'rules', 'entry_sorted', p['id'], category=[p['category'], category['name']], by_note=True, remembered=bool(payee_id))
            del waiting[p['id']]
            count += 1
    for p in waiting.values():
        text = reading.fuller(said.get(p['id']), p['payee_text'])
        payee = db.execute('SELECT id,category_id FROM ledger.payees WHERE id=%s', (p['payee_id'],)).fetchone() if p['payee_id'] else books.find_payee(db, person_id, text)
        payee_id, shop, own = payee and payee['id'], None, None
        category = books.other_side(db, person_id, p['kind'], 'credit' if p['paise'] > 0 else 'debit', payee)
        if category['to_sort'] and not p['shared'] and not p['explained'] and p['kind'] in ('purchase', 'transfer', 'money_in'):
            if names is None:
                names = own_names(db, person_id)
            if reading.person(text) in names or DEPOSIT.match(text or ''):
                category, own = books.category(db, books.MOVES), 'account'
            elif p['paise'] < 0 and shops.invested(text) and (found := books.investments(db, person_id)):
                category, own = found, 'investment'
        if category['to_sort']:
            # Its own email knows better, such as groceries from Swiggy, so that gets its time first. Instamart sells nothing else.
            settled = now - p['at'] >= SETTLED if p['at'] else p['happened_on'] < reading.local(now).date()
            shop = shops.said_by_bank(text) if not p['explained'] and p['kind'] in ('purchase', 'transfer', 'refund') else None
            shop = shop if settled or shop and shop[0] == 'Swiggy Instamart' else None
            if not shop:
                continue
            named = db.execute('SELECT id,category_id FROM ledger.payees WHERE person_id=%s AND name=%s', (person_id, shop[0])).fetchone()
            if not (category := fitting_category(db, person_id, named, shop[1])):
                continue
            payee_id = payee_id or (named or db.execute('INSERT INTO ledger.payees(person_id,name) VALUES (%s,%s) RETURNING id', (person_id, shop[0])).fetchone())['id']
        if p['shared'] and category['kind'] != 'spending':
            continue
        if payee_id != p['payee_id']:
            db.execute('UPDATE ledger.entries SET payee_id=%s WHERE id=%s', (payee_id, p['id']))
        move_to(db, person_id, p['id'], category['id'])
        record(db, person_id, 'rules', 'entry_sorted', p['id'], category=[p['category'], category['name']], **(dict(shop=shop[0]) if shop else {}), **(dict(own=own) if own else {}))
        count += 1
    return count


NAMES = {}  # person: (when, names), so that the same letters are not opened every minute


# A deposit at the person's own bank, made or taken back. Its interest is income, and is not meant here.
DEPOSIT = re.compile(r'(?:IB )?FD (?:THROUGH\b|BOOKED\b|PREMAT PRINCIPAL)|SWEEP-? ?(?:IN|OUT)\b', re.I)


def own_names(db, person_id):
    """What the person's banks call them, from how their emails begin. In two emails at least, so that one odd letter teaches nothing."""
    when, found = NAMES.get(person_id, (None, frozenset()))
    if when is None or time.monotonic() - when > 6 * 3600:
        seen = {}
        for row in db.execute("""SELECT e.id,e.subject,e.text_body,e.html_body,e.capture_status FROM imap_receiver.emails e JOIN mailroom.mailboxes m ON m.mailbox_id=e.mailbox_id
                JOIN ledger.email_results r ON r.email_id=e.id WHERE m.person_id=%s AND r.result<>'suspicious'
                AND EXISTS (SELECT 1 FROM unnest(%s::text[]) AS bank WHERE split_part(lower(e.from_addresses->0->>'address'),'@',2)=bank
                 OR split_part(lower(e.from_addresses->0->>'address'),'@',2) LIKE '%%.'||bank)
                AND left(coalesce(e.text_body,e.html_body),200000) ~* '\\mdear\\M(?!\\s*(customer|card|sir|valued))' ORDER BY e.internal_date DESC NULLS LAST LIMIT 40""",
                               (person_id, [domain for domain, _ in senders.BANKS])).fetchall():
            if (match := GREETING.search(normalize.normalize(row).text)) and (name := reading.person(match[1])):
                seen.setdefault(name, set()).add(row['id'])
        found = frozenset(name for name, emails in seen.items() if len(emails) > 1)
        NAMES[person_id] = time.monotonic(), found
    return found


def match_bills(db, person_id, payments):
    """The payment behind a card bill. The card says when it arrived, which can be days after it left, and often through a service with another name."""
    refused = {(r['out_id'], r['in_id']) for r in db.execute('SELECT out_id,in_id FROM ledger.own_moves WHERE person_id=%s AND refused', (person_id,)).fetchall()}
    free = [p for p in payments if not p['explained'] and not p['paired'] and not p['shared']]
    pairs = [(out, into) for into in free if into['kind'] == 'card_payment' and into['paise'] > 0 for out in free
             if out['paise'] == -into['paise'] and out['account_kind'] == 'bank' and out['kind'] in ('transfer', 'purchase', 'card_payment')
             and (out['to_sort'] or out['category'] == books.MOVES) and timedelta(days=-1) <= into['happened_on'] - out['happened_on'] <= timedelta(days=4)
             # A round amount may be a coincidence, unless the bank's words speak of a card.
             and (into['paise'] % 10000 or PAYS_CARD.search(f"{out['payee_text']} {out['payee'] or ''}")) and (out['id'], into['id']) not in refused]
    moves, count = books.category(db, books.MOVES), 0
    for out, into in pairs:
        if sum(o['id'] == out['id'] or i['id'] == into['id'] for o, i in pairs) == 1:
            pair(db, person_id, out, into, moves)
            count += 1
    return count


def pair(db, person_id, out, into, moves):
    db.execute('INSERT INTO ledger.own_moves(out_id,in_id,person_id) VALUES (%s,%s,%s)', (out['id'], into['id'], person_id))
    for p, other in ((out, into), (into, out)):
        if p['to_sort']:
            move_to(db, person_id, p['id'], moves['id'])
            record(db, person_id, 'rules', 'entry_paired', p['id'], other=str(other['id']), category=[p['category'], moves['name']])


def match_moves(db, person_id, payments):
    refused = {(r['out_id'], r['in_id']) for r in db.execute('SELECT out_id,in_id FROM ledger.own_moves WHERE person_id=%s AND refused', (person_id,)).fetchall()}
    # Only what nobody has explained: unsorted, or already known as a move with its other side missing.
    free = [p for p in payments if not p['explained'] and not p['paired'] and not p['shared'] and p['account_kind'] != 'loan' and p['kind'] != 'cash'
            and (p['to_sort'] or p['category'] == books.MOVES)]
    pairs = []
    for out in (p for p in free if p['paise'] < 0):
        for into in (p for p in free if p['paise'] == -out['paise'] and p['account_id'] != out['account_id'] and p['kind'] != 'refund'):
            if (out['id'], into['id']) in refused:
                continue
            same = out['reference'] and re.sub(r'\W', '', out['reference']) == re.sub(r'\W', '', into['reference'] or '')
            if same or out['at'] and into['at'] and abs(out['at'] - into['at']) <= MOVE and not (out['reference'] and into['reference']):
                pairs.append((out, into))
    moves, count = books.category(db, books.MOVES), 0
    for out, into in pairs:
        if sum(o['id'] == out['id'] or i['id'] == into['id'] for o, i in pairs) != 1 or not (out['to_sort'] or into['to_sort']):
            continue
        pair(db, person_id, out, into, moves)
        count += 1
    return count


def run(db, now=None):
    """Matches what is waiting, for everybody whose mail has all been read."""
    counts = dict(receipts=0, moves=0, names=0)
    for person in db.execute('SELECT id FROM ledger.people').fetchall():
        with db.transaction():
            if db.execute('SELECT ledger.mail_coming(%s) AS more', (person['id'],)).fetchone()['more']:
                continue
            # One order with changes made on the pages, which take the same lock when they write to the history.
            db.execute('SELECT pg_advisory_xact_lock(734301)')
            first = db.execute("""SELECT least((SELECT min(arrived) FROM ledger.receipts WHERE person_id=%s AND (entry_id IS NULL OR NOT sorted) AND NOT refused AND NOT hidden),
                (SELECT min(e.happened_on)::timestamptz FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id JOIN ledger.categories c ON c.id=p.category_id
                 WHERE e.person_id=%s AND c.to_sort)) AS day,coalesce(%s,now()) AS now""", (person['id'], person['id'], now)).fetchone()
            if not first['day']:
                continue
            since = first['day'].date() - timedelta(days=5)
            read = lambda: db.execute(PAYMENTS, (person['id'], since)).fetchall()
            counts['moves'] += match_moves(db, person['id'], read()) + match_bills(db, person['id'], read())
            counts['receipts'] += match_receipts(db, person['id'], read(), first['now']) + sort_later(db, person['id'], read())
            counts['names'] += sort_named(db, person['id'], read(), first['now'])
    return {name: n for name, n in counts.items() if n}


def link(db, person_id, actor, email_id, entry_id):
    """The person says which payment an invoice is for."""
    payment = db.execute("""SELECT e.id,coalesce(bool_or(c.to_sort),false) AS to_sort FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id AND p.account_id IS NOT NULL AND p.paise<0
        LEFT JOIN ledger.postings o ON o.entry_id=e.id AND o.category_id IS NOT NULL LEFT JOIN ledger.categories c ON c.id=o.category_id
        WHERE e.id=%s AND e.state<>'removed' GROUP BY e.id""", (entry_id,)).fetchone()
    if not payment:
        raise books.Refused('Choose one of your payments.')
    # Left unsorted for a payment still to sort, so that the worker names and sorts it like any other match.
    row = db.execute("""UPDATE ledger.receipts SET entry_id=%s,refused=false,hidden=false,category_id=NULL,sorted=%s
        WHERE email_id=%s AND entry_id IS NULL RETURNING shop""", (entry_id, not payment['to_sort'], email_id)).fetchone()
    if not row:
        raise books.Refused('That invoice already has a payment.')
    record(db, person_id, actor, 'invoice_linked', entry_id, shop=row['shop'], email=str(email_id))


def undo_receipt(db, person_id, actor, entry_id, email_id):
    row = db.execute("""UPDATE ledger.receipts r SET refused=true,entry_id=NULL FROM ledger.receipts old WHERE old.email_id=r.email_id
        AND r.email_id=%s AND r.entry_id=%s RETURNING r.shop,r.category_id""", (email_id, entry_id)).fetchone()
    if not row:
        raise books.Refused('That email is not linked to this payment.')
    # Only what the email changed goes back. A name or category the person chose afterwards stays.
    db.execute("""UPDATE ledger.entries e SET payee_id=NULL,updated_at=now() FROM ledger.payees p WHERE e.id=%s AND p.id=e.payee_id AND p.name=%s
        AND NOT EXISTS (SELECT 1 FROM ledger.receipts r WHERE r.entry_id=e.id)""", (entry_id, row['shop']))
    back(db, person_id, entry_id, row['category_id'])
    record(db, person_id, actor, 'match_refused', entry_id, shop=row['shop'])


def undo_move(db, person_id, actor, entry_id):
    row = db.execute('UPDATE ledger.own_moves SET refused=true WHERE %s IN (out_id,in_id) AND NOT refused RETURNING out_id,in_id', (entry_id,)).fetchone()
    if not row:
        raise books.Refused('That payment is not part of a transfer.')
    for side in (row['out_id'], row['in_id']):
        # A side the bank itself called a card payment or a withdrawal was never waiting to be sorted.
        if db.execute('SELECT kind FROM ledger.entries WHERE id=%s', (side,)).fetchone()['kind'] not in ('card_payment', 'cash', 'loan_payment'):
            back(db, person_id, side, books.category(db, books.MOVES)['id'])
        record(db, person_id, actor, 'match_refused', side)


def back(db, person_id, entry_id, category_id):
    now = books.sorted_lines(db, entry_id)
    if category_id and len(now) == 1 and now[0]['category_id'] == category_id:
        move_to(db, person_id, entry_id, books.category(db, books.TO_SORT if now[0]['paise'] > 0 else books.IN_TO_SORT)['id'])
