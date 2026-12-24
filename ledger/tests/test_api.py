"""The web app, used as two different people."""
import os
from unittest import mock

from fastapi.testclient import TestClient
from tabby_ledger import admin, api, cli, people, worker
from .support import BAD, DatabaseCase, card, mail, upi

PASSWORD = 'a made-up test password'


class WebCase(DatabaseCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, PGUSER=admin.WEB, PGPASSWORD=self.passwords['web'])
        patch.start()
        self.addCleanup(patch.stop)
        api.PUBLIC_KEY_FILE = str(self.root / 'key_public')
        api.throttle.failures.clear()
        self.asha_app, self.ravi_app = self.join('Asha'), self.join('Ravi')

    def browser(self):
        return TestClient(api.app, base_url='http://localhost', headers={'origin': 'http://localhost'})

    def join(self, name):
        app = self.browser()
        token = people.link(self.db, people.find(self.db, name)['id']).removeprefix('/#/join/')
        self.assertEqual(app.get('/api/invite/' + token).json(), {'name': name, 'username': name.lower()})
        self.assertEqual(app.post('/api/invite/' + token, json={'password': PASSWORD}).status_code, 200)
        self.assertEqual(self.browser().post('/api/invite/' + token, json={'password': PASSWORD}).status_code, 404)
        return app

    def file(self, *mails, person=None):
        ids = [str(self.receive(raw, person)) for raw in mails]
        worker.once(self.role('worker'))
        return ids

    def category(self, name):
        return next(str(c['id']) for c in self.asha_app.get('/api/lists').json()['categories'] if c['name'] == name)


class Web(WebCase):
    def test_the_first_link_is_for_the_person_added_first(self):
        # As when one file adds both: the same moment, and a name that sorts after the other.
        self.db.execute("UPDATE ledger.people SET created_at=now(),name=CASE id WHEN %s THEN 'Zoya' ELSE name END,password_hash=CASE id WHEN %s THEN NULL ELSE password_hash END",
                        (self.asha, self.asha))
        link = cli.first_link(self.db)
        self.assertEqual(self.browser().get('/api/invite/' + link.removeprefix('/#/join/')).json(), {'name': 'Zoya', 'username': 'asha'})
        self.db.execute("UPDATE ledger.people SET password_hash='set' WHERE id=%s", (self.asha,))
        self.assertEqual(cli.first_link(self.db), '/')

    def test_nothing_without_signing_in(self):
        stranger = self.browser()
        for path in ('today', 'entries?month=2026-12', 'lists', 'settings', 'set-aside', f'emails/{self.asha}', f'entries/{self.asha}'):
            self.assertEqual(stranger.get('/api/' + path).status_code, 401, path)

    def test_wrong_passwords_are_slowed_down(self):
        app = self.browser()
        body = {'username': 'asha', 'password': 'wrong'}
        self.assertEqual([app.post('/api/sign-in', json=body).status_code for _ in range(6)], [401] * 5 + [429])
        self.assertEqual(app.post('/api/sign-in', json=body | {'password': PASSWORD}).status_code, 429)
        self.assertEqual(app.post('/api/sign-in', json={'username': ' Ravi ', 'password': PASSWORD}).status_code, 200)

    def test_other_sites_cannot_act(self):
        for headers in ({'origin': 'https://evil.example'}, {'origin': 'null'}):
            self.assertEqual(self.asha_app.post('/api/sign-out', headers=headers).status_code, 403)
        self.assertEqual(self.asha_app.get('/api/today', headers={'host': 'evil.example'}).status_code, 421)

    def test_sign_out_everywhere(self):
        second = self.browser()
        second.post('/api/sign-in', json={'username': 'asha', 'password': PASSWORD})
        self.assertEqual(second.get('/api/today').status_code, 200)
        self.asha_app.post('/api/sign-out?everywhere=true')
        self.assertEqual(second.get('/api/today').status_code, 401)
        self.assertEqual(self.ravi_app.get('/api/today').status_code, 200)

    def test_one_person_never_sees_or_changes_the_other(self):
        paid, question = self.file(mail(*upi()), mail('Alert', 'Rs. 500.00 has been debited from a/c XX1111 at SECRET SHOP.'))
        entry = self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']
        box = str(self.box[self.asha])
        account = str(self.accounts[self.asha, '1111'])
        payment = dict(account_id=account, direction='debit', amount='1', day='2026-12-05', payee='x', category_id=self.category('To sort'))
        ravi = self.ravi_app
        for path in (f'entries/{entry}', f'emails/{paid}', f'emails/{question}'):
            self.assertEqual(self.asha_app.get('/api/' + path).status_code, 200, path)
            self.assertEqual(ravi.get('/api/' + path).status_code, 404, path)
        for path in ('today', 'entries?month=2026-12', 'lists', 'settings', 'set-aside'):
            body = ravi.get('/api/' + path).text
            for secret in (entry, paid, question, box, account, 'SECRET', 'SHOP ONE', 'asha@example.test', '1111', '2222'):
                self.assertNotIn(secret, body, path)
        self.assertEqual(ravi.patch(f'/api/entries/{entry}', json={'note': 'x'}).status_code, 400)
        for path, body in ((f'entries/{entry}/remove', {'reason': 'x'}), (f'emails/{question}/not-a-payment', {}), (f'emails/{question}/payment', payment),
                           ('entries', payment)):
            self.assertEqual(ravi.post('/api/' + path, json=body).status_code, 400, path)
        for path, body in ((f'mailboxes/{box}/pause', {}), (f'mailboxes/{box}/disconnect', {}), (f'mailboxes/{box}/purge', {}), (f'mailboxes/{box}/password', {'password': 'x'}),
                           (f'accounts/{account}/numbers', {'last4': '8888', 'product': 'card'}), (f'accounts/{account}/closed', {'closed': True})):
            self.assertEqual(ravi.post('/api/' + path, json=body).status_code, 404, path)
        self.assertEqual(ravi.get(f'/api/mailboxes/{box}/purge').status_code, 404)
        self.assertEqual(self.asha_app.get(f'/api/entries/{entry}').json()['entry']['note'], '')

    def month(self):
        return self.asha_app.get('/api/entries?month=2026-12').json()['entries']

    def add_second_mailbox(self):
        body = dict(username='second@example.test', password='x', host='imap.purelymail.com', since='2026-12-01')
        with mock.patch.object(api.mailcheck, 'look'):
            return self.asha_app.post('/api/mailboxes', json=body).json()['id']

    def test_purging_a_mailbox_takes_what_only_it_knew(self):
        first, second = str(self.box[self.asha]), self.add_second_mailbox()
        both = upi(ref='600000000009')
        self.file(mail(*upi()), mail(*both), mail(*card(last4='8888')), mail('Rs.899.00 spent', 'Rs.899.00 was debited at BOOK SHOP'))
        by_hand = self.asha_app.post('/api/entries', json=dict(account_id=str(self.accounts[self.asha, '1111']), direction='debit', amount='10', day='2026-12-04',
                                                               payee='Tea', category_id=self.category('To sort'))).json()['id']
        self.box[self.asha] = second
        self.file(mail(*both))
        self.file(mail(*upi(last4='4444')), person=self.ravi)
        self.assertEqual(len(self.month()), 4)
        self.assertEqual(self.asha_app.get(f'/api/mailboxes/{first}/purge').json(), {'emails': 4, 'payments': 2, 'bills': 0})
        self.assertEqual(self.asha_app.post(f'/api/mailboxes/{first}/purge', json={}).status_code, 200)
        self.assertEqual(self.asha_app.post(f'/api/mailboxes/{first}/purge', json={}).status_code, 404)
        self.assertEqual(self.asha_app.get(f'/api/mailboxes/{first}/purge').status_code, 404)
        left = self.month()
        self.assertEqual(len(left), 2)
        self.assertIn(by_hand, [e['id'] for e in left])
        today = self.asha_app.get('/api/today').json()
        self.assertEqual(([b['id'] for b in today['mailboxes']], today['questions']), ([second], []))
        self.assertNotIn('8888', self.asha_app.get('/api/lists').text)  # the card only that mailbox had named
        self.assertEqual((self.count('imap_receiver.emails'), self.count('ledger.email_results'), self.count('mailroom.logins')), (2, 2, 2))
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])

    def test_a_deleted_account_stays_deleted_until_its_number_is_added(self):
        self.file(mail(*card(last4='8888')))
        found, = (a for a in self.asha_app.get('/api/lists').json()['accounts'] if '8888' in a['numbers'])
        self.assertEqual((found['name'], found['kind'], found['found']), ('HDFC Bank card 8888', 'card', True))
        path = f"/api/accounts/{found['id']}"
        self.assertEqual(self.asha_app.post(path + '/name', json={'name': 'HDFC card'}).status_code, 400)
        self.assertEqual(self.asha_app.post(path + '/name', json={'name': 'Travel card'}).status_code, 200)
        self.db.execute('INSERT INTO ledger.balances(person_id,account_id,paise) VALUES (%s,%s,100)', (self.asha, found['id']))
        for call in (self.ravi_app.post(path + '/delete', json={}), self.ravi_app.post(path + '/name', json={'name': 'Mine'})):
            self.assertEqual(call.status_code, 404)
        self.assertEqual(self.ravi_app.get(path + '/delete').json()['payments'], 0)
        self.assertEqual(self.asha_app.get(path + '/delete').json(), {'payments': 1, 'bills': 0, 'plans': 0})
        self.assertEqual(self.asha_app.post(path + '/delete', json={}).status_code, 200)
        later, = self.file(mail(*card(last4='8888', at='15:00:00')))
        self.assertEqual((self.month(), self.result(later)['reason']), ([], 'account_deleted'))
        self.assertNotIn('8888', self.asha_app.get('/api/lists').text)
        # A replaced card: its number goes to the card that is already there, and both payments come back.
        self.asha_app.post(f"/api/accounts/{self.accounts[self.asha, '2222']}/numbers", json={'last4': '8888', 'product': 'card'})
        worker.once(self.role('worker'))
        self.assertEqual([e['account'] for e in self.month()], ['HDFC card'] * 2)

    def test_signing_in_as_one_after_the_other_leaves_nothing_behind(self):
        self.file(mail(*upi()))
        for _ in range(3):
            self.assertEqual(len(self.asha_app.get('/api/entries?month=2026-12').json()['entries']), 1)
            self.assertEqual(len(self.ravi_app.get('/api/entries?month=2026-12').json()['entries']), 0)

    def test_sort_an_entry_and_remember_the_payee(self):
        self.file(mail(*upi()))
        entry = self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]
        self.assertTrue(entry['to_sort'])
        food = self.asha_app.post('/api/categories', json={'name': 'Food out'}).json()['id']
        change = {'payee': 'Shop One', 'category_id': food, 'note': 'lunch', 'remember': True}
        self.assertEqual(self.asha_app.patch(f"/api/entries/{entry['id']}", json=change).status_code, 200)
        self.file(mail(*upi(ref='600000000002', amount='90.00')))
        page = self.asha_app.get('/api/entries?month=2026-12').json()
        self.assertEqual({(e['payee'], e['category']) for e in page['entries']}, {('Shop One', 'Food out')})
        self.assertEqual((page['totals']['spent'], page['totals']['to_sort']), (54000, 0))
        self.assertEqual(sum(d['paise'] for d in page['totals']['days']), 54000)
        self.assertEqual(sum(c['paise'] for c in page['totals']['categories']), 54000)
        history = self.asha_app.get(f"/api/entries/{entry['id']}").json()['history']
        self.assertEqual([h['action'] for h in history], ['entry_added', 'entry_changed'])

    def test_question_answered_as_a_payment(self):
        question, = self.file(mail('Alert', 'INR 899.00 spent on Sample Card ending 7777 at BOOK SHOP on 04-12-2026.', sender='alerts@axis.bank.in',
                                   checks='purelymail.com; dmarc=pass header.from=axis.bank.in'))
        asked = self.asha_app.get('/api/today').json()['questions']
        self.assertEqual((asked[0]['email_id'], asked[0]['suggestion']['minor']), (question, 89900))
        body = dict(account_id=str(self.accounts[self.asha, '2222']), direction='debit', amount='899.00', day='2026-12-04', payee='Book Shop',
                    category_id=self.category('To sort'))
        self.assertEqual(self.asha_app.post(f'/api/emails/{question}/payment', json=body).status_code, 200)
        self.assertEqual(self.asha_app.post(f'/api/emails/{question}/payment', json=body).status_code, 400)
        self.assertEqual(self.asha_app.get('/api/today').json()['questions'], [])

    def test_suspicious_mail_cannot_become_a_payment(self):
        fake, = self.file(mail(*upi(), checks=BAD))
        body = dict(account_id=str(self.accounts[self.asha, '1111']), direction='debit', amount='450', day='2026-12-05', payee='x',
                    category_id=self.category('To sort'))
        self.assertEqual(self.asha_app.post(f'/api/emails/{fake}/payment', json=body).status_code, 400)
        self.assertEqual(self.asha_app.post(f'/api/emails/{fake}/not-a-payment').status_code, 200)

    def test_remove_and_put_back(self):
        self.file(mail(*card()))
        entry = self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']
        self.assertEqual(self.asha_app.post(f'/api/entries/{entry}/remove', json={'reason': ' '}).status_code, 400)
        self.asha_app.post(f'/api/entries/{entry}/remove', json={'reason': 'Test charge'})
        self.assertEqual(self.asha_app.get('/api/entries?month=2026-12').json()['totals']['spent'], 0)
        self.asha_app.post(f'/api/entries/{entry}/put-back')
        self.assertEqual(self.asha_app.get('/api/entries?month=2026-12').json()['totals']['spent'], 123450)

    def test_entry_by_hand_and_bad_input(self):
        body = dict(account_id=str(self.accounts[self.asha, '1111']), direction='debit', amount='1,250.50', day='2026-12-05', payee='Tailor',
                    category_id=self.category('To sort'), note='two shirts')
        self.assertEqual(self.asha_app.post('/api/entries', json=body).status_code, 200)
        for change, status in (({'amount': '0'}, 400), ({'amount': '-5'}, 422), ({'amount': '1.234'}, 422), ({'day': '2099-01-01'}, 400),
                               ({'currency': 'XXX'}, 400)):
            self.assertEqual(self.asha_app.post('/api/entries', json=body | change).status_code, status, change)

    def test_mail_password_is_sealed_and_never_returned(self):
        secret = 'made-up mailbox password'
        body = dict(username='second@example.test', password=secret, host='imap.gmail.com', since='2026-12-01')
        # The check itself runs against a real mail server in test_mailroom.
        check = mock.patch.object(api.mailcheck, 'look')
        check.start()
        self.addCleanup(check.stop)
        box = self.asha_app.post('/api/mailboxes', json=body)
        self.assertEqual(box.status_code, 200)
        self.assertEqual(self.asha_app.post('/api/mailboxes', json=body).status_code, 400)
        self.assertNotIn(secret, self.asha_app.get('/api/settings').text)
        row = self.db.execute("""SELECT l.sealed,a.credential_ref FROM mailroom.logins l JOIN imap_receiver.accounts a ON a.id=l.account_id
            WHERE a.username='second@example.test'""").fetchone()
        self.assertNotIn(secret.encode(), bytes(row['sealed']))
        from src import mailroom
        with mock.patch.dict(os.environ, PGUSER=admin.READER, PGPASSWORD=self.passwords['reader']):
            self.assertEqual(mailroom.password(row['credential_ref']), secret)

    def test_senders_are_checked_and_ask_for_earlier_mail(self):
        self.assertEqual(self.asha_app.post('/api/senders', json={'pattern': 'orders@shop.example', 'name': 'Shop', 'allowed': True}).status_code, 200)
        self.assertEqual(self.db.execute('SELECT mailbox_id FROM mailroom.look_backs').fetchall(), [{'mailbox_id': self.box[self.asha]}])
        for bad in ('*', 'com', 'a b@c.d', '"x"@y.z', "x' OR 1=1"):
            self.assertEqual(self.asha_app.post('/api/senders', json={'pattern': bad, 'name': 'x', 'allowed': True}).status_code, 400, bad)
