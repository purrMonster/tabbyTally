"""Holds a statement against the ledger, shows what it would change, and changes it when the person says so.

The statement is the bank's own record, so it confirms payments, adds the ones no email told of, and names the ones whose alert hid the name.
It never takes a payment away, and one line and one payment are only ever used once."""
import base64
import binascii
from datetime import timedelta
import hashlib
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import books, invoices, reading, senders, statements
from .access import as_person, database, signed_in
from .compare import DAYS, plain
from .database import record

routes = APIRouter(prefix='/api/statements')
BANKS = [domain for domain, _ in senders.BANKS]
BIGGEST = 10 << 20


class File(BaseModel):
    """Either an email that is here already, or a file. The password is used once and not kept."""
    email_id: UUID | None = None
    name: str = Field(default='', max_length=200)
    data: str = Field(default='', max_length=BIGGEST * 4 // 3 + 4)
    password: str = Field(default='', max_length=128)


class Use(File):
    account_id: UUID | None = None


class Skip(BaseModel):
    email_id: UUID


def opened(db, me, body):
    """(name, fingerprint, text), or None if it is locked and the password does not fit."""
    if body.email_id:
        with as_person(db, me):
            raw = db.execute('SELECT ledger.statement_source(%s,%s) AS raw', (body.email_id, BANKS)).fetchone()['raw']
        files = list(invoices.pdfs(raw).values()) if raw else []
        if not files:
            raise HTTPException(404, 'That statement is not in your mailboxes.')
        name, data = files[0]
    else:
        try:
            name, data = re.sub(r'[\x00-\x1f\x7f/\\]', '_', body.name).strip() or 'Statement', base64.b64decode(body.data, validate=True)
        except (binascii.Error, ValueError):
            raise books.Refused('That file did not arrive whole. Try again.') from None
    if len(data) > BIGGEST:
        raise HTTPException(413, 'That file is over 10 MB.')
    if data[:4] in (b'\xd0\xcf\x11\xe0', b'PK\x03\x04'):
        raise books.Refused('This is an Excel file. Download the statement from the bank as text, CSV or PDF instead.')
    digest = hashlib.sha256(data).hexdigest()
    if b'%PDF-' in data[:1024]:
        state, texts = invoices.text_of(data, body.password)
        if state == 'locked':
            return None
        if state != 'read':
            raise books.Refused('The app could not open this PDF.')
        return name, digest, texts[0]
    try:
        return name, digest, data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return name, digest, data.decode('cp1252', 'replace')


def letters(text):
    return re.sub(r'[^A-Z0-9]', '', reading.payee_name(text or '').upper())


def alike(one, two):
    one, two = letters(one), letters(two)
    return len(one) >= 4 and len(two) >= 4 and (one[:6] in two or two[:6] in one)


def fits(line, entry):
    """How well one line and one payment of the same amount go together, smaller is better. None if they cannot be the same."""
    gap = abs((line.day - entry['day']).days)
    if gap > DAYS:
        return None
    reference = plain(entry['reference'])
    same = reference in {plain(r) for r in line.references}
    transfer = re.compile('[0-9]{11,12}')  # without its leading zeros
    if not same and reference and transfer.fullmatch(reference) and any(transfer.fullmatch(plain(r) or '') for r in line.references):
        return None
    apart = abs((line.moment - entry['at']).total_seconds()) if line.moment and entry['at'] else None
    if entry['before']:
        # Another statement has this payment already. That is fine where two statements overlap, but only for the very same line.
        if not any(b['day'] == str(line.day) and (same or alike(b['text'], line.text)) and (not b['at'] or not line.moment or b['at'] == line.moment.timestamp()) for b in entry['before']):
            return None
    return not same, entry['source'] == 'person', gap, not alike(line.payee, entry['payee']), apart if apart is not None else 86400


def compare(db, account_id, found):
    """[(line, entry or None, how)], and the payments in these days that the statement does not have."""
    first, last = min(l.day for l in found.lines), max(l.day for l in found.lines)
    entries = db.execute("""SELECT e.id,e.happened_on AS day,e.happened_at AS at,p.paise,e.reference,e.payee_text,coalesce(y.name,e.payee_text) AS payee,e.source,e.state,e.kind,e.payee_id,
          e.foreign_minor,e.foreign_currency,(SELECT coalesce(json_agg(json_build_object('day',l.day,'text',l.text,'at',extract(epoch FROM l.moment))),'[]') FROM ledger.statement_lines l WHERE l.entry_id=e.id) AS before
        FROM ledger.entries e LEFT JOIN ledger.postings p ON p.entry_id=e.id AND p.account_id IS NOT NULL LEFT JOIN ledger.payees y ON y.id=e.payee_id
        WHERE coalesce(p.account_id,e.foreign_account_id)=%s AND e.state<>'removed' AND e.happened_on BETWEEN %s AND %s ORDER BY e.happened_on,e.id""",
                         (account_id, first - timedelta(days=DAYS), last + timedelta(days=DAYS))).fetchall() if account_id else []
    by_amount = {}
    for e in entries:
        by_amount.setdefault(e['paise'], []).append(e)
    pairs = sorted(((key, n, e) for n, line in enumerate(found.lines) for e in by_amount.get(line.paise, []) if (key := fits(line, e)) is not None), key=lambda p: p[:2])
    used, taken = {}, set()
    for _, n, e in pairs:
        if n not in used and e['id'] not in taken:
            used[n] = (e, 'found')
            taken.add(e['id'])
    # A payment in another currency waits here for its rupees.
    for n, line in enumerate(found.lines):
        if n in used or line.paise >= 0:
            continue
        waits = [e for e in by_amount.get(None, []) if e['id'] not in taken and abs((e['day'] - line.day).days) <= DAYS
                 and (line.foreign == (e['foreign_currency'], e['foreign_minor']) if line.foreign else alike(line.payee, e['payee']))]
        if len(waits) == 1:
            used[n] = (waits[0], 'completed')
            taken.add(waits[0]['id'])
    return [(line, *used.get(n, (None, 'added'))) for n, line in enumerate(found.lines)], \
        [e for e in entries if e['id'] not in taken and not e['before'] and found.first <= e['day'] <= found.last]


def better_name(line, entry):
    """What the statement calls somebody whose name the alert left out, or None."""
    name = reading.payee_name(line.payee)
    return name if name and not reading.hidden(name) and (not entry['payee_text'] or reading.hidden(entry['payee_text'])) and letters(name) != 'AUTOPAY' else None


def account_of(db, me, found, chosen=None):
    if chosen:
        row = db.execute('SELECT id,name FROM ledger.accounts WHERE id=%s AND kind=%s', (chosen, 'bank' if found.product == 'account' else 'card')).fetchone()
        if not row:
            raise books.Refused('Choose one of your own accounts of this kind.')
        return row
    known, _ = books.find_account(db, me['id'], found.bank, found.product, found.last4)
    return db.execute('SELECT id,name FROM ledger.accounts WHERE id=%s', (known,)).fetchone() if known else None


def shown(db, me, body, digest, name, found):
    account = account_of(db, me, found, getattr(body, 'account_id', None))
    before = db.execute('SELECT 1 FROM ledger.statements WHERE sha256=%s', (digest,)).fetchone()
    rows, extra = compare(db, account and account['id'], found)
    what = lambda line: dict(day=line.day, payee=reading.payee_name(line.payee) or line.text, paise=line.paise)
    return dict(locked=False, name=name, bank=found.bank, product=found.product, last4=found.last4, first=found.first, last=found.last, opening=found.opening, closing=found.closing,
                account=account, already=bool(before), lines=len(rows), known=sum(bool(e and e['before']) for _, e, _ in rows),
                found=sum(how == 'found' and not e['before'] for _, e, how in rows), completed=sum(how == 'completed' for *_, how in rows),
                named=sum(bool(e and not e['before'] and better_name(line, e)) for line, e, _ in rows), new=[what(line) for line, e, _ in rows if not e],
                extra=[dict(id=e['id'], day=e['day'], payee=e['payee'] or 'Unknown', paise=e['paise']) for e in extra])


def read(db, me, body):
    """(name, fingerprint, statement) or None. The words of `Unread` are for the person."""
    got = opened(db, me, body)
    if not got:
        return None
    try:
        return got[0], got[1], statements.read(got[2])
    except statements.Unread as problem:
        raise books.Refused(str(problem)) from None


@routes.get('')
def listed(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return dict(waiting=waiting(db), statements=db.execute("""SELECT s.id,s.name,a.name AS account,s.first_day,s.last_day,s.closing,s.added_at,count(l.*) AS lines,count(l.*) FILTER (WHERE l.how='added') AS added
            FROM ledger.statements s JOIN ledger.accounts a ON a.id=s.account_id LEFT JOIN ledger.statement_lines l ON l.statement_id=s.id GROUP BY s.id,a.name ORDER BY s.last_day DESC,a.name""").fetchall())


def waiting(db):
    return db.execute("""SELECT w.* FROM ledger.statement_emails(%s) w WHERE NOT EXISTS (SELECT 1 FROM ledger.statements s WHERE s.email_id=w.email_id)
        AND NOT EXISTS (SELECT 1 FROM ledger.statement_skips k WHERE k.email_id=w.email_id) ORDER BY w.arrived DESC""", (BANKS,)).fetchall()


@routes.post('/look')
def look(body: Use, me=Depends(signed_in), db=Depends(database)):
    got = read(db, me, body)
    if not got:
        return dict(locked=True)
    with as_person(db, me):
        return shown(db, me, body, got[1], got[0], got[2])


@routes.post('/skip')
def skip(body: Skip, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not any(w['email_id'] == body.email_id for w in waiting(db)):
            raise HTTPException(404, 'That statement is not in your mailboxes.')
        db.execute('INSERT INTO ledger.statement_skips(email_id,person_id) VALUES (%s,%s)', (body.email_id, me['id']))
        record(db, me['id'], me['name'], 'statement_skipped', body.email_id)
    return {'ok': True}


@routes.post('')
def use(body: Use, me=Depends(signed_in), db=Depends(database)):
    got = read(db, me, body)
    if not got:
        raise books.Refused('This password does not open it.')
    name, digest, found = got
    with as_person(db, me):
        # The worker takes the same lock when it writes, so no alert is filed between looking and writing.
        db.execute('SELECT pg_advisory_xact_lock(734301)')
        if db.execute('SELECT 1 FROM ledger.statements WHERE sha256=%s', (digest,)).fetchone():
            raise books.Refused('This statement is here already.')
        account = account_of(db, me, found, body.account_id)
        account = account['id'] if account else books.account_from_email(db, me['id'], found.bank, found.product, found.last4)
        if not account:
            raise books.Refused('You deleted this account before. Add its number again under Settings, Accounts and cards.')
        rows, _ = compare(db, account, found)
        statement = db.execute("""INSERT INTO ledger.statements(person_id,account_id,email_id,name,sha256,first_day,last_day,opening,closing) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                               (me['id'], account, body.email_id, name, digest, found.first, found.last, found.opening, found.closing)).fetchone()['id']
        counts = dict(added=0, found=0, completed=0)
        for n, (line, entry, how) in enumerate(rows, 1):
            was = None
            if entry:
                entry_id = entry['id']
                if how == 'completed':
                    payee = db.execute('SELECT id,category_id FROM ledger.payees WHERE id=%s', (entry['payee_id'],)).fetchone()
                    to = books.other_side(db, me['id'], entry['kind'], 'debit', payee)
                    db.execute('INSERT INTO ledger.postings(entry_id,person_id,account_id,category_id,paise) VALUES (%s,%s,%s,NULL,%s),(%s,%s,NULL,%s,%s)',
                               (entry_id, me['id'], account, line.paise, entry_id, me['id'], to['id'], -line.paise))
                if better := better_name(line, entry):
                    was = entry['payee_text']
                    db.execute('UPDATE ledger.entries SET payee_text=%s WHERE id=%s', (better[:200], entry_id))
                if entry['state'] == 'seen':
                    db.execute("UPDATE ledger.entries SET state='confirmed',updated_at=now() WHERE id=%s", (entry_id,))
                    record(db, me['id'], me['name'], 'entry_confirmed', entry_id, **(dict(named=better) if better else {}), **(dict(paise=line.paise) if how == 'completed' else {}))
            else:
                event = dict(kind=line.kind, minor=abs(line.paise), currency='INR', direction='credit' if line.paise > 0 else 'debit', day=line.day, moment=line.moment, payee=line.payee,
                             reference=line.reference)
                entry_id = books.write(db, me['id'], event, account, source='statement', actor=me['name'])
                db.execute("UPDATE ledger.entries SET state='confirmed' WHERE id=%s", (entry_id,))
            db.execute('INSERT INTO ledger.statement_lines(statement_id,number,person_id,day,moment,paise,text,entry_id,how,was) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                       (statement, n, me['id'], line.day, line.moment, line.paise, line.text[:1000], entry_id, how, was))
            counts[how] += 1
        record(db, me['id'], me['name'], 'statement_added', statement, first=str(found.first), last=str(found.last), **counts)
    return dict(id=statement, **counts)


@routes.post('/{statement_id}/undo')
def undo(statement_id: UUID, me=Depends(signed_in), db=Depends(database)):
    """Everything as it was, except what the person did afterwards."""
    with as_person(db, me):
        db.execute('SELECT pg_advisory_xact_lock(734301)')
        if not db.execute('SELECT 1 FROM ledger.statements WHERE id=%s', (statement_id,)).fetchone():
            raise HTTPException(404, 'That statement is not in your ledger.')
        # Only what no other statement and no email vouches for.
        mine = db.execute("""SELECT l.entry_id,l.was,e.source='statement' AS ours,e.foreign_minor IS NOT NULL AS foreign_one,EXISTS (SELECT 1 FROM ledger.evidence v WHERE v.entry_id=e.id) AS mailed,
             EXISTS (SELECT 1 FROM ledger.splits s WHERE s.entry_id=e.id) OR EXISTS (SELECT 1 FROM ledger.settlements s WHERE e.id IN (s.entry_id,s.other_entry_id)) AS shared
            FROM ledger.statement_lines l JOIN ledger.entries e ON e.id=l.entry_id WHERE l.statement_id=%s AND e.state<>'removed'
            AND NOT EXISTS (SELECT 1 FROM ledger.statement_lines o WHERE o.entry_id=e.id AND o.statement_id<>l.statement_id)""", (statement_id,)).fetchall()
        # Whichever statement brought it, this is the last one that has it.
        if any(e['shared'] and (e['foreign_one'] or e['ours'] and not e['mailed']) for e in mine):
            raise books.Refused('A payment from this statement is shared with somebody. Take the split off first.')
        for e in mine:
            if e['ours'] and not e['mailed']:
                db.execute("UPDATE ledger.entries SET state='removed',removed_reason='Its statement was taken back',updated_at=now() WHERE id=%s", (e['entry_id'],))
                record(db, me['id'], me['name'], 'entry_removed', e['entry_id'], reason='Its statement was taken back')
                continue
            if e['foreign_one']:
                db.execute('DELETE FROM ledger.postings WHERE entry_id=%s', (e['entry_id'],))
            db.execute("UPDATE ledger.entries SET state=CASE WHEN state='confirmed' THEN 'seen' ELSE state END,payee_text=coalesce(%s,payee_text),updated_at=now() WHERE id=%s", (e['was'], e['entry_id']))
        db.execute('DELETE FROM ledger.statements WHERE id=%s', (statement_id,))
        record(db, me['id'], me['name'], 'statement_undone', statement_id)
    return {'ok': True}
