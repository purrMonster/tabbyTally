"""Signs in through a real Authelia in a browser, over https, set up the way the fleet sets up its apps."""
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

from .walkthrough import KEYS, PICTURES, Tour

ROOT, HOME = Path('/authelia'), Path('/authelia/config')
SIGN_IN, SITE = 'https://authelia.example.test:9091', 'https://tabbytally.example.test:8443'
WORDS = {name: secrets.token_hex(12) for name in ('asha', 'ravi', 'client')}


def inside(*command, **options):
    return subprocess.run(['chroot', str(ROOT), '/app/authelia', *command], capture_output=True, text=True, check=True, **options).stdout


def hashed(kind, word):
    return inside('crypto', 'hash', 'generate', *kind, '--password', word).strip().rsplit(' ', 1)[-1]


def configure():
    HOME.mkdir(exist_ok=True)
    for name, source in (('site.crt', '/shared/mail.crt'), ('site.key', '/private/mail.key')):
        (HOME / name).write_text(Path(source).read_text())
    subprocess.run(['openssl', 'genrsa', '-out', str(HOME / 'sign.key'), '2048'], check=True, capture_output=True)
    key = (HOME / 'sign.key').read_text().replace('\n', '\\n')
    argon = ('argon2', '--memory', '8192', '--iterations', '1')
    (HOME / 'users.json').write_text(json.dumps(dict(users={
        n: dict(displayname=f'{n.capitalize()} at home', password=hashed(argon, WORDS[n]), email=f'{n}@example.test', groups=['household']) for n in ('asha', 'ravi')})))
    (HOME / 'configuration.yml').write_text(f'''
server: {{ address: 'tcp://0.0.0.0:9091/', tls: {{ certificate: '/config/site.crt', key: '/config/site.key' }} }}
log: {{ level: 'info' }}
identity_validation: {{ reset_password: {{ jwt_secret: '{secrets.token_hex(32)}' }} }}
authentication_backend: {{ file: {{ path: '/config/users.json' }} }}
access_control: {{ default_policy: 'one_factor' }}
session: {{ secret: '{secrets.token_hex(32)}', cookies: [ {{ domain: 'example.test', authelia_url: '{SIGN_IN}' }} ] }}
storage: {{ encryption_key: '{secrets.token_hex(32)}', local: {{ path: '/config/db.sqlite3' }} }}
notifier: {{ disable_startup_check: true, filesystem: {{ filename: '/config/mail.txt' }} }}
ntp: {{ disable_startup_check: true }}
identity_providers:
  oidc:
    hmac_secret: '{secrets.token_hex(32)}'
    jwks: [ {{ key: "{key}" }} ]
    clients:
      - client_id: 'tabbytally'
        client_name: 'tabbyTally'
        client_secret: '{hashed(("pbkdf2",), WORDS["client"])}'
        public: false
        authorization_policy: 'one_factor'
        require_pkce: true
        pkce_challenge_method: 'S256'
        redirect_uris: [ '{SITE}/api/oidc/callback' ]
        scopes: [ 'openid', 'profile' ]
        response_types: [ 'code' ]
        grant_types: [ 'authorization_code' ]
        access_token_signed_response_alg: 'none'
        userinfo_signed_response_alg: 'none'
        token_endpoint_auth_method: 'client_secret_basic'
''')


def wait(url):
    for _ in range(100):
        try:
            return urllib.request.urlopen(url, context=ssl.create_default_context()).read()
        except OSError:
            time.sleep(.2)
    raise RuntimeError('No answer from ' + url)


def main():
    configure()
    log = open('/tmp/authelia.log', 'w')
    running = [subprocess.Popen(['chroot', str(ROOT), '/app/authelia', '--config', '/config/configuration.yml'], stdout=log, stderr=log)]
    for command in (['keys'], ['setup'], ['people', 'add', 'asha', 'Asha', '--oidc']):
        subprocess.run(['tabby-ledger', *command], check=True)
    environment = dict(os.environ, PGUSER='tabby_web', PGPASSWORD_FILE=str(KEYS / 'web/database'), MAILROOM_PUBLIC_KEY_FILE=str(KEYS / 'web/mail_key_public'),
                       WEB_URL=SITE, OIDC_ISSUER=SIGN_IN, OIDC_CLIENT_ID='tabbytally', OIDC_CLIENT_SECRET=WORDS['client'])
    environment.pop('PGPASSWORD')
    weblog = open('/tmp/web.log', 'w')
    # In real use something in front of the app, such as Traefik, provides the https.
    running.append(subprocess.Popen(['uvicorn', 'tabby_ledger.api:app', '--port', '8443', '--ssl-certfile', '/shared/mail.crt', '--ssl-keyfile', '/private/mail.key'],
                                    env=environment, stdout=weblog, stderr=weblog))
    faults, page = [], None
    try:
        wait(SIGN_IN + '/api/health')
        wait(SITE + '/api/health')
        with sync_playwright() as play:
            browser = play.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])

            def arrive(name, **options):
                page = browser.new_context(ignore_https_errors=True, locale='en-IN', **options).new_page()
                page.set_default_timeout(20000)
                page.goto(SITE)
                return page, Tour(page, name)

            def through(page, person):
                page.get_by_role('link', name='Sign in with Authelia').click()
                page.locator('#username-textfield').fill(person)
                page.locator('#password-textfield').fill(WORDS[person])
                page.locator('#sign-in-button').click()
                page.locator('#openid-consent-accept').click()
            page, tour = arrive('authelia-desktop', viewport=dict(width=1280, height=860))
            expect(page.get_by_label('Password')).to_be_visible()
            tour.look('both-ways')
            through(page, 'asha')
            expect(page.get_by_text('Connect a mailbox to begin')).to_be_visible()
            page.goto(SITE + '/#/settings/people')
            expect(page.get_by_text('You sign in as asha')).to_be_visible()
            expect(page.get_by_role('button', name='Change password')).to_have_count(0)
            tour.look('people')
            page.get_by_role('button', name='Sign out', exact=True).click()
            expect(page.get_by_role('link', name='Sign in with Authelia')).to_be_visible()
            # Authelia knows someone the app does not.
            page, tour2 = arrive('authelia-phone', viewport=dict(width=390, height=844), has_touch=True, color_scheme='dark')
            through(page, 'ravi')
            expect(page.get_by_text('Authelia knows you, but this app does not yet')).to_be_visible()
            tour2.look('not-added')
            subprocess.run(['tabby-ledger', 'people', 'add', 'ravi', 'Ravi', '--oidc'], check=True)
            page.get_by_role('link', name='Sign in with Authelia').click()
            page.locator('#openid-consent-accept').click()
            expect(page.get_by_text('Connect a mailbox to begin')).to_be_visible()
            # What Authelia's own pages print is not this app's.
            faults = [f for t in (tour, tour2) for f in t.faults if not f.startswith('console: ')]
            browser.close()
    except Exception as error:
        faults.append(f'authelia stopped: {error}')
        if page:
            page.screenshot(path=PICTURES / 'authelia-stopped.png')
    for program in running:
        program.terminate()
    said = Path('/tmp/web.log').read_text()
    faults += ['authelia: a password is in the log' for word in WORDS.values() if word in said]
    if faults:
        print(Path('/tmp/authelia.log').read_text()[-3000:], said[-3000:], sep='\n')
    (PICTURES / 'authelia-faults.txt').write_text('\n'.join(faults))
    print('FAULTS', len(faults), *faults, sep='\n')


if __name__ == '__main__':
    main()
