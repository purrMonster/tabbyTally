"""Turns stored emails into entries. Each email is one transaction, so a crash loses and repeats nothing."""
import json
import sys

from psycopg.types.json import Jsonb
from tabby_processing import normalize

from . import books, corrections, invoices, matching, pings, reading, senders, shops
from .database import record

LOCK = 734302
BATCH = """SELECT e.id,e.subject,e.text_body,e.html_body,e.capture_status,e.message_date,e.internal_date,e.message_id,
  e.raw_sha256,e.from_addresses,substring(e.raw_email from 1 for 65536) AS head,m.person_id,a.imap_host
 FROM imap_receiver.emails e JOIN mailroom.mailboxes m ON m.mailbox_id=e.mailbox_id
 JOIN imap_receiver.mailboxes b ON b.id=e.mailbox_id JOIN imap_receiver.accounts a ON a.id=b.account_id
 LEFT JOIN ledger.email_results r ON r.email_id=e.id WHERE r.email_id IS NULL
 ORDER BY e.internal_date NULLS FIRST,e.uid LIMIT 25"""


def log(event, **fields):
    print(json.dumps(dict(event=event, **fields), default=str), flush=True)


def repeated(db, email):
    """The same message again: a second folder, or a mailbox read afresh after the server renumbered it."""
    return db.execute("""SELECT 1 FROM imap_receiver.emails e JOIN ledger.email_results r ON r.email_id=e.id
        WHERE r.person_id=%s AND e.id<>%s AND e.raw_sha256=%s
        UNION ALL SELECT 1 FROM imap_receiver.emails e JOIN ledger.email_results r ON r.email_id=e.id
        WHERE r.person_id=%s AND e.id<>%s AND e.message_id=%s AND e.subject IS NOT DISTINCT FROM %s
        AND e.from_addresses=%s AND r.result<>'suspicious' LIMIT 1""",
                      (email['person_id'], email['id'], email['raw_sha256'], email['person_id'], email['id'],
                       email['message_id'], email['subject'], Jsonb(email['from_addresses']))).fetchone() is not None


def file_email(db, email):
    person = email['person_id']
    sender = email['from_addresses'][0]['address'].lower() if len(email['from_addresses']) == 1 else None
    checked = senders.check(senders.header_block(email['head']), sender, email['imap_host'])
    if checked != 'fail' and repeated(db, email):
        found = reading.Reading('repeat', 'same_message')
    else:
        found = reading.read(email, sender, checked)
        if found.result != 'suspicious' and sender and found.result != 'entry':
            told = shops.read(email, sender, email['from_addresses'][0].get('name')) if checked == 'pass' else None
            shop = shops.listed(sender)
            if told and (shop or reading.bank_of(sender) is None and not shops.under(sender, 'bank.in')):
                db.execute("""INSERT INTO ledger.receipts AS r (email_id,person_id,shop,kind,amounts,arrived,due) VALUES (%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (email_id) DO UPDATE SET due=r.due OR excluded.due,
                    shop=CASE WHEN r.entry_id IS NULL THEN excluded.shop ELSE r.shop END,kind=CASE WHEN r.entry_id IS NULL THEN excluded.kind ELSE r.kind END""",
                           (email['id'], person, *told, email['message_date'] or email['internal_date'], bool(shops.DUE.search(normalize.normalize(email, 200_000).text))))
            if shop:
                # A shop never moves money by itself, so its emails raise no questions.
                found = reading.Reading('set_aside', 'receipt' if told or invoices.already_read(db, email['id']) else 'shop')
            elif (found.result == 'set_aside' or found.result == 'needs_look' and found.reason in invoices.ANSWERED) and invoices.already_read(db, email['id']):
                found = reading.Reading('set_aside', 'receipt')
    if found.result == 'entry':
        event = found.event
        account, guessed = books.find_account(db, person, event['bank'], event['product'], event['last4'])
        if not account and event['last4']:
            account = books.account_from_email(db, person, event['bank'], event['product'], event['last4'])
            guessed = account and 'account: added because of this email'
        inferred = found.inferred + ([guessed] if guessed else [])
        if not account and db.execute('SELECT 1 FROM ledger.deleted_numbers WHERE person_id=%s AND bank=%s AND product=%s AND last4=%s',
                                      (person, event['bank'], event['product'], event['last4'])).fetchone():
            found = reading.Reading('set_aside', 'account_deleted')
        elif not account:
            found = reading.Reading('needs_look', 'account_not_known', suggestion=reading.as_suggestion(event))
        elif entry := books.same_event(db, account, event, email['id']) or books.on_statement(db, account, event):
            books.add_evidence(db, person, entry, email['id'], account, event, found.reason, inferred)
            found = reading.Reading('repeat', 'same_payment')
        else:
            entry = books.write(db, person, event, account, source='email', actor='rules')
            books.add_evidence(db, person, entry, email['id'], account, event, found.reason, inferred)
    db.execute("""INSERT INTO ledger.email_results(email_id,person_id,result,reason,suggestion,rules_version)
        VALUES (%s,%s,%s,%s,%s,%s)""", (email['id'], person, found.result, found.reason,
                                        Jsonb(found.suggestion) if found.suggestion else None, reading.VERSION))
    return found


def once(db):
    """Files what is waiting. An email that breaks the program is put aside for a person, never retried forever."""
    counts = {}
    for email in db.execute(BATCH).fetchall():
        try:
            with db.transaction():
                result = file_email(db, email).result
        except Exception as error:
            log('email_failed', email_id=email['id'], error=type(error).__name__)
            with db.transaction():
                db.execute("""INSERT INTO ledger.email_results(email_id,person_id,result,reason,rules_version)
                    VALUES (%s,%s,'needs_look','program_error',%s)""", (email['id'], email['person_id'], reading.VERSION))
            result = 'needs_look'
        counts[result] = counts.get(result, 0) + 1
    return counts


def read_again(db):
    """After a new template or account: try again everything no person has decided."""
    with db.transaction():
        rows = db.execute("""DELETE FROM ledger.email_results WHERE decided_by='rules'
            AND result IN ('needs_look','heads_up','set_aside') RETURNING email_id""").fetchall()
        record(db, None, 'rules', 'read_again', 'emails', count=len(rows))
    return len(rows)


def catch_up(db):
    """Emails an older version left as a question because their account was not known. Now they add it.
    Done here and not in a migration, because the old worker may still be running while the database is upgraded."""
    rows = db.execute("""DELETE FROM ledger.email_results WHERE decided_by='rules' AND result='needs_look'
        AND reason='account_not_known' AND suggestion->>'last4' ~ '^[0-9]{4}$' RETURNING email_id""").fetchall()
    # Emails from shops, and from senders a person allowed, that were read before receipts, or bills to pay later, were understood.
    rows += db.execute("""DELETE FROM ledger.email_results r USING imap_receiver.emails e WHERE e.id=r.email_id AND r.decided_by='rules'
        AND r.result IN ('needs_look','set_aside','heads_up') AND r.rules_version<>%s AND r.rules_version ~ '^reading-v[1-3][+]'
        AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[]) AS bank WHERE split_part(lower(e.from_addresses->0->>'address'),'@',2)=bank
         OR split_part(lower(e.from_addresses->0->>'address'),'@',2) LIKE '%%.'||bank) RETURNING r.email_id""",
                       (reading.VERSION, [domain for domain, _ in senders.BANKS])).fetchall()
    # Bank emails whose wording a later version may know. Each version tries once, and never what a person has decided.
    rows += db.execute("""DELETE FROM ledger.email_results WHERE decided_by='rules' AND result='needs_look' AND reason='format_not_known'
        AND rules_version<>%s RETURNING email_id""", (reading.VERSION,)).fetchall()
    # Payments of a later month that were taken for the first one again, because a loan or fund keeps its number.
    late = db.execute("""DELETE FROM ledger.evidence v USING ledger.entries e,ledger.email_results r WHERE e.id=v.entry_id AND r.email_id=v.email_id
        AND r.result='repeat' AND r.decided_by='rules' AND abs(e.happened_on-(v.facts->>'day')::date)>3 RETURNING v.email_id""").fetchall()
    if late:
        db.execute('DELETE FROM ledger.email_results WHERE email_id=ANY(%s)', ([r['email_id'] for r in late],))
        rows += late
    if rows:
        log('older_emails_read_again', count=len(rows))
    if found := corrections.run(db):
        log('payments_corrected', **found)


def loop(connect, stop, interval=2):
    import time
    matched_at = 0
    while not stop.is_set():
        try:
            with connect() as db:
                if not db.execute('SELECT pg_try_advisory_lock(%s) AS mine', (LOCK,)).fetchone()['mine']:
                    log('another_worker_is_running')
                    stop.wait(30)
                    continue
                catch_up(db)
                while not stop.is_set():
                    counts = once(db)
                    if counts:
                        log('emails_filed', **counts)
                        matched_at = 0
                    with open('/tmp/worker-alive', 'w') as beat:
                        beat.write(str(time.time()))
                    if not counts:
                        # PDFs before matching, so that every invoice is there to compare.
                        try:
                            read = invoices.once(db)
                        except Exception as error:
                            log('invoice_failed', error=type(error).__name__)
                            read = False
                        if read is not None:
                            matched_at = 0
                            continue
                        # Also once a minute, for what only had to wait and for choices made on the pages.
                        minute = time.monotonic() - matched_at >= 60 or not matched_at
                        if minute:
                            if found := matching.run(db):
                                log('payments_matched', **found)
                            matched_at = time.monotonic()
                        # After matching, so that nobody is asked for a bill that is already here.
                        try:
                            if minute:
                                pings.look(db)
                            if pings.URL and (sent := pings.send(db)):
                                log('pings_sent', count=sent)
                        except Exception as error:
                            log('pings_failed', error=type(error).__name__)
                        stop.wait(interval)
        except Exception as error:
            log('worker_retry', error=type(error).__name__)
            print(type(error).__name__, file=sys.stderr)
            stop.wait(10)
