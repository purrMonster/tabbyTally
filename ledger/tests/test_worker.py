"""Stored emails become entries, once each."""
from datetime import datetime
from unittest import mock

import psycopg
from tabby_ledger import books, database, worker
from .support import BAD, IST, DatabaseCase, card, mail, upi


class Filing(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')

    def file(self, *mails, person=None):
        ids = [self.receive(raw, person) for raw in mails]
        worker.once(self.worker)
        return [self.result(i)['result'] for i in ids]

    def test_a_payment_balances(self):
        self.assertEqual(self.file(mail(*upi())), ['entry'])
        self.assertEqual([(l['name'], l['paise']) for l in self.lines()], [('HDFC savings', -45000), ('To sort', 45000)])
        self.assertEqual(worker.once(self.worker), {})

    def axis(self, amount='50.00', ref='600000000031', at='14:02:11'):
        return mail(f'INR {amount} was debited from your A/c no. XX5555.', f"05-12-2026\nDear Asha,\nHere's the summary of your transaction:\nAmount Debited:\nINR {amount}\nAccount Number:\nXX5555\nDate & Time:\n05-12-26, {at} IST\n"
                    f'Transaction Info:\nUPI/P2M/{ref}/SAMPLE SHOP\nIf this transaction was not initiated by you:\nCall us.\nRegards, Axis Bank Ltd.', sender='alerts@axis.bank.in',
                    checks='purelymail.com; dkim=pass header.d=axis.bank.in; dmarc=pass header.from=axis.bank.in')

    def transfer(self, amount='7,200'):
        return mail('View: Account update for your HDFC Bank A/c', f'HDFC BANK\nDear Customer,\nThank you for banking with HDFC Bank.\nRs. {amount} has been deducted from your Account No. ending in XX1111 for a Transfer to payee '
                    'HDFC0000001 via HDFC Bank Online Banking.\nNot you?Call us.\nWarm Regards,\nHDFC Bank')

    def test_an_axis_account_and_a_transfer_from_hdfc(self):
        self.assertEqual(self.file(self.axis(), self.axis(), self.transfer()), ['entry', 'repeat', 'entry'])
        rows = self.db.execute('SELECT payee_text,reference,happened_on::text AS day,(SELECT p.paise FROM ledger.postings p WHERE p.entry_id=e.id AND p.account_id IS NOT NULL) AS paise FROM ledger.entries e ORDER BY paise').fetchall()
        self.assertEqual([tuple(r.values()) for r in rows], [('', None, '2026-12-05', -720000), ('SAMPLE SHOP', '600000000031', '2026-12-05', -5000)])

    def test_questions_an_older_version_could_not_read_are_read_again(self):
        ids = [self.receive(raw) for raw in (self.axis(), self.transfer(), mail('An alert', 'Rs. 5.00 has been debited in a new way. HDFC Bank'))]
        for email, by in zip(ids, ('rules', 'person', 'rules')):
            self.db.execute("INSERT INTO ledger.email_results(email_id,person_id,result,reason,decided_by,rules_version) VALUES (%s,%s,'needs_look','format_not_known',%s,'reading-v4+bank-templates-v5')", (email, self.asha, by))
        worker.catch_up(self.worker)
        worker.once(self.worker)
        self.assertEqual([self.result(e)['result'] for e in ids], ['entry', 'needs_look', 'needs_look'])
        before = self.db.execute('SELECT * FROM ledger.email_results ORDER BY email_id').fetchall()
        worker.catch_up(self.worker)
        self.assertEqual(self.db.execute('SELECT * FROM ledger.email_results ORDER BY email_id').fetchall(), before)

    def test_two_equal_payments_stay_two(self):
        self.assertEqual(self.file(mail(*upi(ref='600000000001')), mail(*upi(ref='600000000002'))), ['entry', 'entry'])
        self.assertEqual(self.file(mail(*card(at='14:02:11')), mail(*card(at='14:02:12'))), ['entry', 'entry'])
        self.assertEqual(self.count('ledger.entries'), 4)

    def test_one_payment_told_twice_is_one(self):
        self.assertEqual(self.file(mail(*upi()), mail(*upi())), ['entry', 'repeat'])
        self.assertEqual(self.file(mail(*card()), mail(*card())), ['entry', 'repeat'])
        self.assertEqual((self.count('ledger.entries'), self.count('ledger.evidence')), (2, 4))

    def test_the_same_message_in_two_folders(self):
        raw = mail(*upi(), message_id='<same@example.test>')
        self.assertEqual(self.file(raw, raw), ['entry', 'repeat'])
        self.assertEqual(self.count('ledger.evidence'), 1)

    def test_fake_bank_mail_is_never_recorded(self):
        self.assertEqual(self.file(mail(*upi(), checks=BAD)), ['suspicious'])
        self.assertEqual(self.count('ledger.entries'), 0)

    def test_fake_copy_first_does_not_hide_the_real_one(self):
        self.assertEqual(self.file(mail(*upi(), checks=BAD, message_id='<a@example.test>'), mail(*upi(), message_id='<a@example.test>')),
                         ['suspicious', 'entry'])

    def test_card_bill_payment_is_not_spending(self):
        self.file(mail('View: Account update for your HDFC Bank A/c', 'Dear Customer,\nThis is to inform you that an amount of Rs. 9,000.00 has '
                       'been debited from your Account number XX1111 for Credit Card Payment done using HDFC Bank Online Banking.'))
        self.assertEqual([l['name'] for l in self.lines()], ['HDFC savings', 'Moves to match'])

    def test_foreign_purchase_waits_for_rupees(self):
        self.assertEqual(self.file(mail(*card(amount='20.00', currency='USD'))), ['entry'])
        self.assertEqual(self.count('ledger.postings'), 0)
        self.assertEqual(self.db.execute('SELECT foreign_minor,foreign_currency FROM ledger.entries').fetchone(),
                         dict(foreign_minor=2000, foreign_currency='USD'))

    def test_an_unknown_account_is_added_once(self):
        self.assertEqual(self.file(mail(*upi(last4='9999')), mail(*upi(last4='9999', ref='600000000002'))), ['entry', 'entry'])
        added = self.db.execute("SELECT name,kind FROM ledger.accounts WHERE added_by='email'").fetchall()
        self.assertEqual(added, [{'name': 'HDFC Bank account 9999', 'kind': 'bank'}])

    def test_nothing_is_added_for_mail_that_was_not_checked(self):
        self.assertEqual(self.file(mail(*upi(last4='9999'), checks=BAD), mail(*upi(last4='9999'), checks=None)), ['suspicious', 'needs_look'])
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM ledger.accounts WHERE added_by='email'").fetchone()['n'], 0)

    def test_the_other_persons_account_is_not_used(self):
        self.assertEqual(self.file(mail(*upi(last4='4444')), person=self.asha), ['entry'])
        owner = self.db.execute('SELECT a.person_id FROM ledger.postings p JOIN ledger.accounts a ON a.id=p.account_id').fetchone()['person_id']
        self.assertEqual(owner, self.asha)

    def test_known_payee_gets_name_and_category(self):
        food = self.db.execute("INSERT INTO ledger.categories(name,kind,person_id) VALUES ('Food','spending',%s) RETURNING id", (self.asha,)).fetchone()
        payee = self.db.execute('INSERT INTO ledger.payees(person_id,name,category_id) VALUES (%s,%s,%s) RETURNING id',
                                (self.asha, 'Shop One', food['id'])).fetchone()['id']
        self.db.execute("INSERT INTO ledger.payee_keys VALUES (%s,'upi:shop.one@okbank',%s)", (self.asha, payee))
        self.file(mail(*upi()))
        self.assertEqual([l['name'] for l in self.lines()], ['HDFC savings', 'Food'])

    def test_a_crash_midway_leaves_nothing_and_the_next_run_files_it(self):
        email = self.receive(mail(*upi()))
        with mock.patch.object(books, 'add_evidence', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            worker.once(self.worker)
        self.assertEqual((self.count('ledger.entries'), self.result(email)), (0, None))
        worker.once(self.worker)
        self.assertEqual(self.count('ledger.entries'), 1)

    def test_an_email_that_breaks_the_program_is_put_aside(self):
        with mock.patch.object(books, 'write', side_effect=RuntimeError):
            self.assertEqual(self.file(mail(*upi())), ['needs_look'])
        self.assertEqual(worker.once(self.worker), {})

    def test_mail_arriving_out_of_order_keeps_the_payment_day(self):
        self.file(mail(*upi(day='05-12-26', ref='600000000009'), when=datetime(2026, 12, 7, 9, 0, tzinfo=IST)),
                  mail(*upi(day='03-12-26', ref='600000000008'), when=datetime(2026, 12, 3, 9, 0, tzinfo=IST)))
        self.assertEqual({str(l['happened_on']) for l in self.lines()}, {'2026-12-05', '2026-12-03'})


class Rules(DatabaseCase):
    """The database refuses bad records whatever the program does."""
    def entry(self, db, *paise):
        entry = db.execute("INSERT INTO ledger.entries(person_id,happened_on,kind,source) VALUES (%s,'2026-12-05','purchase','person') RETURNING id",
                           (self.asha,)).fetchone()['id']
        category = db.execute("SELECT id FROM ledger.categories WHERE name='To sort'").fetchone()['id']
        for index, value in enumerate(paise):
            db.execute('INSERT INTO ledger.postings(entry_id,person_id,account_id,category_id,paise) VALUES (%s,%s,%s,%s,%s)',
                       (entry, self.asha, None if index else self.accounts[self.asha, '1111'], category if index else None, value))
        return entry

    def test_unbalanced_or_empty_entries_are_refused(self):
        for paise in ((-100, 99), (-100,), ()):
            with self.subTest(paise), self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
                self.entry(self.db, *paise)
        with self.db.transaction():
            entry = self.entry(self.db, -100, 60, 40)
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.db.execute('DELETE FROM ledger.postings WHERE entry_id=%s AND paise=40', (entry,))

    def test_an_entry_cannot_use_the_other_persons_account(self):
        with self.assertRaises(psycopg.errors.ForeignKeyViolation), self.db.transaction():
            entry = self.entry(self.db, -100, 100)
            self.db.execute('UPDATE ledger.postings SET account_id=%s WHERE entry_id=%s AND account_id IS NOT NULL',
                            (self.accounts[self.ravi, '4444'], entry))

    def test_the_history_shows_tampering(self):
        for number in range(4):
            database.record(self.db, self.asha, 'test', 'thing', number, value=number)
        check = lambda: self.db.execute('SELECT ledger.audit_break() AS id').fetchone()['id']
        self.assertIsNone(check())
        middle = self.db.execute("SELECT id FROM ledger.audit WHERE target='2'").fetchone()['id']
        self.db.execute("""UPDATE ledger.audit SET detail='{"value": 9}' WHERE id=%s""", (middle,))
        self.assertEqual(check(), middle)
        self.db.execute("""UPDATE ledger.audit SET detail='{"value": 2}' WHERE id=%s""", (middle,))
        self.assertIsNone(check())
        self.db.execute('DELETE FROM ledger.audit WHERE id=%s', (middle,))
        self.assertIsNotNone(check())

    def test_service_logins_can_do_only_their_own_work(self):
        reader, web, filer = self.role('reader'), self.role('web'), self.role('worker')
        for db, statement in ((web, 'SELECT * FROM mailroom.logins'), (web, 'SELECT * FROM imap_receiver.emails'),
                              (web, 'DELETE FROM ledger.entries'), (web, "UPDATE ledger.audit SET actor='x'"),
                              (web, 'DELETE FROM ledger.audit'), (filer, 'SELECT * FROM mailroom.logins'), (filer, 'DELETE FROM ledger.entries'),
                              (filer, 'SELECT password_hash FROM ledger.people'), (filer, 'UPDATE imap_receiver.emails SET subject=NULL'),
                              (reader, 'SELECT * FROM ledger.entries'), (reader, "UPDATE mailroom.logins SET sealed=''"),
                              (reader, 'SELECT * FROM ledger.people')):
            with self.subTest(statement), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute(statement)
