"""The mail reader against a real IMAP server, then the worker. Everything in the mailboxes is made up."""
from contextlib import contextmanager
from datetime import datetime
import imaplib
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
import unittest

from nacl.public import PublicKey, SealedBox
from tabby_ledger import admin, worker
from tabby_ledger.database import acting_as
from .support import IST, DatabaseCase, card, mail, upi

HOST = 'imap.purelymail.com'
USERS = os.environ.get('MAIL_USERS')
PASSWORDS = {'asha@example.test': 'made-up-one', 'ravi@example.test': 'made-up-two'}


@unittest.skipUnless(USERS, 'needs the test mail server')
class Reader(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.set_passwords(PASSWORDS)
        for person, user in ((self.asha, 'asha@example.test'), (self.ravi, 'ravi@example.test')):
            with self.inbox(user) as box:
                box.store('1:*', '+FLAGS', r'\Deleted') if int(box.select('INBOX')[1][0]) else None
                box.expunge()
            self.save_login(person, PASSWORDS[user])

    def set_passwords(self, passwords):
        Path(USERS).write_text(''.join(f'{user}:{password}\n' for user, password in passwords.items()))
        # The mail server notices the changed file a moment later.
        self.wait(self.accepted)

    def accepted(self):
        try:
            with self.inbox():
                return True
        except imaplib.IMAP4.error:
            return False

    def save_login(self, person, password):
        key = PublicKey(bytes.fromhex((self.root / 'key_public').read_text()))
        with acting_as(self.db, person):
            self.assertTrue(self.db.execute('SELECT mailroom.replace_login(%s,%s) AS ok', (
                self.box[person], SealedBox(key).encrypt(password.encode()))).fetchone()['ok'])

    @contextmanager
    def inbox(self, user='asha@example.test'):
        client = imaplib.IMAP4_SSL(HOST, ssl_context=ssl.create_default_context(), timeout=10)
        password = dict(line.split(':', 1) for line in Path(USERS).read_text().split())[user]
        try:
            client.login(user, password)
            client.select('INBOX')
            yield client
        finally:
            client.logout()

    def deliver(self, *mails, user='asha@example.test', when=datetime(2026, 12, 5, 14, 5, tzinfo=IST)):
        with self.inbox(user) as client:
            for raw in mails:
                self.assertEqual(client.append('INBOX', None, when, raw)[0], 'OK')

    @contextmanager
    def reading(self):
        environment = dict(os.environ, PGUSER=admin.READER, PGPASSWORD=self.passwords['reader'], RECONCILE_SECONDS='10')
        process = subprocess.Popen([sys.executable, '-m', 'src.cli', 'observe'], cwd='/app/imap-receiver', env=environment,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            yield process
        finally:
            process.terminate()
            self.output = process.communicate(timeout=30)[0]

    def wait(self, condition, seconds=25):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if value := condition():
                return value
            time.sleep(0.2)
        self.fail('Nothing happened in time')

    def scanned(self, *people):
        """Every mailbox has been read to its end since this was called."""
        now = self.db.execute('SELECT clock_timestamp() AS t').fetchone()['t']
        return lambda: all(self.db.execute('SELECT last_scan_at>%s AS ok FROM imap_receiver.mailboxes WHERE id=%s',
                                           (now, self.box[p])).fetchone()['ok'] for p in people or (self.asha, self.ravi))

    def subjects(self, person=None):
        return [r['subject'] for r in self.db.execute('SELECT subject FROM imap_receiver.emails WHERE mailbox_id=%s ORDER BY uid',
                                                      (self.box[person or self.asha],)).fetchall()]

    def test_only_listed_senders_are_opened(self):
        self.deliver(mail(*upi()), mail('Dinner?', 'private words', sender='friend@gmail.com', name='Friend'),
                     mail('Your order', 'private words', sender='orders@shop.example', name='Shop'),
                     mail('Payment received', 'private words', sender='billing@paywallet.example'),
                     mail('Looks like a bank', 'private words', sender='alerts@hdfcbank.bank.in.evil.example'))
        with self.reading():
            self.wait(self.scanned())
        self.assertEqual(self.subjects(), [upi()[0]])
        noticed = self.db.execute('SELECT person_id,address FROM mailroom.unlisted_senders ORDER BY address').fetchall()
        self.assertEqual([(r['person_id'], r['address']) for r in noticed],
                         [(self.asha, 'alerts@hdfcbank.bank.in.evil.example'), (self.asha, 'billing@paywallet.example')])
        stored = self.db.execute("SELECT string_agg(e::text,'') AS all FROM imap_receiver.emails e").fetchone()['all']
        self.assertNotIn('private words', stored)
        with self.inbox() as client:
            self.assertEqual(client.search(None, 'SEEN')[1], [b''])

    def test_each_mailbox_goes_to_its_own_person(self):
        self.deliver(mail(*upi()))
        self.deliver(mail(*upi(last4='4444')), user='ravi@example.test')
        with self.reading():
            self.wait(self.scanned())
        worker.once(self.role('worker'))
        rows = self.db.execute('SELECT person_id,count(*) AS n FROM ledger.entries GROUP BY person_id').fetchall()
        self.assertEqual({r['person_id']: r['n'] for r in rows}, {self.asha: 1, self.ravi: 1})

    def test_mail_before_the_start_date_is_left_alone(self):
        self.deliver(mail(*upi(day='29-11-26')), when=datetime(2026, 11, 30, 23, 30, tzinfo=IST))
        self.deliver(mail(*upi(ref='600000000002')))
        with self.reading():
            self.wait(self.scanned())
        self.assertEqual(len(self.subjects()), 1)

    def test_allowing_a_sender_fetches_what_was_passed_over(self):
        self.deliver(mail('Paid', 'one', sender='billing@paywallet.example'), mail(*upi()), mail('Paid', 'two', sender='billing@paywallet.example'))
        with self.reading():
            self.wait(self.scanned())
            self.assertEqual(len(self.subjects()), 1)
            with acting_as(self.db, self.asha):
                self.db.execute("SELECT mailroom.set_sender('billing@paywallet.example','Wallet',true)")
            self.wait(lambda: len(self.subjects()) == 3)
            self.wait(self.scanned())
        self.assertEqual((len(self.subjects()), self.count('mailroom.unlisted_senders')), (3, 0))

    def test_refusing_one_address_inside_an_allowed_domain(self):
        with acting_as(self.db, self.asha):
            self.db.execute("SELECT mailroom.set_sender('offers@hdfcbank.bank.in','Offers',false)")
        self.deliver(mail('Offer', 'buy', sender='offers@hdfcbank.bank.in'), mail(*upi()))
        with self.reading():
            self.wait(self.scanned())
        self.assertEqual(len(self.subjects()), 1)

    def test_changed_password_is_reported_and_catches_up(self):
        with self.reading() as process:
            self.wait(self.scanned())
            self.set_passwords(PASSWORDS | {'asha@example.test': 'changed-later'})
            self.deliver(mail(*upi()), mail(*card()))
        with self.reading():
            error = lambda: self.db.execute('SELECT last_error_code AS e FROM imap_receiver.mailboxes WHERE id=%s', (self.box[self.asha],)).fetchone()['e']
            self.wait(lambda: error() == 'login_refused')
            self.wait(self.scanned(self.ravi))
            self.save_login(self.asha, 'changed-later')
            self.wait(lambda: len(self.subjects()) == 2)
            self.wait(lambda: error() is None)
        self.assertNotIn('changed-later', self.output)
        self.assertNotIn('made-up-one', self.output)

    def test_a_long_gap_is_caught_up_once_and_in_order(self):
        with self.reading():
            self.wait(self.scanned())
        self.deliver(*(mail(*upi(ref=str(600000000000 + n), amount=f'{n + 1}.00')) for n in range(120)))
        with self.reading() as process:
            self.wait(lambda: len(self.subjects()) >= 50)
            process.kill()
        filer = self.role('worker')
        worker.once(filer)
        with self.reading():
            self.wait(lambda: len(self.subjects()) == 120)
        while worker.once(filer):
            pass
        amounts = [l['paise'] for l in self.lines() if l['paise'] > 0]
        self.assertEqual(amounts, [100 * (n + 1) for n in range(120)])

    def test_a_renumbered_folder_makes_no_second_entry(self):
        self.deliver(mail(*upi()), mail(*card()))
        with self.reading():
            self.wait(lambda: len(self.subjects()) == 2)
        filer = self.role('worker')
        worker.once(filer)
        # What the reader finds after a provider moves the mailbox to a new server.
        self.db.execute('UPDATE imap_receiver.mailboxes SET uid_validity=uid_validity-1')
        self.db.execute('UPDATE imap_receiver.emails SET uid_validity=uid_validity-1')
        with self.reading():
            self.wait(lambda: len(self.subjects()) == 4)
        worker.once(filer)
        self.assertEqual((self.count('ledger.entries'), self.count('ledger.evidence')), (2, 2))


if __name__ == '__main__':
    unittest.main()
