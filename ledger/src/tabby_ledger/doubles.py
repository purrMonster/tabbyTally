"""One payment written down twice: once from the bank's alert, and once by hand or from a shop's email. The app only asks. Two equal
payments on one day do happen, so nothing is joined without an answer."""
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from . import books
from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api/doubles')
# `drop` is the one a person wrote. `keep` is the bank's own, with its reference and time.
PAIRS = """WITH paid AS (SELECT e.id,e.happened_on,l.account_id,l.paise,e.source='person' OR EXISTS (SELECT 1 FROM ledger.evidence v WHERE v.entry_id=e.id AND v.rule LIKE 'read by %%') AS written
  FROM ledger.entries e JOIN ledger.postings l ON l.entry_id=e.id AND l.account_id IS NOT NULL WHERE e.state IN ('seen','confirmed') AND e.happened_on>=%s)
 SELECT k.id AS keep,d.id AS drop FROM paid d JOIN paid k ON d.written AND NOT k.written AND k.account_id=d.account_id AND k.paise=d.paise AND abs(k.happened_on-d.happened_on)<=1
 WHERE NOT EXISTS (SELECT 1 FROM ledger.audit a WHERE a.action='not_double' AND a.target=d.id::text AND a.detail->>'other'=k.id::text)
 ORDER BY d.happened_on DESC,d.id,k.id"""


def find(db, since='2000-01-01'):
    return db.execute(PAIRS, (since,)).fetchall()


class Pair(BaseModel):
    keep: UUID
    drop: UUID


def asked(db, pair):
    if dict(keep=pair.keep, drop=pair.drop) not in [dict(p) for p in find(db)]:
        raise books.Refused('One of these two has changed since. Open the page again.')


def join(db, me, keep, drop):
    """What the person wrote moves to the bank's entry where that has nothing yet. The other one stays in the ledger as removed, so this can be undone."""
    if db.execute("""SELECT 1 FROM ledger.splits WHERE entry_id=%(d)s UNION ALL SELECT 1 FROM ledger.bills WHERE entry_id=%(d)s
            UNION ALL SELECT 1 FROM ledger.settlements WHERE %(d)s IN (entry_id,other_entry_id) LIMIT 1""", {'d': drop}).fetchone():
        raise books.Refused('The one added by hand has a bill or is shared with somebody. Take that off first, then add it to the other one.')
    old, new = (db.execute('SELECT e.note,p.name,e.payee_text FROM ledger.entries e LEFT JOIN ledger.payees p ON p.id=e.payee_id WHERE e.id=%s', (i,)).fetchone() for i in (drop, keep))
    was, now = books.sorted_lines(db, drop), books.sorted_lines(db, keep)
    better = len(was) == len(now) == 1 and now[0]['to_sort'] and not was[0]['to_sort']
    books.change(db, me['id'], me['name'], keep, payee=None if new['name'] else old['name'] or old['payee_text'] or None,
                 category_id=was[0]['category_id'] if better else None, note=old['note'] if old['note'] and not new['note'] else None)
    db.execute('UPDATE ledger.receipts SET entry_id=%s WHERE entry_id=%s', (keep, drop))
    # Both may be confirmed by now, and `books.remove` rightly refuses that. Here the payment itself stays, once.
    db.execute("UPDATE ledger.entries SET state='removed',removed_reason='The same payment as another entry',updated_at=now() WHERE id=%s", (drop,))
    record(db, me['id'], me['name'], 'entry_removed', drop, reason='The same payment as another entry', same_as=str(keep))
    record(db, me['id'], me['name'], 'entry_joined', keep, same_as=str(drop))


@routes.post('/same')
def same(body: Pair, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        db.execute('SELECT pg_advisory_xact_lock(734301)')
        asked(db, body)
        join(db, me, body.keep, body.drop)
    return {'ok': True}


@routes.post('/different')
def different(body: Pair, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        asked(db, body)
        record(db, me['id'], me['name'], 'not_double', body.drop, other=str(body.keep))
    return {'ok': True}
