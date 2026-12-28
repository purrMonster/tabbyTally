"""The one-off set-up of categories from what a person has already paid for. All names here are made up."""
from datetime import datetime, timedelta

from tabby_ledger import matching, people, starting
from .support import IST, card, mail, upi
from .test_api import WebCase
from .test_matching import READ, order


class Starting(WebCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        people.start_categories(self.db)

    def spend(self, *names):
        """One payment to each, in the bank's words."""
        self.file(*(mail(*upi(f'{10 + n}.00', f'payee{sum(map(ord, name))}@okbank ({name})', ref=f'6{self.uid + n:011}')) for n, name in enumerate(names)))

    def see(self, app=None):
        return (app or self.asha_app).get('/api/starting').json()

    def groups(self, found=None):
        return {g['name']: sorted(p['name'] for p in g['payees']) for g in (found or self.see())['groups']}

    def use(self, groups, status=200, **more):
        got = self.asha_app.post('/api/starting', json={'groups': groups, **more})
        self.assertEqual(got.status_code, status, got.text)
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        return got.json()

    def shown(self):
        return sorted((e['payee'], e['category']) for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries'])

    def names(self):
        return {r['name'] for r in self.db.execute('SELECT name FROM ledger.categories WHERE person_id=%s', (self.asha,)).fetchall()}

    def later(self):
        return matching.run(self.worker, datetime(2026, 12, 5, 14, 3, tzinfo=IST) + timedelta(hours=9))

    def test_it_proposes_what_fits_and_writes_nothing(self):
        self.spend('SWIGGY', 'CORNER BAKERY', 'HAPPY PET CLINIC', 'CITY PETROL', 'A FRIEND', 'A FRIEND', 'SOME TRADERS')
        before = self.names(), self.count('ledger.audit'), self.shown()
        found = self.see()
        self.assertEqual(self.groups(found), {'Eating out': ['CORNER BAKERY', 'Swiggy'], 'Pets': ['HAPPY PET CLINIC'], 'Fuel': ['CITY PETROL']})
        self.assertEqual({g['name']: g['category_id'] is None for g in found['groups']}, {'Eating out': False, 'Pets': False, 'Fuel': True})
        self.assertEqual([(p['name'], p['n'], p['paise']) for p in found['unplaced']], [('A FRIEND', 2, 2900), ('SOME TRADERS', 1, 1600)])
        self.assertNotIn('Pets', found['unused'])
        self.assertIn('Travel', found['unused'])
        self.assertEqual((self.names(), self.count('ledger.audit'), self.shown()), before)

    def test_a_note_says_what_a_name_does_not(self):
        self.spend('A FRIEND', 'A FRIEND', 'SOMEONE')
        entry = next(e for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries'] if e['payee'] == 'A FRIEND')
        self.asha_app.patch('/api/entries/' + entry['id'], json={'note': 'rent'})
        found = self.see()
        self.assertEqual(self.groups(found), {'Rent and home': ['A FRIEND']})
        self.assertEqual([(p['name'], p['n']) for g in found['groups'] for p in g['payees']], [('A FRIEND', 2)])
        self.assertEqual([p['name'] for p in found['unplaced']], ['SOMEONE'])

    def test_applying_sorts_remembers_and_clears_away(self):
        self.spend('CORNER BAKERY', 'CITY PETROL', 'CITY PETROL', 'A FRIEND', 'SOME TRADERS')
        self.asha_app.post('/api/categories', json={'name': 'Mine and empty', 'kind': 'spending'})
        done = self.use([dict(name='Food', payees=['corner bakery']), dict(name='Petrol', payees=['city petrol']), dict(name=' Football ', payees=['a friend']), dict(name='Nobody', payees=[])],
                        remove_unused=True)
        self.assertEqual(done, dict(categories=3, payments=4, removed=len(people.STARTING)))
        self.assertEqual(self.shown(), [('A FRIEND', 'Football'), ('CITY PETROL', 'Petrol'), ('CITY PETROL', 'Petrol'), ('CORNER BAKERY', 'Food'), ('SOME TRADERS', 'To sort')])
        self.assertEqual(self.names(), {'Food', 'Petrol', 'Football', 'Mine and empty'})
        # The next payment needs nobody, and the next start of the app brings nothing back.
        self.spend('A FRIEND')
        people.start_categories(self.db)
        self.assertEqual((self.shown()[:2], len(self.names())), ([('A FRIEND', 'Football')] * 2, 4))
        self.assertEqual((self.see()['done'], self.asha_app.get('/api/today').json()['set_up']), (True, 0))

    def test_what_a_person_decided_stays(self):
        self.spend('SWIGGY', 'CORNER BAKERY', 'CITY PETROL')
        rows = {e['payee']: e['id'] for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries']}
        self.asha_app.patch('/api/entries/' + rows['CORNER BAKERY'], json={'category_id': self.category('Health')})
        self.asha_app.patch('/api/entries/' + rows['CITY PETROL'], json={'category_id': self.category('Travel')})
        self.asha_app.patch('/api/entries/' + rows['CITY PETROL'], json={'category_id': self.category('To sort')})
        self.assertEqual(self.groups(), {'Eating out': ['Swiggy']})
        self.use([dict(name='Fuel', payees=['city petrol', 'corner bakery'])], remove_unused=True)
        self.assertEqual(self.shown(), [('CITY PETROL', 'To sort'), ('CORNER BAKERY', 'Health'), ('SWIGGY', 'To sort')])
        self.assertEqual(self.names(), {'Health'})

    def test_a_used_starting_category_is_kept(self):
        limit = dict(name='Trips', amount='500', every='month', category_ids=[self.category('Travel')])
        self.assertEqual(self.asha_app.post('/api/limits', json=limit).status_code, 200)
        self.use([], remove_unused=True)
        self.assertEqual(self.names(), {'Travel'})
        self.use([])
        self.assertEqual(self.names(), {'Travel'})

    def test_two_categories_that_fit_are_left_to_the_person(self):
        self.asha_app.post('/api/categories', json={'name': 'Dining with work', 'kind': 'spending'})
        self.spend('CORNER BAKERY')
        found = self.see()
        self.assertEqual((found['groups'], [p['name'] for p in found['unplaced']]), ([], ['CORNER BAKERY']))

    def test_refusals_change_nothing(self):
        self.spend('CORNER BAKERY', 'CITY PETROL')
        before = self.shown(), self.names()
        bakery, petrol = 'corner bakery', 'city petrol'
        ravis = self.ravi_app.post('/api/categories', json={'name': 'Secret'}).json()['id']
        for groups in ([dict(name='Fine', payees=[bakery]), dict(name=' ', payees=[petrol])], [dict(name='A', payees=[bakery]), dict(name='B', payees=[bakery])],
                       [dict(name='To sort', payees=[bakery])], [dict(name='Moves to match', payees=[bakery])], [dict(name='', category_id=ravis, payees=[bakery])],
                       [dict(name='', category_id=self.category('To sort'), payees=[bakery])]):
            self.use(groups, 400, remove_unused=True)
        self.assertEqual((self.shown(), self.names()), before)

    def test_only_ones_own(self):
        self.spend('CORNER BAKERY')
        self.assertEqual((self.see(self.ravi_app)['groups'], self.see(self.ravi_app)['unplaced']), ([], []))
        self.ravi_app.post('/api/starting', json={'groups': [dict(name='Food', payees=['corner bakery'])], 'remove_unused': True})
        self.assertEqual((self.shown(), len(self.names())), ([('CORNER BAKERY', 'To sort')], len(people.STARTING)))
        web = self.role('web')
        with web.transaction():
            web.execute("SELECT set_config('tabby.person',%s,true)", (str(self.ravi),))
            self.assertEqual(web.execute('DELETE FROM ledger.categories WHERE person_id=%s', (self.asha,)).rowcount, 0)
        self.assertEqual(len(self.names()), len(people.STARTING))

    def test_it_is_offered_once(self):
        offered = lambda: self.asha_app.get('/api/today').json()['set_up']
        self.spend('A', 'B', 'CORNER BAKERY', 'SOMEBODY ELSE')
        self.assertEqual(offered(), 0)
        self.spend('CITY PETROL')
        self.assertEqual(offered(), 5)
        self.asha_app.post('/api/starting/skip', json={})
        self.assertEqual((offered(), len(self.groups())), (0, 2))

    def test_an_order_and_later_mail_still_work_beside_it(self):
        self.file(mail(*upi(payee='swiggy.stores@okbank (SWIGGY)')), order(), mail(*card(payee='CITY PETROL')))
        self.assertEqual(self.later(), {'receipts': 1})
        self.assertEqual(self.groups(), {'Fuel': ['CITY PETROL']})
        self.use([dict(name='Fuel', payees=['city petrol'])], remove_unused=True)
        self.assertEqual((self.later(), self.names()), ({}, {'Eating out', 'Fuel'}))

    def test_words_that_say_too_little_are_left_alone(self):
        ask = lambda name, kind='purchase': starting.place(dict(kind=kind, payee=None, shop_kind=None), name)
        for name, key in {'HAPPY PET CLINIC': 'pets', 'CITY CLINIC': 'medicine', 'x@pharmacy (RAMESH)': None, 'GRAND HOTEL': None, 'LAKSHMI STORES': None, 'CARPENTER': None,
                          'BRENTFORD': None, 'SHREE KIRANA': 'groceries', 'UBER INDIA': 'rides', '': None}.items():
            self.assertEqual(ask(name), key, name)
        self.assertEqual((ask('ANY', 'fee'), ask('ANY', 'loan_payment')), ('fees', 'loans'))
