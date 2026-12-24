"""A few numbers for a daily briefing in another program. It has its own key, which opens this one page and nothing else."""
from datetime import timedelta
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException

from . import ahead_api, auth
from .access import as_person, database

routes = APIRouter(prefix='/api')
PREFIX = 'tally_'
DUE_DAYS = 7
# The same patience as the pages have before they say that the mail reader may have stopped.
FRESH = timedelta(minutes=10)


def make_key(db, person_id):
    """A new key replaces the old one, which stops working at once."""
    token = PREFIX + secrets.token_urlsafe(32)
    db.execute("""INSERT INTO ledger.briefing_keys(person_id,token_hash) VALUES (%s,%s)
        ON CONFLICT (person_id) DO UPDATE SET token_hash=excluded.token_hash,made_at=now()""", (person_id, auth.fingerprint(token)))
    return token


def key_holder(authorization: str = Header(''), db=Depends(database)):
    kind, _, token = authorization.partition(' ')
    person = db.execute("""SELECT p.id,p.name FROM ledger.briefing_keys k JOIN ledger.people p ON p.id=k.person_id WHERE k.token_hash=%s""",
                        (auth.fingerprint(token.strip()),)).fetchone() if kind.lower() == 'bearer' else None
    if not person:
        raise HTTPException(401, 'This page needs a briefing key.')
    return person


@routes.get('/briefing')
def briefing(me=Depends(key_holder), db=Depends(database)):
    """Built from what the pages show, so the two cannot disagree. No payees, account names, emails or references."""
    now = ahead_api.now()
    today = now.date()
    ahead, limits = ahead_api.look_ahead(me=me, db=db), ahead_api.limits(me=me, db=db)
    counted = [a for a in ahead['accounts'] if a['now'] is not None]
    balance = ahead['together'] or (counted[0] if counted else None)
    week, month = today - timedelta(days=today.weekday()), today.replace(day=1)
    yesterday = today - timedelta(days=1)
    with as_person(db, me):
        spent = db.execute("""SELECT coalesce(sum(p.paise) FILTER (WHERE e.happened_on=%(yesterday)s),0)::bigint AS yesterday,
            coalesce(sum(p.paise) FILTER (WHERE e.happened_on>=%(week)s),0)::bigint AS week,
            coalesce(sum(p.paise) FILTER (WHERE e.happened_on>=%(month)s),0)::bigint AS month
            FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id JOIN ledger.categories c ON c.id=p.category_id
            WHERE c.kind='spending' AND e.state<>'removed' AND e.happened_on>=%(first)s AND e.happened_on<=%(today)s""",
                           dict(yesterday=yesterday, week=week, month=month, today=today, first=min(yesterday, week, month))).fetchone()
        boxes = db.execute('SELECT last_scan_at,last_error_code FROM mailroom.my_mailboxes WHERE enabled').fetchall()
        needs_look = db.execute("SELECT count(*) AS n FROM ledger.email_results WHERE result IN ('needs_look','suspicious')").fetchone()['n']
    return {
        'as_of': today,
        # Nothing is known about the mail when no mailbox is being read.
        'mail_fresh': all(b['last_scan_at'] and not b['last_error_code'] and now - b['last_scan_at'] <= FRESH for b in boxes) if boxes else None,
        'balance': {'now': balance and balance['now'], 'lowest': balance and balance['lowest']['paise'], 'lowest_on': balance and balance['lowest']['day']},
        'spent': spent,
        # What still has to be paid or done, late ones first. Money coming in is not due.
        'due': [{'name': i['name'], 'paise': i['paise'], 'on': i['day']} for i in ahead['items']
                if i['state'] == 'open' and i['kind'] != 'in' and i['day'] <= today + timedelta(days=DUE_DAYS)],
        'limits': [{'name': row['name'], 'paise': row['paise'], 'spent': row['period'], 'every': row['every']} for row in limits['limits']],
        'needs_look': needs_look,
    }
