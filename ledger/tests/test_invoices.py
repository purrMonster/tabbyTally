"""PDF invoices: read safely, matched to payments, shown with what is missing, and only to their owner."""
from datetime import datetime, timedelta
import time
from unittest import mock

from tabby_ledger import database, invoices, matching, shops, worker
from .support import IST, mail, pdf, upi, with_files
from .test_matching import READ, SHOP, order
from .test_api import WebCase

AT = datetime(2026, 12, 5, 14, 5, tzinfo=IST)
BILL = ('Tax Invoice', ('Item', 'Price'), ('Dal', '400.00'), ('Sub Total', '400.00'), ('Total GST', '50.00'), ('Grand Total', '450.00'))
MONTH = '/api/invoices?month=2026-12'


def invoice(*files, sender='noreply@swiggy.in', name='Swiggy', subject='Your invoice', body='The invoice is attached.', when=AT, passed=True):
    return with_files(order(sender=sender, name=name, subject=subject, body=body, when=when, passed=passed), *files)


class Invoices(WebCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        self.eating = self.asha_app.post('/api/categories', json={'name': 'Eating out', 'kind': 'spending'}).json()['id']

    def allow(self, pattern, name):
        with database.acting_as(self.db, self.asha):
            self.db.execute('SELECT mailroom.set_sender(%s,%s,true)', (pattern, name))
        self.db.execute('UPDATE mailroom.look_backs SET done_at=now()')

    def go(self, *mails, person=None):
        ids = self.file(*mails, person=person)
        while invoices.once(self.worker) is not None:
            pass
        return ids, matching.run(self.worker)

    def page(self, app=None):
        return (app or self.asha_app).get(MONTH).json()

    def files(self):
        return self.db.execute('SELECT name,state,amounts FROM ledger.invoice_files ORDER BY name').fetchall()

    def test_a_pdf_names_the_payment(self):
        ids, found = self.go(mail(*upi(**SHOP)), invoice(('Invoice 7.pdf', pdf(*BILL))))
        self.assertEqual(found, {'receipts': 1})
        self.assertEqual(self.files(), [dict(name='Invoice 7.pdf', state='read', amounts=[45000])])
        page = self.page()
        self.assertEqual([(i['shop'], i['paid'], i['paid_on'], [f['name'] for f in i['files']]) for i in page['invoices']], [('Swiggy', -45000, '2026-12-05', ['Invoice 7.pdf'])])
        self.assertEqual(page['payments'], [])
        entry = self.asha_app.get('/api/entries/' + page['invoices'][0]['entry_id']).json()
        self.assertEqual((entry['entry']['payee'], entry['entry']['category']), ('Swiggy', 'Eating out'))
        self.assertEqual([f['name'] for p in entry['proof'] for f in p.get('files', [])], ['Invoice 7.pdf'])
        self.assertEqual(self.result(ids[1])['reason'], 'receipt')

    def test_the_file_is_for_its_owner_only_and_always_a_download(self):
        data = pdf(*BILL)
        ids, _ = self.go(invoice(('../बिल "1".pdf', data)))
        file = self.page()['invoices'][0]['files'][0]
        path = f"/api/invoices/{ids[0]}/files/{file['sha256']}"
        got = self.asha_app.get(path)
        self.assertEqual((got.status_code, got.content, got.headers['content-type'], got.headers['x-content-type-options']), (200, data, 'application/pdf', 'nosniff'))
        self.assertTrue(got.headers['content-disposition'].startswith('attachment; filename="'))
        self.assertEqual([self.ravi_app.get(path).status_code, self.browser().get(path).status_code, self.asha_app.get(path[:-1] + 'x').status_code], [404, 401, 404])
        for method, end, body in (('get', 'choices', None), ('post', 'payment', {'entry_id': ids[0]}), ('post', 'hidden', {'hidden': True})):
            self.assertEqual(self.ravi_app.request(method, f'/api/invoices/{ids[0]}/{end}', json=body).status_code, 404, end)
        self.assertEqual(self.page(self.ravi_app), dict(invoices=[], aside=[], payments=[]))

    def test_what_is_never_opened(self):
        with mock.patch.object(invoices, 'text_of', side_effect=AssertionError('opened')):
            self.go(invoice(('statement.pdf', pdf(*BILL)), sender='statements@hdfcbank.bank.in', name='HDFC Bank'),
                    invoice(('fake.pdf', pdf(*BILL)), passed=False))
        self.assertEqual([f['state'] for f in self.files()], ['not_for_reading'] * 2)
        self.assertEqual(self.page()['invoices'], [])

    def test_files_that_cannot_be_read(self):
        self.go(invoice(('a.pdf', pdf(*BILL, password='secret')), when=AT), invoice(('b.pdf', b'%PDF-1.4 broken'), when=AT + timedelta(hours=1)),
                invoice(('c.pdf', pdf('Hello')), when=AT + timedelta(hours=2)), invoice(('d.pdf', b'MZ not a pdf'), when=AT + timedelta(hours=3)))
        self.assertEqual([f['state'] for f in self.files()], ['locked', 'unreadable', 'no_total', 'unreadable'])
        # They are called invoices, so they are listed, and the person can say which payment it was.
        self.assertEqual([(i['amounts'], i['entry_id']) for i in self.page()['invoices']], [([], None)] * 4)
        with mock.patch.object(invoices, 'BIGGEST', 10):
            self.assertEqual(invoices.text_of(pdf(*BILL)), ('too_big', []))

    def test_a_pdf_that_opens_without_a_password_or_takes_forever(self):
        from io import BytesIO
        from pypdf import PdfWriter
        writer, out = PdfWriter(clone_from=BytesIO(pdf(*BILL))), BytesIO()
        writer.encrypt('', 'owner only', algorithm='AES-256')
        writer.write(out)
        self.assertEqual(invoices.text_of(out.getvalue())[0], 'read')
        started = time.monotonic()
        with mock.patch.object(invoices, 'SECONDS', 0.01):
            self.assertEqual(invoices.text_of(pdf(*BILL)), ('unreadable', []))
        self.assertLess(time.monotonic() - started, 5)

    def test_one_payment_over_two_invoices(self):
        self.assertEqual(self.go(mail(*upi(**SHOP)), invoice(('food.pdf', pdf('Invoice', ('Invoice Total', '404.00'))), ('delivery.pdf', pdf('Invoice', ('Invoice Total', '46.00')))))[1],
                         {'receipts': 1})

    def test_an_invoice_that_follows_its_order_joins_the_same_payment(self):
        self.assertEqual(self.go(mail(*upi(**SHOP)), order())[1], {'receipts': 1})
        self.assertEqual(self.go(invoice(('later.pdf', pdf(*BILL)), when=AT + timedelta(days=1)))[1], {'receipts': 1})
        page = self.page()
        self.assertEqual(len({i['entry_id'] for i in page['invoices']}), 1)
        self.assertEqual((len(page['invoices']), self.count('ledger.entries'), matching.run(self.worker)), (2, 1, {}))

    def test_a_bill_is_paid_later(self):
        self.allow('lamps.example', 'Lamp Power')
        bill = lambda when: invoice(('bill.pdf', pdf('Electricity bill', 'Due date: 20-12-2026', ('Amount payable', 'Rs. 450'))), sender='bills@lamps.example', name='Lamp Power', subject='Your bill', when=when)
        paid = mail(*upi(payee='lamp.power@okbank (LAMP POWER)'))
        self.assertEqual(self.go(bill(AT - timedelta(days=40)), paid)[1], {})
        ids, found = self.go(bill(AT - timedelta(days=12)))
        self.assertEqual(found, {'receipts': 1})
        self.assertEqual((self.result(ids[0])['result'], self.result(ids[0])['reason']), ('set_aside', 'receipt'))
        self.assertEqual(self.shown_payee(), 'Lamp Power')

    def shown_payee(self):
        return self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['payee']

    @mock.patch.object(matching, 'sort_named', return_value=0)  # about the emails alone
    def test_not_a_bill_and_a_much_later_payment_do_not_match(self, _):
        self.assertEqual(self.go(invoice(('i.pdf', pdf(*BILL)), when=AT - timedelta(days=12)), mail(*upi(**SHOP)))[1], {})
        self.assertEqual(self.go(invoice(('i.pdf', pdf(*BILL)), subject='Refund for your order'))[1], {})

    def test_the_person_links_an_invoice_and_can_take_it_off(self):
        ids, _ = self.go(mail(*upi(payee='someone@okbank (A PERSON)')), mail(*upi('70.00', 'other@okbank (OTHER)', ref='600000000002')), invoice(('i.pdf', pdf(*BILL)), when=AT + timedelta(days=2)))
        page = self.page()
        self.assertEqual((len(page['payments']), page['invoices'][0]['entry_id']), (2, None))
        choices = self.asha_app.get(f'/api/invoices/{ids[2]}/choices').json()
        self.assertEqual([c['paise'] for c in choices], [-45000, -7000])
        link = lambda entry: self.asha_app.post(f'/api/invoices/{ids[2]}/payment', json={'entry_id': entry}).status_code
        self.assertEqual([link(ids[0]), link(choices[0]['id']), link(choices[1]['id'])], [400, 200, 400])
        self.assertEqual(matching.run(self.worker), {'receipts': 1})  # now named and sorted
        page = self.page()
        self.assertEqual((len(page['payments']), page['invoices'][0]['payee']), (1, 'Swiggy'))
        self.assertEqual(self.asha_app.post(f"/api/entries/{choices[0]['id']}/not-this-email", json={'email_id': ids[2]}).status_code, 200)
        self.assertEqual((matching.run(self.worker), self.page()['invoices'][0]['entry_id']), ({}, None))
        self.assertEqual(link(choices[1]['id']), 200)
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])

    @mock.patch.object(matching, 'sort_named', return_value=0)  # about the emails alone
    def test_what_is_not_an_invoice_is_put_aside_and_never_matched(self, _):
        ids, _ = self.go(invoice(('i.pdf', pdf(*BILL))))
        hide = lambda hidden: self.asha_app.post(f'/api/invoices/{ids[0]}/hidden', json={'hidden': hidden}).status_code
        self.assertEqual(hide(True), 200)
        self.assertEqual((self.page()['invoices'], len(self.page()['aside'])), ([], 1))
        self.assertEqual(self.go(mail(*upi(**SHOP)))[1], {})
        self.assertEqual((hide(False), matching.run(self.worker), hide(True)), (200, {'receipts': 1}, 404))

    def test_emails_from_before_and_a_second_reading(self):
        """Stored and filed by the version before, which knew nothing of PDFs."""
        self.allow('lamps.example', 'Lamp Power')
        ids = self.file(mail(*upi(**SHOP)), invoice(('i.pdf', pdf(*BILL))), invoice(('b.pdf', pdf('Bill', ('Amount payable', 'Rs. 99'))), sender='bills@lamps.example', name='Lamp Power', subject='Your bill'))
        self.db.execute("UPDATE ledger.email_results SET rules_version='reading-v2+x' WHERE email_id<>%s", (ids[0],))
        self.db.execute("UPDATE ledger.email_results SET result='needs_look',reason='format_not_known' WHERE email_id=%s", (ids[2],))
        for _ in range(2):
            worker.catch_up(self.worker)
            worker.once(self.worker)
            self.go()
            self.assertEqual([self.result(i)['reason'] for i in ids[1:]], ['receipt'] * 2)
            self.db.execute("DELETE FROM ledger.email_results WHERE result='set_aside'")  # as when a new account number is typed
        self.assertEqual((self.count('ledger.receipts'), self.count('ledger.invoice_files'), len([i for i in self.page()['invoices'] if i['entry_id']])), (2, 2, 1))

    def test_a_purge_takes_the_files_along(self):
        self.go(mail(*upi(**SHOP)), invoice(('i.pdf', pdf(*BILL))))
        with database.acting_as(self.db, self.asha):
            self.db.execute('SELECT mailroom.purge(%s)', (self.box[self.asha],))
        self.assertEqual([self.count(t) for t in ('ledger.receipts', 'ledger.invoice_files', 'ledger.entries')], [0, 0, 0])

    def test_one_bad_email_does_not_stop_the_others(self):
        self.file(invoice(('i.pdf', pdf(*BILL))), invoice(('j.pdf', pdf(*BILL)), subject='Another invoice'))
        with mock.patch.object(invoices, 'look', side_effect=ValueError), self.assertRaises(ValueError):
            invoices.once(self.worker)
        self.assertEqual((invoices.once(self.worker), invoices.once(self.worker)), (True, None))
        self.assertEqual(sorted(f['state'] for f in self.files()), ['not_for_reading', 'read'])


class Totals(WebCase):
    def test_the_final_amount(self):
        for text, wanted in (('Sub Total 400.00\nTotal GST 50.00\nGrand Total 450.00', [45000]), ('Total 1 400.00 25.00 25.00 450.00', [45000]), ('Grand Total\n₹1,234.50', [123450]),
                             ('Invoice Total (Incl. of all taxes) Rs. 450', [45000]), ('Total amount before tax 400.00\nAmount Payable: INR 450.00', [45000]),
                             ('Total items 4\nTotal savings 80.00', []), ('Amount due 0.00\nTotal paid 450.00 Amount saved 50.00', [45000]), ('Total 450', []), ('GST 18.00%', []),
                             ('Previous total 99.00\nNet Payable Rs 100.00', [10000])):
            self.assertEqual(shops.invoice_totals(text), wanted, text)
