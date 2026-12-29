"""Names the app gave by mistake, one payment written down twice, and money that only moved."""
from datetime import datetime, timedelta

from tabby_ledger import books, corrections, matching, people, reading, shops, starting, worker
from .support import IST, card, mail, upi
from .test_api import WebCase
from .test_matching import READ, order

GATE = '********payu@hdfcbank'
QR = '*********k7wq@pty'


def hidden(amount, address, ref, day='05-12-26', last4='2222'):
    return ('❗ You have done a UPI txn. Check details!', f'Dear Customer,\nRs. {amount} has been debited from your RuPay Credit Card (ending {last4})\nPaid to {address}\nDate: {day}\n'
            f'UPI Transaction Reference Number: {ref}.\nRegards,\nHDFC Bank')


def bill(amount='18,240.00', day='02-Dec-2026'):
    good = 'purelymail.com; dkim=pass header.d=icici.bank.in; dmarc=pass header.from=icici.bank.in'
    return mail('Payment received on your ICICI Bank Credit Card.', f'Dear Customer,\nWe have received payment of INR {amount} on your ICICI Bank Credit Card account 4000 XXXX XXXX 3333 on {day}.',
                sender='alerts@icici.bank.in', checks=good, when=datetime(2026, 12, 5, 20, 0, tzinfo=IST))


class Corrected(WebCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        people.start_categories(self.db)
        people.tidy(self.db)
        matching.NAMES.clear()

    def later(self, hours=30):
        found = matching.run(self.worker, datetime(2026, 12, 5, 14, 3, tzinfo=IST) + timedelta(hours=hours))
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        return found

    def all(self):
        return self.asha_app.get('/api/entries?month=2026-12').json()['entries']

    def shown(self):
        return {-e['paise'] // 100: (e['payee'], e['category']) for e in self.all() if e['state'] != 'removed'}

    def entry(self, rupees):
        return next(e['id'] for e in self.all() if abs(e['paise']) == rupees * 100)

    def patch(self, rupees, **body):
        self.assertEqual(self.asha_app.patch('/api/entries/' + self.entry(rupees), json=body).status_code, 200)

    def test_what_a_hidden_address_still_tells(self):
        for said, keys in {GATE: [], '*******.rzp@hdfcbank': [], '*****************e.cf@axisbank': [], '**********aytm@hdfcbank': [], '*******SHOP@ybl': [], QR: ['mask:' + QR],
                           '******0417@ybl': ['mask:******0417@ybl'], '*********mple@ptybl': ['mask:*********mple@ptybl'], 'shop@okbank': ['upi:shop@okbank'],
                           'RAVI K (VPA: *****z901@okaxis)': ['mask:*****z901@okaxis', 'name:RAVIK']}.items():
            self.assertEqual(reading.payee_keys(said), keys, said)
        self.assertEqual(reading.payee_name('RAVI K (VPA: *****z901@okaxis)'), 'RAVI K')

    def test_two_shops_behind_one_payment_service_are_not_one(self):
        self.file(mail(*hidden('700.00', GATE, '600000000001')), mail(*hidden('465.00', GATE, '600000000002')), mail(*hidden('20.00', QR, '600000000003')), mail(*hidden('30.00', QR, '600000000004')))
        self.assertEqual(self.count('ledger.entries'), 4)
        self.assertTrue(self.asha_app.get('/api/entries/' + self.entry(700)).json()['hidden'])
        self.assertFalse(self.asha_app.get('/api/entries/' + self.entry(20)).json()['hidden'])
        self.patch(700, payee='Films', category_id=self.category('Entertainment'), remember=True)
        self.patch(20, payee='Tea stall', category_id=self.category('Eating out'), remember=True)
        self.later()
        self.assertEqual(self.shown(), {700: ('Films', 'Entertainment'), 465: (GATE, 'To sort'), 20: ('Tea stall', 'Eating out'), 30: ('Tea stall', 'Eating out')})

    def test_a_monthly_payment_keeps_its_number_and_is_a_payment_each_month(self):
        first, again, next_month, last = self.file(*(mail(*upi('5,000.00', day=f'05-{month}-26', ref='600000000077'), when=datetime(2026, month, 5, hour, 3, tzinfo=IST)) for month, hour in ((10, 14), (10, 15), (11, 14), (12, 14))))
        self.assertEqual([self.result(e)['result'] for e in (first, again, next_month, last)], ['entry', 'repeat', 'entry', 'entry'])
        # As 0.9 left it: every month was put to the first one.
        one = self.db.execute('SELECT entry_id FROM ledger.evidence WHERE email_id=%s', (first,)).fetchone()['entry_id']
        self.db.execute('UPDATE ledger.evidence SET entry_id=%s', (one,))
        with self.db.transaction():
            self.db.execute('DELETE FROM ledger.postings WHERE entry_id<>%s', (one,))
            self.db.execute('DELETE FROM ledger.entries WHERE id<>%s', (one,))
        self.db.execute("UPDATE ledger.email_results SET result='repeat',reason='same_payment' WHERE email_id<>%s", (first,))
        for _ in range(2):
            worker.catch_up(self.worker)
            worker.once(self.worker)
            self.assertEqual([self.result(e)['result'] for e in (first, again, next_month, last)], ['entry', 'repeat', 'entry', 'entry'])
            self.assertEqual([str(r['d']) for r in self.db.execute('SELECT happened_on AS d FROM ledger.entries ORDER BY 1').fetchall()], ['2026-10-05', '2026-11-05', '2026-12-05'])
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])

    def as_before(self):
        """What 0.9 left behind: the stars were dropped, so one shop's name went to all the others."""
        self.file(mail(*hidden('700.00', GATE, '600000000001')), mail(*hidden('465.00', GATE, '600000000002')), mail(*hidden('90.00', GATE, '600000000005')),
                  mail(*hidden('20.00', QR, '600000000003')), mail(*hidden('30.00', QR, '600000000004')), mail(*card('61.00', 'SWIGGY E COM')))
        self.patch(700, payee='Films', category_id=self.category('Entertainment'))
        self.patch(20, payee='Tea stall', category_id=self.category('Eating out'))
        films, tea = (self.db.execute('SELECT id FROM ledger.payees WHERE name=%s', (n,)).fetchone()['id'] for n in ('Films', 'Tea stall'))
        food = self.db.execute("INSERT INTO ledger.payees(person_id,name) VALUES (%s,'Swiggy') RETURNING id", (self.asha,)).fetchone()['id']
        self.db.execute('UPDATE ledger.payees SET category_id=%s WHERE id=%s', (self.category('Eating out'), tea))
        for payee, key, amounts, category in ((films, 'upi:payu@hdfcbank', (465, 90), 'Entertainment'), (tea, 'upi:k7wq@pty', (30,), 'Eating out'), (food, 'name:SWIGGYECOM', (61,), 'Eating out')):
            self.db.execute('INSERT INTO ledger.payee_keys VALUES (%s,%s,%s)', (self.asha, key, payee))
            for amount in amounts:
                with self.db.transaction():
                    self.db.execute('UPDATE ledger.entries SET payee_id=%s WHERE id=%s', (payee, self.entry(amount)))
                    matching.move_to(self.db, self.asha, self.entry(amount), self.category(category))

    def test_names_given_by_mistake_are_taken_back_and_choices_stay(self):
        self.as_before()
        self.patch(90, category_id=self.category('Pets'))
        self.assertEqual(corrections.run(self.worker), {'keys': 3, 'names': 2})
        self.later()
        self.assertEqual(self.shown(), {700: ('Films', 'Entertainment'), 465: (GATE, 'To sort'), 90: ('Films', 'Pets'), 20: ('Tea stall', 'Eating out'), 30: ('Tea stall', 'Eating out'),
                                        61: ('Swiggy Instamart', 'Groceries')})
        self.assertEqual(corrections.run(self.worker), {})
        last = self.asha_app.get('/api/entries/' + self.entry(465)).json()['history'][-1]
        self.assertEqual((last['action'], last['detail']), ('entry_corrected', {'was': 'Films', 'category': ['Entertainment', 'To sort']}))
        self.file(mail(*hidden('31.00', QR, '600000000009')))
        self.assertEqual(self.shown()[31], ('Tea stall', 'Eating out'))

    def test_a_list_confirmed_at_once_is_no_choice_about_a_wrong_name(self):
        self.as_before()
        with self.db.transaction():
            for amount in (465, 61):
                matching.move_to(self.db, self.asha, self.entry(amount), self.category('To sort'))
        body = [dict(name=name, category_id=self.category(name), payees=[payee]) for name, payee in (('Entertainment', 'films'), ('Eating out', 'swiggy'))]
        self.assertEqual(self.asha_app.post('/api/starting', json=dict(groups=body)).status_code, 200)
        self.assertEqual({self.shown()[n][1] for n in (465, 61)}, {'Entertainment', 'Eating out'})
        self.assertEqual(corrections.run(self.worker)['names'], 3)
        self.later()
        self.assertEqual((self.shown()[465], self.shown()[61]), ((GATE, 'To sort'), ('Swiggy Instamart', 'Groceries')))

    def test_hidden_shops_are_not_proposed_as_one_payee(self):
        self.file(*(mail(*hidden(f'{n}.00', GATE, f'60000000000{n}')) for n in range(1, 4)))
        shown = self.asha_app.get('/api/starting').json()
        self.assertEqual((shown['nameless'], shown['unplaced']), (3, []))

    def test_instamart(self):
        for said, shop in {'SWIGGY E COM': 'Swiggy Instamart', 'SWIGGY PVT LTD E COM': 'Swiggy Instamart', 'SWIGGY INSTA MART E': 'Swiggy Instamart', 'SWIGGY PVT LTD GROCE': 'Swiggy Instamart',
                           'SWIGGY INSTAMART PRIVA': 'Swiggy Instamart', 'SWIGGY FOOD': 'Swiggy', 'SWIGGY PVT LTD FOO': 'Swiggy', 'SWIGGY': 'Swiggy', 'SWIGGY ADD MONEY': None}.items():
            found = shops.said_by_bank(said)
            self.assertEqual(found and found[0], shop, said)
        self.file(mail(*card('640.00', 'SWIGGY E COM')), order(sender='noreply@instamart.in', name='', subject='Your Instamart order was successfully delivered',
                  body='Order Summary\nItem Bill\n₹625.00\nHandling Fee\n₹15.00\nGrand Total\n₹640.00'))
        self.assertEqual((self.later(), self.shown()), ({'receipts': 1}, {640: ('Swiggy Instamart', 'Groceries')}))

    def test_instamart_needs_no_wait_and_its_email_still_joins(self):
        self.file(mail(*card('640.00', 'Swiggy Instamart')), mail(*card('210.00', 'SWIGGY FOOD')))
        self.assertEqual((self.later(0), self.shown()), ({'names': 1}, {640: ('Swiggy Instamart', 'Groceries'), 210: ('SWIGGY FOOD', 'To sort')}))
        self.file(order(sender='noreply@instamart.in', name='', subject='Your Instamart order was successfully delivered',
                        body='Order Summary\nItem Bill\n₹625.00\nHandling Fee\n₹15.00\nGrand Total\n₹640.00'))
        self.assertEqual((self.later(1), self.shown()[640]), ({'receipts': 1}, ('Swiggy Instamart', 'Groceries')))

    def test_a_card_bill_is_not_spending_even_days_later_and_through_a_service(self):
        self.file(mail(*upi('18,240.00', 'cred.club@axisb (Axis Bank)', day='01-12-26')), bill())
        self.assertEqual((self.later(), {c for _, c in self.shown().values()}), ({'moves': 1}, {books.MOVES}))
        self.assertEqual(self.asha_app.get('/api/today').status_code, 200)
        self.asha_app.post(f'/api/entries/{self.all()[-1]["id"]}/not-a-transfer')
        self.assertEqual(self.later(), {})

    def test_a_round_amount_or_two_that_fit_are_left_alone(self):
        self.file(mail(*upi('5,000.00', 'ravi@okbank (RAVI K)', day='02-12-26')), bill('5,000.00'))
        self.assertEqual(self.later(), {})
        self.file(mail(*upi('18,240.00', 'a@okbank (A SHOP)', day='01-12-26', ref='600000000002')), mail(*upi('18,240.00', 'b@okbank (B SHOP)', day='02-12-26', ref='600000000003')), bill())
        self.assertEqual(self.later(), {})

    def test_money_put_into_funds_is_not_spent(self):
        self.file(mail(*upi('5,000.00', 'icclmf@okbank (INDIAN CLEARING CORP/1234)')))
        self.assertEqual((self.later(), self.shown()[5000][1]), ({'names': 1}, 'Investments'))
        self.assertEqual(self.asha_app.get('/api/entries?month=2026-12').json()['totals']['spent'], 0)
        self.assertEqual(self.count('ledger.categories WHERE person_id IS NULL'), 5)
        people.tidy(self.db)
        self.assertEqual(self.count('ledger.categories WHERE person_id IS NULL'), 5)

    def test_a_transfer_to_yourself_is_not_spent(self):
        letter = lambda n, name='Asha Rao Sample': mail('Your statement', f'Dear {name},\nNews about your account {n}.')
        self.file(mail(*upi('4,900.00', 'asha@okbank (ASHA RAO SAMPLE)')), mail(*upi('70.00', 'x@okbank (ASHA RAO)', ref='600000000002')), letter(1), letter(2, 'Ravi Somebody Else'))
        self.assertEqual(self.later(), {})  # one letter is not enough
        self.file(letter(3, 'Mr./ Ms. ASHA RAO SAMPLE'))
        matching.NAMES.clear()
        self.assertEqual((self.later(), self.shown()), ({'names': 1}, {4900: ('ASHA RAO SAMPLE', books.MOVES), 70: ('ASHA RAO', 'To sort')}))

    def write(self, payee='Lamp shop', amount='1999', day='2026-12-05', **more):
        body = dict(account_id=str(self.accounts[self.asha, '2222']), direction='debit', amount=amount, day=day, payee=payee, category_id=self.category('Shopping'), note='for the desk')
        return self.asha_app.post('/api/entries', json=body | more).json()['id']

    def doubles(self):
        return [(d['keep']['id'], d['drop']['id']) for d in self.asha_app.get('/api/today').json()['doubles']]

    def test_one_payment_written_twice_is_asked_about_and_joined(self):
        self.file(mail(*hidden('1,999.00', '*********payu@axisbank', '600000000001')))
        bank, mine = self.entry(1999), self.write()
        self.assertEqual(self.doubles(), [(bank, mine)])
        pair = dict(keep=bank, drop=mine)
        self.assertEqual(self.ravi_app.post('/api/doubles/same', json=pair).status_code, 400)
        self.assertEqual(self.asha_app.post('/api/doubles/same', json=dict(keep=mine, drop=bank)).status_code, 400)
        self.assertEqual(self.asha_app.post('/api/doubles/same', json=pair).status_code, 200)
        self.assertEqual((self.shown(), self.doubles()), ({1999: ('Lamp shop', 'Shopping')}, []))
        self.assertEqual(self.asha_app.get('/api/entries/' + bank).json()['entry']['note'], 'for the desk')
        self.assertEqual(self.asha_app.get('/api/entries?month=2026-12').json()['totals']['spent'], 199900)
        self.assertEqual(self.asha_app.post(f'/api/entries/{mine}/put-back').status_code, 200)
        self.assertEqual(len(self.doubles()), 1)

    def test_two_real_payments_are_asked_about_once_at_most(self):
        self.file(mail(*hidden('1,999.00', QR, '600000000001')), mail(*hidden('1,999.00', QR, '600000000002')))
        self.assertEqual(self.doubles(), [])  # the bank told of each
        self.write(day='2026-12-03'), self.write(amount='1998')
        self.assertEqual(self.doubles(), [])
        self.write(day='2026-12-04')
        for keep, drop in self.doubles():
            self.assertEqual(self.asha_app.post('/api/doubles/different', json=dict(keep=keep, drop=drop)).status_code, 200)
        self.assertEqual(self.doubles(), [])
