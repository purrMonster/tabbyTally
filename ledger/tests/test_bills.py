"""Bills added by hand, messages about missing ones and about limits, search in all months and export."""
import csv
from datetime import datetime, timedelta
import io
from unittest import mock
from urllib.parse import quote

import psycopg
from tabby_ledger import matching, pings
from .support import IST, Lounge, mail, pdf, png, upi
from .test_api import WebCase
from .test_matching import READ, SHOP, order


class Bills(WebCase):
    def setUp(self):
        super().setUp()
        self.today = datetime.now(IST).date()
        self.noon = datetime.now(IST).replace(hour=12, minute=0, second=0, microsecond=0)

    def tearDown(self):
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])

    def paid(self, amount='450', payee='Corner Cafe', days=0, note='', direction='debit', category='To sort'):
        reply = self.asha_app.post('/api/entries', json=dict(account_id=str(self.accounts[self.asha, '1111']), direction=direction, amount=amount, day=str(self.today - timedelta(days=days)),
                                                             payee=payee, category_id=self.category(category), note=note))
        self.assertEqual(reply.status_code, 200, reply.text)
        # As if it had been entered in the morning.
        self.db.execute('UPDATE ledger.entries SET created_at=%s WHERE id=%s', (self.noon - timedelta(hours=1), reply.json()['id']))
        return reply.json()['id']

    def add(self, entry, data, name='bill.jpg', app=None):
        return (app or self.asha_app).post(f'/api/entries/{entry}/bills', content=data, headers={'x-file-name': quote(name)})

    def detail(self, entry):
        return self.asha_app.get('/api/entries/' + entry).json()

    def missing(self):
        return [p['payee'] for p in self.asha_app.get('/api/reminders').json()['payments']]

    def test_a_photo_and_a_pdf(self):
        entry = self.paid()
        self.assertTrue(self.detail(entry)['wants_bill'])
        picture, paper = png(), pdf('Bill', 'Total 450.00')
        self.assertEqual(self.add(entry, picture, 'Café "bill".png').status_code, 200)
        self.assertEqual(self.add(entry, picture, 'the same again.png').status_code, 200)
        self.assertEqual(self.add(entry, paper, '../../etc/bill.pdf').status_code, 200)
        detail = self.detail(entry)
        self.assertEqual([(b['name'], b['kind'], b['bytes']) for b in detail['bills']],
                         [('Café "bill".png', 'image/png', len(picture)), ('.._.._etc_bill.pdf', 'application/pdf', len(paper))])
        self.assertFalse(detail['wants_bill'])
        self.assertEqual([h['action'] for h in detail['history']], ['entry_added', 'bill_added', 'bill_added'])
        shown, saved = (self.asha_app.get('/api/bills/' + b['id']) for b in detail['bills'])
        self.assertEqual((shown.content, shown.headers['content-type'], shown.headers['x-content-type-options']), (picture, 'image/png', 'nosniff'))
        self.assertTrue(shown.headers['content-disposition'].startswith('inline; filename="Caf_ _bill_.png"'))
        self.assertTrue(saved.headers['content-disposition'].startswith('attachment;'))
        self.assertEqual(self.asha_app.post(f"/api/bills/{detail['bills'][0]['id']}/remove", json={}).status_code, 200)
        self.assertEqual(len(self.detail(entry)['bills']), 1)

    def test_only_its_owner_and_only_real_files(self):
        entry = self.paid()
        self.add(entry, png())
        bill = self.detail(entry)['bills'][0]['id']
        for reply in (self.ravi_app.get('/api/bills/' + bill), self.ravi_app.post(f'/api/bills/{bill}/remove', json={}), self.add(entry, png(9, 9), app=self.ravi_app),
                      self.ravi_app.post(f'/api/entries/{entry}/no-bill', json={})):
            self.assertEqual(reply.status_code, 404)
        self.assertEqual(self.browser().get('/api/bills/' + bill).status_code, 401)
        self.assertEqual(self.add(entry, png(), app=self.browser()).status_code, 401)
        for data in (b'', b'<svg xmlns="http://www.w3.org/2000/svg"/>', b'<html>', b'GIF89a'):
            self.assertEqual(self.add(entry, data).status_code, 400)
        self.assertEqual(self.add(entry, b'\xff\xd8\xff' + bytes(10 << 20)).status_code, 413)
        for n in range(9):
            self.assertEqual(self.add(entry, png(10 + n)).status_code, 200)
        self.assertEqual(self.add(entry, png(50)).status_code, 400)
        self.assertEqual(self.count('ledger.bills'), 10)
        # The worker learns that there is a bill, and cannot open it.
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            self.role('worker').execute('SELECT data FROM ledger.bills')

    def test_what_is_missing(self):
        for payee, more in (('Tailor', {}), ('Old', dict(days=20)), ('Known', dict(note='a present'))):
            self.paid(payee=payee, **more)
        self.paid(payee='Employer', direction='credit', category='Money in, to sort')
        nothing, photo = self.paid(payee='Auto'), self.paid(payee='Chemist')
        self.assertEqual(sorted(self.missing()), ['Auto', 'Chemist', 'Tailor'])
        self.assertEqual(self.asha_app.get('/api/today').json()['bills_wanted'], 3)
        self.asha_app.post(f'/api/entries/{nothing}/no-bill', json={})
        self.add(photo, png())
        self.assertEqual(self.missing(), ['Tailor'])
        self.assertEqual(self.ravi_app.get('/api/reminders').json()['payments'], [])

    def test_a_purge_and_a_deletion_say_and_take_the_bills(self):
        self.file(mail(*upi()))
        entry = str(self.db.execute('SELECT id FROM ledger.entries').fetchone()['id'])
        self.add(entry, png())
        box, account = self.box[self.asha], self.accounts[self.asha, '1111']
        self.assertEqual(self.asha_app.get(f'/api/mailboxes/{box}/purge').json(), {'emails': 1, 'payments': 1, 'bills': 1})
        self.assertEqual(self.asha_app.get(f'/api/accounts/{account}/delete').json(), {'payments': 1, 'bills': 1, 'plans': 0})
        self.assertEqual(self.asha_app.post(f'/api/mailboxes/{box}/purge', json={}).status_code, 200)
        self.assertEqual((self.count('ledger.entries'), self.count('ledger.bills')), (0, 0))

    # Messages

    def connect(self, **chosen):
        lounge = Lounge()
        self.addCleanup(lounge.close)
        patch = mock.patch.multiple(pings, URL=lounge.url, USER='bot', PASSWORD='made-up-bot-word', SITE='https://tally.example.test')
        patch.start()
        self.addCleanup(patch.stop)
        self.assertEqual(self.asha_app.put('/api/pings', json=dict(bills=True, limits=True) | chosen).status_code, 200)
        self.db.execute('UPDATE ledger.ping_settings SET bills_since=%s', (self.noon - timedelta(days=1),))
        self.service = self.role('worker')
        return lounge

    def minute(self, when):
        pings.look(self.service, when)
        return pings.send(self.service, when)

    def test_asked_at_once_then_after_one_day_and_three(self):
        lounge = self.connect()
        first = self.paid(payee='Secret Shop', amount='12345')
        self.paid(payee='Tailor')
        self.minute(self.noon)
        self.assertEqual(list(lounge.said.values()), ['Asha: 2 payments need a bill or a note. https://tally.example.test/#/reminders'])
        self.minute(self.noon + timedelta(hours=1))
        self.assertEqual(len(lounge.said), 1)
        self.add(first, png())
        for days, sent in ((1, 2), (2, 2), (3, 3), (4, 3), (7, 3), (13, 3)):
            self.minute(self.noon + timedelta(days=days))
            self.assertEqual(len(lounge.said), sent, days)
        self.assertEqual(list(lounge.said.values())[1:], ['Asha: 1 payment still needs a bill or a note. https://tally.example.test/#/reminders'] * 2)

    def test_a_payee_explained_once_is_not_asked_about_again(self):
        lounge = self.connect()
        self.asha_app.post('/api/categories', json={'name': 'Milk', 'kind': 'spending'})
        first, second = self.paid(payee='Milkman', note='every week'), self.paid(payee='Milkman')
        for entry in (first, second):
            self.asha_app.patch('/api/entries/' + entry, json={'payee': 'Milkman', 'category_id': self.category('Milk')})
        self.minute(self.noon)
        self.assertEqual(lounge.said, {})
        self.assertEqual(self.missing(), ['Milkman'])  # a bill can still be added
        # Still to sort means that the first note was not enough.
        self.asha_app.patch('/api/entries/' + second, json={'category_id': self.category('To sort')})
        self.minute(self.noon + timedelta(minutes=1))
        self.assertEqual(len(lounge.said), 1)

    def test_quiet_at_night_and_time_to_find_the_order(self):
        lounge = self.connect()
        entry = self.paid()
        for hour in (0, 7, 23):
            self.minute(self.noon.replace(hour=hour))
        self.db.execute('UPDATE ledger.entries SET created_at=%s WHERE id=%s', (self.noon - timedelta(minutes=5), entry))
        self.minute(self.noon)
        self.assertEqual(lounge.said, {})
        self.minute(self.noon + timedelta(minutes=6))
        self.assertEqual(len(lounge.said), 1)

    def test_small_payments_can_wait_for_the_evening(self):
        lounge = self.connect(evening_below='500')
        self.paid(amount='499.99')
        self.minute(self.noon)
        self.assertEqual(len(lounge.said), 0)
        self.paid(amount='500')
        self.minute(self.noon)
        self.assertIn('1 payment needs', list(lounge.said.values())[0])
        self.minute(self.noon.replace(hour=21))
        self.assertEqual(len(lounge.said), 2)

    def test_nothing_unless_it_is_switched_on(self):
        lounge = self.connect(bills=False, limits=False)
        self.paid()
        self.minute(self.noon)
        self.assertEqual(lounge.said, {})
        # Payments from before the switch stay quiet. In the morning, 11 o'clock would be after it.
        self.db.execute("UPDATE ledger.entries SET created_at=least(created_at,now()-interval '1 minute')")
        self.asha_app.put('/api/pings', json=dict(bills=True, limits=False))
        self.minute(self.noon)
        self.assertEqual(lounge.said, {})
        self.assertEqual(self.ravi_app.get('/api/reminders').json()['settings'], {'bills': False, 'limits': False, 'evening_below': None})
        with mock.patch.object(pings, 'URL', ''):
            self.assertEqual(self.asha_app.post('/api/pings/test', json={}).status_code, 400)
            self.assertFalse(self.asha_app.get('/api/reminders').json()['possible'])

    def test_a_retry_never_posts_twice(self):
        lounge = self.connect()
        self.paid()
        lounge.answers = [(503, {'Retry-After': '600'})]
        self.minute(self.noon)
        row = self.db.execute('SELECT * FROM ledger.pings').fetchone()
        self.assertEqual((row['state'], row['problem'], row['next_try']), ('waiting', 'busy', self.noon + timedelta(seconds=600)))
        self.minute(self.noon + timedelta(seconds=599))
        self.assertEqual(lounge.said, {})
        self.minute(self.noon + timedelta(seconds=601))
        self.assertEqual(list(lounge.said), [f"tabbytally-{row['id']}"])
        # The message arrived, but its answer was lost: the same key is sent again, and the room keeps one.
        self.db.execute("UPDATE ledger.pings SET state='waiting'")
        self.minute(self.noon + timedelta(minutes=15))
        self.assertEqual((len(lounge.said), self.db.execute('SELECT state FROM ledger.pings').fetchone()['state']), (1, 'sent'))

    def test_to_a_group_once_the_bot_is_in_it(self):
        lounge = self.connect()
        self.paid()
        with mock.patch.object(pings, 'CHANNEL', 'house-group'):
            self.minute(self.noon)  # the bot isn't in the group yet: meowGram refuses, and the app says so
            row = self.db.execute('SELECT * FROM ledger.pings').fetchone()
            self.assertEqual((row['state'], row['problem'], lounge.said), ('waiting', 'refused', {}))
            lounge.groups.add('house-group')  # a person adds the bot to the group
            self.minute(self.noon + timedelta(hours=1))
        self.assertEqual(lounge.rooms, {f"tabbytally-{row['id']}": 'house-group'})
        self.assertEqual(list(lounge.said.values()), ['Asha: 1 payment needs a bill or a note. https://tally.example.test/#/reminders'])

    def test_without_a_group_it_is_the_lounge(self):
        lounge = self.connect()
        self.paid()
        self.minute(self.noon)
        self.assertEqual(list(lounge.rooms.values()), [None])

    def signs_in(self, person, subject):
        self.db.execute("UPDATE ledger.people SET oidc_issuer='https://auth.example.test',oidc_subject=%s WHERE id=%s", (subject, person))

    def test_each_person_has_a_private_chat(self):
        lounge = self.connect()
        self.signs_in(self.asha, 'asha-id')
        lounge.met.add('asha-id')
        self.assertTrue(self.asha_app.get('/api/reminders').json()['private'])
        self.assertFalse(self.ravi_app.get('/api/reminders').json()['private'])
        for app in (self.asha_app, self.ravi_app):
            self.assertEqual(app.post('/api/pings/test', json={}).status_code, 200)
        with mock.patch.object(pings, 'CHANNEL', 'house-group'):
            lounge.groups.add('house-group')
            pings.send(self.service, datetime.now(IST) + timedelta(minutes=1))
        self.assertEqual({text.split(':')[0]: lounge.rooms[key] for key, text in lounge.said.items()}, {'Asha': 'chat with asha-id', 'Ravi': 'house-group'})

    def test_without_a_private_chat_nothing_goes_to_a_shared_room(self):
        lounge = self.connect()
        self.signs_in(self.asha, 'asha-id')  # but Asha has never opened meowGram
        for app in (self.asha_app, self.ravi_app):
            app.post('/api/pings/test', json={})
        now = datetime.now(IST) + timedelta(minutes=1)
        self.assertEqual(pings.send(self.service, now), 1)  # Ravi's does not wait for it
        seen = lambda: self.asha_app.get('/api/reminders').json()['pings'][0]
        self.assertEqual((seen()['state'], seen()['problem']), ('failed', 'no_chat'))
        lounge.met.add('asha-id')
        self.assertEqual(pings.send(self.service, now + timedelta(hours=1)), 0)  # meowGram asks not to try the same one again
        self.assertEqual([t.split(':')[0] for t in lounge.said.values()], ['Ravi'])
        self.paid()
        self.minute(self.noon)  # the next one comes
        self.assertEqual([r for r in lounge.rooms.values() if r], ['chat with asha-id'])

    def test_the_bot_and_an_old_meowgram_are_told_apart_from_the_person(self):
        lounge = self.connect()
        self.signs_in(self.asha, 'asha-id')
        now = datetime.now(IST) + timedelta(minutes=1)
        for code, word, state, problem in ((403, 'forbidden', 'waiting', 'refused'), (400, 'invalid_body', 'failed', 'too_old'), (400, 'invalid_request', 'failed', 'not_accepted'), (403, '', 'waiting', 'refused')):
            self.db.execute('DELETE FROM ledger.pings')
            self.asha_app.post('/api/pings/test', json={})
            lounge.answers, lounge.word, lounge.met = [(code, {})], word, {'asha-id'}
            pings.send(self.service, now)
            row = self.db.execute('SELECT state,problem FROM ledger.pings').fetchone()
            self.assertEqual((row['state'], row['problem']), (state, problem), (code, word))
        self.assertEqual(lounge.said, {})

    def test_what_goes_wrong_is_said(self):
        lounge = self.connect()
        self.assertEqual(self.asha_app.post('/api/pings/test', json={}).status_code, 200)
        soon = datetime.now(IST) + timedelta(minutes=1)
        steps = [(dict(PASSWORD='wrong'), [], 'waiting', 'refused'), (dict(URL='http://meow.example.test'), [], 'waiting', 'not_set_up'), (dict(URL='http://127.0.0.1:1'), [], 'waiting', 'no_answer'),
                 ({}, [(302, {'Location': 'https://elsewhere.example.test/'})], 'failed', 'not_accepted')]
        for n, (wrong, answers, state, problem) in enumerate(steps):
            lounge.answers = answers
            with mock.patch.multiple(pings, **{'USER': 'bot'} | wrong):
                pings.send(self.service, soon + timedelta(hours=2 * n))
            seen = self.asha_app.get('/api/reminders').json()['pings'][0]
            self.assertEqual((seen['state'], seen['problem']), (state, problem))
        self.assertEqual(lounge.said, {})
        self.assertEqual(self.ravi_app.get('/api/reminders').json()['pings'], [])

    def row(self):
        return self.db.execute('SELECT id,state,problem,tries,next_try FROM ledger.pings').fetchone()

    def test_three_retries_and_then_the_person_decides(self):
        for kind, waits in (('test', (15, 30, 60)), ('bills', (300, 1800, 7200))):
            with self.subTest(kind):
                self.db.execute('DELETE FROM ledger.pings')
                lounge = self.connect()
                self.asha_app.post('/api/pings/test', json={})
                self.db.execute('UPDATE ledger.pings SET kind=%s', (kind,))
                now = datetime.now(IST) + timedelta(minutes=1)
                # What meowGram answers while its user directory is away. One second would use up every try at once.
                lounge.answers = [(503, {'Retry-After': '1'}), (500, {}), (401, {}), (503, {'Retry-After': '1'})]
                for tries, wait in enumerate(waits, 1):
                    pings.send(self.service, now)
                    row = self.row()
                    self.assertEqual((row['state'], row['tries'], row['next_try']), ('waiting', tries, now + timedelta(seconds=wait)))
                    now += timedelta(seconds=wait)
                pings.send(self.service, now)
                self.assertEqual((self.row()['state'], self.row()['problem'], self.row()['tries'], lounge.answers), ('failed', 'busy', 4, []))
                self.assertEqual(pings.send(self.service, now + timedelta(days=1)), 0)
                again = f"/api/pings/{self.row()['id']}/again"
                self.assertEqual(self.ravi_app.post(again, json={}).status_code, 400)  # not Ravi's
                self.assertEqual(self.row()['state'], 'failed')
                self.assertEqual(self.asha_app.post(again, json={}).status_code, 200)
                self.assertEqual((self.row()['state'], self.row()['problem'], self.row()['tries']), ('waiting', None, 0))
                self.assertEqual(pings.send(self.service, datetime.now(IST) + timedelta(seconds=1)), 1)
                self.assertEqual(self.asha_app.post(again, json={}).status_code, 400)  # it has been sent
                self.assertEqual((self.row()['state'], len(lounge.said)), ('sent', 1))

    def test_a_test_message_that_is_stuck_can_be_sent_again(self):
        lounge = self.connect()
        self.asha_app.post('/api/pings/test', json={})
        # As 0.9.0 left one: many tries, and the next one half an hour away.
        self.db.execute("UPDATE ledger.pings SET problem='refused',tries=7,created_at=now()-interval '2 hours',next_try=now()+interval '30 minutes'")
        soon = datetime.now(IST) + timedelta(minutes=1)
        self.assertEqual(pings.send(self.service, soon), 0)
        self.assertEqual(self.asha_app.post('/api/pings/test', json={}).status_code, 200)
        self.assertEqual(pings.send(self.service, soon), 1)
        self.assertEqual((self.row()['state'], len(lounge.said)), ('sent', 1))
        # Left alone, it stops after one more try.
        self.db.execute("UPDATE ledger.pings SET state='waiting',problem='refused',tries=7,next_try=now()")
        lounge.answers = [(401, {})]
        pings.send(self.service, soon)
        self.assertEqual(self.row()['state'], 'failed')
        # And what a message says can't be changed from the web app.
        with self.assertRaises(Exception) as refused:
            self.role('web').execute("UPDATE ledger.pings SET text='x'")
        self.assertEqual(type(refused.exception).__name__, 'InsufficientPrivilege')

    def test_a_limit_is_told_once(self):
        lounge = self.connect(bills=False)
        eating = self.asha_app.post('/api/categories', json={'name': 'Eating out', 'kind': 'spending'}).json()['id']
        self.assertEqual(self.asha_app.post('/api/limits', json={'name': 'Secret limit', 'amount': '1000', 'every': 'year', 'category_ids': [eating]}).status_code, 200)
        self.paid(amount='900', category='Eating out')
        self.minute(self.noon)
        self.assertEqual(lounge.said, {})
        self.paid(amount='200', category='Eating out')
        for minutes in (0, 1, 60):
            self.minute(self.noon + timedelta(minutes=minutes))
        self.assertEqual(list(lounge.said.values()), ['Asha: a spending limit is passed. https://tally.example.test/#/reminders'])
        self.assertEqual([r['name'] for r in self.asha_app.get('/api/reminders').json()['limits']], ['Secret limit'])

    def test_an_order_email_answers_it(self):
        self.db.execute(READ)
        self.file(mail(*upi(**SHOP)), order())
        matching.run(self.role('worker'))
        found = self.db.execute('SELECT count(*) AS n FROM ledger.receipts WHERE entry_id IS NOT NULL').fetchone()['n']
        wants = self.db.execute(f'SELECT count(*) AS n FROM ledger.entries e WHERE {pings.WANTS}').fetchone()['n']
        self.assertEqual((found, wants), (1, 0))

    # Search and export

    def search(self, app=None, **body):
        reply = (app or self.asha_app).post('/api/search', json=body)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def test_search_in_all_months(self):
        self.paid(amount='1250.50', payee='Tailor', days=70, note='Blue 100% wool')
        self.paid(amount='80', payee='Corner Cafe')
        for text in ('tailor', '1,250.50', '₹1250', 'wool blue', '100%', 'hdfc tailor'):
            found = self.search(text=text)
            self.assertEqual((found['count'], found['paise'], [e['payee'] for e in found['entries']]), (1, -125050, ['Tailor']), text)
        self.assertEqual(self.search(text='_')['count'], 0)
        self.assertEqual(self.search()['count'], 2)
        self.assertEqual(self.search(to_sort=True, account='HDFC savings')['count'], 2)
        self.assertEqual(self.search(account='HDFC card')['count'], 0)
        self.assertEqual(self.search(category_id=self.category('To sort'))['count'], 2)
        self.assertEqual(self.search(self.ravi_app)['count'], 0)

    def test_export(self):
        entry = self.paid(amount='1250.50', payee='=HYPERLINK("x")', note='two\nlines, "quoted"')
        self.add(entry, png())
        gone = self.paid(payee='Mistake')
        self.asha_app.post(f'/api/entries/{gone}/remove', json={'reason': 'twice'})
        self.paid(payee='Earlier', days=3)
        days = f'first={self.today}&last={self.today}'
        reply = self.asha_app.get('/api/export.csv?' + days)
        self.assertIn(f'tabbytally-{self.today}-to-{self.today}.csv', reply.headers['content-disposition'])
        rows = list(csv.DictReader(io.StringIO(reply.content.decode('utf-8-sig'), newline='')))
        self.assertEqual(len(rows), 1)
        self.assertEqual([rows[0][k] for k in ('Date', 'Name', 'Rupees', 'My part', 'Account', 'Category', 'Note', 'Bills')],
                         [str(self.today), '\'=HYPERLINK("x")', '-1250.50', '', 'HDFC savings', 'To sort', 'two\nlines, "quoted"', '1'])
        self.assertEqual(len(self.ravi_app.get('/api/export.csv?' + days).content.decode('utf-8-sig').splitlines()), 1)
        self.assertEqual(self.asha_app.get(f'/api/export.csv?first={self.today}&last=2020-01-01').status_code, 400)
        self.assertEqual(self.browser().get('/api/export.csv?' + days).status_code, 401)
