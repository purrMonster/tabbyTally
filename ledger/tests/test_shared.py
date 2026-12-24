"""Shared costs: splits with people and guests, what each side sees, and paying back."""
import psycopg
from datetime import date, datetime, timedelta

from tabby_ledger import database, matching, worker
from .support import IST, card, mail, upi
from .test_api import WebCase
from .test_matching import READ, SHOP, order

DECEMBER = '/api/entries?month=2026-12'


class Shared(WebCase):
    def setUp(self):
        super().setUp()
        self.group = self.asha_app.post('/api/groups', json={'name': 'Flat 4'}).json()['id']
        self.asha_app.post(f'/api/groups/{self.group}/people', json={'username': 'ravi'})
        self.ravi_app.post(f'/api/groups/{self.group}/answer', json={'join': True})
        self.eating = self.asha_app.post('/api/categories', json={'name': 'Eating out', 'kind': 'spending'}).json()['id']

    def tearDown(self):
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])

    def paid(self, app=None, amount='900', payee='Corner Cafe', direction='debit', category=None, day='2026-12-05'):
        app = app or self.asha_app
        account = self.accounts[(self.asha, '1111') if app is self.asha_app else (self.ravi, '4444')]
        category = category or (self.eating if direction == 'debit' and app is self.asha_app else self.category('To sort' if direction == 'debit' else 'Money in, to sort'))
        reply = app.post('/api/entries', json=dict(account_id=str(account), direction=direction, amount=amount, day=day, payee=payee, category_id=category, note='a private note'))
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()['id']

    def split(self, entry, mine, *shares, app=None, status=200):
        reply = (app or self.asha_app).post(f'/api/shared/entries/{entry}/split', json=dict(mine=mine, shares=[dict(who, paise=paise) for who, paise in shares]))
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json()

    def say(self, app, path, body=None, status=200):
        reply = app.post('/api/shared/' + path, json=body or {})
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json()

    def between(self, app):
        return {p['name']: p['paise'] for p in app.get('/api/shared').json()['people']}

    def month(self, app=None):
        found = (app or self.asha_app).get(DECEMBER).json()['totals']
        return found['spent'], found['money_in']

    @property
    def ravi_is(self):
        return {'person_id': str(self.ravi)}

    @property
    def asha_is(self):
        return {'person_id': str(self.asha)}

    def test_a_split_with_a_person_and_a_guest(self):
        entry = self.paid()
        self.assertEqual(self.month(), (90000, 0))
        self.split(entry, 30000, (self.ravi_is, 30000), ({'name': '  Meera   K '}, 30000))
        self.assertEqual(self.between(self.asha_app), {'Meera K': 30000, 'Ravi': 30000})
        self.assertEqual(self.between(self.ravi_app), {'Asha': -30000})
        # Only my part is my spending, the bank's amount stays, and the lines add up.
        self.assertEqual(self.month(), (30000, 0))
        detail = self.asha_app.get('/api/entries/' + entry).json()
        self.assertEqual((detail['entry']['paise'], detail['entry']['my_share'], detail['entry']['category']), (-90000, 30000, 'Eating out'))
        self.assertEqual([(l['name'], l['paise']) for l in detail['lines']], [('HDFC savings', -90000), ('Eating out', 30000), ('Between people', 60000)])
        self.assertEqual({s['name']: s['paise'] for s in detail['split']['shares']}, {'Ravi': 30000, 'Meera K': 30000})
        # Splitting never puts anything into the other person's own ledger.
        self.assertEqual(self.month(self.ravi_app), (0, 0))
        # The same guest again, typed in other letters, is the same guest.
        self.split(self.paid(amount='100'), 5000, ({'name': 'MEERA K'}, 5000))
        self.assertEqual(self.between(self.asha_app)['Meera K'], 35000)

    def test_the_other_person_sees_only_shop_day_total_and_their_share(self):
        entry = self.paid()
        made = self.split(entry, 40000, (self.ravi_is, 30000), ({'name': 'Meera'}, 20000))['id']
        shown = self.ravi_app.get(f'/api/shared/with/{self.asha}').json()
        self.assertEqual(shown, {'other': {'id': str(self.asha), 'name': 'Asha', 'color': shown['other']['color'], 'guest': False}, 'paise': -30000, 'more': False,
                                 'items': [{'id': made, 'what': 'split', 'mine': False, 'title': 'Corner Cafe', 'day': '2026-12-05', 'total': 90000, 'paise': -30000, 'entry_id': None}]})
        for path in ('shared', 'shared/choices', f'shared/with/{self.asha}', 'today', 'lists', DECEMBER.removeprefix('/api/')):
            body = self.ravi_app.get('/api/' + path).text
            for secret in (entry, 'a private note', 'Meera', 'Eating out', '20000', '40000', '1111'):
                self.assertNotIn(secret, body, path)
        # Ravi cannot change it, not on the pages and not in the database.
        self.assertEqual(self.ravi_app.get('/api/entries/' + entry).status_code, 404)
        self.say(self.ravi_app, f'splits/{made}/remove', status=404)
        self.split(entry, 90000 - 1, (self.asha_is, 1), app=self.ravi_app, status=404)
        web = self.role('web')
        with database.acting_as(web, self.ravi):
            for table in ('splits', 'split_shares', 'settlements', 'guests'):
                self.assertEqual(web.execute(f'SELECT count(*) AS n FROM ledger.{table}').fetchone()['n'], 0, table)
            self.assertEqual(web.execute('UPDATE ledger.split_shares SET paise=1').rowcount, 0)
        # Nobody signed in, nothing shown.
        self.assertEqual(web.execute('SELECT count(*) AS n FROM ledger.between').fetchone()['n'], 0)
        self.assertEqual(self.browser().get('/api/shared').status_code, 401)

    def test_changing_and_taking_off_a_split(self):
        entry = self.paid()
        made = self.split(entry, 45000, (self.ravi_is, 45000))['id']
        guest = {'name': 'Meera'}
        self.assertEqual(self.split(entry, 0, (self.ravi_is, 50000), (guest, 40000))['id'], made)
        self.assertEqual((self.between(self.asha_app), self.month()), ({'Ravi': 50000, 'Meera': 40000}, (0, 0)))
        # All of it was for others, so there is no category to change.
        self.assertEqual(self.asha_app.patch('/api/entries/' + entry, json={'category_id': self.eating}).status_code, 400)
        self.assertEqual(self.asha_app.patch('/api/entries/' + entry, json={'note': 'still mine'}).status_code, 200)
        self.split(entry, 45000, (self.ravi_is, 45000))
        self.assertEqual(self.asha_app.patch('/api/entries/' + entry, json={'category_id': self.eating}).status_code, 200)
        self.assertEqual(self.asha_app.patch('/api/entries/' + entry, json={'category_id': self.category('Moves to match')}).status_code, 400)
        self.assertEqual(self.month(), (45000, 0))
        self.say(self.asha_app, f'splits/{made}/remove')
        self.assertEqual((self.between(self.ravi_app), self.month()), ({}, (90000, 0)))
        self.assertEqual(self.asha_app.get('/api/entries/' + entry).json()['entry']['category'], 'Eating out')
        # Meera is still on the list, with nothing open, and can go.
        meera = self.asha_app.get('/api/shared/choices').json()['guests'][0]['id']
        self.say(self.asha_app, f'guests/{meera}/remove')
        self.assertEqual(self.between(self.asha_app), {})

    def test_what_cannot_be_split(self):
        entry = self.paid()
        half = (self.ravi_is, 45000)
        self.split(entry, 45000, (self.ravi_is, 45001), status=400)
        self.split(entry, 0, half, half, status=400)
        self.split(entry, 45000, ({'person_id': str(self.asha)}, 45000), status=400)
        self.split(entry, 45000, ({'name': '  '}, 45000), status=400)
        self.split(entry, 45000, ({}, 45000), status=400)
        self.split(entry, 90000, (self.ravi_is, 0), status=422)
        self.split(self.paid(direction='credit'), 45000, half, status=400)
        self.split(self.paid(category=self.category('Moves to match')), 45000, half, status=400)
        self.file(mail(*card(currency='USD', amount='20.00')))
        foreign = next(e['id'] for e in self.asha_app.get(DECEMBER).json()['entries'] if e['foreign_currency'])
        self.split(foreign, 1000, (self.ravi_is, 1000), status=400)
        self.assertEqual((self.count('ledger.splits'), self.count('ledger.guests')), (0, 0))
        # The database keeps the sum right by itself.
        with self.assertRaises(psycopg.errors.CheckViolation):
            with self.db.transaction():
                made = self.db.execute("INSERT INTO ledger.splits(owner_id,title,day,paise) VALUES (%s,'x','2026-12-05',100) RETURNING id", (self.asha,)).fetchone()['id']
                self.db.execute('INSERT INTO ledger.split_shares(split_id,owner_id,person_id,paise) VALUES (%s,%s,%s,99)', (made, self.asha, self.ravi))

    def test_a_removed_payment_is_owed_by_nobody(self):
        entry = self.paid()
        self.split(entry, 45000, (self.ravi_is, 45000))
        self.asha_app.post(f'/api/entries/{entry}/remove', json={'reason': 'twice'})
        self.assertEqual((self.between(self.asha_app), self.between(self.ravi_app)), ({}, {}))
        self.asha_app.post(f'/api/entries/{entry}/put-back', json={})
        self.assertEqual(self.between(self.ravi_app), {'Asha': -45000})

    def test_only_people_in_a_group_together(self):
        entry, second = self.paid(), self.paid(amount='100')
        self.split(entry, 45000, (self.ravi_is, 45000))
        self.assertEqual(self.ravi_app.post(f'/api/groups/{self.group}/leave', json={}).status_code, 200)
        # What was owed stays, can be changed and settled, but nothing new can be added.
        self.assertEqual(self.asha_app.get('/api/shared/choices').json()['people'], [])
        self.split(second, 5000, (self.ravi_is, 5000), status=400)
        self.split(entry, 50000, (self.ravi_is, 40000))
        self.assertEqual(self.between(self.ravi_app), {'Asha': -40000})
        self.say(self.ravi_app, 'paid-back', dict(self.asha_is, paise=40000, they_paid=False, day='2026-12-06'))
        self.assertEqual(self.between(self.asha_app), {'Ravi': 0})
        web = self.role('web')
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), database.acting_as(web, self.asha):
            made = web.execute("INSERT INTO ledger.splits(owner_id,title,day,paise) VALUES (%s,'x','2026-12-05',100) RETURNING id", (self.asha,)).fetchone()['id']
            web.execute('INSERT INTO ledger.split_shares(split_id,owner_id,person_id,paise) VALUES (%s,%s,%s,100)', (made, self.asha, self.ravi))

    def test_a_stranger_cannot_be_billed_or_named(self):
        self.ravi_app.post(f'/api/groups/{self.group}/leave', json={})
        self.split(self.paid(), 45000, (self.ravi_is, 45000), status=400)
        self.say(self.asha_app, 'paid-back', dict(self.ravi_is, paise=100, they_paid=True, day='2026-12-05'), status=400)
        self.assertEqual(self.asha_app.get(f'/api/shared/with/{self.ravi}').status_code, 404)

    def test_paying_back_in_cash_counts_once(self):
        self.split(self.paid(), 45000, (self.ravi_is, 45000))
        back = self.say(self.asha_app, 'paid-back', dict(self.ravi_is, paise=20000, they_paid=True, day='2026-12-06'))['id']
        self.assertEqual((self.between(self.asha_app), self.between(self.ravi_app)), ({'Ravi': 25000}, {'Asha': -25000}))
        # Ravi records the same money from his side.
        same = dict(self.asha_is, paise=20000, they_paid=False, day='2026-12-07')
        self.say(self.ravi_app, 'paid-back', same, status=409)
        self.say(self.ravi_app, 'paid-back', dict(same, another=True))
        self.assertEqual(self.between(self.asha_app), {'Ravi': 5000})
        self.say(self.ravi_app, f'paid-back/{back}/remove', status=404)
        self.say(self.asha_app, f'paid-back/{back}/remove')
        self.assertEqual(self.between(self.ravi_app), {'Asha': -25000})
        self.say(self.asha_app, 'paid-back', dict(self.ravi_is, paise=1, they_paid=True, day=str(date.today() + timedelta(days=3))), status=400)

    def test_both_bank_payments_of_one_transfer_count_once(self):
        self.split(self.paid(), 45000, (self.ravi_is, 45000))
        went = self.paid(self.ravi_app, '450', 'Asha')
        came = self.paid(amount='450', payee='Ravi', direction='credit', day='2026-12-06')
        self.assertEqual(self.month(), (45000, 45000))
        self.say(self.ravi_app, f'entries/{went}/paid-back', self.asha_is)
        self.say(self.asha_app, f'entries/{came}/paid-back', self.ravi_is)
        self.assertEqual(self.count('ledger.settlements'), 1)
        self.assertEqual((self.between(self.asha_app), self.between(self.ravi_app)), ({'Ravi': 0}, {'Asha': 0}))
        # No income for Asha. For Ravi it is what his share cost him.
        self.assertEqual((self.month(), self.month(self.ravi_app)), ((45000, 0), (45000, 0)))
        for app, entry, name in ((self.ravi_app, went, 'Asha'), (self.asha_app, came, 'Ravi')):
            self.assertEqual(app.get('/api/entries/' + entry).json()['paid_back']['name'], name)
            self.assertNotIn(came if app is self.ravi_app else went, app.get(f'/api/shared/with/{self.asha if app is self.ravi_app else self.ravi}').text)
        made = self.asha_app.get('/api/entries/' + came).json()['paid_back']['id']
        self.say(self.ravi_app, f'paid-back/{made}/remove', status=400)  # Asha's payment is linked to it
        self.say(self.asha_app, f'paid-back/{made}/remove')
        self.assertEqual((self.month(), self.between(self.asha_app)), ((45000, 45000), {'Ravi': 0}))
        self.say(self.ravi_app, f'paid-back/{made}/remove')
        self.assertEqual(self.between(self.asha_app), {'Ravi': 45000})

    def test_a_guest_paid(self):
        body = dict(name='Meera', title='Dinner', day='2026-12-04', total=120000, mine=40000)
        self.say(self.asha_app, 'guest-paid', dict(body, mine=120001), status=400)
        made = self.say(self.asha_app, 'guest-paid', body)['id']
        self.assertEqual(self.asha_app.get('/api/shared').json() | {'people': None}, {'people': None, 'owed': 0, 'owing': 40000})
        meera = self.asha_app.get('/api/shared').json()['people'][0]['id']
        self.assertEqual(self.asha_app.patch(f'/api/shared/guests/{meera}', json={'name': 'Meera K'}).status_code, 200)
        self.say(self.asha_app, f'guests/{meera}/remove', status=400)
        back = self.paid(amount='400', payee='Meera')
        self.say(self.asha_app, f'entries/{back}/paid-back', {'guest_id': meera})
        self.assertEqual((self.between(self.asha_app), self.month()), ({'Meera K': 0}, (40000, 0)))
        self.split(back, 20000, (self.ravi_is, 20000), status=400)
        self.say(self.asha_app, f'splits/{made}/remove')
        self.assertEqual(self.between(self.asha_app), {'Meera K': 40000})
        # Another person's guest is nobody to Ravi.
        self.assertEqual(self.ravi_app.get(f'/api/shared/with/{meera}').status_code, 404)
        self.split(self.paid(self.ravi_app), 45000, ({'guest_id': meera}, 45000), app=self.ravi_app, status=400)
        self.say(self.ravi_app, 'guest-paid', dict(body, name=None, person_id=str(self.asha)), status=400)

    def test_an_order_email_still_names_and_sorts_a_split_payment(self):
        self.db.execute(READ)
        self.file(mail(*upi(**SHOP)))
        entry = self.asha_app.get(DECEMBER).json()['entries'][0]['id']
        self.split(entry, 22500, (self.ravi_is, 22500))
        email, = self.file(order())
        self.assertEqual(matching.run(self.role('worker')), {'receipts': 1})
        detail = self.asha_app.get('/api/entries/' + entry).json()
        self.assertEqual([(l['name'], l['paise']) for l in detail['lines']], [('HDFC savings', -45000), ('Eating out', 22500), ('Between people', 22500)])
        self.assertEqual(self.ravi_app.get(f'/api/shared/with/{self.asha}').json()['items'][0]['title'], 'Swiggy')
        self.assertEqual(self.asha_app.post(f'/api/entries/{entry}/not-this-email', json={'email_id': email}).status_code, 200)
        self.assertEqual((self.month(), self.between(self.asha_app)), ((22500, 0), {'Ravi': 22500}))

    def test_what_is_owed_outlives_a_purged_mailbox(self):
        self.file(mail(*upi()))
        entry = self.asha_app.get(DECEMBER).json()['entries'][0]
        self.split(entry['id'], 22500, (self.ravi_is, 22500))
        self.asha_app.patch('/api/entries/' + entry['id'], json={'payee': 'Corner Shop'})
        self.assertEqual(self.asha_app.post(f'/api/mailboxes/{self.box[self.asha]}/purge', json={}).status_code, 200)
        shown = self.ravi_app.get(f'/api/shared/with/{self.asha}').json()['items'][0]
        self.assertEqual((shown['title'], shown['paise']), ('Corner Shop', -22500))
        self.say(self.asha_app, f"splits/{shown['id']}/remove")
        self.assertEqual(self.between(self.ravi_app), {})

    def test_leaving_the_group_keeps_the_split_in_place(self):
        shared = self.asha_app.post('/api/categories', json={'name': 'Flat food', 'kind': 'spending', 'group_id': self.group}).json()['id']
        entry = self.paid(category=shared)
        self.split(entry, 45000, (self.ravi_is, 45000))
        self.assertEqual(self.asha_app.post(f'/api/groups/{self.group}/leave', json={}).status_code, 200)
        self.assertEqual((self.month(), self.between(self.asha_app)), ((45000, 0), {'Ravi': 45000}))
