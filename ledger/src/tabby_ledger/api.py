"""The web app's server. Every request runs as one person, and the database enforces what they see."""
from datetime import date, datetime, timedelta
from importlib import resources
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from nacl.public import PublicKey, SealedBox
import psycopg
from pydantic import BaseModel, Field
from tabby_processing import normalize

from . import ahead_api, assistants, auth, bills_api, books, briefing, doubles, groups_api, invoices_api, mailcheck, matching, oidc, people, reading, saved_list, search_api, senders, shared_api, starting, statements_api
from .access import COOKIE, as_person, database, signed_in
from .database import record
from .insights import categories

SITE = os.environ.get('WEB_URL', 'http://localhost:8790').rstrip('/')
SECURE = SITE.startswith('https://')
# The container's own health check asks for localhost. ALSO_CALLED is for other containers next to this one, such as tabbytally.
HOSTS = {'localhost', '127.0.0.1', urlsplit(SITE).hostname, *os.environ.get('ALSO_CALLED', '').lower().split()}
# Two ways to sign in. Each can be off, but not both.
PASSWORDS = os.environ.get('PASSWORD_SIGN_IN', '1') != '0'
PROVIDER = oidc.from_settings(SITE)
if not PASSWORDS and not PROVIDER:
    raise ValueError('PASSWORD_SIGN_IN is 0 and OIDC_ISSUER is empty, so nobody could sign in')
PUBLIC_KEY_FILE = os.environ.get('MAILROOM_PUBLIC_KEY_FILE', '/run/secrets/mail_key_public')
RECORDS_START = date.fromisoformat(os.environ.get('RECORDS_START', '2027-01-01'))

app = FastAPI(title='tabbyTally', docs_url=None, redoc_url=None, openapi_url=None, lifespan=assistants.mcp_door.open)
throttle = auth.Throttle()


@app.middleware('http')
async def guard(request: Request, call_next):
    host = (request.headers.get('host') or '').rsplit(':', 1)[0].lower()
    if host not in HOSTS:
        return JSONResponse({'detail': 'Unknown address.'}, 421)
    if request.method not in ('GET', 'HEAD'):
        # Another website must not be able to act as the signed-in person.
        origin = request.headers.get('origin')
        # A program with a key is not a browser and names no site. A cookie opens nothing there.
        if (not origin and request.url.path != '/mcp') or origin and origin.split('://', 1)[-1] != request.headers.get('host'):
            return JSONResponse({'detail': 'This request came from another site.'}, 403)
    response = await call_next(request)
    response.headers.update({
        'Content-Security-Policy': "default-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY'})
    if request.url.path.startswith('/api/') or request.url.path == '/mcp':
        response.headers['Cache-Control'] = 'no-store'
    return response


@app.exception_handler(books.Refused)
async def refused(_, error):
    return JSONResponse({'detail': str(error)}, 400)


def sign_in(db, response, person_id, hours=auth.HOURS):
    response.set_cookie(COOKIE, auth.start_session(db, person_id, hours), max_age=hours * 3600, httponly=True,
                        samesite='strict', secure=SECURE, path='/')


# Signing in

class Password(BaseModel):
    password: str = Field(min_length=people.SHORTEST, max_length=people.LONGEST)


class SignIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=people.LONGEST)


class NewPassword(Password):
    current: str = Field(max_length=people.LONGEST)


class Me(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'\S')
    color: str


@app.get('/api/hello')
def hello(request: Request, db=Depends(database)):
    """Says who is signed in and nothing else. Someone who is not learns no names."""
    return {'me': auth.person_for(db, request.cookies.get(COOKIE)), 'records_start': RECORDS_START, 'colors': people.COLORS,
            'ways': {'password': PASSWORDS, 'oidc': PROVIDER and PROVIDER.name}}


def passwords_on():
    if not PASSWORDS:
        raise HTTPException(403, 'Passwords are switched off here.')


def check_password(db, username, password):
    """Whose password it is, or nobody. A username that does not exist takes as long as a wrong password."""
    if seconds := throttle.wait(username):
        raise HTTPException(429, f'Too many tries. Wait {seconds} seconds.')
    row = db.execute('SELECT id,password_hash FROM ledger.people WHERE username=%s', (username,)).fetchone()
    if not auth.password_ok(password, row and row['password_hash']):
        throttle.failed(username)
        return None
    throttle.passed(username)
    return row


@app.post('/api/sign-in', dependencies=[Depends(passwords_on)])
def do_sign_in(body: SignIn, response: Response, db=Depends(database)):
    row = check_password(db, body.username.strip().lower(), body.password)
    if not row:
        raise HTTPException(401, 'That username or password is not right.')
    with db.transaction():
        sign_in(db, response, row['id'])
        record(db, row['id'], 'person', 'signed_in', row['id'])
    return {'ok': True}


def oidc_cookie():
    """Kept for a few minutes while the person is at the provider. The longer name stops other sites on the same domain from setting it."""
    return ('__Host-' if SECURE else '') + 'tabby_oidc'


def door(code):
    response = RedirectResponse(f'/#/sign-in/{code}' if code else '/#/today', 303)
    response.delete_cookie(oidc_cookie(), path='/', secure=SECURE, httponly=True)
    return response


@app.get('/api/oidc/start')
def oidc_start():
    if not PROVIDER:
        raise HTTPException(404, 'Not found.')
    try:
        page, bring_back = PROVIDER.start()
    except oidc.Trouble as trouble:
        return door(trouble.code)
    response = RedirectResponse(page, 303)
    # Lax, because the provider's page is what brings the person back.
    response.set_cookie(oidc_cookie(), bring_back, max_age=oidc.MINUTES * 60, httponly=True, samesite='lax', secure=SECURE, path='/')
    return response


@app.get(oidc.CALLBACK)
def oidc_callback(request: Request, db=Depends(database)):
    if not PROVIDER:
        raise HTTPException(404, 'Not found.')
    try:
        found = PROVIDER.finish(dict(request.query_params), request.cookies.get(oidc_cookie(), ''))
        with db.transaction():
            person_id = people.from_provider(db, PROVIDER, *found)
            response = door(None)
            # Shorter than with a password, so that someone removed at the provider is out within a week.
            sign_in(db, response, person_id, 24 * 7)
            record(db, person_id, 'person', 'signed_in', person_id, through='oidc')
        return response
    except oidc.Trouble as trouble:
        return door(trouble.code)


@app.get('/api/invite/{token}', dependencies=[Depends(passwords_on)])
def see_invite(token: str, db=Depends(database)):
    person = auth.invited(db, token)
    if not person:
        raise HTTPException(404, 'This link has been used or has expired. Ask for a new one.')
    return {'name': person['name'], 'username': person['username']}


@app.post('/api/invite/{token}', dependencies=[Depends(passwords_on)])
def accept_invite(token: str, body: Password, response: Response, db=Depends(database)):
    with db.transaction():
        person = auth.invited(db, token)
        if not person:
            raise HTTPException(404, 'This link has been used or has expired. Ask for a new one.')
        db.execute('UPDATE ledger.invites SET used_at=now() WHERE token_hash=%s', (auth.fingerprint(token),))
        people.set_password(db, person['id'], body.password, 'person', 'password_chosen')
        sign_in(db, response, person['id'])
    return {'ok': True}


@app.post('/api/sign-out')
def sign_out(request: Request, response: Response, everywhere: bool = False, me=Depends(signed_in), db=Depends(database)):
    if everywhere:
        auth.end_all(db, me['id'])
    else:
        db.execute('DELETE FROM ledger.sessions WHERE token_hash=%s', (auth.fingerprint(request.cookies[COOKIE]),))
    response.delete_cookie(COOKIE, path='/')
    return {'ok': True}


@app.post('/api/password', dependencies=[Depends(passwords_on)])
def change_password(body: NewPassword, response: Response, me=Depends(signed_in), db=Depends(database)):
    """Signs out every other browser and keeps this one."""
    if not check_password(db, me['username'], body.current):
        raise HTTPException(400, 'Your current password is not right.')
    with db.transaction():
        people.set_password(db, me['id'], body.password, 'person', 'password_changed')
        sign_in(db, response, me['id'])
    return {'ok': True}


@app.patch('/api/me')
def change_me(body: Me, me=Depends(signed_in), db=Depends(database)):
    if body.color not in people.COLORS:
        raise HTTPException(400, 'Choose one of the colours shown.')
    with db.transaction():
        db.execute('UPDATE ledger.people SET name=%s,color=%s WHERE id=%s', (body.name.strip(), body.color, me['id']))
        record(db, me['id'], me['name'], 'person_changed', me['id'], name=body.name.strip(), color=body.color)
    return {'ok': True}


# Reading the ledger

ENTRY = """SELECT e.id,e.happened_on,e.happened_at,e.kind,e.state,coalesce(p.name,nullif(e.payee_text,''),'Unknown') AS payee,
  e.payee_text,p.id IS NOT NULL AS payee_known,e.note,e.reference,e.foreign_minor,e.foreign_currency,e.source,e.removed_reason,
  x.paise,x.account,c.name AS category,c.id AS category_id,c.kind AS category_kind,coalesce(c.to_sort,false) AS to_sort,
  (SELECT coalesce(sum(h.paise) FILTER (WHERE h.person_id=e.person_id),0)::bigint FROM ledger.splits s JOIN ledger.split_shares h ON h.split_id=s.id WHERE s.entry_id=e.id
   HAVING count(*)>0) AS my_share
 FROM ledger.entries e LEFT JOIN ledger.payees p ON p.id=e.payee_id
 LEFT JOIN LATERAL (SELECT q.paise,a.name AS account FROM ledger.postings q JOIN ledger.accounts a ON a.id=q.account_id
   WHERE q.entry_id=e.id ORDER BY q.paise LIMIT 1) y ON true
 LEFT JOIN LATERAL (SELECT y.paise,coalesce(y.account,(SELECT name FROM ledger.accounts WHERE id=e.foreign_account_id)) AS account) x ON true
 LEFT JOIN LATERAL (SELECT g.id,g.name,g.kind,g.to_sort FROM ledger.postings q JOIN ledger.categories g ON g.id=q.category_id
   WHERE q.entry_id=e.id ORDER BY g.kind='move' LIMIT 1) c ON true"""


def month_range(month):
    if not re.fullmatch(r'20\d\d-(0[1-9]|1[0-2])', month):
        raise HTTPException(400, 'Use a month such as 2027-01.')
    first = date.fromisoformat(month + '-01')
    return first, (first + timedelta(days=32)).replace(day=1)


def totals(db, first, after):
    """Spending and money in. Moves between accounts and removed entries are in neither."""
    row = db.execute("""SELECT coalesce(sum(p.paise) FILTER (WHERE c.kind='spending'),0)::bigint AS spent,
        coalesce(-sum(p.paise) FILTER (WHERE c.kind='income'),0)::bigint AS money_in,
        count(DISTINCT e.id) FILTER (WHERE c.to_sort) AS to_sort
        FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id JOIN ledger.categories c ON c.id=p.category_id
        WHERE e.happened_on>=%s AND e.happened_on<%s AND e.state<>'removed'""", (first, after)).fetchone()
    waiting = db.execute("""SELECT count(*) AS n FROM ledger.entries WHERE foreign_minor IS NOT NULL AND state='seen'
        AND happened_on>=%s AND happened_on<%s
        AND NOT EXISTS (SELECT 1 FROM ledger.postings p WHERE p.entry_id=entries.id)""", (first, after)).fetchone()['n']
    spending = """FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id JOIN ledger.categories c ON c.id=p.category_id
        WHERE e.happened_on>=%s AND e.happened_on<%s AND e.state<>'removed' AND c.kind='spending'"""
    days = db.execute(f'SELECT e.happened_on AS day,sum(p.paise)::bigint AS paise {spending} GROUP BY 1 ORDER BY 1', (first, after)).fetchall()
    kinds = db.execute(f"""SELECT c.id,c.name,c.to_sort,sum(p.paise)::bigint AS paise {spending}
        GROUP BY c.id,c.name,c.to_sort HAVING sum(p.paise)>0 ORDER BY 4 DESC,2""", (first, after)).fetchall()
    names = {c['id']: c['name'] for c in categories(db)}
    return dict(row, awaiting_rupees=waiting, days=days, categories=[dict(k, name=names[k['id']]) for k in kinds])


def mailboxes(db):
    return db.execute('SELECT * FROM mailroom.my_mailboxes ORDER BY username').fetchall()


@app.get('/api/today')
def today(me=Depends(signed_in), db=Depends(database)):
    now = datetime.now(reading.LOCAL)
    first, after = month_range(now.strftime('%Y-%m'))
    with as_person(db, me):
        recent = db.execute(ENTRY + """ WHERE e.happened_on>=%s AND e.state<>'removed'
            ORDER BY e.happened_on DESC,e.happened_at DESC NULLS LAST,e.created_at DESC LIMIT 200""",
                            (now.date() - timedelta(days=6),)).fetchall()
        return {'date': now.date(), 'month': totals(db, first, after), 'recent': recent, 'mailboxes': mailboxes(db),
                'questions': questions(db), 'unlisted': unlisted(db), 'invitations': groups_api.invitations(db),
                'bills_wanted': bills_api.wanted(db), 'set_up': starting.offered(db, me['id']),
                'statements': sum(w['arrived'] > datetime.now(reading.LOCAL) - timedelta(days=35) for w in statements_api.waiting(db)),
                'doubles': [{side: db.execute(ENTRY + ' WHERE e.id=%s', (pair[side],)).fetchone() for side in ('keep', 'drop')} for pair in doubles.find(db)[:5]],
                'set_aside': db.execute("""SELECT reason,count(*) AS count FROM ledger.email_results
                    WHERE result IN ('set_aside','heads_up') AND processed_at>now()-interval '7 days'
                    GROUP BY reason ORDER BY count(*) DESC""").fetchall(),
                'chain_ok': db.execute('SELECT ledger.audit_break() IS NULL AS ok').fetchone()['ok']}


def questions(db):
    return db.execute("""SELECT r.email_id,r.result,r.reason,r.suggestion,e.subject,e.from_addresses->0->>'address' AS sender,
        coalesce(e.message_date,e.internal_date) AS arrived FROM ledger.email_results r JOIN ledger.my_emails e ON e.id=r.email_id
        WHERE r.result IN ('needs_look','suspicious') ORDER BY arrived DESC LIMIT 200""").fetchall()


def unlisted(db):
    return db.execute("""SELECT address,display_name,messages,last_seen FROM mailroom.unlisted_senders
        ORDER BY messages DESC,address LIMIT 50""").fetchall()


class Email(BaseModel):
    email_id: UUID


@app.get('/api/entries')
def entries(month: str, me=Depends(signed_in), db=Depends(database)):
    first, after = month_range(month)
    with as_person(db, me):
        rows = db.execute(ENTRY + ' WHERE e.happened_on>=%s AND e.happened_on<%s ORDER BY e.happened_on DESC,e.happened_at DESC NULLS LAST,e.created_at DESC',
                          (first, after)).fetchall()
        return {'entries': rows, 'totals': totals(db, first, after)}


@app.get('/api/entries/{entry_id}')
def entry(entry_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        row = db.execute(ENTRY + ' WHERE e.id=%s', (entry_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'That entry is not in your ledger.')
        lines = db.execute("""SELECT coalesce(a.name,c.name) AS name,a.id IS NOT NULL AS is_account,p.paise FROM ledger.postings p
            LEFT JOIN ledger.accounts a ON a.id=p.account_id LEFT JOIN ledger.categories c ON c.id=p.category_id
            WHERE p.entry_id=%s ORDER BY is_account DESC,c.kind='move',p.paise""", (entry_id,)).fetchall()
        proof = db.execute("""SELECT v.email_id,v.rule,v.facts->'inferred' AS inferred,e.subject,e.from_addresses->0->>'address' AS sender,
            coalesce(e.message_date,e.internal_date) AS arrived FROM ledger.evidence v JOIN ledger.my_emails e ON e.id=v.email_id
            WHERE v.entry_id=%s ORDER BY arrived""", (entry_id,)).fetchall()
        proof += db.execute("""SELECT r.email_id,'receipt' AS rule,NULL AS inferred,e.subject,e.from_addresses->0->>'address' AS sender,r.arrived,r.shop,""" + invoices_api.FILES + """
            FROM ledger.receipts r JOIN ledger.my_emails e ON e.id=r.email_id WHERE r.entry_id=%s ORDER BY r.arrived""", (entry_id,)).fetchall()
        move = db.execute(ENTRY + ' WHERE e.id=(SELECT CASE WHEN out_id=%s THEN in_id ELSE out_id END FROM ledger.own_moves WHERE %s IN (out_id,in_id) AND NOT refused)',
                          (entry_id, entry_id)).fetchone()
        history = db.execute('SELECT at,actor,action,detail FROM ledger.audit WHERE target=%s ORDER BY id', (str(entry_id),)).fetchall()
        said = db.execute("SELECT facts->>'payee' AS said FROM ledger.evidence WHERE entry_id=%s ORDER BY 1 DESC LIMIT 1", (entry_id,)).fetchone()
        return {'entry': row, 'hidden': bool(said and reading.hidden(said['said']) and not reading.payee_keys(said['said'])), 'lines': lines, 'proof': proof, 'move': move, 'history': history} | shared_api.about(db, entry_id) | bills_api.about(db, entry_id)


@app.post('/api/entries/{entry_id}/not-this-email')
def not_this_email(entry_id: UUID, body: Email, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        matching.undo_receipt(db, me['id'], me['name'], entry_id, body.email_id)
    return {'ok': True}


@app.post('/api/entries/{entry_id}/not-a-transfer')
def not_a_transfer(entry_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        matching.undo_move(db, me['id'], me['name'], entry_id)
    return {'ok': True}


@app.get('/api/emails/{email_id}')
def email(email_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        row = db.execute('SELECT * FROM ledger.my_emails WHERE id=%s', (email_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'That email is not in your mailboxes.')
    text = normalize.normalize(row)
    return {'subject': row['subject'], 'sender': row['from_addresses'][0]['address'] if row['from_addresses'] else None,
            'arrived': row['message_date'] or row['internal_date'],
            # Plain text only: no images, links or scripts from the email ever reach the page.
            'text': text.text.partition('\n\n')[2] if text.text.startswith('Subject: ') else text.text}


@app.get('/api/set-aside')
def set_aside(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return db.execute("""SELECT r.email_id,r.result,r.reason,e.subject,e.from_addresses->0->>'address' AS sender,
            coalesce(e.message_date,e.internal_date) AS arrived FROM ledger.email_results r JOIN ledger.my_emails e ON e.id=r.email_id
            WHERE r.result IN ('set_aside','heads_up') ORDER BY arrived DESC LIMIT 300""").fetchall()


# Changing the ledger

class Change(BaseModel):
    payee: str | None = None
    category_id: UUID | None = None
    note: str | None = None
    remember: bool = False


class Reason(BaseModel):
    reason: str


class Payment(BaseModel):
    account_id: UUID
    direction: str = Field(pattern='^(debit|credit)$')
    amount: str = Field(pattern=r'^[0-9][0-9,]{0,17}(\.[0-9]{1,2})?$')
    currency: str = Field(default='INR', pattern='^[A-Z]{3}$')
    day: date
    payee: str = Field(min_length=1, max_length=120)
    category_id: UUID
    note: str = Field(default='', max_length=2000)


@app.patch('/api/entries/{entry_id}')
def change_entry(entry_id: UUID, body: Change, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        books.change(db, me['id'], me['name'], entry_id, payee=body.payee, category_id=body.category_id, note=body.note,
                     remember=body.remember)
    return {'ok': True}


@app.post('/api/entries/{entry_id}/remove')
def remove_entry(entry_id: UUID, body: Reason, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        books.remove(db, me['id'], me['name'], entry_id, body.reason)
    return {'ok': True}


@app.post('/api/entries/{entry_id}/put-back')
def put_back(entry_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        books.put_back(db, me['id'], me['name'], entry_id)
    return {'ok': True}


def write_payment(db, me, body, source):
    account = db.execute('SELECT id,bank,kind FROM ledger.accounts WHERE id=%s', (body.account_id,)).fetchone()
    chosen = db.execute('SELECT id,name,kind FROM ledger.categories WHERE id=%s', (body.category_id,)).fetchone()
    if not account or not chosen:
        raise books.Refused('Choose an account and a category.')
    if body.day > datetime.now(reading.LOCAL).date():
        raise books.Refused('The date is in the future.')
    try:
        amount = reading.minor(body.amount, body.currency)
    except ValueError:
        raise books.Refused('That amount or currency cannot be used.') from None
    kind = ('transfer' if chosen['kind'] == 'move' else 'purchase') if body.direction == 'debit' else (
        'refund' if chosen['kind'] == 'spending' else 'money_in')
    event = dict(kind=kind, bank=account['bank'], last4=None, minor=amount, currency=body.currency, direction=body.direction,
                 day=body.day, moment=None, payee=body.payee.strip(), reference=None)
    return books.write(db, me['id'], event, account['id'], source=source, actor=me['name'], balance=chosen, note=body.note.strip()), event


@app.post('/api/entries')
def add_entry(body: Payment, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return {'id': write_payment(db, me, body, 'person')[0]}


def open_question(db, email_id, kinds):
    row = db.execute('SELECT result FROM ledger.email_results WHERE email_id=%s FOR UPDATE', (email_id,)).fetchone()
    if not row or row['result'] not in kinds:
        raise books.Refused('That email has already been dealt with.')


@app.post('/api/emails/{email_id}/payment')
def email_is_payment(email_id: UUID, body: Payment, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        # A suspicious email can never become an entry.
        open_question(db, email_id, ('needs_look', 'set_aside', 'heads_up'))
        entry_id, event = write_payment(db, me, body, 'email')
        books.add_evidence(db, me['id'], entry_id, email_id, body.account_id, event, 'read by ' + me['name'])
        db.execute("UPDATE ledger.email_results SET result='entry',reason='read_by_person',decided_by='person' WHERE email_id=%s", (email_id,))
        return {'id': entry_id}


@app.post('/api/emails/{email_id}/not-a-payment')
def email_is_nothing(email_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        open_question(db, email_id, ('needs_look', 'suspicious'))
        db.execute("UPDATE ledger.email_results SET result='set_aside',reason='not_a_payment',decided_by='person' WHERE email_id=%s", (email_id,))
        record(db, me['id'], me['name'], 'email_set_aside', email_id)
    return {'ok': True}


# Settings

class Mailbox(BaseModel):
    username: str = Field(pattern=r'^[^@\s"\\]+@[^@\s"\\]+$', max_length=254)
    password: str = Field(min_length=1, max_length=500)
    host: str = Field(pattern=r'^[A-Za-z0-9.-]+$', max_length=253)
    port: int = Field(default=993, ge=1, le=65535)
    folder: str = Field(default='INBOX', pattern=r'^[ -~]+$', max_length=200)
    since: date


class NewPassword(BaseModel):
    password: str = Field(min_length=1, max_length=500)


class Sender(BaseModel):
    pattern: str = Field(max_length=320)
    name: str = Field(min_length=1, max_length=80)
    allowed: bool


class Account(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    bank: str = Field(min_length=1, max_length=80)
    kind: str = Field(pattern='^(bank|card|loan|wallet|cash)$')
    last4: str | None = Field(default=None, pattern='^[0-9]{4}$')


class Number(BaseModel):
    last4: str = Field(pattern='^[0-9]{4}$')
    product: str = Field(pattern='^(account|card|loan)$')


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r'\S')


class Closed(BaseModel):
    closed: bool


class Category(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'\S')
    kind: str = Field(default='spending', pattern='^(spending|income)$')
    # Without a group, only the person who adds it sees it.
    group_id: UUID | None = None


def seal(password):
    key = PublicKey(bytes.fromhex(Path(PUBLIC_KEY_FILE).read_text().strip()))
    return SealedBox(key).encrypt(password.encode('utf-8'))


@app.get('/api/lists')
def lists(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        used = {r['category_id']: r['n'] for r in db.execute("""SELECT p.category_id,count(*) AS n FROM ledger.postings p JOIN ledger.entries e ON e.id=p.entry_id
            WHERE p.category_id IS NOT NULL AND e.state<>'removed' AND e.happened_on>current_date-120 GROUP BY 1""").fetchall()}
        return {'categories': [c | {'used': used.get(c['id'], 0)} for c in categories(db)],
                'accounts': db.execute("""SELECT a.id,a.name,a.bank,a.kind,a.closed,a.added_by='email' AS found,coalesce(array_agg(n.last4 ORDER BY n.last4)
                    FILTER (WHERE n.last4 IS NOT NULL),'{}') AS numbers FROM ledger.accounts a
                    LEFT JOIN ledger.account_numbers n ON n.account_id=a.id GROUP BY a.id ORDER BY a.closed,a.kind,a.name""").fetchall(),
                'payees': [r['name'] for r in db.execute('SELECT name FROM ledger.payees ORDER BY name').fetchall()]}


@app.get('/api/settings')
def settings(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return {'mailboxes': mailboxes(db), 'unlisted': unlisted(db),
                'senders': db.execute('SELECT pattern,name,allowed FROM mailroom.senders ORDER BY allowed DESC,name,pattern').fetchall()}


@app.post('/api/mailboxes/check')
def check_mailbox(body: Mailbox, me=Depends(signed_in)):
    if body.since > datetime.now(reading.LOCAL).date():
        raise books.Refused('The start date is in the future.')
    return mailcheck.look(body.host.lower(), body.port, body.username.strip(), body.password, body.folder, body.since)


@app.post('/api/mailboxes')
def add_mailbox(body: Mailbox, me=Depends(signed_in), db=Depends(database)):
    # Checked again here, so that nothing is ever saved that does not work.
    check_mailbox(body, me)
    with as_person(db, me):
        try:
            box = db.execute('SELECT mailroom.add_mailbox(%s,%s,%s,%s,%s,%s) AS id',
                             (body.host.lower(), body.port, body.username.strip(), body.folder, seal(body.password), body.since)).fetchone()['id']
        except psycopg.errors.UniqueViolation:
            raise books.Refused('That mailbox is already connected.') from None
        record(db, me['id'], me['name'], 'mailbox_added', box, since=str(body.since))
    return {'id': box}


def one_mailbox(db, me, call, action, box, *values):
    with as_person(db, me):
        if not db.execute(f'SELECT mailroom.{call} AS ok', (box, *values)).fetchone()['ok']:
            raise HTTPException(404, 'That is not one of your mailboxes.')
        record(db, me['id'], me['name'], action, box)
    return {'ok': True}


@app.post('/api/mailboxes/{box}/password')
def replace_login(box: UUID, body: NewPassword, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        row = db.execute('SELECT host,port,username,folder,start_date FROM mailroom.my_mailboxes WHERE id=%s', (box,)).fetchone()
    if row:
        mailcheck.look(row['host'], row['port'], row['username'], body.password, row['folder'], row['start_date'])
    return one_mailbox(db, me, 'replace_login(%s,%s)', 'mailbox_password_replaced', box, seal(body.password))


@app.post('/api/mailboxes/{box}/pause')
def pause(box: UUID, me=Depends(signed_in), db=Depends(database)):
    return one_mailbox(db, me, 'pause(%s,true)', 'mailbox_paused', box)


@app.post('/api/mailboxes/{box}/resume')
def resume(box: UUID, me=Depends(signed_in), db=Depends(database)):
    return one_mailbox(db, me, 'pause(%s,false)', 'mailbox_resumed', box)


@app.post('/api/mailboxes/{box}/disconnect')
def disconnect(box: UUID, me=Depends(signed_in), db=Depends(database)):
    return one_mailbox(db, me, 'disconnect(%s)', 'mailbox_disconnected', box)


@app.get('/api/mailboxes/{box}/purge')
def purge_size(box: UUID, me=Depends(signed_in), db=Depends(database)):
    """What a purge would take, for the question before it."""
    with as_person(db, me):
        size = db.execute('SELECT * FROM mailroom.purge_size(%s)', (box,)).fetchone()
    if not size:
        raise HTTPException(404, 'That is not one of your mailboxes.')
    return size


@app.post('/api/mailboxes/{box}/purge')
def purge(box: UUID, me=Depends(signed_in), db=Depends(database)):
    """The mailbox, its password, its stored emails and the payments known only from them. The real mailbox is not touched."""
    return one_mailbox(db, me, 'purge(%s)', 'mailbox_purged', box)


@app.post('/api/senders')
def set_sender(body: Sender, me=Depends(signed_in), db=Depends(database)):
    pattern = body.pattern.strip().lower().removeprefix('@')
    with as_person(db, me):
        try:
            sender = db.execute('SELECT mailroom.set_sender(%s,%s,%s) AS id', (pattern, body.name.strip(), body.allowed)).fetchone()['id']
        except psycopg.errors.CheckViolation:
            raise books.Refused('Write an address such as alerts@bank.com, or a domain such as bank.com.') from None
        record(db, me['id'], me['name'], 'sender_allowed' if body.allowed else 'sender_refused', sender, pattern=pattern)
    return {'ok': True}


@app.post('/api/accounts')
def add_account(body: Account, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        try:
            row = db.execute('INSERT INTO ledger.accounts(person_id,name,bank,kind) VALUES (%s,%s,%s,%s) RETURNING id',
                             (me['id'], body.name.strip(), body.bank.strip(), body.kind)).fetchone()
            if body.last4 and body.kind in ('bank', 'card', 'loan'):
                add_number(db, me, row['id'], body.bank.strip(), {'bank': 'account'}.get(body.kind, body.kind), body.last4)
        except psycopg.errors.UniqueViolation:
            raise books.Refused('You already have an account with that name or number.') from None
        record(db, me['id'], me['name'], 'account_added', row['id'], name=body.name.strip())
    return {'id': row['id']}


def add_number(db, me, account_id, bank, product, last4):
    db.execute('DELETE FROM ledger.deleted_numbers WHERE bank=%s AND product=%s AND last4=%s', (bank, product, last4))
    db.execute('INSERT INTO ledger.account_numbers(person_id,account_id,bank,product,last4) VALUES (%s,%s,%s,%s,%s)',
               (me['id'], account_id, bank, product, last4))
    db.execute('SELECT ledger.read_again()')


@app.post('/api/accounts/{account_id}/numbers')
def another_number(account_id: UUID, body: Number, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        row = db.execute('SELECT id,bank FROM ledger.accounts WHERE id=%s', (account_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'That is not one of your accounts.')
        try:
            add_number(db, me, row['id'], row['bank'], body.product, body.last4)
        except psycopg.errors.UniqueViolation:
            raise books.Refused('That number already belongs to one of your accounts.') from None
        record(db, me['id'], me['name'], 'account_number_added', account_id, last4=body.last4)
    return {'ok': True}


@app.post('/api/accounts/{account_id}/closed')
def close_account(account_id: UUID, body: Closed, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('UPDATE ledger.accounts SET closed=%s WHERE id=%s RETURNING id', (body.closed, account_id)).fetchone():
            raise HTTPException(404, 'That is not one of your accounts.')
        record(db, me['id'], me['name'], 'account_closed' if body.closed else 'account_reopened', account_id)
    return {'ok': True}


@app.post('/api/accounts/{account_id}/name')
def rename_account(account_id: UUID, body: Name, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        try:
            # Whoever names an account wants to keep it, so a purge leaves it alone from now on.
            row = db.execute("UPDATE ledger.accounts SET name=%s,added_by='person' WHERE id=%s RETURNING id", (body.name.strip(), account_id)).fetchone()
        except psycopg.errors.UniqueViolation:
            raise books.Refused('You already have an account with that name.') from None
        if not row:
            raise HTTPException(404, 'That is not one of your accounts.')
        record(db, me['id'], me['name'], 'account_renamed', account_id, name=body.name.strip())
    return {'ok': True}


@app.get('/api/accounts/{account_id}/delete')
def delete_size(account_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return db.execute("""SELECT (SELECT count(*) FROM ledger.entries e WHERE e.foreign_account_id=%(a)s OR EXISTS
                (SELECT 1 FROM ledger.postings p WHERE p.entry_id=e.id AND p.account_id=%(a)s)) AS payments,
            (SELECT count(*) FROM ledger.bills b JOIN ledger.entries e ON e.id=b.entry_id WHERE e.foreign_account_id=%(a)s OR EXISTS
                (SELECT 1 FROM ledger.postings p WHERE p.entry_id=e.id AND p.account_id=%(a)s)) AS bills,
            (SELECT count(*) FROM ledger.plans WHERE removed_at IS NULL AND %(a)s IN (account_id,to_account_id)) AS plans""", {'a': account_id}).fetchone()


@app.post('/api/accounts/{account_id}/delete')
def delete_account(account_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('SELECT ledger.delete_account(%s) AS ok', (account_id,)).fetchone()['ok']:
            raise HTTPException(404, 'That is not one of your accounts.')
        record(db, me['id'], me['name'], 'account_deleted', account_id)
    return {'ok': True}


@app.post('/api/categories')
def add_category(body: Category, me=Depends(signed_in), db=Depends(database)):
    name = body.name.strip()
    with as_person(db, me):
        if body.group_id and not db.execute('SELECT 1 FROM ledger.my_groups() AS mine WHERE mine=%s', (body.group_id,)).fetchone():
            raise HTTPException(404, 'That is not one of your groups.')
        if db.execute('SELECT 1 FROM ledger.categories WHERE lower(name)=lower(%s) LIMIT 1', (name,)).fetchone():
            raise books.Refused('You already have a category with that name.')
        try:
            row = db.execute('INSERT INTO ledger.categories(name,kind,person_id,group_id) VALUES (%s,%s,%s,%s) RETURNING id',
                             (name, body.kind, None if body.group_id else me['id'], body.group_id)).fetchone()
        except psycopg.errors.UniqueViolation:
            raise books.Refused('That category already exists.') from None
        record(db, me['id'], me['name'], 'category_added', row['id'], name=name)
    return {'id': row['id']}


app.include_router(ahead_api.routes)
app.include_router(briefing.routes)
app.include_router(doubles.routes)
app.include_router(starting.routes)
app.include_router(saved_list.routes)
app.include_router(statements_api.routes)
app.include_router(groups_api.routes)
app.include_router(invoices_api.routes)
app.include_router(bills_api.routes)
app.include_router(search_api.routes)
app.include_router(shared_api.routes)
app.include_router(assistants.keys)
app.include_router(assistants.v1)
app.router.add_route('/mcp', assistants.mcp_door, include_in_schema=False)


@app.get('/api/health')
def health(db=Depends(database)):
    db.execute('SELECT 1')
    return {'ok': True}


STATIC = Path(str(resources.files('tabby_ledger').joinpath('static')))


@app.get('/{path:path}')
def page(path: str):
    if path.startswith('api/'):
        raise HTTPException(404, 'Not found.')
    target = (STATIC / path).resolve()
    if path and target.is_file() and target.is_relative_to(STATIC.resolve()):
        return FileResponse(target, headers={'Cache-Control': 'public, max-age=31536000, immutable'} if path.startswith('assets/') else {'Cache-Control': 'no-cache'})
    return FileResponse(STATIC / 'index.html', headers={'Cache-Control': 'no-cache'})
