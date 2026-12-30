"""Uses the whole app in a browser the way different people would, on made-up mail, and saves pictures of every page.

Reader, worker and web app run as the same separate programs, with the same database logins, as in real use."""
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
import imaplib
import json
import multiprocessing
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

from .support import BAD, IST, Lounge, card, mail, pdf, png, upi, with_files
from .test_statements import card_file

NOW = datetime.now(IST).replace(microsecond=0)
PICTURES, KEYS, SITE = Path('/pictures'), Path('/keys'), 'http://localhost:8790'
PASSWORD = 'a made-up test password'
TODAY = NOW.date()
def on(days):
    return str(TODAY + timedelta(days=days))


COMING = dict(
    balances=[dict(account='HDFC savings', paise=4125050, counted_at=str(NOW - timedelta(days=2)))],
    plans=[dict(name='Rent', kind='bill', account='HDFC savings', paise=2200000, first_on=on(4)),
           dict(name='HDFC card bill', kind='card', account='HDFC savings', paise=1350000, careful_paise=1600000, first_on=on(9), note='The statement comes on the 21st.'),
           dict(name='Pay', kind='in', account='HDFC savings', paise=6500000, first_on=on(12), weekend='before'),
           dict(name='Electricity', kind='bill', account='HDFC savings', paise=185000, first_on=on(1)),
           dict(name='Money for daily things', kind='everyday', account='HDFC savings', paise=600000, first_on=on(0)),
           dict(name='Ask the bank for a better loan rate', kind='date', every='once', first_on=on(200), remind_days=30)],
    limits=[dict(name='Eating out', paise=600000, every='month', categories=['Eating out']), dict(name='Groceries', paise=250000, every='week', categories=['Groceries']),
            dict(name='Health', paise=1800000, every='year', categories=['Health'])])
SEED = dict(
    groups=[dict(name='Lake House', people=['Asha', 'Ravi'], categories=[dict(name=n, kind=k) for n, k in (('Groceries', 'spending'), ('Eating out', 'spending'), ('Health', 'spending'), ('Transport', 'spending'),
                                                  ('Subscriptions', 'spending'), ('Salary', 'income'), ('Interest', 'income'))])],
    people=[dict(name='Asha', **COMING, accounts=[
        dict(name='HDFC savings', bank='HDFC Bank', kind='bank', numbers=[dict(product='account', last4='1111')]),
        dict(name='HDFC card', bank='HDFC Bank', kind='card', numbers=[dict(product='card', last4='2222')]),
        dict(name='Axis card', bank='Axis Bank', kind='card', numbers=[dict(product='card', last4='7777')])],
        payees=[dict(name='Green Grocer', category='Groceries', seen_as=['green.grocer@okbank (GREEN GROCER AND SONS)']),
                dict(name='Corner Cafe', category='Eating out', seen_as=['CORNER CAFE'])]),
            dict(name='Ravi', accounts=[dict(name='HDFC savings', bank='HDFC Bank', kind='bank', numbers=[dict(product='account', last4='4444')])])])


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
    yield mail(*upi('486.00', 'swiggy.stores@okbank (SWIGGY)', short(1), '700000000501'), when=back(1, 13))
    yield mail('Your Swiggy order was delivered', 'Item total Rs. 520.00\nDiscount Rs. 80.00\nDelivery fee Rs. 46.00\nOrder Total: Rs. 486.00', sender='noreply@swiggy.in', name='Swiggy',
               when=back(1, 14), checks='purelymail.com; dkim=pass header.d=swiggy.in; dmarc=pass header.from=swiggy.in')
    yield with_files(mail('Your order from Zomato', 'Thanks for your order. The invoice is attached.', sender='noreply@zomato.com', name='Zomato', when=back(1, 14, 20),
                          checks='purelymail.com; dkim=pass header.d=zomato.com; dmarc=pass header.from=zomato.com'),
                     ('Tax Invoice December 0042.pdf', pdf('Tax Invoice', ('Two coffees', '271.43'), ('Total GST', '13.57'), ('Grand Total', '285.00'))))
    yield with_files(mail('Your monthly invoice', 'Your invoice is attached.', sender='billing@supertails.com', name='Supertails', when=back(1, 12),
                          checks='purelymail.com; dkim=pass header.d=supertails.com; dmarc=pass header.from=supertails.com'), ('locked.pdf', pdf('Invoice', password='made-up')))
    yield with_files(mail('Your HDFC Bank Credit Card Statement', 'Dear Customer,\nYour statement is attached.', when=back(1, 7)), ('statement.pdf', pdf('Statement', password='made-up')))
    yield mail('Dinner on Friday?', 'private words', sender='friend@gmail.com', name='A Friend', when=back(1, 20))


def programs():
    subprocess.run(['tabby-ledger', 'keys'], check=True)
    subprocess.run(['tabby-ledger', 'setup'], check=True)
    subprocess.run(['tabby-ledger', 'import'], input=json.dumps(SEED), text=True, check=True)
    for role, user, command, cwd in (('reader', 'imap_receiver_runtime', [sys.executable, '-m', 'src.cli', 'observe'], '/app/imap-receiver'),
                                     ('worker', 'tabby_worker', ['tabby-ledger', 'worker'], '/'), ('web', 'tabby_web', ['tabby-ledger', 'web'], '/')):
        environment = dict(os.environ, PGUSER=user, PGPASSWORD_FILE=str(KEYS / role / 'database'), RECONCILE_SECONDS='10',
                           MAILROOM_KEY_FILE=str(KEYS / 'reader/mail_key'), MAILROOM_PUBLIC_KEY_FILE=str(KEYS / 'web/mail_key_public'),
                           MEOWGRAM_URL='http://127.0.0.1:8799', MEOWGRAM_USER='bot', MEOWGRAM_PASSWORD='made-up-bot-word')
        environment.pop('PGPASSWORD')
        yield subprocess.Popen(command, cwd=cwd, env=environment, stdout=open(f'/tmp/{role}.log', 'w'), stderr=subprocess.STDOUT)


CONTRAST = """() => {
  const parse = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return [m[0], m[1], m[2], m[3] ?? 1] }
  const light = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4 }); return .2126 * r + .7152 * g + .0722 * b }
  const bad = new Set()
  const dialog = document.querySelector('dialog[open]')
  for (const el of (dialog ?? document.body).querySelectorAll('*')) {
    if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) || !el.checkVisibility() || el.closest('.sr, :disabled, option')) continue
    // Glass lets the page through, so every layer counts, down to the first solid one.
    const layers = []
    for (let up = el; up && layers.at(-1)?.[3] !== 1; up = up.parentElement) layers.push(parse(getComputedStyle(up).backgroundColor))
    const back = layers.reduceRight((under, [r, g, b, a]) => [r, g, b].map((v, i) => v * a + under[i] * (1 - a)), [255, 255, 255])
    const a = light(parse(getComputedStyle(el).color)), b = light(back), ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05)
    if (ratio < 4.5) bad.add(ratio.toFixed(2) + ' ' + el.textContent.trim().slice(0, 40))
  }
  return [...bad]
}"""
SMALL = """() => [...document.querySelectorAll('button, a, input, select, textarea')].filter((e) => e.checkVisibility() && !e.closest('.skip, .choice, .check, .colors, .switch, p') )
  .map((e) => [e, e.getBoundingClientRect()]).filter(([, r]) => r.width && (r.height < 43.5 || r.width < 43.5)).map(([e, r]) => `${e.textContent.slice(0, 30)} ${Math.round(r.width)}x${Math.round(r.height)}`)"""


class Tour:
    def expected(self, words):
        """The browser reports every refused request. This one was refused on purpose, and must have happened."""
        self.faults.remove(next((f for f in self.faults if words in f), None))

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


def everything(page):
    """Today shows one thing at a time. This opens the whole pile."""
    page.get_by_role('button', name='Show everything').click()


LOOKS = (('dark', dict(viewport=dict(width=1280, height=860), color_scheme='dark')),
         ('tablet', dict(viewport=dict(width=800, height=1100), has_touch=True)),
         ('phone', dict(viewport=dict(width=390, height=844), has_touch=True)),
         ('small-phone', dict(viewport=dict(width=320, height=640), has_touch=True, color_scheme='dark')))


def visit(look):
    """One person on one kind of screen. Each runs as its own program, at the same time as the others."""
    name, options = look
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        tour = None
        try:
            context = browser.new_context(locale='en-IN', timezone_id='Asia/Kolkata', **options)
            page = context.new_page()
            tour = Tour(page, name)
            page.goto(SITE)
            expect(page.get_by_text('Asha')).to_have_count(0)
            page.get_by_label('Username').fill('asha')
            page.get_by_label('Password').fill(PASSWORD)
            tour.look('sign-in')
            page.get_by_role('button', name='Sign in').click()
            expect(page.locator('.longcat')).to_be_visible()
            tour.look('today')
            page.get_by_role('link', name='Ahead', exact=True).click()
            expect(page.get_by_text('HDFC savings, lowest on')).to_be_visible()
            page.get_by_role('slider').press('ArrowRight')
            tour.look('ahead')
            page.locator('.due li .link').first.click()
            expect(page.locator('dialog')).to_be_visible()
            tour.look('one-time')
            page.keyboard.press('Escape')
            page.get_by_role('link', name='Ledger').click()
            expect(page.locator('.row').first).to_be_visible()
            tour.look('ledger')
            page.locator('.row', has_text='REALLY LONG').click()
            expect(page.get_by_role('heading', name='What was this for?')).to_be_visible()
            tour.look('entry')
            page.get_by_role('button', name='More', exact=True).click()
            expect(page.get_by_text('Where the money moved')).to_be_visible()
            tour.look('entry-more')
            page.keyboard.press('Escape')
            expect(page.locator('dialog')).to_have_count(0)
            page.locator('.row', has_text='Book Shop').click()
            page.get_by_role('button', name='Change split').click()
            expect(page.locator('.splitter')).to_be_visible()
            page.get_by_role('button', name='Save split').scroll_into_view_if_needed()
            tour.look('split')
            page.keyboard.press('Escape')
            page.get_by_role('link', name='Shared', exact=True).click()
            expect(page.locator('.link', has_text='Ravi')).to_be_visible()
            tour.look('shared')
            page.locator('.link', has_text='Ravi').click()
            expect(page.get_by_text('What it is made of')).to_be_visible()
            tour.look('shared-with-a-person')
            page.keyboard.press('Escape')
            page.get_by_role('link', name='Invoices', exact=True).click()
            expect(page.locator('.row').first).to_be_visible()
            tour.look('invoices')
            page.locator('.row', has_text='Zomato').click()
            tour.look('invoice')
            page.keyboard.press('Escape')
            page.goto(SITE + '/#/reminders')
            expect(page.locator('.row').first).to_be_visible()
            tour.look('reminders')
            page.get_by_role('link', name='Ledger').click()
            page.get_by_role('button', name='Filters', exact=True).click()
            page.get_by_label('Look in all months').check()
            page.get_by_label('Search', exact=True).fill('green')
            expect(page.locator('.row')).to_have_count(1)
            # A full-page picture with the cursor still in a field moves the page under the next tap.
            page.get_by_label('Search', exact=True).blur()
            tour.look('ledger-all-months')
            page.locator('.row').click()
            expect(page.locator('dialog')).to_be_visible()
            page.get_by_role('button', name='More', exact=True).click()
            page.locator('.photo img').scroll_into_view_if_needed()
            tour.look('entry-with-a-bill')
            page.keyboard.press('Escape')
            page.get_by_role('link', name='Settings').click()
            expect(page.get_by_role('link', name='Accounts and cards')).to_be_visible()
            tour.look('settings')
            page.get_by_role('link', name='Accounts and cards').click()
            expect(page.get_by_role('heading', name='Accounts and cards')).to_be_visible()
            tour.look('settings-accounts')
            page.goto(SITE + '/#/starting')
            expect(page.locator('.groups li').first).to_be_visible()
            tour.look('categories-proposed')
            page.locator('.groups summary').first.click()
            tour.look('categories-proposed-payees')
            for part, shown in (('senders', '.senders'), ('statements', '.pad'), ('categories', '.names'), ('limits', '.links'), ('reminders', '.pad'), ('people', '.myself')):
                page.goto(SITE + '/#/settings/' + part)
                expect(page.locator(shown).first).to_be_visible()
                tour.look('settings-' + part)
        except Exception as error:
            page.screenshot(path=PICTURES / f'{name}-stopped.png')
            return [f'{name} stopped: {error}'] + (tour.faults if tour else [])
        return [f'{name}: {fault}' for fault in tour.faults]


def set_up():
    """Applies the proposal, after everybody else has looked at it."""
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        page = browser.new_context(viewport=dict(width=1280, height=860), locale='en-IN', timezone_id='Asia/Kolkata').new_page()
        page.set_default_timeout(15000)
        tour = Tour(page, 'set-up')
        try:
            page.goto(SITE)
            page.get_by_label('Username').fill('asha')
            page.get_by_label('Password').fill(PASSWORD)
            page.get_by_role('button', name='Sign in').click()
            everything(page)
            page.get_by_role('link', name='See the proposal').click()
            page.get_by_label('Name of the category').first.fill('The cat')
            page.get_by_label('Category for DRIVER 2').select_option(label='Transport')
            page.get_by_role('button', name='Add a category').click()
            expect(page.get_by_label('Name of the category').last).to_be_focused()
            page.keyboard.type('Rides to work')
            page.get_by_label('Category for DRIVER 3').select_option(label='Rides to work')
            tour.look('changed')
            page.get_by_role('button', name='Apply and sort 3 payments').click()
            expect(page.get_by_text('3 payments sorted. 2 new categories')).to_be_visible()
            tour.look('done')
            page.get_by_role('link', name='Open the ledger').click()
            for payee, category in (('PET CLINIC', 'The cat'), ('DRIVER 2', 'Transport'), ('DRIVER 3', 'Rides to work'), ('DRIVER 4', 'Sort')):
                expect(page.locator('.row', has_text=payee)).to_contain_text(category)
            page.goto(SITE + '/#/today')
            everything(page)
            expect(page.get_by_role('link', name='See the proposal')).to_have_count(0)
            # Somebody on a phone who still has the categories everybody starts with.
            subprocess.run(['tabby-ledger', 'people', 'add', 'meera'], input=PASSWORD + '\n', text=True, check=True, capture_output=True)
            subprocess.run(['psql', '-v', 'ON_ERROR_STOP=1', '-c', """WITH a AS (INSERT INTO ledger.accounts(person_id,name,bank,kind) SELECT id,'Bank','HDFC Bank','bank' FROM ledger.people WHERE username='meera' RETURNING id,person_id),
                e AS (INSERT INTO ledger.entries(person_id,happened_on,kind,payee_text,note,source) SELECT person_id,current_date,'purchase',t,'','email' FROM a,
                 unnest(ARRAY['CORNER BAKERY','CITY PETROL','CITY PETROL','SHREE KIRANA','A FRIEND']) t RETURNING id,person_id)
                INSERT INTO ledger.postings(entry_id,person_id,account_id,category_id,paise) SELECT e.id,e.person_id,a.id,NULL,-5000 FROM e,a
                 UNION ALL SELECT e.id,e.person_id,NULL,(SELECT id FROM ledger.categories WHERE name='To sort'),5000 FROM e"""], check=True, capture_output=True)
            page = browser.new_context(viewport=dict(width=390, height=844), locale='en-IN', timezone_id='Asia/Kolkata', has_touch=True).new_page()
            page.set_default_timeout(15000)
            phone = Tour(page, 'set-up-phone')
            page.goto(SITE)
            page.get_by_label('Username').fill('meera')
            page.get_by_label('Password').fill(PASSWORD)
            page.get_by_role('button', name='Sign in').click()
            everything(page)
            page.get_by_role('link', name='See the proposal').click()
            expect(page.get_by_text('Remove the starting categories you have not used')).to_be_visible()
            phone.look('with-starting-categories')
            page.get_by_role('button', name='Apply and sort 4 payments').click()
            expect(page.get_by_text('1 new category, 8 unused removed')).to_be_visible()
            # A payment written down by hand before the bank's email came, and a list kept somewhere else.
            subprocess.run(['psql', '-v', 'ON_ERROR_STOP=1', '-c', """WITH a AS (SELECT id,person_id FROM ledger.accounts WHERE name='Bank'),
                e AS (INSERT INTO ledger.entries(person_id,happened_on,kind,payee_text,note,source) SELECT person_id,current_date,'purchase',t,'',s FROM a,
                 (VALUES ('****payu@okbank','email'),('Lamp shop','person')) v(t,s) RETURNING id,person_id)
                INSERT INTO ledger.postings(entry_id,person_id,account_id,category_id,paise) SELECT e.id,e.person_id,a.id,NULL,-199900 FROM e,a
                 UNION ALL SELECT e.id,e.person_id,NULL,(SELECT id FROM ledger.categories WHERE name='To sort'),199900 FROM e"""], check=True, capture_output=True)
            page.goto(SITE + '/#/today')
            page.reload()
            everything(page)
            expect(page.get_by_text('Is this the same payment twice?')).to_be_visible()
            phone.look('same-payment')
            page.get_by_role('button', name='Yes, keep one').click()
            expect(page.get_by_text('Is this the same payment twice?')).to_have_count(0)
            page.goto(SITE + '/#/starting/list')
            phone.look('list')
            page.get_by_label('The file').set_input_files(files=[dict(name='list.json', mimeType='application/json', buffer=json.dumps(dict(categories=[dict(name='Small things')], payees=[
                dict(name='A friend', category='Small things'), dict(name='Corner Bakery', category='Dining out'), dict(name='Night Cafe', category='Dining out'), dict(name='No category')])).encode())])
            expect(page.get_by_role('heading', name='Categories of your list')).to_be_visible()
            phone.look('list-read')
            page.get_by_role('button', name='and sort 1 payment', exact=False).click()
            expect(page.get_by_role('heading', name='Your list is in')).to_be_visible()
            phone.look('list-done')
            page.goto(SITE + '/#/settings/statements')
            days = [f'{NOW - timedelta(days=n):%d/%m/%Y}' for n in range(5)]
            text = card_file((days[4], 'SAMPLE STORES WITH A REALLY LONG REGISTERED NAME PRIVATE LIMITED', -1234.5), (days[3], 'YEARLY FEE', -500), (days[2], '10% Shop CashBack', 45), last4='6666', date=days[0])
            page.get_by_label('Or choose files').set_input_files(files=[dict(name='december.csv', mimeType='text/csv', buffer=text.encode()), dict(name='letter.txt', mimeType='text/plain', buffer=b'Dear Customer')])
            expect(page.get_by_text('letter.txt: The app does not know this kind of statement yet', exact=False)).to_be_visible()
            phone.expected('400')
            page.get_by_text('See what will be added').click()
            phone.look('statement-read')
            page.get_by_role('button', name='Add this statement').click()
            expect(page.get_by_text('3 payments added and 0 confirmed', exact=False)).to_be_visible()
            page.get_by_role('button', name='Take back').click()
            phone.look('statement-added')
            page.get_by_role('button', name='Yes, take it back').click()
            expect(page.get_by_text('Taken back.', exact=False)).to_be_visible()
            expect(page.get_by_role('heading', name='Added')).to_have_count(0)
            tour.faults += phone.faults
        except Exception as error:
            page.screenshot(path=PICTURES / 'set-up-stopped.png')
            return tour.faults + [f'set-up stopped: {error}']
        return tour.faults


def main():
    lounge = Lounge(8799)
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
            page.get_by_role('button', name='Check connection').click()
            expect(page.get_by_text('refused this address and password')).to_be_visible(timeout=40000)
            tour.look('wrong-mail-password')
            tour.expected('400')
            page.get_by_label('Mailbox password').fill('made-up-one')
            page.get_by_role('button', name='Check connection').click()
            expect(page.get_by_text('Nothing is saved yet')).to_be_visible(timeout=40000)
            tour.look('mailbox-checked')
            page.get_by_role('button', name='Save and start reading').click()
            expect(page.get_by_text('Latest', exact=True).first).to_be_visible(timeout=40000)
            expect(page.get_by_text('Emails found')).to_be_visible()
            tour.look('settings')
            page.get_by_role('button', name='Delete and purge').click()
            expect(page.get_by_text('It cannot be undone')).to_be_visible()
            tour.look('mailbox-purge')
            page.get_by_role('button', name='Cancel').click()
            for part in ('Accounts and cards', 'Senders', 'Categories', 'People and groups'):
                page.get_by_role('link', name=part).click()
                expect(page.get_by_role('heading', name=part, level=2)).to_be_visible()
                if part == 'Senders':
                    page.get_by_label('Find a sender').fill('hdfc')
                    expect(page.locator('.senders li')).to_have_count(1)
                    expect(page.get_by_role('switch')).to_have_count(2)
                    page.get_by_label('Find a sender').fill('')
                tour.look('settings-' + part.split()[0].lower())
            page.get_by_role('link', name='Today').click()
            expect(page.get_by_role('button', name='Later')).to_be_visible(timeout=30000)
            tour.look('today')
            everything(page)
            expect(page.get_by_text('Suspicious email')).to_be_visible()
            expect(page.get_by_text('Pay Wallet')).to_be_visible()
            for hidden in ('Dinner on Friday', 'A Friend'):
                expect(page.get_by_text(hidden)).to_have_count(0)
            tour.look('today-everything')
            page.get_by_role('link', name='Ledger').click()
            ordered = page.locator('.row', has_text='Swiggy')
            expect(ordered).to_contain_text('Eating out', timeout=90000)
            ordered.click()
            page.get_by_role('button', name='More', exact=True).click()
            expect(page.get_by_text('Matched by amount and time: Swiggy')).to_be_visible()
            expect(page.locator('.history li').first).not_to_contain_text('category from')
            page.get_by_role('button', name='This email is about something else').scroll_into_view_if_needed()
            tour.look('matched-to-an-order')
            page.keyboard.press('Escape')
            page.get_by_role('link', name='Invoices', exact=True).click()
            expect(page.locator('.row', has_text='Zomato')).to_be_visible(timeout=30000)
            tour.look('invoices')
            page.locator('.row', has_text='Your order from Zomato').click()
            expect(page.get_by_text('Which payment is it for?')).to_be_visible()
            with page.expect_download() as saved:
                page.get_by_role('link', name='Tax Invoice December 0042.pdf').click()
            assert Path(saved.value.path()).read_bytes().startswith(b'%PDF-')
            cafe = page.locator('dialog .plainlist li', has_text='Corner Cafe')
            expect(cafe).to_contain_text('the same amount')
            tour.look('invoice-without-a-payment')
            cafe.get_by_role('button').click()
            expect(page.locator('dialog')).to_have_count(0)
            expect(page.locator('.row', has_text='Your order from Zomato')).to_contain_text('Paid')
            page.get_by_label('Without a payment (1)').check()
            expect(page.locator('.row')).to_have_count(1)
            page.locator('.row', has_text='monthly invoice').click()
            expect(page.get_by_text('locked with a password')).to_be_visible()
            tour.look('invoice-locked')
            page.get_by_role('button', name='This is not an invoice').click()
            expect(page.locator('dialog')).to_have_count(0)
            page.get_by_role('button', name='Show 1 email you said').click()
            expect(page.locator('.row', has_text='monthly invoice')).to_be_visible()
            page.get_by_label('Payments without an invoice').check()
            expect(page.locator('.row', has_text='Green Grocer')).to_be_visible()
            tour.look('payments-without-an-invoice')
            page.get_by_role('link', name='Settings').first.click()
            page.get_by_role('link', name='Accounts and cards').click()
            page.get_by_role('button', name='HDFC Bank card 8888').click()
            page.get_by_role('button', name='Delete account').click()
            expect(page.get_by_text('New emails about it are ignored')).to_be_visible()
            tour.look('account-added-from-email')
            page.keyboard.press('Escape')
            page.get_by_role('link', name='Today').click()
            everything(page)
            clinic = page.locator('li.ask', has_text='PET CLINIC')
            clinic.get_by_role('button', name='Add to ledger').click()
            expect(clinic).to_have_count(0)
            page.get_by_role('link', name='Ledger').click()
            expect(page.locator('.row', has_text='BOOK SHOP')).to_be_visible(timeout=45000)
            page.locator('.row', has_text='BOOK SHOP').click()
            page.get_by_role('button', name='Rename').click()
            page.get_by_label('Name', exact=True).fill('Book Shop')
            page.get_by_role('button', name='Something else').click()
            page.locator('dialog').get_by_label('Category', exact=True).select_option(label='Eating out')
            page.get_by_role('button', name='Add a note').click()
            page.locator('dialog').get_by_label('Note').fill('a present')
            page.get_by_role('button', name='More', exact=True).click()
            page.get_by_role('button', name='Show the email').click()
            expect(page.locator('dialog pre')).to_contain_text('999.00')
            tour.look('entry')
            page.get_by_role('button', name='Save', exact=True).click()
            expect(page.locator('dialog')).to_have_count(0)
            expect(page.locator('.row', has_text='Book Shop')).to_contain_text('Eating out')
            page.get_by_role('link', name='Today').click()
            due = page.locator('.due li', has_text='Electricity').first
            due.get_by_role('button', name='Paid: Electricity').click()
            expect(page.locator('.due li', has_text='Electricity')).to_have_count(0)
            page.get_by_role('link', name='Ahead', exact=True).click()
            expect(page.get_by_text('HDFC savings, lowest on')).to_be_visible()
            expect(page.locator('.due li', has_text='Electricity').first).to_contain_text('Paid')
            expect(page.get_by_role('heading', name='Left to spend')).to_be_visible()
            tour.look('ahead')
            page.get_by_role('slider').focus()
            for _ in range(10):
                page.keyboard.press('ArrowRight')
            expect(page.locator('.tip')).to_contain_text('HDFC card bill')
            tour.look('ahead-one-day')
            page.get_by_text('See the days as a list').click()
            page.get_by_role('button', name='Add a date').click()
            page.get_by_label('Name', exact=True).fill('Insurance')
            page.get_by_label('Usual amount in rupees').fill('30,000')
            page.get_by_label('Paid from').select_option(label='HDFC savings')
            page.get_by_label('First day').fill(on(6))
            tour.look('add-a-date')
            page.get_by_role('button', name='Add', exact=True).click()
            expect(page.locator('dialog')).to_have_count(0)
            expect(page.get_by_text('goes under ₹5,000')).to_be_visible()
            tour.look('ahead-short')
            page.locator('.due li', has_text='Insurance').first.locator('.link').click()
            page.locator('dialog').get_by_label('Amount in rupees').fill('2,000')
            tour.look('one-time')
            page.get_by_role('button', name='Save this time').click()
            expect(page.locator('.due li', has_text='Insurance').first).to_contain_text('amount set for this time')
            page.get_by_role('button', name='Update').click()
            page.locator('dialog').get_by_label('Balance now').fill('-250.75')
            tour.look('balances')
            page.get_by_role('button', name='Save balances').click()
            expect(page.locator('.plainlist .amount', has_text='251')).to_be_visible()
            page.get_by_role('button', name='Update').click()
            page.locator('dialog').get_by_label('Balance now').fill('41,250')
            page.get_by_role('button', name='Save balances').click()
            expect(page.locator('dialog')).to_have_count(0)
            page.get_by_role('link', name='Settings').click()
            page.get_by_role('link', name='Limits').click()
            page.get_by_role('button', name='Add a limit').click()
            page.get_by_label('Name', exact=True).fill('Getting around')
            page.get_by_label('Rupees').fill('1500')
            page.locator('dialog').get_by_label('Transport').check()
            tour.look('add-a-limit')
            page.locator('dialog').get_by_role('button', name='Add limit').click()
            expect(page.locator('.link', has_text='Getting around')).to_be_visible()
            tour.look('settings-limits')
            page.get_by_role('link', name='Backups').click()
            expect(page.get_by_text('No copy yet')).to_be_visible()
            subprocess.run(['psql', '-c', "INSERT INTO ledger.backups(file,bytes,checked) VALUES ('ledger-2026-12-22-0200.dump',184320,true)"], check=True, capture_output=True)
            page.reload()
            expect(page.get_by_text('Opened and checked')).to_be_visible()
            tour.look('settings-backups')
            page.get_by_role('link', name='Assistants').click()
            expect(page.get_by_text('No keys, so no assistant')).to_be_visible()
            page.get_by_role('button', name='Make a key').click()
            page.get_by_label('Name', exact=True).fill('Claude on the laptop')
            page.get_by_label('Totals and single payments').check()
            tour.look('make-a-key')
            page.locator('dialog').get_by_role('button', name='Make key').click()
            expect(page.get_by_text('shown only this once')).to_be_visible()
            key = page.locator('dialog pre').first.inner_text()
            tour.look('new-key')
            expect(page.locator('dialog pre').last).to_contain_text(f'{SITE}/mcp --header "Authorization: Bearer {key}"')
            page.get_by_role('button', name='Done').click()
            with urllib.request.urlopen(urllib.request.Request(SITE + '/api/v1/overview', headers={'Authorization': 'Bearer ' + key})) as reply:
                assert json.load(reply)['this_key_reads'] == 'totals and single payments'
            page.reload()
            expect(page.get_by_text('Last used')).to_be_visible()
            tour.look('settings-assistants')
            page.locator('.link', has_text='Claude on the laptop').click()
            tour.look('remove-a-key')
            page.get_by_role('button', name='Remove key').click()
            expect(page.get_by_text('No keys, so no assistant')).to_be_visible()
            page.get_by_role('link', name='Ledger').click()
            page.get_by_role('button', name='Add an entry').click()
            page.get_by_label('Amount in rupees').fill('1,250.50')
            page.locator('dialog').get_by_label('Account').select_option(label='HDFC savings')
            page.get_by_label('Paid to').fill('Tailor')
            tour.look('add-by-hand')
            page.get_by_role('button', name='Add to ledger').click()
            expect(page.locator('.row', has_text='Tailor')).to_be_visible()
            tour.look('ledger')
            page.locator('.sorting').click()
            expect(page.get_by_role('status')).to_contain_text('10 of')
            expect(page.locator('.row', has_text='Green Grocer')).to_have_count(0)
            tour.look('ledger-to-sort')
            page.locator('.row', has_text='DRIVER 1').click()
            sheet = page.locator('dialog')
            expect(sheet.get_by_role('status')).to_have_text('10 left to sort')
            sheet.get_by_role('button', name='Something else').click()
            sheet.get_by_label('Category', exact=True).select_option(label='Transport')
            page.get_by_role('button', name='Save and show next').click()
            expect(sheet.get_by_role('status')).to_have_text('9 left to sort')
            expect(sheet.get_by_role('heading', name='DRIVER 0')).to_be_visible()
            expect(sheet.locator('.chips button').first).to_be_focused()
            tour.look('sorting')
            page.get_by_role('button', name='Skip').click()
            expect(sheet.get_by_role('heading', name='PET CLINIC')).to_be_visible()
            page.keyboard.press('Escape')
            expect(page.get_by_role('status')).to_contain_text('9 of')
            page.get_by_role('link', name='Eating out').click()
            expect(page.locator('.row', has_text='Corner Cafe')).to_be_visible()
            expect(page.locator('.row', has_text='Tailor')).to_have_count(0)
            page.go_back()
            expect(page.locator('.row', has_text='Tailor')).to_be_visible()
            page.get_by_role('button', name='Clear filters').click()
            expect(page.locator('.row', has_text='Green Grocer')).to_be_visible()
            page.get_by_label('Search').fill('driver')
            expect(page.get_by_role('status')).to_contain_text('7 of')
            page.get_by_role('button', name='Clear filters').click()
            page.locator('.row', has_text='Tailor').click()
            page.get_by_role('button', name='More', exact=True).click()
            page.get_by_role('button', name='This is not a payment').click()
            page.get_by_label('Why is this not a payment?').fill('Entered twice')
            page.get_by_role('button', name='Remove entry').click()
            expect(page.locator('.row', has_text='Tailor')).to_contain_text('Removed')
            page.keyboard.press('Tab')
            page.get_by_role('link', name='Settings').click()
            page.get_by_role('link', name='People and groups').click()
            page.get_by_role('button', name='Make a group').click()
            page.get_by_label('Name').fill('Goa trip')
            page.get_by_role('dialog').get_by_role('button', name='Make group').click()
            trip = page.locator('.card', has=page.get_by_role('heading', name='Goa trip'))
            trip.get_by_role('button', name='Invite someone').click()
            page.get_by_label('Their username').fill('nobody-here')
            page.get_by_role('button', name='Invite', exact=True).click()
            expect(page.get_by_text('Nobody here has that username')).to_be_visible()
            tour.look('invite-unknown')
            tour.expected('400 (Bad Request)')
            page.get_by_label('Their username').fill('ravi')
            page.get_by_role('button', name='Invite', exact=True).click()
            expect(trip.get_by_text('has not answered yet')).to_be_visible()
            page.get_by_role('button', name='Name and colour').click()
            page.get_by_label('Teal').check()
            tour.look('name-and-colour')
            page.get_by_role('button', name='Save').click()
            tour.look('groups')
            page.get_by_role('button', name='Change password').click()
            page.get_by_label('Current password').fill(PASSWORD)
            page.get_by_label('New password').fill(PASSWORD + ' again')
            tour.look('change-password')
            page.get_by_role('dialog').get_by_role('button', name='Change password').click()
            expect(page.get_by_text('Your password is changed')).to_be_visible()
            subprocess.run(['tabby-ledger', 'people', 'password', 'asha'], input=PASSWORD + '\n', text=True, check=True, capture_output=True)
            subprocess.run(['tabby-ledger', 'people', 'password', 'ravi'], input=PASSWORD + ' two\n', text=True, check=True, capture_output=True)
            other = browser.new_context(viewport=dict(width=390, height=844), locale='en-IN', timezone_id='Asia/Kolkata', has_touch=True)
            second = other.new_page()
            second.goto(SITE)
            second.get_by_label('Username').fill('ravi')
            second.get_by_label('Password').fill(PASSWORD + ' two')
            second.get_by_role('button', name='Sign in').click()
            expect(second.get_by_text('Asha invites you to Goa trip')).to_be_visible()
            Tour(second, 'second').look('invited')
            second.get_by_role('button', name='Join').click()
            expect(second.get_by_text('Asha invites you to Goa trip')).to_have_count(0)
            expect(second.get_by_text('Connect a mailbox to begin')).to_be_visible()
            for secret in ('Green Grocer', 'Book Shop', 'asha@example.test', 'Rent', 'Left to spend'):
                expect(second.get_by_text(secret)).to_have_count(0)
            # Shared costs: a payment split with somebody here and with a guest, seen from both sides, and paid back.
            page.goto(SITE)
            page.reload()
            page.get_by_label('Username').fill('asha')
            page.get_by_label('Password').fill(PASSWORD)
            page.get_by_role('button', name='Sign in').click()
            page.get_by_role('link', name='Ledger').click()
            page.locator('.row', has_text='Book Shop').click()
            page.get_by_role('button', name='Split it').click()
            page.get_by_role('button', name='Everybody in Goa trip').click()
            page.get_by_label('Someone without an account').fill('Meera')
            page.get_by_role('button', name='Add guest').click()
            expect(page.locator('.splitter .lines div')).to_have_count(3)
            expect(page.locator('.splitter .lines')).to_contain_text('₹333.00')
            page.get_by_role('button', name='Split payment').scroll_into_view_if_needed()
            tour.look('split-equally')
            page.get_by_label('Exact amounts').check()
            page.locator('.splitter .lines').get_by_label('Ravi').fill('2000')
            page.locator('.splitter .lines').get_by_label('Meera').fill('100')
            expect(page.get_by_text('more than the payment')).to_be_visible()
            page.locator('.splitter .lines').get_by_label('Ravi').fill('500')
            expect(page.locator('.splitter .lines')).to_contain_text('₹399.00')
            tour.look('split-exact-amounts')
            page.get_by_role('button', name='Split payment').click()
            expect(page.get_by_role('button', name='Change split')).to_be_visible()
            tour.look('entry-split')
            page.keyboard.press('Escape')
            expect(page.locator('.row', has_text='Book Shop')).to_contain_text('your part ₹399.00')
            page.get_by_role('link', name='Shared', exact=True).click()
            page.get_by_role('button', name='A guest paid for me').click()
            page.get_by_label('Who paid').fill('Kabir')
            page.get_by_label('What for').fill('Boat tickets')
            page.get_by_label('Whole amount in rupees').fill('1,200')
            page.get_by_label('Your share in rupees').fill('400')
            tour.look('guest-paid')
            page.get_by_role('button', name='Add', exact=True).click()
            expect(page.locator('.link', has_text='Kabir')).to_contain_text('you owe')
            tour.look('shared')
            page.locator('.link', has_text='Ravi').click()
            page.get_by_role('button', name='Settle up').click()
            page.locator('dialog').get_by_label('Amount in rupees').fill('200')
            tour.look('settle-up')
            page.get_by_role('button', name='Record it').click()
            expect(page.locator('dialog .total')).to_contain_text('₹300.00')
            tour.look('shared-with-a-person')
            page.keyboard.press('Escape')
            second.get_by_role('link', name='Shared', exact=True).click()
            second.locator('.link', has_text='Asha').click()
            expect(second.locator('dialog')).to_contain_text('Book Shop')
            expect(second.locator('dialog .total')).to_contain_text('₹300.00')
            for secret in ('Meera', 'a present', 'Eating out', 'HDFC'):
                expect(second.get_by_text(secret)).to_have_count(0)
            seen = Tour(second, 'second')
            seen.count = 1
            seen.look('shared-with-asha')
            # A bill by hand, the page that lists what is missing, messages, search in all months and export.
            page.goto(SITE + '/#/today')
            # The payments to sort come last in the pile. One tap answers, and the next one is there.
            everything(page)
            expect(page.get_by_text('no bill or note')).to_be_visible()
            tour.look('today-bills')
            page.get_by_role('link', name='See them').click()
            grocer = page.locator('.row', has_text='Green Grocer')
            expect(grocer).to_be_visible()
            expect(page.locator('.row', has_text='Swiggy')).to_have_count(0)
            expect(page.locator('.row', has_text='Book Shop')).to_have_count(0)
            tour.look('reminders')
            grocer.click()
            page.locator('input[type=file]').set_input_files(dict(name='notes.txt', mimeType='text/plain', buffer=b'not a bill'))
            expect(page.get_by_text('Add a photo (JPEG')).to_be_visible()
            tour.expected('400')
            page.locator('input[type=file]').set_input_files([dict(name='Grocer bill.png', mimeType='image/png', buffer=png(240, 320)), dict(name='Grocer bill.pdf', mimeType='application/pdf', buffer=pdf('Bill', 'Total 640.00'))])
            photo = page.get_by_alt_text('Bill: Grocer bill.png')
            expect(photo).to_be_visible()
            page.wait_for_function('() => document.querySelector(".photo img").naturalWidth === 240')
            photo.scroll_into_view_if_needed()
            tour.look('entry-with-a-bill')
            with page.expect_download() as saved:
                page.get_by_role('link', name='Grocer bill.pdf').click()
            assert Path(saved.value.path()).read_bytes().startswith(b'%PDF-')
            page.get_by_role('button', name='Remove Grocer bill.pdf').click()
            page.get_by_role('button', name='Delete this bill').click()
            expect(page.get_by_role('link', name='Grocer bill.pdf')).to_have_count(0)
            page.keyboard.press('Escape')
            expect(grocer).to_have_count(0)
            page.locator('.row', has_text='DRIVER 0').click()
            page.get_by_role('button', name='There is no bill').click()
            expect(page.get_by_role('button', name='There is no bill')).to_have_count(0)
            page.keyboard.press('Escape')
            expect(page.locator('.row', has_text='DRIVER 0')).to_have_count(0)
            page.get_by_role('link', name='Messages through meowGram').click()
            page.get_by_label('When a payment has no bill').check()
            page.get_by_label('When a spending limit').check()
            page.get_by_role('button', name='Save').click()
            expect(page.get_by_text('Saved.')).to_be_visible()
            page.get_by_role('button', name='Send a test message').click()
            expect(page.locator('.plainlist li', has_text='this is a test message')).to_contain_text('Sent', timeout=30000)
            assert f'Asha: this is a test message. {SITE}/#/reminders' in lounge.said.values()
            # One that cannot arrive says why, and goes out once the person asks for it again.
            time.sleep(10)  # one test in ten seconds
            lounge.answers = [(400, {})]
            page.get_by_role('button', name='Send a test message').click()
            row = page.locator('.plainlist li', has_text='this is a test message').first
            expect(row).to_contain_text('Not sent: meowGram did not accept the message', timeout=30000)
            tour.look('settings-reminders')
            row.get_by_role('button', name='Send again').click()
            expect(row).to_contain_text('Sent', timeout=30000)
            expect(row.get_by_role('button')).to_have_count(0)
            page.get_by_role('link', name='Ledger').click()
            page.get_by_label('Search', exact=True).fill('640')
            page.get_by_role('button', name='Filters', exact=True).click()
            page.get_by_label('Look in all months').check()
            expect(page.get_by_text('1 entry in all months')).to_be_visible()
            expect(page.locator('.row')).to_have_count(1)
            tour.look('ledger-all-months')
            page.get_by_role('button', name='Export').click()
            page.get_by_label('From').fill(on(-40))
            page.get_by_label('To', exact=True).fill(on(0))
            tour.look('export')
            with page.expect_download() as saved:
                page.get_by_role('link', name='Download').click()
            table = Path(saved.value.path()).read_text('utf-8-sig')
            assert table.startswith('Date,Name,Rupees') and 'Green Grocer,-640.00' in table, table[:300]
            page.keyboard.press('Escape')
            page.goto(SITE + '/#/today')
            expect(page.locator('.needs')).to_be_visible()
            for _ in range(20):
                if page.get_by_role('heading', name='What was this for?').count():
                    break
                page.get_by_role('button', name='Later').click()
            asked = page.locator('.sort .who b')
            first = asked.inner_text()
            tour.look('today-to-sort')
            page.get_by_label(f'Always for {first}').uncheck()
            page.locator('.sort .chips button').first.click()
            expect(page.locator('.needs').get_by_role('status')).to_contain_text(f'{first} is in')
            expect(asked).not_to_have_text(first)
            page.get_by_role('slider').focus()
            page.keyboard.press('ArrowLeft')
            expect(page.locator('.bubble')).to_be_visible()
            tour.look('today-one-day')
            everything(page)
            page.get_by_role('link', name='See the proposal').click()
            expect(page.locator('.groups li').first).to_be_visible()
            tour.look('categories-proposed')
            page.locator('.groups summary').first.click()
            tour.look('categories-proposed-payees')
            faults += tour.faults + seen.faults
            browser.close()
        with ProcessPoolExecutor(4, multiprocessing.get_context('spawn')) as pool:
            for found in pool.map(visit, LOOKS):
                faults += found
            faults += pool.submit(set_up).result()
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
