"""PDF invoices in stored emails: which ones to read, what they say, and the file itself for its owner.

Works from the stored email, so invoices that arrived before this existed are read too."""
from email import policy
from email.parser import BytesParser
import hashlib
import json
import subprocess
import sys

from tabby_processing import normalize

from . import reading, senders, shops

FILES, BIGGEST, SECONDS = 5, 10 << 20, 12
# One at a time: a PDF can take seconds, and the worker shows that it is alive between two emails.
NEXT = """SELECT e.id,e.subject,e.text_body,e.html_body,e.capture_status,e.message_date,e.internal_date,e.from_addresses,e.raw_email,m.person_id,a.imap_host,r.result
 FROM imap_receiver.emails e JOIN mailroom.mailboxes m ON m.mailbox_id=e.mailbox_id JOIN imap_receiver.mailboxes b ON b.id=e.mailbox_id
 JOIN imap_receiver.accounts a ON a.id=b.account_id JOIN ledger.email_results r ON r.email_id=e.id
 WHERE EXISTS (SELECT 1 FROM imap_receiver.attachments t WHERE t.email_id=e.id AND (lower(t.content_type)='application/pdf' OR lower(t.filename) LIKE '%.pdf'))
 AND NOT EXISTS (SELECT 1 FROM ledger.invoice_files f WHERE f.email_id=e.id) ORDER BY e.internal_date NULLS FIRST,e.uid LIMIT 1"""
# Questions that an invoice answers. One about an unknown account is about a payment, and stays.
ANSWERED = ('format_not_known', 'date_unclear', 'date_far_from_email', 'body_unavailable', 'input_incomplete')


def pdfs(raw):
    """(name, bytes) of every PDF in an email, wherever it sits."""
    found = {}
    for part in BytesParser(policy=policy.default).parsebytes(bytes(raw or b'')).walk():
        if part.is_multipart():
            continue
        name = part.get_filename() or ''
        if part.get_content_type() == 'application/pdf' or name.lower().endswith('.pdf'):
            data = part.get_payload(decode=True) or b''
            clean = ''.join(c for c in name.replace('\\', '/').rpartition('/')[2] if c.isprintable()).strip()[:120]
            found.setdefault(hashlib.sha256(data).hexdigest(), (clean or 'invoice.pdf', data))
    return found


def text_of(data, password=None):
    """('read', texts), or why not."""
    if len(data) > BIGGEST:
        return 'too_big', []
    if b'%PDF-' not in data[:1024]:
        return 'unreadable', []
    try:
        # An empty environment, so that nothing about the database is within its reach.
        asked, first = ([], b'') if password is None else (['statement'], json.dumps({'password': password}).encode() + b'\n')
        done = subprocess.run([sys.executable, '-I', '-B', '-m', 'tabby_ledger.pdftext', *asked], input=first + data, capture_output=True, timeout=SECONDS, env={}, cwd='/')
        found = json.loads(done.stdout) if done.returncode == 0 else {}
    except (subprocess.TimeoutExpired, ValueError):
        found = {}
    return found.get('state', 'unreadable'), [t.replace('\x00', '') for t in found.get('texts', [])]


def for_reading(email, sender):
    """Shops and other senders on the person's list. A bank's PDFs are statements, and a sender nobody vouched for is not opened."""
    return bool(sender) and email['result'] in ('needs_look', 'set_aside', 'heads_up') and reading.bank_of(sender) is None \
        and not shops.under(sender, 'bank.in') and senders.check(senders.header_block(bytes(email['raw_email'])[:65536]), sender, email['imap_host']) == 'pass'


def look(email):
    """The rows for its files, and what they say together: (texts, amounts, due)."""
    rows, texts, due = [], [], False
    for sha, (name, data) in list(pdfs(email['raw_email']).items())[:FILES]:
        state, found = text_of(data)
        amounts = next((a for a in map(shops.invoice_totals, found) if a), [])
        if state == 'read' and not amounts:
            state = 'no_total'
        rows.append((sha, name, state, amounts))
        texts += found[:1]
        due = due or any(shops.DUE.search(t) for t in found)
    named = [r[3] for r in rows if r[3]]
    amounts = {a for some in named for a in some}
    # A shop may split one payment over several invoices, such as the food and the delivery.
    if len(named) > 1 and all(len(some) == 1 for some in named):
        amounts.add(sum(some[0] for some in named))
    return rows, '\n'.join(texts), sorted(amounts)[:8], due


def file(db, email):
    person, sender = email['person_id'], email['from_addresses'][0]['address'].lower() if len(email['from_addresses']) == 1 else None
    rows, text, amounts, due = look(email) if for_reading(email, sender) else ([], '', [], False)
    with db.transaction():
        for sha, name, state, found in rows or [('', '', 'not_for_reading', [])]:
            # From the email itself, so that one purged in the meantime leaves nothing behind.
            db.execute("""INSERT INTO ledger.invoice_files(email_id,sha256,person_id,name,state,amounts)
                SELECT id,%s,%s,%s,%s,%s::bigint[] FROM imap_receiver.emails WHERE id=%s ON CONFLICT DO NOTHING""", (sha, person, name, state, found, email['id']))
        subject = email['subject'] or ''
        about = ' '.join([subject, *(r[1].replace('_', ' ') for r in rows)])
        # One without a readable total is still an invoice if it is called one. The person can link it.
        if not rows or shops.NOT_PAID.search(about) or not (amounts or shops.INVOICE.search(about)):
            return bool(rows)
        shop, kind = shops.who(sender, email['from_addresses'][0].get('name'), subject, text) or (list_name(db, person, sender), 'other')
        # What the email itself says was paid is closer to the payment than a total on an invoice.
        db.execute("""INSERT INTO ledger.receipts AS r (email_id,person_id,shop,kind,amounts,arrived,due) SELECT id,%s,%s,%s,%s::bigint[],coalesce(message_date,internal_date),%s
            FROM imap_receiver.emails WHERE id=%s ON CONFLICT (email_id) DO UPDATE SET due=r.due OR excluded.due,
            amounts=CASE WHEN r.amounts='{}' THEN excluded.amounts ELSE r.amounts END""", (person, shop, kind, amounts, due, email['id']))
        db.execute("""UPDATE ledger.email_results SET result='set_aside',reason='receipt',suggestion=NULL WHERE email_id=%s AND decided_by='rules'
            AND (result='needs_look' AND reason=ANY(%s) OR result='set_aside')""", (email['id'], list(ANSWERED)))
    return True


def list_name(db, person, sender):
    """What the person's own list calls this sender."""
    rows = db.execute('SELECT pattern,name FROM mailroom.senders WHERE person_id=%s AND allowed ORDER BY length(pattern) DESC', (person,)).fetchall()
    return next((r['name'] for r in rows if r['pattern'] == sender or '@' not in r['pattern'] and shops.under(sender, r['pattern'])), sender.rpartition('@')[2])[:80]


def once(db):
    """Reads the PDFs of one email. None when there is nothing left."""
    email = db.execute(NEXT).fetchone()
    if not email:
        return None
    try:
        return file(db, email)
    except Exception:
        # Never tried forever: the email itself is still there to read.
        db.execute("""INSERT INTO ledger.invoice_files(email_id,sha256,person_id,name,state) SELECT id,'',%s,'','not_for_reading'
            FROM imap_receiver.emails WHERE id=%s ON CONFLICT DO NOTHING""", (email['person_id'], email['id']))
        raise


def already_read(db, email_id):
    return db.execute("""SELECT 1 FROM ledger.receipts r JOIN ledger.invoice_files f ON f.email_id=r.email_id
        WHERE r.email_id=%s AND f.sha256<>'' LIMIT 1""", (email_id,)).fetchone() is not None
