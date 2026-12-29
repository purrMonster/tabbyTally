"""A list of payees and categories that a person already keeps. All names here are made up."""
from datetime import datetime, timedelta

from tabby_ledger import matching, people, reading, saved_list
from .support import IST, mail, upi
from .test_api import WebCase
from .test_corrections import hidden
from .test_matching import READ

LIST = {'groups': [{'name': 'Home', 'people': ['Asha', 'Ravi'], 'categories': [{'name': 'Dining Out', 'kind': 'spending'}, {'name': 'Food Delivery', 'kind': 'spending'}, {'name': 'Small Things', 'kind': 'spending'},
                    {'name': 'Loans & EMIs', 'kind': 'spending'}, {'name': 'Government Fees', 'kind': 'spending'}, {'name': 'Investments', 'kind': 'move'}, {'name': 'Pay', 'kind': 'income'}]}],
        'people': [{'name': 'Asha', 'accounts': [{'name': 'Another account', 'bank': 'HDFC Bank', 'kind': 'bank'}], 'payees': [
            {'name': 'Kati Roll Corner', 'category': 'Dining Out', 'seen_as': ['upi-kati-9000000417@okbank']}, {'name': 'Hot Momos', 'category': 'Food Delivery'},
            {'name': 'Lamp Seller', 'category': 'Small Things', 'seen_as': ['.rzp@hdfcbank', '0417@ybl', '9000010417@ybl']}, {'name': 'Passport Office', 'category': 'Government Fees'},
            {'name': 'Sample Fund', 'category': 'Investments'}, {'name': 'Sample Works', 'category': 'Pay'}, {'name': 'Somebody', 'category': None}]}, {'name': 'Ravi', 'payees': []}]}


class SavedList(WebCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        people.start_categories(self.db)
        people.tidy(self.db)

    def see(self, file=LIST, status=200, app=None):
        got = (app or self.asha_app).post('/api/starting/list', json={'file': file})
        self.assertEqual(got.status_code, status, got.text)
        return got.json()

    def use(self, found, status=200):
        got = self.asha_app.post('/api/starting/list/use', json=dict(payees=found['payees'], groups=[dict(name=g['name'], kind=g['kind'], category_id=g['category_id'], payees=[p['key'] for p in g['payees']])
                                                                                                for g in found['groups']]))
        self.assertEqual(got.status_code, status, got.text)
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        return got.json()

    def shown(self):
        matching.run(self.worker, datetime(2026, 12, 5, 14, 3, tzinfo=IST) + timedelta(hours=30))
        return {-e['paise'] // 100: (e['payee'], e['category']) for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries']}

    def spend(self):
        self.file(mail(*upi('10.00', '9000000417@okbank (KATI R)', ref='600000000001')), mail(*upi('11.00', 'x@okbank (HOT MOMOS)', ref='600000000002')), mail(*hidden('12.00', '******0417@ybl', '600000000003')),
                  mail(*hidden('13.00', '*******.rzp@hdfcbank', '600000000004')), mail(*upi('14.00', 'y@okbank (SOMEBODY NEW)', ref='600000000005')), mail(*upi('15.00', 'z@okbank (KATI ROLL CORN)', ref='600000000006')))

    def test_it_shows_first_and_writes_nothing(self):
        self.spend()
        tables = ('ledger.payees', 'ledger.payee_keys', 'ledger.categories', 'ledger.audit', 'ledger.accounts')
        before = [self.count(t) for t in tables]
        found = self.see()
        self.assertEqual({g['name']: (g['category_id'] is None, g['listed'], [(p['name'], p['n']) for p in g['payees']]) for g in found['groups']}, {
            'Eating out': (False, ['Dining Out', 'Food Delivery'], [('Kati Roll Corner', 2), ('Hot Momos', 1)]), 'Small Things': (True, ['Small Things'], [('Lamp Seller', 1)]),
            'Government Fees': (True, ['Government Fees'], [('Passport Office', 0)]), 'Investments': (False, ['Investments'], [('Sample Fund', 0)]), 'Pay': (True, ['Pay'], [('Sample Works', 0)])})
        self.assertEqual((found['bare'], found['kept'], found['unplaced']), (1, [], []))
        self.assertEqual([self.count(t) for t in tables], before)

    def test_it_sorts_what_waits_and_what_comes(self):
        self.spend()
        self.assertEqual(self.use(self.see()), {'categories': 3, 'payees': 6, 'payments': 4})
        self.assertEqual(self.shown(), {10: ('Kati Roll Corner', 'Eating out'), 11: ('Hot Momos', 'Eating out'), 12: ('Lamp Seller', 'Small Things'), 13: ('*******.rzp@hdfcbank', 'To sort'),
                                        14: ('SOMEBODY NEW', 'To sort'), 15: ('Kati Roll Corner', 'Eating out')})
        self.file(mail(*hidden('16.00', '******0417@ybl', '600000000009')))
        self.assertEqual(self.shown()[16], ('Lamp Seller', 'Small Things'))
        self.assertEqual(self.count("ledger.accounts WHERE name='Another account'"), 0)
        again = self.see()
        self.assertEqual((again['groups'], len(again['kept'])), ([], 6))
        self.assertEqual(self.use(again), {'categories': 0, 'payees': 0, 'payments': 0})

    def test_what_the_person_chose_stays(self):
        self.spend()
        entry = {-e['paise'] // 100: e['id'] for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries']}
        self.asha_app.patch('/api/entries/' + entry[11], json=dict(payee='Hot Momos', category_id=self.category('Pets'), remember=True))
        self.asha_app.patch('/api/entries/' + entry[12], json=dict(payee='My lamp man', category_id=self.category('Shopping'), remember=True))
        found = self.see()
        self.assertEqual(found['kept'], [dict(name='Hot Momos', category='Pets', listed='Food Delivery')])
        self.use(found)
        shown = self.shown()
        self.assertEqual((shown[11], shown[12]), (('Hot Momos', 'Pets'), ('My lamp man', 'Shopping')))
        self.file(mail(*hidden('16.00', '******0417@ybl', '600000000009')))
        self.assertEqual(self.shown()[16], ('My lamp man', 'Shopping'))

    def test_one_address_behind_two_payees_tells_neither(self):
        self.file(mail(*hidden('12.00', '******0417@ybl', '600000000003')))
        file = {'payees': [{'name': 'Lamp Seller', 'category': 'Shopping', 'seen_as': ['9000010417@ybl']}, {'name': 'Tea Seller', 'category': 'Groceries', 'seen_as': ['9000020417@ybl']}]}
        self.assertEqual(self.use(self.see(file))['payments'], 0)
        self.assertEqual(self.shown()[12][1], 'To sort')

    def test_a_file_that_does_not_fit(self):
        for file in ({}, {'people': 'x'}, {'people': [{'name': 'A', 'payees': [{'name': 'B'}]}, {'name': 'C', 'payees': [{'name': 'D'}]}]}, {'payees': [{'title': 'x'}]}, {'payees': ['x']},
                     {'payees': [{'name': 'x', 'category': 'y'}], 'categories': ['z']}, {'payees': 5}):
            self.see(file, 400)
        self.see(LIST, app=self.browser(), status=401)

    def test_how_a_bank_hides_an_address(self):
        self.assertEqual(reading.masks('9000010417@ybl'), ['mask:******0417@ybl'])
        self.assertEqual([reading.masks(a) for a in ('lamp.rzp@hdfcbank', '0417@ybl', '')], [[], [], []])
