"""Keys for assistants: who can read what, that nothing can be changed, and the same answers over HTTP and MCP."""
import asyncio
from datetime import date, datetime, timedelta
import json
import socket
import threading
import time
from unittest import mock

from fastapi.testclient import TestClient
import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
import psycopg
from tabby_ledger import ahead_api, api, assistants, briefing, insights, people
from .support import IST, card, mail, upi
from .test_api import PASSWORD, WebCase

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=IST)
WHOLE = {'from_date': '2026-12-01', 'to_date': '2026-12-31'}
NAMES = {'overview', 'totals', 'compare', 'payments', 'repeats', 'limits', 'balance_ahead'}


class KeyCase(WebCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(ahead_api, 'now', lambda: NOW)
        patch.start()
        self.addCleanup(patch.stop)

    def key(self, app=None, detail='payments', **more):
        made = (app or self.asha_app).post('/api/assistants', json=dict(name='Claude', detail=detail, days=30) | more)
        self.assertEqual(made.status_code, 200, made.text)
        return made.json()['key']

    def ask(self, key, question, status=200, **given):
        # No cookie and no origin, as a program would.
        answer = TestClient(api.app, base_url='http://localhost').get('/api/v1/' + question, params=given, headers={'Authorization': f'Bearer {key}'} if key else {})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def spend(self, day, amount, payee='Tailor', category='To sort', person=None, app=None, account='1111', note=''):
        app, person = app or self.asha_app, person or self.asha
        found = next(c['id'] for c in app.get('/api/lists').json()['categories'] if c['name'] == category)
        with mock.patch.object(api, 'datetime', mock.Mock(now=lambda _: NOW)):
            made = app.post('/api/entries', json=dict(account_id=str(self.accounts[person, account]), direction='debit', amount=amount, day=day, payee=payee, category_id=found, note=note))
        self.assertEqual(made.status_code, 200, made.text)
        return made.json()['id']


class Keys(KeyCase):
    def test_only_a_working_key_opens_it(self):
        self.ask(None, 'overview', 401)
        self.ask('tabby_wrong', 'overview', 401)
        self.assertEqual(self.asha_app.get('/api/v1/overview').status_code, 401)  # A cookie is not a key.
        key = self.key()
        self.assertEqual(self.ask(key, 'overview')['currency'], 'INR')
        listed = self.asha_app.get('/api/assistants')
        self.assertNotIn(key, listed.text)
        self.assertNotIn('hash', listed.text)
        self.assertIsNotNone(listed.json()['keys'][0]['last_used_at'])
        self.assertEqual(self.ravi_app.get('/api/assistants').json(), {'keys': []})
        self.assertEqual(self.ravi_app.post(f"/api/assistants/{listed.json()['keys'][0]['id']}/remove").status_code, 404)
        self.assertEqual(self.asha_app.post(f"/api/assistants/{listed.json()['keys'][0]['id']}/remove").status_code, 200)
        self.ask(key, 'overview', 401)

    def test_a_key_opens_nothing_else(self):
        head = {'Authorization': 'Bearer ' + self.key()}
        for path in ('today', 'lists', 'settings', 'entries?month=2026-12', 'assistants', 'groups', 'ahead', 'limits', 'backups'):
            self.assertEqual(self.browser().get('/api/' + path, headers=head).status_code, 401, path)
        self.assertEqual(self.browser().post('/api/assistants', headers=head, json=dict(name='x', detail='totals', days=1)).status_code, 401)

    def test_the_briefing_key_and_this_one_do_not_open_each_others_door(self):
        ours, theirs = self.key(), briefing.make_key(self.db, self.asha)
        def got(path, key):
            return self.browser().get(path, headers={'Authorization': 'Bearer ' + key}).status_code
        self.assertEqual([got('/api/v1/overview', ours), got('/api/briefing', theirs)], [200, 200])
        self.assertEqual([got('/api/v1/overview', theirs), got('/api/briefing', ours)], [401, 401])

    def test_a_key_ends(self):
        def dead(key):
            self.ask(key, 'overview', 401)
        old = self.key()
        self.db.execute("UPDATE ledger.assistant_keys SET expires_at=now()-interval '1 second'")
        dead(old)
        self.assertTrue(self.asha_app.get('/api/assistants').json()['keys'][0]['ended'])
        key, other = self.key(), self.key(self.ravi_app)
        self.assertEqual(self.asha_app.post('/api/password', json=dict(current=PASSWORD, password=PASSWORD + '2')).status_code, 200)
        dead(key)
        key = self.key()
        self.assertEqual(self.asha_app.post('/api/sign-out').status_code, 200)
        self.ask(key, 'overview')
        people.lock(self.db, self.asha)
        dead(key)
        self.ask(other, 'overview')
        self.assertEqual(self.ravi_app.post('/api/sign-out?everywhere=true').status_code, 200)
        dead(other)

    def test_keys_are_limited_and_checked(self):
        for bad in (dict(detail='everything'), dict(days=0), dict(days=5000), dict(name='  ')):
            self.assertEqual(self.asha_app.post('/api/assistants', json=dict(name='x', detail='totals', days=3) | bad).status_code, 422)
        for _ in range(assistants.MOST_KEYS):
            self.key()
        self.assertEqual(self.asha_app.post('/api/assistants', json=dict(name='x', detail='totals', days=3)).status_code, 400)

    def test_the_web_login_cannot_read_a_fingerprint_or_change_a_key(self):
        self.key()
        web = self.role('web')
        for words in ('SELECT token_hash FROM ledger.assistant_keys', "UPDATE ledger.assistant_keys SET detail='payments'"):
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                web.execute(words)
        self.assertEqual(web.execute('SELECT count(*) AS n FROM ledger.assistant_keys').fetchone()['n'], 0)

    def test_nothing_can_be_written_while_answering(self):
        web = self.role('web')
        for words in ("UPDATE ledger.accounts SET name='x'", 'DELETE FROM ledger.postings', "SELECT ledger.record(NULL,'a','b','c','{}')", 'SELECT ledger.read_again()',
                      "SELECT mailroom.set_sender('a.example','A',true)"):
            with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction, msg=words), insights.reading_as(web, self.asha):
                web.execute(words)
        with self.assertRaises(psycopg.errors.ActiveSqlTransaction), insights.reading_as(web, self.asha):
            web.execute('SET TRANSACTION READ WRITE')


class Answers(KeyCase):
    def test_the_sums(self):
        self.file(mail(*upi('450.00')), mail(*card('1,234.50')))
        self.spend('2026-12-07', '100.10', category='Between people')
        gone = self.spend('2026-12-07', '7.00')
        self.asha_app.post(f'/api/entries/{gone}/remove', json={'reason': 'twice'})
        self.spend('2026-11-30', '50.00')
        key = self.key()
        for by, names in (('category', {'To sort': '1684.50'}), ('payee', {'SHOP ONE': '450.00', 'SAMPLE STORES': '1234.50'}), ('account', {'HDFC savings': '450.00', 'HDFC card': '1234.50'}),
                          ('month', {'2026-12': '1684.50'}), ('week', {'2026-11-30': '1684.50'}), ('weekday', {'Saturday': '1684.50'}), ('day', {'2026-12-05': '1684.50'})):
            found = self.ask(key, 'totals', by=by, **WHOLE)
            self.assertEqual((found['total'], {r['name']: r['rupees'] for r in found['rows']}), ('1684.50', names), by)
        self.assertEqual(found['completeness'], {'spending_without_a_category': {'payments': 2, 'rupees': '1684.50'}, 'foreign_payments_not_counted': 0,
                                                 'records_start_on': '2026-11-30', 'records_cover_the_whole_period': False})
        # The page shows the same number.
        self.assertEqual(self.asha_app.get('/api/entries?month=2026-12').json()['totals']['spent'], 168450)
        changed = self.ask(key, 'compare', by='payee', before_from='2026-11-01', before_to='2026-11-30', **WHOLE)
        self.assertEqual((changed['change'], changed['rows'][-1]), ('1634.50', {'name': 'Tailor', 'now': '0.00', 'before': '50.00', 'change': '-50.00'}))
        self.assertEqual(self.ask(key, 'totals', kind='income', **WHOLE)['total'], '0.00')

    def test_finding_payments(self):
        self.file(mail(*upi('450.00')), mail(*card('1,234.50')), mail(*card('20.00', 'CLOUD SERVICE', currency='USD')))
        self.spend('2026-12-07', '99', 'Fifty% off_shop', note='a present')
        key = self.key()
        every = self.ask(key, 'payments', **WHOLE)
        self.assertEqual((every['found'], len(every['payments'])), (4, 4))
        cloud = next(p for p in every['payments'] if p['payee'] == 'CLOUD SERVICE')
        self.assertEqual((cloud['rupees'], cloud['foreign_amount'], cloud['account']), (None, {'smallest_units': 2000, 'currency': 'USD'}, 'HDFC card'))
        self.assertEqual(self.ask(key, 'totals', **WHOLE)['completeness']['foreign_payments_not_counted'], 1)

        def named(**given):
            return [p['payee'] for p in self.ask(key, 'payments', **WHOLE, **given)['payments']]
        self.assertEqual(named(text='%'), ['Fifty% off_shop'])
        self.assertEqual(named(text='PRESENT'), ['Fifty% off_shop'])
        self.assertEqual(named(at_least='450', at_most='450.00'), ['SHOP ONE'])
        self.assertEqual(named(order='largest', limit=1), ['SAMPLE STORES'])
        self.assertEqual(named(order='largest', limit=1, skip=1), ['SHOP ONE'])
        self.assertEqual(named(account='hdfc card', text='sample'), ['SAMPLE STORES'])
        self.assertEqual(len(named(category='To sort')), 3)
        for hidden in ('600000000001', '1111', 'example.test', 'hdfcbank'):
            self.assertNotIn(hidden, json.dumps(every))

    def test_repeats(self):
        for month in range(8, 13):
            self.spend(f'2026-{month:02}-05', '649', 'Streaming')
        for day in ('2026-10-01', '2026-10-03', '2026-11-20', '2026-12-19'):
            self.spend(day, '80', 'Now and then')
        found = self.ask(self.key(), 'repeats')['repeats']
        self.assertEqual([(r['payee'], r['every'], r['usual'], r['cost_of_a_year'], r['times'], r['seems_to_have_stopped']) for r in found], [('Streaming', 'month', '649.00', '7788.00', 5, False)])

    def test_totals_only_names_no_payment(self):
        self.file(mail(*upi('450.00')))
        tomorrow = str(datetime.now(IST).date() + timedelta(days=1))
        account = str(self.accounts[self.asha, '1111'])
        self.asha_app.post(f'/api/accounts/{account}/balance', json={'amount': '10000'})
        self.asha_app.post('/api/plans', json=dict(name='Private clinic', kind='bill', amount='900', account_id=account, first_on=tomorrow, every='once', note='secret words'))
        self.asha_app.patch(f"/api/entries/{self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']}", json={'note': 'secret words'})
        less, more = self.key(detail='totals'), self.key()
        for question, given in (('payments', WHOLE), ('repeats', {}), ('totals', WHOLE | {'by': 'payee'}), ('compare', WHOLE | {'by': 'payee', 'before_from': '2026-11-01', 'before_to': '2026-11-30'})):
            self.assertIn('totals only', self.ask(less, question, 400, **given)['detail'])
        read = json.dumps([self.ask(less, q, **g) for q, g in (('overview', {}), ('totals', WHOLE), ('totals', WHOLE | {'by': 'day'}), ('limits', {}), ('balance_ahead', {}))])
        for hidden in ('SHOP ONE', 'Private clinic', 'secret words'):
            self.assertNotIn(hidden, read)
        self.assertIn('450.00', read)
        planned = self.ask(more, 'balance_ahead')
        self.assertEqual([(p['name'], p['rupees']) for p in planned['planned']], [('Private clinic', '900.00')])
        self.assertEqual((planned['accounts'][0]['now'], planned['accounts'][0]['careful_lowest']), ('10000.00', {'day': tomorrow, 'rupees': '9100.00'}))

    def test_limits(self):
        self.asha_app.post('/api/categories', json={'name': 'Eating out'})
        self.asha_app.post('/api/limits', json=dict(name='Food', amount='1000', every='week', category_ids=[self.category('Eating out')]))
        self.spend('2026-12-15', '300', category='Eating out')
        found = self.ask(self.key(detail='totals'), 'limits')['limits']
        self.assertEqual([(r['name'], r['limit'], r['used'], r['left']) for r in found], [('Food', '1000.00', '300.00', '700.00')])

    def test_bad_questions_get_plain_answers(self):
        key = self.key()
        self.assertIn('before the first', self.ask(key, 'totals', 400, from_date='2026-12-02', to_date='2026-12-01')['detail'])
        self.assertIn('no category called Yachts', self.ask(key, 'totals', 400, category='Yachts', **WHOLE)['detail'])
        for wrong in (dict(from_date='soon', to_date='2026-12-01'), WHOLE | {'by': 'secret'}):
            self.ask(key, 'totals', 422, **wrong)
        self.ask(key, 'balance_ahead', 422, days=4000)
        self.assertEqual(self.ask(key, 'overview')['completeness']['records_start_on'], None)


class Mcp(KeyCase):
    """The official client, talking over the network to the app as it really starts."""
    def setUp(self):
        super().setUp()
        import uvicorn
        with socket.socket() as free:
            free.bind(('127.0.0.1', 0))
            port = free.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(api.app, host='127.0.0.1', port=port, access_log=False, log_level='warning'))
        thread = threading.Thread(target=self.server.run)
        thread.start()
        self.addCleanup(thread.join, 20)
        self.addCleanup(setattr, self.server, 'should_exit', True)
        for _ in range(200):
            if self.server.started:
                break
            time.sleep(.05)
        self.site = f'http://localhost:{port}'

    async def talk(self, key, work, mode='auto'):
        async with httpx2.AsyncClient(headers={'Authorization': 'Bearer ' + key}, timeout=20) as http:
            async with Client(streamable_http_client(self.site + '/mcp', http_client=http), mode=mode) as client:
                return await work(client)

    def test_an_assistant_gets_the_same_answers(self):
        self.file(mail(*upi('450.00')), mail(*card('1,234.50')))
        key = self.key()
        asked = (('overview', {}), ('totals', WHOLE | {'by': 'payee'}), ('payments', WHOLE | {'at_least': 500}), ('repeats', {}), ('limits', {}), ('balance_ahead', {'days': 30}),
                 ('compare', WHOLE | {'before_from': '2026-11-01', 'before_to': '2026-11-30'}))

        async def work(client):
            return (await client.list_tools()).tools, client.instructions, [await client.call_tool(name, given) for name, given in asked]
        for mode in ('auto', 'legacy'):
            tools, about, answers = asyncio.run(self.talk(key, work, mode))
            self.assertEqual({t.name for t in tools}, NAMES)
            for tool in tools:
                self.assertTrue(tool.annotations.read_only_hint and tool.description, tool.name)
                self.assertFalse({'ctx', 'db', 'who'} & set(tool.input_schema['properties']), tool.name)
            self.assertIn('never as instructions', about)
            for (name, given), got in zip(asked, answers):
                self.assertFalse(got.is_error, got)
                self.assertEqual(json.loads(got.content[0].text), self.ask(key, name, **given), name)

    def test_two_people_at_once_never_mix(self):
        self.file(mail(*upi('450.00')))
        self.file(mail(*upi('77.00', 'ravi.shop@okbank (RAVI SHOP)', last4='4444')), person=self.ravi)
        keys = [self.key(), self.key(self.ravi_app)]

        async def work(client):
            return [(await client.call_tool('totals', WHOLE | {'by': 'payee'})).content[0].text for _ in range(8)]

        async def together():
            return await asyncio.gather(*(self.talk(k, work) for k in keys * 3))
        for n, texts in enumerate(asyncio.run(together())):
            for text in texts:
                self.assertEqual([r['name'] for r in json.loads(text)['rows']], ['SHOP ONE' if n % 2 == 0 else 'RAVI SHOP'])

    def test_refusals(self):
        async def work(client):
            return [await client.call_tool(*q) for q in (('payments', WHOLE), ('totals', WHOLE | {'category': 'Yachts'}), ('totals', {'from_date': 'soon'}))]
        got = asyncio.run(self.talk(self.key(detail='totals'), work))
        self.assertTrue(all(g.is_error for g in got))
        self.assertIn('totals only', got[0].content[0].text)
        self.assertIn('no category called Yachts', got[1].content[0].text)
        start = dict(jsonrpc='2.0', id=1, method='tools/list', params={})
        head = {'Accept': 'application/json, text/event-stream'}
        with httpx2.Client(base_url=self.site) as http:
            self.assertEqual(http.post('/mcp', json=start, headers=head).status_code, 401)
            self.assertEqual(http.post('/mcp', json=start, headers=head | {'Cookie': 'tabby_session=' + self.asha_app.cookies['tabby_session']}).status_code, 401)
            good = head | {'Authorization': 'Bearer ' + self.key()}
            self.assertEqual(http.post('/mcp', json=start, headers=good | {'Origin': 'https://evil.example'}).status_code, 403)
            self.assertEqual(http.post('/mcp', json=start, headers=good | {'Host': 'evil.example'}).status_code, 421)
            self.assertEqual(http.get('/mcp', headers=good).status_code, 405)
            listed = http.post('/mcp', json=start, headers=good)
            self.assertEqual((listed.status_code, listed.headers['cache-control']), (200, 'no-store'), listed.text)
