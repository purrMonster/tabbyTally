"""Signing in through an OpenID Connect provider, such as Authelia. Off until OIDC_ISSUER is set.

The authorization code flow with PKCE, a state and a nonce, for a client that has a secret. What the provider says is
believed only after its signature, sender, audience and age are checked."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote_plus, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jwt

CALLBACK = '/api/oidc/callback'
MINUTES, KEEP = 10, 3600
SIGNATURES = ('RS256', 'PS256', 'ES256', 'EdDSA')


class Trouble(Exception):
    """The code picks the words on the sign-in page. The reason goes to the log and holds nothing personal."""
    def __init__(self, code, reason=''):
        super().__init__(code)
        self.code = code
        if reason:
            print(f'oidc: {reason}', file=sys.stderr, flush=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Provider:
    def __init__(self, issuer, client_id, secret, site, name='Authelia', signup=False):
        address = urlsplit(issuer)
        if address.scheme != 'https' and address.hostname not in ('localhost', '127.0.0.1'):
            raise ValueError('OIDC_ISSUER must start with https://')
        if not client_id or not secret:
            raise ValueError('OIDC_ISSUER is set, so OIDC_CLIENT_ID and OIDC_CLIENT_SECRET are needed too')
        self.issuer, self.client_id, self.secret, self.name, self.signup = issuer, client_id, secret, name, signup
        self.scheme, self.back = address.scheme, site + CALLBACK
        self.web = build_opener(NoRedirect)
        self.saved = {}

    def fetch(self, url, form=None, **headers):
        if urlsplit(url).scheme != self.scheme:
            raise Trouble('failed', 'the provider gave an address that is not https')
        try:
            with self.web.open(Request(url, urlencode(form).encode() if form else None, {'Accept': 'application/json', **headers}), timeout=10) as answer:
                return json.loads(answer.read(1_000_000))
        except HTTPError as error:
            # Such as invalid_client, when the secret is not the one the provider knows.
            try:
                said = str(json.loads(error.read(10_000)).get('error', ''))[:60]
            except (ValueError, AttributeError):
                said = ''
            raise Trouble('down' if error.code >= 500 else 'failed', f'{urlsplit(url).path} answered {error.code} {said}') from None
        except (OSError, ValueError) as error:
            raise Trouble('down', f'{urlsplit(url).path}: {type(error).__name__}') from None

    def kept(self, what, url, fresh=False):
        value, until = self.saved.get(what, (None, 0))
        if fresh or time.monotonic() > until:
            value = self.fetch(url)
            self.saved[what] = value, time.monotonic() + KEEP
        return value

    def about(self):
        found = self.kept('about', self.issuer.rstrip('/') + '/.well-known/openid-configuration')
        if found.get('issuer') != self.issuer:
            self.saved.clear()
            raise Trouble('failed', 'the provider calls itself something else than OIDC_ISSUER')
        return found

    def start(self):
        """The provider's page to go to, and what this browser has to bring back."""
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        page = self.about()['authorization_endpoint']
        return page + ('&' if '?' in page else '?') + urlencode(dict(
            response_type='code', client_id=self.client_id, redirect_uri=self.back, scope='openid profile', state=state, nonce=nonce,
            code_challenge=proof, code_challenge_method='S256')), f'{state}.{nonce}.{verifier}'

    def finish(self, answer, brought):
        """Who signed in: the provider's number for them, their username and their name."""
        state, nonce, verifier = (brought.split('.') + [''] * 3)[:3]
        if not state or not hmac.compare_digest(state.encode(), answer.get('state', '').encode()):
            raise Trouble('expired')
        if 'error' in answer:
            raise Trouble('refused' if answer['error'] == 'access_denied' else 'failed', f"the provider said {answer['error'][:60]!r}")
        if answer.get('iss', self.issuer) != self.issuer or not answer.get('code'):
            raise Trouble('failed', 'the answer came from another provider or has no code')
        about = self.about()
        login = base64.b64encode(f'{quote_plus(self.client_id)}:{quote_plus(self.secret)}'.encode()).decode()
        tokens = self.fetch(about['token_endpoint'], dict(grant_type='authorization_code', code=answer['code'], redirect_uri=self.back, code_verifier=verifier),
                            Authorization='Basic ' + login)
        claims = self.checked(tokens.get('id_token', ''), nonce)
        # Authelia leaves names out of the signed token, so they come from here.
        more = self.fetch(about['userinfo_endpoint'], Authorization='Bearer ' + str(tokens.get('access_token', '')))
        if more.get('sub') != claims['sub']:
            raise Trouble('failed', 'the two answers are about different people')
        return claims['sub'], str(more.get('preferred_username') or ''), str(more.get('name') or '')

    def checked(self, token, nonce):
        try:
            claims = jwt.decode(token, self.key(jwt.get_unverified_header(token)), algorithms=SIGNATURES, audience=self.client_id, issuer=self.issuer,
                                leeway=60, options=dict(require=['iss', 'sub', 'aud', 'exp', 'iat']))
        except jwt.PyJWTError as error:
            raise Trouble('failed', f'the signed token was refused: {type(error).__name__}') from None
        if not hmac.compare_digest(str(claims.get('nonce', '')).encode(), nonce.encode()) or claims.get('azp', self.client_id) != self.client_id:
            raise Trouble('failed', 'the signed token belongs to another sign-in')
        return claims

    def key(self, header):
        # A key this app has not seen may be new, so the list is read once more before saying no.
        for fresh in (False, True):
            keys = jwt.PyJWKSet.from_dict(self.kept('keys', self.about()['jwks_uri'], fresh)).keys
            match = [k for k in keys if k.public_key_use in (None, 'sig') and ('kid' not in header or k.key_id == header['kid'])]
            if match:
                return match[0]
        raise Trouble('failed', 'the token is signed with a key the provider does not list')


def from_settings(site, settings=os.environ):
    if not settings.get('OIDC_ISSUER'):
        return None
    file = settings.get('OIDC_CLIENT_SECRET_FILE')
    secret = Path(file).read_text(encoding='utf-8').strip() if file else settings.get('OIDC_CLIENT_SECRET', '')
    return Provider(settings['OIDC_ISSUER'], settings.get('OIDC_CLIENT_ID', ''), secret, site, settings.get('OIDC_NAME') or 'Authelia', settings.get('OIDC_SIGNUP') == '1')
