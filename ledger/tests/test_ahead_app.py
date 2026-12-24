"""Balance ahead, dates, limits and backups in the web app, used as different people."""
from datetime import datetime, timedelta
from unittest import mock

from tabby_ledger import ahead_api, private_import
from .support import IST, card, mail, upi
from .test_api import WebCase

NOW = datetime(2026, 12, 23, 10, 30, tzinfo=IST)


class AheadApp(WebCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(ahead_api, 'now', lambda: NOW)
        patch.start()
        self.addCleanup(patch.stop)
        self.bank = str(self.accounts[self.asha, '1111'])

    def ask(self, method, path, body=None, app=None, status=200):
        answer = (app or self.asha_app).request(method, '/api/' + path, json=body)
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def plan(self, app=None, status=200, **changes):
        made = self.ask('POST', 'plans', dict(name='Card bill', kind='card', account_id=self.bank, amount='6,000', every='month', first_on='2027-01-10') | changes, app, status).get('id')
        # Typed in at the test's own time. The database's clock is the real one, and a date from before a plan was typed in does not count.
        self.db.execute('UPDATE ledger.plans SET created_at=%s WHERE id=%s', (NOW, made))
        return made

    def named(self, name):
        # Category names stay from one test to the next, as they are shared.
        found = self.db.execute('SELECT id FROM ledger.categories WHERE name=%s', (name,)).fetchone()
        return str(found['id']) if found else self.ask('POST', 'categories', dict(name=name))['id']

    def balance(self, amount, at=NOW - timedelta(hours=1)):
        self.ask('POST', f'accounts/{self.bank}/balance', {'amount': amount})
        self.db.execute('UPDATE ledger.balances SET counted_at=%s WHERE account_id=%s AND counted_at>%s', (at, self.bank, NOW))

    def view(self, path='ahead?days=45'):
        data = self.ask('GET', path)
        return data, next(a for a in data['accounts'] if a['id'] == self.bank)

    def test_the_tightest_day_and_what_would_fix_it(self):
        self.balance('10,000.50')
        self.plan()
        self.plan(name='Pay', kind='in', amount='50000', first_on='2026-12-31', weekend='before')
        data, account = self.view()
        self.assertEqual([(i['name'], i['day']) for i in data['items']], [('Pay', '2026-12-31'), ('Card bill', '2027-01-10'), ('Pay', '2027-01-29')])
        self.assertEqual((account['now'], account['lowest'], account['short_on'], len(account['points'])), (1000050, {'day': '2026-12-23', 'paise': 1000050}, None, 46))
        self.ask('POST', f'accounts/{self.bank}/floor', {'amount': '12000'})
        self.assertEqual({k: self.view()[1][k] for k in ('floor', 'short_on', 'short_by')}, {'floor': 1200000, 'short_on': '2026-12-23', 'short_by': 199950})
        self.balance('-500', NOW - timedelta(minutes=1))
        self.assertEqual(self.view()[1]['now'], -50000)

    def test_the_ledger_moves_a_typed_balance_and_answers_the_bill(self):
        self.db.execute('INSERT INTO ledger.balances(person_id,account_id,paise,counted_at) VALUES (%s,%s,1000000,%s)', (self.asha, self.bank, NOW.replace(day=4)))
        self.db.execute("INSERT INTO ledger.plans(person_id,name,kind,account_id,paise,every,first_on,created_at) VALUES (%s,'Gas','bill',%s,45000,'once','2026-12-06','2026-12-01')",
                        (self.asha, self.bank))
        self.assertEqual(self.view()[0]['items'][0]['late'], True)
        self.file(mail(*upi('450.00', day='05-12-26')))
        with mock.patch.object(ahead_api, 'now', lambda: NOW.replace(day=7)):
            data, account = self.view()
        self.assertEqual((account['now'], data['items'][0]['state']), (955000, 'seen'))

    def test_one_time_paid_changed_and_undone(self):
        self.balance('10,000')
        plan = self.plan()
        mark = f'plans/{plan}/mark'
        self.ask('POST', mark, dict(due_on='2027-01-10', state='open', amount='6420.25', day='2027-01-08'))
        self.assertEqual(self.view()[1]['lowest'], {'day': '2027-01-08', 'paise': 357975})
        self.ask('POST', mark, dict(due_on='2027-01-10', state='paid', amount='6420.25', day='2026-12-23'))
        data, account = self.view()
        self.assertEqual((account['now'], data['items'][0]['state']), (357975, 'paid'))
        self.ask('POST', mark, dict(due_on='2027-01-10', state='open'))
        self.assertEqual(self.view()[1]['now'], 1000000)
        self.ask('POST', mark, dict(due_on='2027-01-10', state='skipped'))
        self.assertEqual(self.view()[1]['lowest']['paise'], 1000000)
        self.ask('POST', mark, dict(due_on='2027-01-11', state='paid'), status=404)
        self.ask('POST', mark, dict(due_on='2027-01-10', state='paid', day='2027-01-10'), status=400)

    def test_an_account_that_pays_nothing_is_not_called_low(self):
        self.balance('1,200')
        self.assertEqual((self.view()[1]['short_on'], self.view()[1]['floor']), (None, 500000))
        self.plan(kind='in', name='Pay')
        self.assertIsNone(self.view()[1]['short_on'])
        self.plan(amount='10')
        self.assertEqual(self.view()[1]['short_on'], '2026-12-23')

    def test_dates_can_be_changed_and_removed(self):
        plan = self.plan(name='Loan: ask for the new rate', kind='date', amount=None, account_id=None, every='once', first_on='2027-09-07', remind_days=30)
        self.assertEqual([(row['name'], row['day']) for row in self.view()[0]['later']], [('Loan: ask for the new rate', '2027-09-07')])
        self.ask('PUT', 'plans/' + plan, dict(name='Loan', kind='date', every='once', first_on='2026-12-24'))
        self.assertEqual([(i['name'], i['soon']) for i in self.view()[0]['items']], [('Loan', True)])
        self.ask('POST', f'plans/{plan}/remove', {})
        self.assertEqual(self.view()[0]['plans'], [])
        self.ask('PUT', 'plans/' + plan, dict(name='Loan', kind='date', every='once', first_on='2026-12-24'), status=404)

    def test_what_cannot_be_typed(self):
        card_account = str(self.accounts[self.asha, '2222'])
        for change in (dict(amount=None), dict(account_id=card_account), dict(kind='move'), dict(kind='move', to_account_id=self.bank), dict(last_on='2026-01-01')):
            self.plan(status=400, **change)
        for change in (dict(amount='-5'), dict(kind='gift'), dict(name=' '), dict(remind_days=400), dict(every='day')):
            self.plan(status=422, **change)
        self.ask('POST', f'accounts/{card_account}/balance', {'amount': '5'}, status=400)
        self.ask('GET', 'ahead?days=5000', status=400)

    def test_nobody_sees_or_changes_the_others(self):
        self.balance('10,000')
        plan = self.plan()
        groceries = self.named('Groceries')
        limit = self.ask('POST', 'limits', dict(name='Food', amount='500', every='week', category_ids=[groceries]))['id']
        other = self.ask('GET', 'ahead', app=self.ravi_app)
        self.assertEqual((other['items'], other['plans'], [a['now'] for a in other['accounts']]), ([], [], [None]))
        self.assertEqual(self.ask('GET', 'limits', app=self.ravi_app)['limits'], [])
        his = self.ask('POST', 'categories', dict(name='Fruit'), app=self.ravi_app)['id']
        for method, path, body, status in (('POST', f'plans/{plan}/remove', {}, 404), ('POST', f'plans/{plan}/mark', dict(due_on='2027-01-10', state='paid'), 404),
                                           ('PUT', f'plans/{plan}', dict(name='x', kind='date', first_on='2027-01-01'), 404), ('POST', f'limits/{limit}/remove', {}, 404),
                                           ('PUT', f'limits/{limit}', dict(name='x', amount='5', every='week', category_ids=[his]), 404),
                                           ('POST', 'limits', dict(name='x', amount='5', every='week', category_ids=[groceries]), 400),
                                           ('POST', f'accounts/{self.bank}/balance', {'amount': '1'}, 400), ('POST', f'accounts/{self.bank}/floor', {'amount': '1'}, 400)):
            self.ask(method, path, body, self.ravi_app, status)
        self.plan(self.ravi_app, 400)
        self.assertEqual(self.view()[1]['now'], 1000000)
        stranger = self.browser()
        self.assertEqual([stranger.get('/api/' + path).status_code for path in ('ahead', 'limits', 'backups')], [401] * 3)

    def test_the_weekly_number_counts_the_ledger(self):
        food, home = (self.named(name) for name in ('Eating out', 'Home'))
        limit = dict(name='Eating out', amount='3,100', every='month', category_ids=[food])
        made = self.ask('POST', 'limits', limit)['id']
        for day, amount, category in (('2026-12-15', '900', food), ('2026-12-22', '700', food), ('2026-12-22', '5000', home)):
            self.ask('POST', 'entries', dict(account_id=self.bank, direction='debit', amount=amount, day=day, payee='Somewhere', category_id=category))
        view = self.ask('GET', 'limits')
        row, = view['limits']
        # 2,200 is left for the 11 days from Monday 21 December, so this week gets 1,400 of it.
        self.assertEqual((row['share'], row['used'], row['left'], row['period'], row['last']), (140000, 70000, 70000, 160000, '2026-12-27'))
        self.assertEqual((view['started'], view['unsorted']['n']), (True, 0))
        self.ask('POST', 'limits', limit | dict(name='Second'), status=400)
        self.ask('POST', 'limits', limit | dict(category_ids=[home]), status=400)
        self.ask('POST', 'limits', limit | dict(name='Zero', amount='0', category_ids=[home]), status=400)
        self.ask('PUT', 'limits/' + made, limit | dict(every='week', amount='800', category_ids=[food, home]))
        self.assertEqual(self.ask('GET', 'limits')['limits'][0]['state'], 'over')
        self.ask('POST', f'limits/{made}/remove', {})
        self.assertEqual(self.ask('GET', 'limits')['limits'], [])

    def test_a_silent_account_is_noticed(self):
        self.file(*(mail(*card(f'{100 + n}.00', day=f'{n:02} Dec, 2026', at=f'10:00:{n:02}'), when=NOW.replace(day=n)) for n in range(1, 8)))
        self.assertEqual(self.view()[0]['quiet'], [{'account': 'HDFC card', 'days': 16, 'usual': 1, 'last': '2026-12-07'}])

    def test_backups_are_shown_and_missed(self):
        self.assertEqual(self.ask('GET', 'backups'), {'copies': [], 'elsewhere': None, 'late': True})
        with mock.patch.object(ahead_api, 'BACKUPS_BY', 'the nightly job'):
            self.assertEqual(self.ask('GET', 'backups'), {'copies': [], 'elsewhere': 'the nightly job', 'late': False})
        self.db.execute("INSERT INTO ledger.backups(taken_at,file,bytes,checked) VALUES (%s,'ledger-1.dump',5,true)", (NOW - timedelta(hours=8),))
        self.assertEqual(self.ask('GET', 'backups')['late'], False)
        self.db.execute("INSERT INTO ledger.backups(taken_at,file,bytes,checked) VALUES (%s,'ledger-2.dump',5,false)", (NOW,))
        self.assertEqual(self.ask('GET', 'backups')['late'], True)

    def test_a_private_list_starts_it_once(self):
        data = dict(people=[dict(name='Asha', categories=[dict(name='Pocket money', kind='spending')], balances=[dict(account='HDFC savings', paise=123400, counted_at='2026-12-20T18:00:00+05:30')],
            plans=[dict(name='Rent', kind='bill', account='HDFC savings', paise=100000, first_on='2027-01-01'), dict(name='Renewal', kind='date', every='once', first_on='2027-04-30')],
            limits=[dict(name='Pocket money', paise=310000, every='month', categories=['Pocket money'])])])
        self.assertEqual({k: v for k, v in private_import.load(self.db, data).items() if v}, dict(categories=1, balances=1, plans=2, limits=1))
        self.ask('POST', f"plans/{next(p['id'] for p in self.view()[0]['plans'] if p['name'] == 'Rent')}/remove", {})
        self.assertEqual({k: v for k, v in private_import.load(self.db, data).items() if v}, {})
        self.assertEqual((self.view()[1]['now'], [p['name'] for p in self.view()[0]['plans']]), (123400, ['Renewal']))
