"""Bank statements. Every name, number and amount here is made up; only the layouts are the banks'."""
import base64
from datetime import datetime

from tabby_ledger import matching, people, pings, statements, worker
from .support import IST, card, mail, pdf, upi, with_files
from .test_api import WebCase
from .test_corrections import hidden
from .test_matching import READ


def money(paise):
    return f'{abs(paise) / 100:,.2f}'


def card_file(*rows, last4='2222', before=0, date='21/12/2026'):
    """(day, text, rupees), and money that came in is positive."""
    lines = [(d, t, round(r * 100)) for d, t, r in rows]
    paid, spent = sum(p for *_, p in lines if p > 0), -sum(p for *_, p in lines if p < 0)
    return '\n'.join([f'Card No: 4000 00XX XXXX {last4} ', f'Statement Date~|~{date} ', 'Transaction type~|~Name~|~DATE~|~Description~|~AMT~|~Debit / Credit ',
                      *(f'Domestic~|~ASHA~|~{d}~|~{t}~|~{money(p)}~|~{"Cr" if p > 0 else ""} ' for d, t, p in lines),
                      'Opening Bal~|~-~|~Payment / Credit~|~+~|~Purchases / Debits~|~+~|~Finance Charges~|~=~|~Total Dues ',
                      f'{money(before)}~|~-~|~{money(paid)}~|~+~|~{money(spent)}~|~+~|~0.00~|~=~|~{money(before - paid + spent)} ', 'Opening Balance~|~Earned ', '10~|~20 '])


def account_file(*rows, last4='1111', opening=1000000, first='01/12/2026', last='31/12/2026'):
    out, balance = ['HDFC BANK Ltd.                Page No .: 1', f'Account No : 5010000000{last4}   OTHER', f'Statement From : {first}  To : {last}', '--------', 'Date  Narration  Withdrawal Amt.  Deposit Amt.  Closing Balance'], opening
    for day, text, ref, rupees in rows:
        balance += round(rupees * 100)
        cells = (money(rupees * 100), '') if rupees < 0 else ('', money(rupees * 100))
        out.append(f'{day}  {text[:40]:40}  {ref:>16}  {day}  {cells[0]:>18}  {cells[1]:>18}  {money(balance):>18}')
        out += [f'{"":10}{text[n:n + 40]}' for n in range(40, len(text), 40)]
    out += ['', 'STATEMENT SUMMARY', 'Opening Balance   Debits   Credits   Closing Bal', f'{money(opening)}  1.00  1.00  {money(balance)}']
    return '\r\n'.join(out)


def icici_file(first=None, cards=('4000XXXXXXXX3333',)):
    """With `first`, the letter for 1, amounts are shown in letters and there is a hidden copy with other amounts."""
    shown = lambda text: text.translate(str.maketrans('1234567890', ''.join(chr(ord(first) + n) for n in range(10)))) if first else text
    rows = lambda one, two, three: (f'05/12/2026 11111111111 UPI-600000000001-SHOPS ON E\nLIMITED IN\n4 {one}\n' + cards[-1] + f'\n06/12/2026 22222222222 BBPS Payment received 0 {two} CR\n'
                                    f'07/12/2026 33333333333 FAR SHOP 2 3.50 USD {three}\n')
    return ('ICICI Bank Credit Card\n' + '\n'.join(cards[:-1] or cards) + '\n' + (rows('375.00', '83.33', '25.00') if first else '') + rows(shown('450.00'), shown('100.00'), shown('1,030.00'))
            + 'Credit Limit (Including cash) Available Credit (Including cash) Cash Limit Available Cash\n' + ' '.join('`' + shown(a) for a in ('50,000.00', '48,520.00', '5,000.00', '5,000.00'))
            + '\nStatement period : November 29, 2026 to December 28, 2026\nPrevious Balance Purchases / Charges Cash Advances Payments / Credits\n'
            + ' '.join('`' + shown(a) for a in ('100.00', '1,480.00', '0.00', '100.00')) + '\n1 Credit Limit 26,000.00\n')


class Layouts(WebCase):
    def read(self, text):
        found = statements.read(text)
        return found, [(str(l.day), l.paise, l.kind, l.payee) for l in found.lines]

    def test_hdfc_card_pdf(self):
        text = ('HDFC Bank Credit Cards\nCredit Card No. 400000XXXXXX2222\n22 Nov, 2026 - 21 Dec, 2026\nPREVIOUS STATEMENT DUES PAYMENTS PURCHASES FINANCE CHARGES\nC100.00 C100.00 C1,534.50 C0.00\n'
                '01/12/2026| 00:00 BPPY CC PAYMENT AB12 (Ref# ST1) + C 100.00 l\n05/12/2026| 14:02 SAMPLE STORESBENGALURU C 1,234.50 l\n06/12/2026| 10:00 FAR AWAY SHOP USD 3.50 C 300.00 l\n')
        found, lines = self.read(text)
        self.assertEqual((found.bank, found.product, found.last4, str(found.first), str(found.last), found.opening, found.closing), ('HDFC Bank', 'card', '2222', '2026-11-22', '2026-12-21', -10000, -153450))
        self.assertEqual(lines, [('2026-12-01', 10000, 'card_payment', 'BPPY CC PAYMENT AB12'), ('2026-12-05', -123450, 'purchase', 'SAMPLE STORES'), ('2026-12-06', -30000, 'purchase', 'FAR AWAY SHOP')])
        self.assertEqual((found.lines[0].moment, found.lines[1].moment, found.lines[2].foreign), (None, datetime(2026, 12, 5, 14, 2, tzinfo=IST), ('USD', 350)))
        with self.assertRaisesRegex(statements.Unread, 'Nothing was used'):
            statements.read(text.replace('1,234.50', '1,234.60'))

    def test_hdfc_card_csv(self):
        found, lines = self.read(card_file(('05/12/2026 14:02:11', 'UPI-600000000001-HOT MOMO S KITCHEN IN', -80), ('06/12/2026 00:00:00', 'EMI UPI-LAMP SELLER', -20), ('07/12/2026', 'IGST-VPS2500000000001-RATE 18.0 -29', -1),
                                           ('08/12/2026', 'OFFUS EMI,PRIN NB:01,0 0000100000001', -9), ('09/12/2026', '10% Shop CashBack', 5)))
        self.assertEqual(lines, [('2026-12-05', -8000, 'purchase', 'HOT MOMOS KITCHEN'), ('2026-12-06', -2000, 'purchase', 'LAMP SELLER'), ('2026-12-07', -100, 'fee', 'IGST'), ('2026-12-08', -900, 'loan_payment', 'OFFUS EMI,PRIN'),
                                 ('2026-12-09', 500, 'money_in', '10% Shop CashBack')])
        self.assertEqual((found.lines[0].reference, str(found.first), str(found.last)), ('600000000001', '2026-11-22', '2026-12-21'))

    def test_icici_card_in_digits_and_in_any_letters(self):
        for first in (None, 'H', 'B', 'A', 'Q'):
            found, lines = self.read(icici_file(first))
            self.assertEqual((found.last4, found.opening, found.closing), ('3333', -10000, -148000), first)
            self.assertEqual(lines, [('2026-12-05', -45000, 'purchase', 'SHOPS ONE LIMITED'), ('2026-12-06', 10000, 'card_payment', 'BBPS Payment received'), ('2026-12-07', -103000, 'purchase', 'FAR SHOP')], first)

    def test_icici_card_that_was_replaced(self):
        self.assertEqual(self.read(icici_file(cards=('4000XXXXXXXX2222', '0000XXXXXXXX1111', '4000XXXXXXXX3333')))[0].last4, '3333')

    def test_icici_card_that_does_not_add_up_is_refused(self):
        for text in (icici_file().replace('4 450.00', '4 451.00'), icici_file('B').replace('`EI,FCK.KK', '`EI,FCK.KB').replace('`FK,KKK.KK', '`FK,KKK.KB'), icici_file('H').replace('Credit Limit (', 'Limit (')):
            with self.assertRaises(statements.Unread):
                statements.read(text)

    def test_axis_card(self):
        text = ("Credit Card Number: 4000XXXXXXXX4444\nTotal Payment Due\n₹ 350.00\nOpening Balance\n₹ 100.00\n05 Dec '26 SAMPLE CAFE,GUWAHATI ₹ 350.00 Debit\n04 Dec '26 MB PAYMENT #4XYZ ₹ 100.00 Credit\n"
                'Axis Bank Sample Visa Credit Card Monthly Statement\n')
        self.assertEqual(self.read(text)[1], [('2026-12-05', -35000, 'purchase', 'SAMPLE CAFE'), ('2026-12-04', 10000, 'card_payment', 'MB PAYMENT #4XYZ')])
        with self.assertRaises(statements.Unread):
            statements.read(text.replace('₹ 100.00 Credit', '₹ 90.00 Credit'))

    def test_hdfc_account(self):
        found, lines = self.read(account_file(('01/12/26', 'UPI-HOT MOMOS-9000000417@OKBANK-OKBK0000001-600000000001-UPI', '0000600000000001', -450), ('02/12/26', 'IB FD PREMAT PRINCIPAL-50300000000001', '', 5000),
                                              ('03/12/26', 'IB BILLPAY DR-HDFC4U-400000XXXXXX2222', 'XY1', -100), ('04/12/26', '50100000000001-TPT-DECEMBER-RAVI SAMPLE', '', -70), ('05/12/26', 'NEFT CR-ABCD0000001-SAMPLE WORKS-ASHA-1', '', 90)))
        self.assertEqual(lines, [('2026-12-01', -45000, 'transfer', '9000000417@okbank (HOT MOMOS)'), ('2026-12-02', 500000, 'money_in', 'IB FD PREMAT PRINCIPAL'), ('2026-12-03', -10000, 'card_payment', 'IB BILLPAY DR-HDFC4U-400000XXXXXX2222'),
                                 ('2026-12-04', -7000, 'transfer', 'RAVI SAMPLE'), ('2026-12-05', 9000, 'money_in', 'SAMPLE WORKS')])
        self.assertEqual((found.opening, found.closing), (1000000, 1447000))
        with self.assertRaisesRegex(statements.Unread, 'does not follow'):
            statements.read(account_file(('01/12/26', 'A', '', -450), ('02/12/26', 'B', '', -20)).replace('9,530.00', '9,531.00', 1))

    def test_axis_account_has_its_headings_exchanged(self):
        text = ('Statement of Account No - 900000000004444 for the period (From : 01-12-2026 To : 31-12-2026)\n\nTran Date,CHQNO,PARTICULARS,DR,CR,BAL,SOL\n01-12-2026,-,UPI/P2M/600000000001/SHOP, ONE/UPI/BANK/, ,50.00,950.00,1\n'
                '02-12-2026,-,UPI/P2A/600000000002/RAVI SAMPLE/UPI/BANK/,25.00, ,975.00,1\n')
        self.assertEqual(self.read(text)[1], [('2026-12-01', -5000, 'transfer', 'SHOP, ONE'), ('2026-12-02', 2500, 'money_in', 'RAVI SAMPLE')])

    def test_anything_else(self):
        for text in ('', 'Dear Customer', 'HDFC Bank Credit Card', 'a~|~b', 'ICICI Bank Credit Card', 'Statement of Account No - 1\nTran Date,CHQNO'):
            with self.assertRaises(statements.Unread):
                statements.read(text)


class Used(WebCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        people.start_categories(self.db)
        people.tidy(self.db)
        matching.NAMES.clear()

    def send(self, path, text, status=200, app=None, password='', **more):
        data = text if isinstance(text, bytes) else text.encode()
        got = (app or self.asha_app).post('/api/statements' + path, json=dict(name='december.txt', data=base64.b64encode(data).decode(), password=password, **more))
        self.assertEqual(got.status_code, status, got.text)
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        return got.json()

    def use(self, text, **more):
        done = self.send('', text, **more)
        return done['added'], done['found'], done['completed']

    def entries(self, month='2026-12', app=None):
        return sorted((e for e in (app or self.asha_app).get(f'/api/entries?month={month}').json()['entries'] if e['state'] != 'removed'), key=lambda e: (e['paise'] or 0))

    def undo(self, status=200):
        latest = self.db.execute('SELECT id FROM ledger.statements ORDER BY added_at DESC LIMIT 1').fetchone()['id']
        got = self.asha_app.post(f'/api/statements/{latest}/undo', json={})
        self.assertEqual(got.status_code, status, got.text)
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])

    def test_it_confirms_names_and_adds(self):
        self.file(mail(*card()), mail(*hidden('80.00', '********payu@hdfcbank', '600000000003')), mail(*card('55.00', 'NOT YET BILLED', day='04 Dec, 2026')))
        text = card_file(('05/12/2026 14:02:11', 'SAMPLE STORES BENGALURU', -1234.5), ('06/12/2026', 'UPI-600000000003-NETFLIX PAY IN', -80), ('07/12/2026', 'YEARLY FEE', -500))
        before = self.count('ledger.audit')
        look = self.send('/look', text)
        self.assertEqual((look['found'], look['named'], look['completed'], look['known'], look['already'], look['account']['name']), (2, 1, 0, 0, False, self.entries()[0]['account']))
        self.assertEqual(([(n['payee'], n['paise']) for n in look['new']], [(e['payee'], e['paise']) for e in look['extra']]), ([('YEARLY FEE', -50000)], [('NOT YET BILLED', -5500)]))
        self.assertEqual((self.count('ledger.audit'), self.count('ledger.statements')), (before, 0))
        self.assertEqual(self.use(text), (1, 2, 0))
        self.assertEqual([(e['paise'], e['payee'], e['state']) for e in self.entries()], [(-123450, 'SAMPLE STORES', 'confirmed'), (-50000, 'YEARLY FEE', 'confirmed'), (-8000, 'NETFLIX PAY', 'confirmed'), (-5500, 'NOT YET BILLED', 'seen')])
        # The name is good enough to sort by, stays when the worker starts again, and is remembered.
        self.asha_app.patch('/api/entries/' + self.entries()[2]['id'], json=dict(payee='Netflix', category_id=self.category('Entertainment'), remember=True))
        worker.catch_up(self.worker)
        self.assertEqual(self.entries()[2]['payee'], 'Netflix')
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM ledger.payee_keys WHERE key='name:NETFLIXPAY'").fetchone()['n'], 1)
        self.send('', text, status=400)
        listed = self.asha_app.get('/api/statements').json()
        self.assertEqual([(s['lines'], s['added']) for s in listed['statements']], [(3, 1)])
        # Nothing of the file but its lines is there.
        self.assertNotIn('Statement Date', str(self.db.execute('SELECT * FROM ledger.statements').fetchall()))

    def test_two_statements_with_the_same_days(self):
        day = lambda n: (f'0{n}/12/26', f'UPI-SHOP {n}-SHOP{n}@OKBANK-OKBK0000001-60000000000{n}-UPI', '', -10)
        self.assertEqual(self.use(account_file(day(1), day(2))), (2, 0, 0))
        look = self.send('/look', account_file(day(2), day(3), opening=900000))
        self.assertEqual((look['known'], len(look['new']), look['extra']), (1, 1, []))
        self.assertEqual(self.use(account_file(day(2), day(3), opening=900000)), (1, 1, 0))
        self.assertEqual(len(self.entries()), 3)
        self.undo()
        self.assertEqual(([e['payee'] for e in self.entries()], {e['state'] for e in self.entries()}), (['SHOP 2', 'SHOP 1'], {'confirmed'}))
        self.undo()
        self.assertEqual(self.entries(), [])

    def test_equal_payments_stay_as_many_as_the_bank_says(self):
        self.file(mail(*upi('20.00', ref='600000000001')), mail(*upi('20.00', ref='600000000002')))
        line = lambda n: ('05/12/26', f'UPI-SHOP ONE-SHOP.ONE@OKBANK-OKBK0000001-60000000000{n}-UPI', '', -20)
        self.assertEqual(self.use(account_file(line(1), line(2), line(3))), (1, 2, 0))
        self.assertEqual(len(self.entries()), 3)

    def test_different_numbers_are_different_payments(self):
        self.file(mail(*upi('20.00', ref='600000000001')))
        self.assertEqual(self.use(account_file(('05/12/26', 'UPI-SHOP TWO-SHOP.TWO@OKBANK-OKBK0000001-600000000002-UPI', '', -20))), (1, 0, 0))

    def test_an_alert_that_comes_later_adds_nothing(self):
        self.use(account_file(('05/12/26', 'UPI-SHOP ONE-SHOP.ONE@OKBANK-OKBK0000001-600000000001-UPI', '', -450)))
        email, other = self.file(mail(*upi()), mail(*upi(ref='600000000009')))
        self.assertEqual((self.result(email)['result'], self.result(other)['result'], len(self.entries())), ('repeat', 'entry', 2))
        # The email vouches for it now, so taking the statement back leaves it.
        self.undo()
        self.assertEqual([e['state'] for e in self.entries()], ['seen', 'seen'])

    def test_a_payment_in_another_currency_gets_its_rupees(self):
        self.file(mail(*card('3.50', 'FAR AWAY SHOP', currency='USD', day='05 Dec, 2026')))
        text = card_file(('06/12/2026', 'FAR AWAY SHOP', -300))
        self.assertEqual(self.send('/look', text)['completed'], 1)
        self.assertEqual(self.use(text), (0, 0, 1))
        self.assertEqual([(e['paise'], e['state']) for e in self.entries()], [(-30000, 'confirmed')])
        self.undo()
        self.assertEqual([(e['paise'], e['state']) for e in self.entries()], [(None, 'seen')])

    def test_taking_it_back(self):
        self.file(mail(*hidden('80.00', '********payu@hdfcbank', '600000000003')))
        text = card_file(('05/12/2026', 'UPI-600000000003-NETFLIX PAY IN', -80), ('07/12/2026', 'YEARLY FEE', -500))
        self.use(text)
        self.undo()
        self.assertEqual([(e['payee'], e['state']) for e in self.entries()], [('********payu@hdfcbank', 'seen')])
        self.assertEqual(self.use(text), (1, 1, 0))
        # Not while somebody owes for a part of it.
        shared = self.asha_app.post(f"/api/shared/entries/{self.entries()[0]['id']}/split", json=dict(mine=25000, shares=[dict(name='Meera', paise=25000)]))
        self.assertEqual(shared.status_code, 200, shared.text)
        self.undo(400)
        self.assertEqual(len(self.entries()), 2)

    def test_a_new_card_and_the_reminders(self):
        self.db.execute('INSERT INTO ledger.ping_settings(person_id,bills,limits) VALUES (%s,true,false)', (self.asha,))
        self.assertEqual(self.use(card_file(('05/12/2026', 'SAMPLE STORES', -900), last4='7777')), (1, 0, 0))
        self.assertEqual(self.entries()[0]['account'], 'HDFC Bank card 7777')
        self.assertEqual(self.asha_app.get('/api/today').json()['bills_wanted'], 0)
        self.assertEqual(self.db.execute(f'SELECT count(*) AS n FROM ledger.entries e WHERE {pings.WANTS}').fetchone()['n'], 0)

    def test_deposits_and_monthly_numbers(self):
        self.use(account_file(('05/12/26', 'SWEEP-IN CREDIT - 50300000000001', '', 400), ('05/12/26', 'IB FD PREMAT INT PAID-50300000000001', '', 4)))
        matching.run(self.worker, datetime(2026, 12, 8, tzinfo=IST))
        self.assertEqual({e['paise']: e['category'] for e in self.entries()}, {40000: 'Moves to match', 400: 'Money in, to sort'})

    def test_locked_and_other_files(self):
        lines = ('HDFC Bank Credit Cards', 'Credit Card No. 400000XXXXXX2222', '22 Nov, 2026 - 21 Dec, 2026', 'FINANCE CHARGES', 'C0.00 C0.00 C1,234.50 C0.00', '05/12/2026| 14:02 SAMPLE STORES C 1,234.50 l')
        locked = pdf(*lines, password='sample')
        self.assertEqual((self.send('/look', locked), self.send('/look', locked, password='wrong')), ({'locked': True}, {'locked': True}))
        self.send('', locked, status=400)
        self.assertEqual(len(self.send('/look', locked, password='sample')['new']), 1)
        for data in (b'PK\x03\x04zip', b'\xd0\xcf\x11\xe0old', b'hello', b'%PDF-1.4 broken'):
            self.assertIn('error', str(self.send('/look', data, status=400)).lower().replace('detail', 'error'))
        self.assertEqual(self.asha_app.post('/api/statements/look', json=dict(data='***')).status_code, 400)

    def test_from_the_mailbox(self):
        file = pdf('HDFC Bank Credit Cards', 'Credit Card No. 400000XXXXXX2222', '22 Nov, 2026 - 21 Dec, 2026', 'FINANCE CHARGES', 'C0.00 C0.00 C1,234.50 C0.00', '05/12/2026| 14:02 SAMPLE STORES C 1,234.50 l', password='sample')

        def letter(subject, **more):
            return with_files(mail(subject, 'Dear Customer,\nYour statement is attached.', **more), ('december.pdf', file))
        good, *_ = self.file(letter('Your HDFC Bank Credit Card Statement'), letter('Your statement', sender='someone@example.test'), letter('Card Statement', checks='purelymail.com; dkim=fail; dmarc=fail'), letter('Your offer'))
        waiting = self.asha_app.get('/api/statements').json()['waiting']
        self.assertEqual([w['email_id'] for w in waiting], [good])
        self.assertEqual(self.ravi_app.get('/api/statements').json(), {'waiting': [], 'statements': []})
        ask = lambda app=self.asha_app, path='/look', **more: app.post('/api/statements' + path, json=dict(email_id=good, **more))
        self.assertEqual((ask().json(), ask(self.ravi_app).status_code), ({'locked': True}, 404))
        self.assertEqual(ask(path='', password='sample').json()['added'], 1)
        self.assertEqual(self.asha_app.get('/api/statements').json()['waiting'], [])
        self.undo()
        self.assertEqual((ask(self.ravi_app, '/skip').status_code, ask(path='/skip').status_code), (404, 200))
        self.assertEqual(self.asha_app.get('/api/statements').json(), {'waiting': [], 'statements': []})

    def test_nobody_else_sees_or_undoes_it(self):
        self.use(card_file(('05/12/2026', 'SAMPLE STORES', -900)))
        statement = self.asha_app.get('/api/statements').json()['statements'][0]['id']
        self.assertEqual(self.ravi_app.get('/api/statements').json()['statements'], [])
        self.assertEqual(self.ravi_app.post(f'/api/statements/{statement}/undo', json={}).status_code, 404)
