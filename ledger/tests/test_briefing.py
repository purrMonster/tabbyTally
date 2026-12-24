"""The briefing numbers: right, the same as on the pages, and behind a key that opens nothing else."""
import argparse
import contextlib
from datetime import datetime, timedelta
import io
from unittest import mock

from tabby_ledger import ahead_api, api, people, people_cli
from .support import BAD, IST, card, mail, upi
from .test_api import WebCase

NOW = datetime(2026, 12, 23, 10, 30, tzinfo=IST)  # a Wednesday


class Briefing(WebCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(ahead_api, 'now', lambda: NOW)
        patch.start()
        self.addCleanup(patch.stop)
        self.bank = str(self.accounts[self.asha, '1111'])

    def script(self, *words):
        parser = argparse.ArgumentParser()
        people_cli.arguments(parser)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(people_cli.run(self.db, parser.parse_args(words)), 0)
        return said.getvalue().split()[-1]

    def read(self, key, status=200):
        answer = self.browser().get('/api/briefing', headers={'Authorization': f'Bearer {key}'})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def ask(self, method, path, body=None):
        answer = self.asha_app.request(method, '/api/' + path, json=body)
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.json()

    def plan(self, **changes):
        made = self.ask('POST', 'plans', dict(name='Card bill', kind='card', account_id=self.bank, amount='6,000', every='once', first_on='2026-12-26') | changes)['id']
        self.db.execute('UPDATE ledger.plans SET created_at=%s WHERE id=%s', (NOW, made))
        return made

    def test_an_empty_ledger_says_not_known(self):
        self.db.execute('UPDATE imap_receiver.accounts SET enabled=false')
        self.assertEqual(self.read(self.script('briefing-key', 'asha')), {
            'as_of': '2026-12-23', 'mail_fresh': None, 'balance': {'now': None, 'lowest': None, 'lowest_on': None},
            'spent': {'yesterday': 0, 'week': 0, 'month': 0}, 'due': [], 'limits': [], 'needs_look': 0})

    def test_the_numbers_are_the_ones_on_the_pages(self):
        self.file(mail(*upi('450.00', day='05-12-26', ref='600000000001')), mail(*upi('100.00', day='21-12-26', ref='600000000002'), when=NOW - timedelta(days=2)),
                  mail(*card('1,234.50', day='22 Dec, 2026'), when=NOW - timedelta(days=1)), mail(*upi('70.00', day='23-12-26', ref='600000000003'), when=NOW - timedelta(hours=1)),
                  mail(*upi('99.00', ref='600000000005', last4='4444')), mail(*upi('5.00', ref='600000000004'), checks=BAD))
        # Any category will do for the limit: what matters is that the briefing and the page agree.
        food = self.ask('POST', 'categories', dict(name='Briefing food'))['id']
        for row in self.ask('GET', 'entries?month=2026-12')['entries'][:2]:
            self.ask('PATCH', f"entries/{row['id']}", dict(category_id=food))
        self.ask('POST', 'limits', dict(name='Food', amount='3000', every='month', category_ids=[food]))
        self.ask('POST', f'accounts/{self.bank}/balance', {'amount': '10,000'})
        self.db.execute('UPDATE ledger.balances SET counted_at=%s', (NOW - timedelta(minutes=5),))
        paid = self.plan(name='Paid already', first_on='2026-12-24')
        self.ask('POST', f'plans/{paid}/mark', dict(due_on='2026-12-24', state='skipped'))
        for changes in (dict(), dict(name='Pay', kind='in', first_on='2026-12-25'), dict(name='Seventh day', first_on='2026-12-30', amount='10'),
                        dict(name='Eighth day', first_on='2026-12-31', amount='10'),
                        dict(name='Renew the lease', kind='date', first_on='2026-12-24', amount=None, account_id=None)):
            self.plan(**changes)
        got = self.read(self.script('briefing-key', 'asha'))
        self.assertEqual(got['spent'], {'yesterday': 123450, 'week': 10000 + 123450 + 7000, 'month': 45000 + 10000 + 123450 + 7000})
        self.assertEqual(got['spent']['month'], self.ask('GET', 'entries?month=2026-12')['totals']['spent'])
        page = next(a for a in self.ask('GET', 'ahead')['accounts'] if a['id'] == self.bank)
        self.assertEqual(got['balance'], {'now': page['now'], 'lowest': page['lowest']['paise'], 'lowest_on': page['lowest']['day']})
        self.assertEqual((got['balance']['now'], got['balance']['lowest_on']), (1000000, '2026-12-31'))
        self.assertEqual(got['due'], [{'name': 'Renew the lease', 'paise': None, 'on': '2026-12-24'}, {'name': 'Card bill', 'paise': 600000, 'on': '2026-12-26'},
                                      {'name': 'Seventh day', 'paise': 1000, 'on': '2026-12-30'}])
        self.assertEqual(got['limits'], [{'name': 'Food', 'paise': 300000, 'spent': self.ask('GET', 'limits')['limits'][0]['period'], 'every': 'month'}])
        self.assertGreater(got['limits'][0]['spent'], 0)
        shown = self.asha_app.get('/api/today').json()['questions']
        self.assertEqual((got['needs_look'], len(shown)), (2, 2))
        for private in ('SHOP', 'SAMPLE', 'HDFC', '6000000', '1111', 'example.test'):
            self.assertNotIn(private, str(got))

    def test_accounts_are_added_together(self):
        wallet = self.ask('POST', 'accounts', dict(name='Wallet', bank='Paytm', kind='wallet'))['id']
        for account, amount in ((self.bank, '10000'), (wallet, '250.50')):
            self.ask('POST', f'accounts/{account}/balance', {'amount': amount})
        self.db.execute('UPDATE ledger.balances SET counted_at=%s', (NOW - timedelta(minutes=5),))
        self.assertEqual(self.read(self.script('briefing-key', 'asha'))['balance'], {'now': 1025050, 'lowest': 1025050, 'lowest_on': '2026-12-23'})

    def test_stale_or_failing_mail_is_said(self):
        key = self.script('briefing-key', 'asha')
        self.assertIs(self.read(key)['mail_fresh'], False)  # never read yet
        for ago, error, fresh in ((2, None, True), (2, 'login', False), (30, None, False)):
            self.db.execute('UPDATE imap_receiver.mailboxes SET last_scan_at=%s,last_error_code=%s', (NOW - timedelta(minutes=ago), error))
            self.assertIs(self.read(key)['mail_fresh'], fresh, (ago, error))

    def test_the_key_opens_one_page_for_one_person(self):
        self.file(mail(*upi('450.00', day='23-12-26'), when=NOW - timedelta(hours=1)))
        key, his = self.script('briefing-key', 'asha'), self.script('briefing-key', 'ravi')
        self.assertEqual((self.read(key)['spent']['month'], self.read(his)['spent']['month']), (45000, 0))
        stranger = self.browser()
        with_key = {'Authorization': f'Bearer {key}'}
        paths = sorted({r.path for r in api.app.routes if 'GET' in (getattr(r, 'methods', None) or ()) and r.path.startswith('/api/')})
        paths += sorted({r.path for part in (api.ahead_api.routes, api.groups_api.routes, api.assistants.keys, api.assistants.v1) for r in part.routes if 'GET' in r.methods})
        self.assertIn('/api/entries', paths)
        for path in set(paths) - {'/api/briefing', '/api/hello', '/api/health', '/api/oidc/start', '/api/oidc/callback', '/api/invite/{token}'}:
            for headers, cookies in ((with_key, {}), ({}, {'tabby_session': key})):
                url = path.replace('{entry_id}', str(self.asha)).replace('{email_id}', str(self.asha)) + '?month=2026-12'
                stranger.cookies.clear()
                stranger.cookies.update(cookies)
                self.assertEqual(stranger.get(url, headers=headers).status_code, 401, path)
        stranger.cookies.clear()
        self.assertIsNone(stranger.get('/api/hello', headers=with_key).json()['me'])
        self.assertEqual(stranger.post('/api/sign-out', headers=with_key).status_code, 401)
        self.assertEqual(self.asha_app.get('/api/briefing').status_code, 401)
        for bad in ('', 'Bearer', 'Bearer ', f'Basic {key}', key, f'Bearer {key}x'):
            self.assertEqual(stranger.get('/api/briefing', headers={'Authorization': bad}).status_code, 401, bad)
        self.assertNotIn(key, str(self.db.execute('SELECT * FROM ledger.briefing_keys').fetchall()) + str(self.db.execute('SELECT * FROM ledger.audit').fetchall()))

    def test_a_key_can_be_replaced_and_stopped(self):
        first = self.script('briefing-key', 'asha')
        second = self.script('briefing-key', 'asha')
        self.read(first, 401)
        self.read(second)
        self.script('briefing-key', 'asha', '--off')
        self.read(second, 401)
        third = self.script('briefing-key', 'asha')
        people.lock(self.db, self.asha)
        self.read(third, 401)

    def test_a_program_next_to_it_may_use_the_container_name(self):
        ask = lambda host: self.browser().get('/api/briefing', headers={'host': host}).status_code
        self.assertEqual(ask('tabbytally:8790'), 421)
        with mock.patch.object(api, 'HOSTS', api.HOSTS | {'tabbytally'}):
            self.assertEqual((ask('tabbytally:8790'), ask('evil.example:8790')), (401, 421))
