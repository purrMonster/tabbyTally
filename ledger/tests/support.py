"""A fresh database per test class, made-up people and made-up bank emails."""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import os
from pathlib import Path
import tempfile
import unittest
import uuid

from nacl.public import PrivateKey
import psycopg
from psycopg import sql
from src import admin as reader_admin, migrate as reader_migrate
from src.capture import parse_source, store_email
from tabby_ledger import admin, database, people

IST = timezone(timedelta(hours=5, minutes=30))
GOOD = 'purelymail.com; spf=pass smtp.mailfrom=bounce.hdfcbank.bank.in; dkim=pass header.d=hdfcbank.bank.in; dmarc=pass header.from=hdfcbank.bank.in'
BAD = 'purelymail.com; spf=softfail smtp.mailfrom=evil.example; dkim=none; dmarc=fail header.from=hdfcbank.bank.in'


def mail(subject, body, *, sender='alerts@hdfcbank.bank.in', when=datetime(2026, 12, 5, 14, 3, 0, tzinfo=IST), checks=GOOD,
         message_id=None, html=False, name='Bank'):
    message = EmailMessage()
    message['Subject'], message['From'], message['To'] = subject, f'{name} <{sender}>', 'me@example.test'
    message['Date'] = when
    message['Message-ID'] = message_id or f'<{uuid.uuid4()}@example.test>'
    message.set_content(body, subtype='html' if html else 'plain')
    head = b'' if checks is None else b'Authentication-Results: ' + checks.encode() + b'\r\n'
    return head + message.as_bytes()


def upi(amount='450.00', payee='shop.one@okbank (SHOP ONE)', day='05-12-26', ref='600000000001', last4='1111'):
    return ('❗ You have done a UPI txn. Check details!',
            f'Dear Customer,\nRs.{amount} is debited from your account ending {last4} towards VPA {payee} on {day}.\n'
            f'UPI transaction reference no.: {ref}.\nRegards,\nHDFC Bank')


def card(amount='1,234.50', payee='SAMPLE STORES', day='05 Dec, 2026', at='14:02:11', last4='2222', currency='Rs.'):
    return ('A payment was made using your Credit Card',
            f'Dear Customer,\nWe would like to inform you that {currency} {amount} has been debited from your HDFC Bank Credit Card '
            f'ending {last4} towards {payee} on {day} at {at}.\nRegards')


class DatabaseCase(unittest.TestCase):
    """Set-up runs exactly as it does on a real machine: same migrations, same service logins."""
    @classmethod
    def setUpClass(cls):
        cls.server = dict(host=os.environ['PGHOST'], user=os.environ['PGUSER'], password=os.environ['PGPASSWORD'])
        cls.name = 'ledger_' + uuid.uuid4().hex
        with psycopg.connect(dbname=os.environ['PGDATABASE'], autocommit=True, **cls.server) as db:
            db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(cls.name)))
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        cls.passwords = {role: uuid.uuid4().hex + uuid.uuid4().hex for role in ('reader', 'worker', 'web')}
        for role, value in cls.passwords.items():
            (root / role).write_text(value)
        key = PrivateKey.generate()
        (root / 'key').write_text(bytes(key).hex())
        (root / 'key_public').write_text(bytes(key.public_key).hex())
        cls.root = root
        cls.environment = dict(os.environ)
        os.environ.update(PGDATABASE=cls.name, RUNTIME_PASSWORD_FILE=str(root / 'reader'), MAILROOM_KEY_FILE=str(root / 'key'),
                          MAILROOM_PUBLIC_KEY_FILE=str(root / 'key_public'))
        with database.connect() as db:
            reader_migrate.migrate(db)
            reader_admin.provision()
            cls.upgrade(db)

    @classmethod
    def upgrade(cls, db):
        database.migrate(db)
        admin.provision(db, cls.root / 'worker', cls.root / 'web')

    @classmethod
    def tearDownClass(cls):
        os.environ.clear()
        os.environ.update(cls.environment)
        cls.folder.cleanup()
        with psycopg.connect(dbname=os.environ['PGDATABASE'], autocommit=True, **cls.server) as db:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name)))

    def setUp(self):
        self.db = database.connect()
        self.addCleanup(self.db.close)
        tables = self.db.execute("""SELECT string_agg(format('%I.%I',schemaname,tablename),',') AS names FROM pg_tables
            WHERE schemaname IN ('ledger','mailroom','imap_receiver') AND tablename<>'schema_migrations'""").fetchone()['names']
        ours = self.db.execute('SELECT id,name,kind,to_sort FROM ledger.categories WHERE person_id IS NULL AND group_id IS NULL').fetchall()
        self.db.execute('TRUNCATE ' + tables + ' CASCADE')
        for row in ours:
            self.db.execute('INSERT INTO ledger.categories(id,name,kind,to_sort) VALUES (%(id)s,%(name)s,%(kind)s,%(to_sort)s)', row)
        self.asha, self.ravi = (people.add(self.db, name, start=False) for name in ('asha', 'ravi'))
        self.box = {}
        for person, address in ((self.asha, 'asha@example.test'), (self.ravi, 'ravi@example.test')):
            with database.acting_as(self.db, person):
                self.box[person] = self.db.execute("SELECT mailroom.add_mailbox('imap.purelymail.com',993,%s,'INBOX','x'::bytea,'2026-12-01') AS id",
                                                   (address,)).fetchone()['id']
        self.accounts = {}
        for person, name, bank, kind, product, last4 in (
                (self.asha, 'HDFC savings', 'HDFC Bank', 'bank', 'account', '1111'), (self.asha, 'HDFC card', 'HDFC Bank', 'card', 'card', '2222'),
                (self.asha, 'ICICI card', 'ICICI Bank', 'card', 'card', '3333'), (self.ravi, 'HDFC savings', 'HDFC Bank', 'bank', 'account', '4444')):
            account = self.db.execute('INSERT INTO ledger.accounts(person_id,name,bank,kind) VALUES (%s,%s,%s,%s) RETURNING id',
                                      (person, name, bank, kind)).fetchone()['id']
            self.db.execute('INSERT INTO ledger.account_numbers VALUES (%s,%s,%s,%s,%s)', (person, account, bank, product, last4))
            self.accounts[person, last4] = account
        self.uid = 0

    def role(self, name):
        role = {'worker': admin.WORKER, 'web': admin.WEB, 'reader': admin.READER}[name]
        db = database.connect(user=role, password=self.passwords[name])
        self.addCleanup(db.close)
        return db

    def receive(self, raw, person=None):
        self.uid += 1
        box = self.box[person or self.asha]
        store_email(self.db, box, 1, self.uid, len(raw), datetime(2026, 12, 5, 14, 5, tzinfo=IST), raw, parse_source(raw))
        return self.db.execute('SELECT id FROM imap_receiver.emails WHERE mailbox_id=%s AND uid=%s', (box, self.uid)).fetchone()['id']

    def result(self, email_id):
        return self.db.execute('SELECT * FROM ledger.email_results WHERE email_id=%s', (email_id,)).fetchone()

    def lines(self):
        return self.db.execute("""SELECT e.id,e.kind,e.happened_on,coalesce(a.name,c.name) AS name,p.paise FROM ledger.entries e
            JOIN ledger.postings p ON p.entry_id=e.id LEFT JOIN ledger.accounts a ON a.id=p.account_id
            LEFT JOIN ledger.categories c ON c.id=p.category_id ORDER BY e.created_at,p.account_id NULLS LAST""").fetchall()

    def count(self, table):
        return self.db.execute(f'SELECT count(*) AS n FROM {table}').fetchone()['n']


def pdf(*lines, password=None):
    """A real, small PDF. A line is text, or (text, ...) for the cells of a table row."""
    from io import BytesIO
    from pypdf import PdfWriter
    cells = [(60 + 150 * x, 780 - 22 * y, text) for y, line in enumerate(lines) for x, text in enumerate([line] if isinstance(line, str) else line)]
    drawn = b'BT /F1 11 Tf ' + b' '.join(b'1 0 0 1 %d %d Tm (%s) Tj' % (x, y, t.replace('(', r'\(').replace(')', r'\)').encode('latin-1')) for x, y, t in cells) + b' ET'
    parts = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
             b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>',
             b'<</Length %d>>stream\n%s\nendstream' % (len(drawn), drawn), b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>']
    out, places = b'%PDF-1.4\n', []
    for n, part in enumerate(parts, 1):
        places.append(len(out))
        out += b'%d 0 obj' % n + part + b'endobj\n'
    out += b'xref\n0 6\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % p for p in places) + b'trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % len(out)
    if not password:
        return out
    writer, locked = PdfWriter(clone_from=BytesIO(out)), BytesIO()
    writer.encrypt(password, algorithm='AES-256')
    writer.write(locked)
    return locked.getvalue()


def with_files(raw, *files):
    """The same email with files attached: (name, bytes)."""
    from email import message_from_bytes, policy
    head, _, rest = raw.partition(b'\r\n')
    message = message_from_bytes(rest, policy=policy.default)
    for name, data in files:
        message.add_attachment(data, maintype='application', subtype='pdf', filename=name)
    return head + b'\r\n' + message.as_bytes()


def png(width=60, height=90):
    """A plain picture, as a photo of a bill would arrive."""
    import struct
    import zlib
    part = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\0' + (b'\x5a\x50\x46' if y % 9 == 4 else b'\xd2\xc8\xb4') * width for y in range(height))
    return b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) + part(b'IDAT', zlib.compress(rows)) + part(b'IEND', b'')


class Lounge:
    """Stands in for meowGram's bot interface: only a text, a key for each message, and the same answer to the same key."""
    def __init__(self, port=0):
        from base64 import b64decode
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import json
        import threading
        lounge = self
        self.said, self.answers, self.rooms = {}, [], {}
        self.word = ''  # another word to refuse with
        self.met = set()  # the people who have opened meowGram
        self.groups = set()  # the groups the bot is in; a send to another is 403, as meowGram does

        class Room(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                key, login = self.headers['Idempotency-Key'], b64decode(self.headers['Authorization'].removeprefix('Basic ')).decode()
                word, (code, extra) = 'forbidden', lounge.answers.pop(0) if lounge.answers else (201, {})
                if self.path != '/api/messages' or not {'text_content'} <= set(body) <= {'text_content', 'channel_id', 'recipient'} or {'channel_id', 'recipient'} <= set(body) or not 1 <= len(key) <= 255:
                    code = 400
                elif login != 'bot:made-up-bot-word':
                    code = 401
                elif body.get('channel_id') is not None and body['channel_id'] not in lounge.groups:
                    code = 403
                elif 'recipient' in body and body['recipient'] not in lounge.met:
                    code, word = 403, 'recipient_unavailable'
                elif code == 201 and lounge.said.setdefault(key, body['text_content']) != body['text_content']:
                    code = 409
                if code == 201:
                    lounge.rooms[key] = 'chat with ' + body['recipient'] if 'recipient' in body else body.get('channel_id')
                self.send_response(code)
                for name, value in extra.items():
                    self.send_header(name, value)
                answer = json.dumps({'error': lounge.word or word}).encode()
                self.send_header('Content-Length', str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *_):
                pass
        self.server = ThreadingHTTPServer(('127.0.0.1', port), Room)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
