"""Uses the whole app in a browser the way two people would, on made-up mail, and saves pictures of every page.

Reader, worker and web app run as the same separate programs, with the same database logins, as in real use."""
from datetime import datetime, timedelta
import imaplib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

from .support import BAD, IST, card, mail, upi

NOW = datetime.now(IST).replace(microsecond=0)
PICTURES, KEYS, SITE = Path('/pictures'), Path('/keys'), 'http://localhost:8790'
PASSWORD = 'a made-up test password'
SEED = dict(
    categories=[dict(name=n, kind=k) for n, k in (('Groceries', 'spending'), ('Eating out', 'spending'), ('Health', 'spending'), ('Transport', 'spending'),
                                                  ('Subscriptions', 'spending'), ('Salary', 'income'), ('Interest', 'income'))],
    people=[dict(name='Asha', color='blue', accounts=[
        dict(name='HDFC savings', bank='HDFC Bank', kind='bank', numbers=[dict(product='account', last4='1111')]),
        dict(name='HDFC card', bank='HDFC Bank', kind='card', numbers=[dict(product='card', last4='2222')]),
        dict(name='Axis card', bank='Axis Bank', kind='card', numbers=[dict(product='card', last4='7777')])],
        payees=[dict(name='Green Grocer', category='Groceries', seen_as=['green.grocer@okbank (GREEN GROCER AND SONS)']),
                dict(name='Corner Cafe', category='Eating out', seen_as=['CORNER CAFE'])]),
            dict(name='Ravi', color='orange', accounts=[dict(name='HDFC savings', bank='HDFC Bank', kind='bank', numbers=[dict(product='account', last4='4444')])])])


def mails():
    def back(days, hour=11, minute=5):
        return (NOW - timedelta(days=days)).replace(hour=hour, minute=minute, second=9)
    short, long = lambda d: back(d).strftime('%d-%m-%y'), lambda d: back(d).strftime('%d %b, %Y')
    axis = 'purelymail.com; dkim=pass header.d=axis.bank.in; dmarc=pass header.from=axis.bank.in'
    yield mail(*upi('640.00', 'green.grocer@okbank (GREEN GROCER AND SONS)', short(0), '700000000001'), when=back(0, 0, 2))
    yield mail(*card('285.00', 'CORNER CAFE', long(1), '09:14:22'), when=back(1, 9))
    yield mail(*card('1,49,999.00', 'A SHOP WITH A REALLY LONG REGISTERED NAME PRIVATE LIMITED BENGALURU', long(1), '18:40:02'), when=back(1, 18))
    for n in range(7):
        yield mail(*upi(f'{40 + n}.00', f'auto.driver{n}@okbank (DRIVER {n})', short(2), f'70000000001{n}'), when=back(2, 8 + n))
    yield mail(*card('20.00', 'CLOUD SERVICE', long(3), '22:10:41', currency='USD'), when=back(3, 22))
    yield mail(*card('999.00', 'BOOK SHOP', long(3), '12:10:41', last4='8888'), when=back(3, 12))
    yield mail('Transaction alert', f'Dear Customer, INR 899.00 spent on your Axis Bank Credit Card ending 7777 at PET CLINIC on {back(4):%d-%m-%Y}.\n'
               'Available limit: INR 50,000.00', sender='alerts@axis.bank.in', when=back(4), checks=axis)
    yield mail(*upi('9,999.00', 'refund.desk@okbank (KYC UPDATE)', short(0), '700000000666'), checks=BAD, when=back(0, 0, 1))
    yield mail('Your OTP', '123456 is your OTP for a transaction of Rs. 500.00.', when=back(1, 9))
    yield mail('Autopay reminder', 'Rs. 649.00 will be debited from your account on 28-12-2026 for STREAMING.', when=back(2, 9))
    yield mail('Payment received', 'You paid Rs. 120.00', sender='billing@paywallet.example', name='Pay Wallet', when=back(1, 10))
    yield mail('Dinner on Friday?', 'private words', sender='friend@gmail.com', name='A Friend', when=back(1, 20))


def programs():
    subprocess.run(['tabby-ledger', 'keys'], check=True)
    subprocess.run(['tabby-ledger', 'setup'], check=True)
    subprocess.run(['tabby-ledger', 'import'], input=json.dumps(SEED), text=True, check=True)
    for role, user, command, cwd in (('reader', 'imap_receiver_runtime', [sys.executable, '-m', 'src.cli', 'observe'], '/app/imap-receiver'),
                                     ('worker', 'tabby_worker', ['tabby-ledger', 'worker'], '/'), ('web', 'tabby_web', ['tabby-ledger', 'web'], '/')):
        environment = dict(os.environ, PGUSER=user, PGPASSWORD_FILE=str(KEYS / role / 'database'), RECONCILE_SECONDS='10',
                           MAILROOM_KEY_FILE=str(KEYS / 'reader/mail_key'), MAILROOM_PUBLIC_KEY_FILE=str(KEYS / 'web/mail_key_public'))
        environment.pop('PGPASSWORD')
        yield subprocess.Popen(command, cwd=cwd, env=environment, stdout=open(f'/tmp/{role}.log', 'w'), stderr=subprocess.STDOUT)


CONTRAST = """() => {
  const parse = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return [m[0], m[1], m[2], m[3] ?? 1] }
  const light = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4 }); return .2126 * r + .7152 * g + .0722 * b }
  const bad = new Set()
  const dialog = document.querySelector('dialog[open]')
  for (const el of (dialog ?? document.body).querySelectorAll('*')) {
    if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) || !el.checkVisibility() || el.closest('.sr, :disabled, option')) continue
    let up = el, back = [0, 0, 0, 0]
    while (up && back[3] < 1) { back = parse(getComputedStyle(up).backgroundColor); up = up.parentElement }
    const a = light(parse(getComputedStyle(el).color)), b = light(back), ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05)
    if (ratio < 4.5) bad.add(ratio.toFixed(2) + ' ' + el.textContent.trim().slice(0, 40))
  }
  return [...bad]
}"""
SMALL = """() => [...document.querySelectorAll('button, a, input, select, textarea')].filter((e) => e.checkVisibility() && !e.closest('.skip, .choice, .check, .switch, p') )
  .map((e) => [e, e.getBoundingClientRect()]).filter(([, r]) => r.width && (r.height < 43.5 || r.width < 43.5)).map(([e, r]) => `${e.textContent.slice(0, 30)} ${Math.round(r.width)}x${Math.round(r.height)}`)"""


class Tour:
    def __init__(self, page, name):
        self.page, self.name, self.count, self.faults = page, name, 0, []
        page.on('console', lambda m: self.faults.append('console: ' + m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: self.faults.append('page error: ' + str(e)))

    def look(self, what):
        self.count += 1
        self.page.wait_for_timeout(1100)
        size = self.page.evaluate('() => [document.documentElement.scrollWidth, innerWidth]')
        if size[0] > size[1]:
            self.faults.append(f'{what}: page is wider than the screen {size}')
        for name, script in (('contrast', CONTRAST), ('small target', SMALL)):
            self.faults += [f'{what}: {name} {found}' for found in self.page.evaluate(script)]
        # A sheet is fixed to the screen, so a full-page picture would cut it off.
        self.page.screenshot(path=PICTURES / f'{self.name}-{self.count:02}-{what}.png', full_page=not self.page.locator('dialog[open]').count())


def main():
    running = list(programs())
    for _ in range(100):
        try:
            urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8790/api/health', headers={'Host': 'localhost'}))
            break
        except OSError:
            time.sleep(0.2)
    with imaplib.IMAP4_SSL('imap.purelymail.com', ssl_context=ssl.create_default_context()) as box:
        box.login('asha@example.test', 'made-up-one')
        for raw in mails():
            box.append('INBOX', None, NOW, raw)
    faults = []
    try:
        with sync_playwright() as play:
            browser = play.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
            desk = browser.new_context(viewport=dict(width=1280, height=860), locale='en-IN', timezone_id='Asia/Kolkata')
            page = desk.new_page()
            page.set_default_timeout(15000)
            tour = Tour(page, 'desktop')
            link = subprocess.run(['tabby-ledger', 'first-link'], capture_output=True, text=True, check=True).stdout.strip()
            page.goto(SITE + link)
            page.get_by_label('New password').fill(PASSWORD)
            tour.look('join')
            page.get_by_role('button', name='Start').click()
            expect(page.get_by_text('Connect a mailbox to begin')).to_be_visible()
            tour.look('empty')
            page.get_by_role('main').get_by_role('link', name='Connect a mailbox').click()
            page.get_by_label('Email address').fill('asha@example.test')
            page.get_by_label('Mailbox password').fill('wrong on purpose')
            page.get_by_role('button', name='Connect', exact=True).click()
            expect(page.get_by_text('The mailbox refused the password')).to_be_visible(timeout=40000)
            tour.look('wrong-mail-password')
            page.get_by_role('button', name='Change password').click()
            page.get_by_label('New mailbox password').fill('made-up-one')
            page.get_by_role('button', name='Save password').click()
            expect(page.get_by_text('Read at').first).to_be_visible(timeout=40000)
            tour.look('settings')
            for part in ('Accounts and cards', 'Senders', 'Categories', 'People'):
                page.get_by_role('link', name=part).click()
                expect(page.get_by_role('heading', name=part, level=2)).to_be_visible()
                tour.look('settings-' + part.split()[0].lower())
            page.get_by_role('link', name='Today').click()
            expect(page.get_by_text('Green Grocer').first).to_be_visible(timeout=30000)
            expect(page.get_by_text('Suspicious email')).to_be_visible()
            expect(page.get_by_text('Pay Wallet')).to_be_visible()
            for hidden in ('Dinner on Friday', 'A Friend'):
                expect(page.get_by_text(hidden)).to_have_count(0)
            tour.look('today')
            clinic = page.locator('li.ask', has_text='PET CLINIC')
            clinic.get_by_role('button', name='Add to ledger').click()
            expect(clinic).to_have_count(0)
            book = page.locator('li.ask', has_text='BOOK SHOP')
            book.get_by_label('Which account ends 8888?').select_option(label='HDFC card')
            book.get_by_role('button', name='Link it').click()
            expect(book).to_have_count(0)
            expect(page.locator('.row', has_text='BOOK SHOP')).to_be_visible(timeout=25000)
            page.locator('.row', has_text='BOOK SHOP').click()
            page.get_by_label('Name', exact=True).fill('Book Shop')
            page.locator('dialog').get_by_label('Category', exact=True).select_option(label='Eating out')
            page.locator('dialog').get_by_label('Note').fill('a present')
            page.get_by_role('button', name='Show the email').click()
            expect(page.locator('dialog pre')).to_contain_text('999.00')
            tour.look('entry')
            page.get_by_role('button', name='Save changes').click()
            expect(page.locator('dialog')).to_have_count(0)
            expect(page.locator('.row', has_text='Book Shop')).to_contain_text('Eating out')
            page.get_by_role('link', name='Ledger').click()
            page.get_by_role('button', name='Add an entry').click()
            page.get_by_label('Amount in rupees').fill('1,250.50')
            page.locator('dialog').get_by_label('Account').select_option(label='HDFC savings')
            page.get_by_label('Paid to').fill('Tailor')
            tour.look('add-by-hand')
            page.get_by_role('button', name='Add to ledger').click()
            expect(page.locator('.row', has_text='Tailor')).to_be_visible()
            tour.look('ledger')
            page.get_by_label('Search').fill('driver')
            expect(page.get_by_role('status')).to_contain_text('7 of')
            page.get_by_role('button', name='Clear filters').click()
            page.locator('.row', has_text='Tailor').click()
            page.get_by_role('button', name='This is not a payment').click()
            page.get_by_label('Why is this not a payment?').fill('Entered twice')
            page.get_by_role('button', name='Remove entry').click()
            expect(page.locator('.row', has_text='Tailor')).to_contain_text('Removed')
            page.keyboard.press('Tab')
            page.get_by_role('link', name='Settings').click()
            page.get_by_role('link', name='People').click()
            page.get_by_role('button', name='Make an invite link').click()
            invite = page.locator('.invite code').inner_text()
            other = browser.new_context(viewport=dict(width=390, height=844), locale='en-IN', timezone_id='Asia/Kolkata', has_touch=True)
            second = other.new_page()
            second.goto(invite)
            second.get_by_label('New password').fill(PASSWORD + ' two')
            second.get_by_role('button', name='Start').click()
            expect(second.get_by_text('Connect a mailbox to begin')).to_be_visible()
            for secret in ('Green Grocer', 'Book Shop', 'asha@example.test'):
                expect(second.get_by_text(secret)).to_have_count(0)
            faults += tour.faults
            for name, options in (('dark', dict(viewport=dict(width=1280, height=860), color_scheme='dark')),
                                  ('phone', dict(viewport=dict(width=390, height=844), has_touch=True)),
                                  ('small-phone', dict(viewport=dict(width=320, height=640), has_touch=True, color_scheme='dark'))):
                context = browser.new_context(locale='en-IN', timezone_id='Asia/Kolkata', **options)
                page = context.new_page()
                tour = Tour(page, name)
                page.goto(SITE)
                page.get_by_role('button', name='Asha').click()
                page.get_by_label('Password for Asha').fill(PASSWORD)
                tour.look('sign-in')
                page.get_by_role('button', name='Sign in').click()
                expect(page.locator('.row').first).to_be_visible()
                tour.look('today')
                page.get_by_role('link', name='Ledger').click()
                expect(page.locator('.row').first).to_be_visible()
                tour.look('ledger')
                page.locator('.row', has_text='REALLY LONG').click()
                expect(page.get_by_text('Where the money moved')).to_be_visible()
                tour.look('entry')
                page.keyboard.press('Escape')
                expect(page.locator('dialog')).to_have_count(0)
                page.get_by_role('link', name='Settings').click()
                expect(page.get_by_role('link', name='Accounts and cards')).to_be_visible()
                tour.look('settings')
                page.get_by_role('link', name='Accounts and cards').click()
                expect(page.get_by_role('heading', name='Accounts and cards')).to_be_visible()
                tour.look('settings-accounts')
                faults += [f'{name}: {fault}' for fault in tour.faults]
            browser.close()
    except Exception as error:
        faults.append(f'stopped: {error}')
        try:
            page.screenshot(path=PICTURES / 'stopped.png', full_page=True)
        except Exception:
            pass
    for program in running:
        program.terminate()
    for role in ('reader', 'worker', 'web'):
        text = Path(f'/tmp/{role}.log').read_text()
        faults += [f'{role}: a password is in the log' for secret in ('made-up-one', 'wrong on purpose', PASSWORD) if secret in text]
        (PICTURES / f'{role}.log').write_text(text)
    (PICTURES / 'faults.txt').write_text('\n'.join(dict.fromkeys(faults)))
    print('FAULTS', len(faults), *dict.fromkeys(faults), sep='\n')


if __name__ == '__main__':
    main()
