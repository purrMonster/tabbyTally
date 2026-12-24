"""Balance ahead, important dates, limits and the last backup."""
from datetime import date, datetime, timedelta
import os
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
import psycopg
from pydantic import BaseModel, Field

from . import ahead, books, reading
from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api')
RUPEES = r'^[0-9][0-9,]{0,17}(\.[0-9]{1,2})?$'
# Who makes the copies when it is not backup.sh, in words for the page. The app cannot see those copies, so it does not call them late.
BACKUPS_BY = os.environ.get('BACKUPS_BY', '').strip()
KINDS = '^(in|bill|card|loan|move|everyday|date)$'


class Plan(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r'\S')
    kind: str = Field(pattern=KINDS)
    account_id: UUID | None = None
    to_account_id: UUID | None = None
    amount: str | None = Field(default=None, pattern=RUPEES)
    careful: str | None = Field(default=None, pattern=RUPEES)
    every: str = Field(default='month', pattern='^(once|week|month|quarter|year)$')
    first_on: date
    last_on: date | None = None
    weekend: str = Field(default='same', pattern='^(same|before|after)$')
    remind_days: int = Field(default=3, ge=0, le=90)
    note: str = Field(default='', max_length=2000)


class Mark(BaseModel):
    due_on: date
    state: str = Field(pattern='^(open|paid|skipped)$')
    amount: str | None = Field(default=None, pattern=RUPEES)
    day: date | None = None


class Balance(BaseModel):
    amount: str = Field(pattern=r'^-?[0-9][0-9,]{0,17}(\.[0-9]{1,2})?$')


class Floor(BaseModel):
    amount: str = Field(pattern=RUPEES)


class Limit(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'\S')
    amount: str = Field(pattern=RUPEES)
    every: str = Field(pattern='^(week|month|year)$')
    category_ids: list[UUID] = Field(min_length=1, max_length=100)


def now():
    return datetime.now(reading.LOCAL)


def paise(text):
    """Rupees as typed, to paise. Zero is allowed here: money that may not come counts as nothing."""
    if text is None:
        return None
    sign, digits = (-1, text[1:]) if text.startswith('-') else (1, text)
    if not digits.replace(',', '').replace('.', '').strip('0'):
        return 0
    try:
        return sign * reading.minor(digits, 'INR')
    except ValueError:
        raise books.Refused('That amount cannot be used.') from None


# Balance ahead

ACCOUNTS = """SELECT a.id,a.name,a.bank,a.kind,a.floor_paise,b.paise AS counted,b.counted_at,
  (b.counted_at AT TIME ZONE 'Asia/Kolkata')::date AS counted_on,
  b.paise+coalesce((SELECT sum(p.paise) FROM ledger.postings p JOIN ledger.entries e ON e.id=p.entry_id
   WHERE p.account_id=a.id AND e.state<>'removed'
   AND coalesce(e.happened_at>b.counted_at,e.happened_on>(b.counted_at AT TIME ZONE 'Asia/Kolkata')::date)),0)::bigint AS now,
  EXISTS (SELECT 1 FROM ledger.evidence v WHERE v.account_id=a.id AND v.happened_at>now()-interval '45 days') AS followed
 FROM ledger.accounts a LEFT JOIN LATERAL (SELECT paise,counted_at FROM ledger.balances WHERE account_id=a.id ORDER BY counted_at DESC,id LIMIT 1) b ON true
 WHERE NOT a.closed AND a.kind IN ('bank','wallet','cash') ORDER BY a.kind,a.name"""


def load_plans(db):
    return db.execute("""SELECT id,name,kind,account_id,to_account_id,paise,careful_paise,every,first_on,last_on,weekend,remind_days,note,
        (created_at AT TIME ZONE 'Asia/Kolkata')::date AS created_on FROM ledger.plans WHERE removed_at IS NULL ORDER BY name,id""").fetchall()


def forecast(db, days):
    today = now().date()
    accounts, plans = db.execute(ACCOUNTS).fetchall(), load_plans(db)
    marks = {(r['plan_id'], r['due_on']): r for r in db.execute('SELECT plan_id,due_on,state,paise,day,marked_at FROM ledger.plan_marks').fetchall()}
    seen = db.execute("""SELECT p.id,p.account_id,p.paise,e.happened_on AS day FROM ledger.postings p JOIN ledger.entries e ON e.id=p.entry_id
        WHERE p.account_id IS NOT NULL AND e.state<>'removed' AND e.happened_on>=%s ORDER BY e.happened_on,p.id""", (today - timedelta(days=60),)).fetchall()
    mail = db.execute("""SELECT a.name,array_agg((v.happened_at AT TIME ZONE 'Asia/Kolkata')::date) AS days FROM ledger.evidence v
        JOIN ledger.accounts a ON a.id=v.account_id WHERE NOT a.closed AND v.happened_at>now()-interval '180 days'
        AND EXISTS (SELECT 1 FROM mailroom.my_mailboxes WHERE enabled) GROUP BY a.id,a.name ORDER BY a.name""").fetchall()
    items = ahead.upcoming(plans, marks, seen, today, days)
    # An account nothing is paid from, such as a wallet, is only watched for going below zero.
    pays = {plan['account_id'] for plan in plans if plan['kind'] not in ('in', 'date')}
    lines = []
    for account in accounts:
        view = {key: account[key] for key in ('id', 'name', 'bank', 'kind', 'counted', 'counted_at', 'followed')} | {'floor': account['floor_paise'], 'now': None}
        if account['counted_at']:
            account['now'] += ahead.paid_by_hand(items, account)
            view |= {'now': account['now']} | ahead.summary(ahead.line(account, items, plans, today, days), account['floor_paise'] if account['id'] in pays else 0) | {'floor': account['floor_paise']}
        lines.append(view)
    counted = [view for view in lines if view['now'] is not None]
    together = None
    if len(counted) > 1:
        points = [dict(day=row[0]['day'], likely=sum(p['likely'] for p in row), careful=sum(p['careful'] for p in row)) for row in zip(*(v['points'] for v in counted))]
        together = dict(now=sum(v['now'] for v in counted)) | ahead.summary(points, sum(v['floor'] for v in counted))
    shown = {item['plan_id'] for item in items}
    later = []
    for plan in plans:
        if plan['id'] not in shown and plan['kind'] != 'everyday':
            following = next(ahead.dates(plan, today, today + timedelta(days=3660)), None)
            if following:
                later.append(dict(plan_id=plan['id'], name=plan['name'], kind=plan['kind'], day=following[1], paise=plan['paise'], every=plan['every'], note=plan['note']))
    later.sort(key=lambda row: (row['day'], row['name']))
    return {'today': today, 'days': days, 'accounts': lines, 'together': together, 'items': [{k: v for k, v in i.items() if k != 'marked_at'} for i in items],
            'later': later, 'plans': plans, 'quiet': ahead.quiet(mail, today)}


@routes.get('/ahead')
def look_ahead(days: int = 45, me=Depends(signed_in), db=Depends(database)):
    if not 7 <= days <= 120:
        raise HTTPException(400, 'Choose between 7 and 120 days.')
    with as_person(db, me):
        return forecast(db, days)


def own_account(db, account_id, kinds, words):
    row = db.execute('SELECT kind FROM ledger.accounts WHERE id=%s', (account_id,)).fetchone()
    if not row or row['kind'] not in kinds:
        raise books.Refused(words)


def plan_values(db, body):
    """The same checks as the database, said in words a person can use."""
    money = body.kind != 'date'
    if money and not body.amount:
        raise books.Refused('Give the amount. A good guess is fine; you can change it later.')
    if body.account_id and money:
        own_account(db, body.account_id, ('bank', 'wallet', 'cash'), 'Choose the bank account or wallet the money leaves or reaches.')
    if body.kind == 'move':
        if not body.account_id or not body.to_account_id or body.account_id == body.to_account_id:
            raise books.Refused('Choose two different accounts for a move.')
        own_account(db, body.to_account_id, ('bank', 'wallet', 'cash'), 'Choose the account the money moves to.')
    if body.last_on and body.last_on < body.first_on:
        raise books.Refused('The last date is before the first.')
    return dict(name=body.name.strip(), kind=body.kind, account_id=body.account_id if money else None,
                to_account_id=body.to_account_id if body.kind == 'move' else None, paise=paise(body.amount) if money else None,
                careful_paise=paise(body.careful) if money else None, every='month' if body.kind == 'everyday' else body.every,
                first_on=body.first_on, last_on=body.last_on, weekend=body.weekend, remind_days=body.remind_days, note=body.note.strip())


def told(values):
    """For the history: what was set, without empty details."""
    return {key: str(value) for key, value in values.items() if value not in (None, '') and not key.endswith('_id')}


@routes.post('/plans')
def add_plan(body: Plan, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        values = plan_values(db, body)
        row = db.execute("""INSERT INTO ledger.plans(person_id,name,kind,account_id,to_account_id,paise,careful_paise,every,first_on,last_on,weekend,remind_days,note)
            VALUES (%(me)s,%(name)s,%(kind)s,%(account_id)s,%(to_account_id)s,%(paise)s,%(careful_paise)s,%(every)s,%(first_on)s,%(last_on)s,%(weekend)s,
            %(remind_days)s,%(note)s) RETURNING id""", values | {'me': me['id']}).fetchone()
        record(db, me['id'], me['name'], 'plan_added', row['id'], **told(values))
    return {'id': row['id']}


@routes.put('/plans/{plan_id}')
def change_plan(plan_id: UUID, body: Plan, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        values = plan_values(db, body)
        if not db.execute("""UPDATE ledger.plans SET name=%(name)s,kind=%(kind)s,account_id=%(account_id)s,to_account_id=%(to_account_id)s,paise=%(paise)s,
            careful_paise=%(careful_paise)s,every=%(every)s,first_on=%(first_on)s,last_on=%(last_on)s,weekend=%(weekend)s,remind_days=%(remind_days)s,note=%(note)s
            WHERE id=%(id)s AND removed_at IS NULL RETURNING id""", values | {'id': plan_id}).fetchone():
            raise HTTPException(404, 'That is not one of your dates.')
        record(db, me['id'], me['name'], 'plan_changed', plan_id, **told(values))
    return {'ok': True}


@routes.post('/plans/{plan_id}/remove')
def remove_plan(plan_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('UPDATE ledger.plans SET removed_at=now() WHERE id=%s AND removed_at IS NULL RETURNING id', (plan_id,)).fetchone():
            raise HTTPException(404, 'That is not one of your dates.')
        record(db, me['id'], me['name'], 'plan_removed', plan_id)
    return {'ok': True}


@routes.post('/plans/{plan_id}/mark')
def mark_one(plan_id: UUID, body: Mark, me=Depends(signed_in), db=Depends(database)):
    """Says something about one time only: its amount, its day, that it is paid, or that it will not happen."""
    with as_person(db, me):
        plan = next((p for p in load_plans(db) if p['id'] == plan_id), None)
        near = timedelta(days=3)
        if not plan or plan['kind'] == 'everyday' or all(due != body.due_on for due, _ in ahead.dates(plan, body.due_on - near, body.due_on + near)):
            raise HTTPException(404, 'That is not one of your dates.')
        if body.state == 'paid' and body.day and body.day > now().date():
            raise books.Refused('The day it was paid is in the future.')
        amount = paise(body.amount) if plan['kind'] != 'date' else None
        db.execute("""INSERT INTO ledger.plan_marks(plan_id,person_id,due_on,state,paise,day) VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (plan_id,due_on) DO UPDATE SET state=excluded.state,paise=excluded.paise,day=excluded.day,marked_at=clock_timestamp()""",
                   (plan_id, me['id'], body.due_on, body.state, amount, body.day))
        record(db, me['id'], me['name'], 'plan_marked', plan_id, due_on=str(body.due_on), state=body.state, paise=amount, day=str(body.day or ''))
    return {'ok': True}


@routes.post('/accounts/{account_id}/balance')
def set_balance(account_id: UUID, body: Balance, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        own_account(db, account_id, ('bank', 'wallet', 'cash'), 'Only bank accounts, wallets and cash have a balance here.')
        amount = paise(body.amount)
        db.execute('INSERT INTO ledger.balances(person_id,account_id,paise) VALUES (%s,%s,%s)', (me['id'], account_id, amount))
        record(db, me['id'], me['name'], 'balance_typed', account_id, paise=amount)
    return {'ok': True}


@routes.post('/accounts/{account_id}/floor')
def set_floor(account_id: UUID, body: Floor, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        own_account(db, account_id, ('bank', 'wallet', 'cash'), 'Only bank accounts, wallets and cash have a floor.')
        db.execute('UPDATE ledger.accounts SET floor_paise=%s WHERE id=%s', (paise(body.amount), account_id))
        record(db, me['id'], me['name'], 'floor_set', account_id, paise=paise(body.amount))
    return {'ok': True}


# Limits

def limit_rows(db, today=None):
    """The person is named in each query as well, because the worker asks this too and its login may see everybody's payments."""
    today = today or now().date()
    since = min(today.replace(month=1, day=1), today - timedelta(days=42))
    rows = db.execute("""SELECT l.id,l.name,l.paise,l.every,array_agg(c.category_id ORDER BY c.category_id) AS category_ids FROM ledger.limits l
        JOIN ledger.limit_categories c ON c.limit_id=l.id GROUP BY l.id ORDER BY l.created_at,l.name""").fetchall()
    spent = {}
    for r in db.execute("""SELECT c.limit_id,e.happened_on AS day,sum(p.paise)::bigint AS paise FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id
        JOIN ledger.limit_categories c ON c.category_id=p.category_id WHERE e.person_id=ledger.me() AND e.state<>'removed' AND e.happened_on>=%s GROUP BY 1,2""", (since,)).fetchall():
        spent.setdefault(r['limit_id'], {})[r['day']] = r['paise']
    # Payments nobody has sorted yet are in no limit, so the numbers can be too kind.
    unsorted = db.execute("""SELECT count(DISTINCT e.id) AS n,coalesce(sum(p.paise),0)::bigint AS paise FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id
        JOIN ledger.categories c ON c.id=p.category_id WHERE e.person_id=ledger.me() AND c.to_sort AND c.kind='spending' AND e.state<>'removed' AND e.happened_on>=%s""",
                          (today - timedelta(days=today.weekday()),)).fetchone()
    started = db.execute('SELECT EXISTS (SELECT 1 FROM ledger.entries) AS yes').fetchone()['yes']
    return {'limits': [row | ahead.left(row, spent.get(row['id'], {}), today) for row in rows], 'unsorted': unsorted, 'started': started, 'today': today}


@routes.get('/limits')
def limits(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return limit_rows(db)


def write_limit(db, me, limit_id, body):
    ids = list(dict.fromkeys(body.category_ids))
    known = db.execute("SELECT count(*) AS n FROM ledger.categories WHERE kind='spending' AND NOT to_sort AND id=ANY(%s)", (ids,)).fetchone()['n']
    if known != len(ids):
        raise books.Refused('Choose spending categories.')
    values = (body.name.strip(), paise(body.amount), body.every)
    if not values[1]:
        raise books.Refused('Give an amount above zero.')
    try:
        if limit_id:
            if not db.execute('UPDATE ledger.limits SET name=%s,paise=%s,every=%s WHERE id=%s RETURNING id', (*values, limit_id)).fetchone():
                raise HTTPException(404, 'That is not one of your limits.')
            db.execute('DELETE FROM ledger.limit_categories WHERE limit_id=%s', (limit_id,))
        else:
            limit_id = db.execute('INSERT INTO ledger.limits(name,paise,every,person_id) VALUES (%s,%s,%s,%s) RETURNING id', (*values, me['id'])).fetchone()['id']
        for category in ids:
            db.execute('INSERT INTO ledger.limit_categories(person_id,category_id,limit_id) VALUES (%s,%s,%s)', (me['id'], category, limit_id))
    except psycopg.errors.UniqueViolation as error:
        raise books.Refused('You already have a limit with that name.' if 'name' in (error.diag.constraint_name or '')
                            else 'One of those categories already counts towards another limit.') from None
    record(db, me['id'], me['name'], 'limit_set', limit_id, name=values[0], paise=values[1], every=body.every, categories=len(ids))
    return limit_id


@routes.post('/limits')
def add_limit(body: Limit, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return {'id': write_limit(db, me, None, body)}


@routes.put('/limits/{limit_id}')
def change_limit(limit_id: UUID, body: Limit, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return {'id': write_limit(db, me, limit_id, body)}


@routes.post('/limits/{limit_id}/remove')
def remove_limit(limit_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('DELETE FROM ledger.limits WHERE id=%s RETURNING id', (limit_id,)).fetchone():
            raise HTTPException(404, 'That is not one of your limits.')
        record(db, me['id'], me['name'], 'limit_removed', limit_id)
    return {'ok': True}


@routes.get('/backups')
def backups(me=Depends(signed_in), db=Depends(database)):
    rows = db.execute('SELECT taken_at,file,bytes,checked FROM ledger.backups ORDER BY id DESC LIMIT 14').fetchall()
    return {'copies': rows, 'elsewhere': BACKUPS_BY or None, 'late': not BACKUPS_BY and (not rows or not rows[0]['checked'] or now() - rows[0]['taken_at'] > timedelta(hours=50))}
