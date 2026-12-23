"""Signing in through a provider: a small one made for the tests, which can also lie."""
import base64
from contextlib import redirect_stdout
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import threading
import time
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from tabby_ledger import api, cli, oidc, people, people_cli
from .test_api import PASSWORD, WebCase

SECRET = 'made-up & secret'


class Provider(BaseHTTPRequestHandler):
    """Behaves like Authelia: names come only from the userinfo page."""
    key, other = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))

    def log_message(self, *_):
        pass

    def reply(self, body, code=200):
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        me, site = self.server.me, self.server.site
        if self.path.endswith('openid-configuration'):
            self.reply(dict(issuer=me.issuer or site, authorization_endpoint=site + '/authorize', token_endpoint=site + '/token', userinfo_endpoint=site + '/userinfo', jwks_uri=site + '/keys'))
        elif self.path == '/keys':
            self.reply(dict(keys=[json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key())) | dict(kid='one', use='sig', alg='RS256')]))
        elif self.path == '/userinfo':
            self.reply(dict(sub=me.info_sub or me.sub, preferred_username=me.username, name=me.name), 200 if self.headers['Authorization'] == 'Bearer access' else 401)

    def do_POST(self):
        me = self.server.me
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode()).items()}
        proof = base64.urlsafe_b64encode(hashlib.sha256(form['code_verifier'].encode()).digest()).rstrip(b'=').decode()
        login = base64.b64decode(self.headers['Authorization'].removeprefix('Basic ')).decode()
        if login != 'tabbytally:made-up+%26+secret':
            return self.reply(dict(error='invalid_client'), 401)
        if form['code'] != 'a-code' or proof != me.asked['code_challenge'] or form['redirect_uri'] != me.asked['redirect_uri']:
            return self.reply(dict(error='invalid_grant'), 400)
        claims = dict(iss=self.server.site, sub=me.sub, aud='tabbytally', iat=int(time.time()), exp=int(time.time()) + 300, nonce=me.asked['nonce']) | me.claims
        self.reply(dict(access_token='access', token_type='bearer', id_token=jwt.encode(claims, me.key or self.key, algorithm='RS256', headers=dict(kid=me.kid))))


class SignIn(WebCase):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.server.site = f'http://127.0.0.1:{self.server.server_port}'
        self.they = self.server.me = SimpleNamespace(sub='number-1', info_sub=None, username='asha', name='Asha K', issuer=None, claims={}, key=None, kid='one', asked=None)
        self.use(oidc.Provider(self.server.site, 'tabbytally', SECRET, 'http://localhost'))

    def use(self, provider, **more):
        patch = mock.patch.multiple(api, PROVIDER=provider, **more)
        patch.start()
        self.addCleanup(patch.stop)

    def go(self, app=None, **answer):
        """What a browser does. Returns it and the page it ends on."""
        app = app or self.browser()
        page = app.get('/api/oidc/start', follow_redirects=False).headers['location']
        if not page.startswith(self.server.site):
            return app, page
        self.they.asked = {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}
        back = app.get(oidc.CALLBACK, params=dict(code='a-code', state=self.they.asked['state'], iss=self.server.site) | answer, follow_redirects=False)
        self.assertEqual(back.status_code, 303)
        return app, back.headers['location']

    def who(self, app):
        me = app.get('/api/hello').json()['me']
        return me and me['username']

    def allow(self, username, on=True):
        people.expect_provider(self.db, people.find(self.db, username)['id'], on)

    def test_a_person_the_script_allowed(self):
        self.assertEqual(self.browser().get('/api/hello').json()['ways'], {'password': True, 'oidc': 'Authelia'})
        self.allow('asha')
        app, page = self.go()
        self.assertEqual((page, self.who(app)), ('/#/today', 'asha'))
        self.assertEqual({k: self.they.asked[k] for k in ('response_type', 'scope', 'code_challenge_method', 'redirect_uri')},
                         dict(response_type='code', scope='openid profile', code_challenge_method='S256', redirect_uri='http://localhost/api/oidc/callback'))
        # Their number counts from now on, not the username, and the password still works.
        self.they.username = 'renamed'
        self.assertEqual(self.who(self.go()[0]), 'asha')
        self.they.sub, self.they.username = 'number-2', 'asha'
        self.assertEqual(self.go()[1], '/#/sign-in/unknown')
        self.assertEqual(self.browser().post('/api/sign-in', json=dict(username='asha', password=PASSWORD)).status_code, 200)

    def test_a_username_alone_opens_nothing(self):
        app, page = self.go()
        self.assertEqual((page, self.who(app)), ('/#/sign-in/unknown', None))
        self.use(oidc.Provider(self.server.site, 'tabbytally', SECRET, 'http://localhost', signup=True))
        app, page = self.go()
        self.assertEqual((page, self.who(app)), ('/#/sign-in/taken', None))

    def test_new_accounts_only_when_switched_on(self):
        self.they.username, self.they.name = 'Zoya', ''
        self.assertEqual(self.go()[1], '/#/sign-in/unknown')
        self.assertEqual(self.count('ledger.people'), 2)
        self.use(oidc.Provider(self.server.site, 'tabbytally', SECRET, 'http://localhost', signup=True))
        app, _ = self.go()
        me = app.get('/api/hello').json()['me']
        self.assertEqual((me['username'], me['name'], me['has_password']), ('zoya', 'Zoya', False))
        self.assertGreater(len(app.get('/api/settings').json()['senders']), 3)
        self.assertEqual(app.get('/api/lists').json()['accounts'], [])
        self.go()
        self.assertEqual(self.count('ledger.people'), 3)
        self.they.sub, self.they.username = 'number-3', 'not a username!'
        self.assertEqual(self.go()[1], '/#/sign-in/unknown')

    def test_locked_and_switched_off(self):
        self.allow('asha')
        app, _ = self.go()
        self.allow('asha', False)
        self.assertEqual((self.who(app), self.go()[1]), (None, '/#/sign-in/unknown'))
        self.allow('asha')
        app, _ = self.go()
        people.lock(self.db, people.find(self.db, 'asha')['id'])
        self.assertEqual((self.who(app), self.go()[1]), (None, '/#/sign-in/unknown'))
        self.use(None)
        self.assertEqual(self.browser().get('/api/oidc/start').status_code, 404)

    def test_answers_that_are_not_right(self):
        self.allow('asha')
        now = int(time.time())
        for what, value in (('claims', dict(aud='another-app')), ('claims', dict(iss='https://evil.example')), ('claims', dict(exp=now - 600)), ('claims', dict(nonce='old')),
                            ('claims', dict(azp='another-app')), ('key', Provider.other), ('kid', 'two'), ('info_sub', 'number-9')):
            with self.subTest(what, value=str(value)[:40]), mock.patch.object(self.they, what, value):
                app, page = self.go()
                self.assertEqual((page, self.who(app)), ('/#/sign-in/failed', None))
        self.assertEqual(self.go(code='wrong')[1], '/#/sign-in/failed')
        self.assertEqual(self.go(iss='https://evil.example')[1], '/#/sign-in/failed')
        self.assertEqual(self.go(state='made-up')[1], '/#/sign-in/expired')
        self.assertEqual(self.go(error='access_denied')[1], '/#/sign-in/refused')
        # A link someone else prepared: this browser never started.
        self.assertEqual(self.browser().get(oidc.CALLBACK, params=dict(code='a-code', state=self.they.asked['state']), follow_redirects=False).headers['location'], '/#/sign-in/expired')
        self.assertEqual(self.go()[1], '/#/today')

    def test_an_unsigned_token(self):
        self.allow('asha')
        page = self.browser()
        page.get('/api/oidc/start', follow_redirects=False)
        with self.assertRaises(oidc.Trouble):
            api.PROVIDER.checked(jwt.encode(dict(iss=self.server.site, sub='number-1', aud='tabbytally', iat=1, exp=9999999999, nonce='n'), None, algorithm='none', headers=dict(kid='one')), 'n')

    def test_a_wrong_secret_or_a_provider_that_is_away(self):
        self.use(oidc.Provider(self.server.site, 'tabbytally', 'wrong', 'http://localhost'))
        self.assertEqual(self.go()[1], '/#/sign-in/failed')
        self.they.issuer = 'https://somebody.example'
        self.use(oidc.Provider(self.server.site, 'tabbytally', SECRET, 'http://localhost'))
        self.assertEqual(self.go()[1], '/#/sign-in/failed')
        self.use(oidc.Provider('http://127.0.0.1:1', 'tabbytally', SECRET, 'http://localhost'))
        self.assertEqual(self.go()[1], '/#/sign-in/down')

    def test_only_the_provider(self):
        self.use(api.PROVIDER, PASSWORDS=False)
        app = self.browser()
        self.assertFalse(app.get('/api/hello').json()['ways']['password'])
        for answer in (app.post('/api/sign-in', json=dict(username='asha', password=PASSWORD)), app.get('/api/invite/x'), app.post('/api/invite/x', json=dict(password=PASSWORD)),
                       self.asha_app.post('/api/password', json=dict(current=PASSWORD, password=PASSWORD))):
            self.assertEqual(answer.status_code, 403)
        self.allow('asha')
        self.assertEqual(self.go()[1], '/#/today')
        with mock.patch.dict('os.environ', PASSWORD_SIGN_IN='0'):
            self.assertEqual(cli.first_link(self.db), '/')

    def test_cookies(self):
        self.allow('asha')
        app = self.browser()
        away = app.get('/api/oidc/start', follow_redirects=False).headers['set-cookie']
        for part in ('tabby_oidc=', 'HttpOnly', 'SameSite=lax', 'Max-Age=600'):
            self.assertIn(part, away)
        with mock.patch.object(api, 'SECURE', True):
            away = app.get('/api/oidc/start', follow_redirects=False).headers['set-cookie']
        self.assertTrue(away.startswith('__Host-tabby_oidc=') and 'Secure' in away and 'Path=/' in away)
        self.go(app)
        days = self.db.execute("SELECT max(expires_at-created_at) AS d FROM ledger.sessions WHERE token_hash=(SELECT token_hash FROM ledger.sessions ORDER BY created_at DESC LIMIT 1)").fetchone()['d'].days
        self.assertEqual(days, 7)

    def test_settings(self):
        good = dict(OIDC_ISSUER='https://authelia.example', OIDC_CLIENT_ID='tabbytally', OIDC_CLIENT_SECRET='x')
        self.assertIsNone(oidc.from_settings('http://localhost', {}))
        self.assertFalse(oidc.from_settings('http://localhost', good).signup)
        file = self.root / 'oidc'
        file.write_text('from a file\n')
        self.assertEqual(oidc.from_settings('http://localhost', good | dict(OIDC_CLIENT_SECRET_FILE=str(file))).secret, 'from a file')
        for bad in (dict(OIDC_ISSUER='http://authelia.example'), dict(OIDC_CLIENT_SECRET=''), dict(OIDC_CLIENT_ID='')):
            with self.assertRaises(ValueError):
                oidc.from_settings('http://localhost', good | bad)

    def test_the_script(self):
        def run(action, **more):
            said = io.StringIO()
            with redirect_stdout(said):
                self.assertEqual(people_cli.run(self.db, SimpleNamespace(action=action, **more)), 0)
            return said.getvalue()
        self.assertIn('Zoya can sign in at http://localhost:8790 through Authelia', run('add', username='zoya', name='Zoya', color=None, link=False, oidc=True))
        said = run('oidc', username='asha', off=False)
        self.assertIn('zoya  Zoya, can sign in through Authelia (not used yet)', said)
        self.assertIn('asha  Asha, can sign in, also through Authelia (not used yet)', said)
        self.go()
        self.assertIn('asha  Asha, can sign in, also through Authelia\n', run(None))
        self.assertIn('asha  Asha, can sign in\n', run('oidc', username='asha', off=True))
