"""Shared costs: splitting a payment, who owes whom, and paying back.

The bank's amount in the ledger never changes. A split only moves the part that others owe out of the payer's spending."""
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
import psycopg
from pydantic import BaseModel, Field

from . import books, reading
from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api/shared')
Paise = Annotated[int, Field(gt=0, le=9 * 10 ** 15)]
MOST = 300


class Other(BaseModel):
    """Somebody here, a guest there already is, or the name of a new guest. One of the three."""
    person_id: UUID | None = None
    guest_id: UUID | None = None
    name: str | None = Field(default=None, max_length=60)


class Share(Other):
    paise: Paise


class Split(BaseModel):
    shares: list[Share] = Field(min_length=1, max_length=50)
    # Nothing, if they paid only for others.
    mine: int = Field(ge=0, le=9 * 10 ** 15)


class GuestPaid(Other):
    title: str = Field(min_length=1, max_length=120, pattern=r'\S')
    day: date
    total: Paise
    mine: Paise


class PaidBack(Other):
    paise: Paise
    they_paid: bool
    day: date
    # It is not the one the other person has already recorded.
    another: bool = False


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'\S')


def lock(db):
    """One order with the worker and with the other person, who may be recording the same money."""
    db.execute('SELECT pg_advisory_xact_lock(734301)')


def not_future(day):
    if day > datetime.now(reading.LOCAL).date():
        raise books.Refused('The date is in the future.')


def who(db, me, other):
    """(person_id, guest_id, name). A new name becomes a guest; one that is there already is used again."""
    if sum(v is not None for v in (other.person_id, other.guest_id, other.name)) != 1:
        raise books.Refused('Choose a person or type a name.')
    if other.person_id:
        row = db.execute('SELECT name FROM ledger.my_partners WHERE id=%s', (other.person_id,)).fetchone()
        if not row:
            raise books.Refused('They are not in one of your groups. Type their name to add them as a guest.')
        return other.person_id, None, row['name']
    if other.guest_id:
        row = db.execute('SELECT id,name FROM ledger.guests WHERE id=%s', (other.guest_id,)).fetchone()
        if not row:
            raise books.Refused('That guest is not on your list.')
        return None, row['id'], row['name']
    name = ' '.join(other.name.split())
    if not name:
        raise books.Refused('Type a name.')
    row = db.execute('SELECT id,name FROM ledger.guests WHERE lower(name)=lower(%s)', (name,)).fetchone()
    if not row:
        row = db.execute('INSERT INTO ledger.guests(owner_id,name) VALUES (%s,%s) RETURNING id,name', (me['id'], name)).fetchone()
        record(db, me['id'], me['name'], 'guest_added', row['id'], name=name)
    return None, row['id'], row['name']


def payment(db, entry_id):
    """One of my payments with its rupee amount. Locked, so that nothing changes it meanwhile."""
    row = db.execute('SELECT id,state,happened_on,payee_text,payee_id FROM ledger.entries WHERE id=%s FOR UPDATE', (entry_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'That entry is not in your ledger.')
    if row['state'] in ('closed', 'removed'):
        raise books.Refused('This entry is closed.' if row['state'] == 'closed' else 'This entry was removed.')
    lines = db.execute('SELECT paise FROM ledger.postings WHERE entry_id=%s AND account_id IS NOT NULL', (entry_id,)).fetchall()
    if len(lines) != 1:
        raise books.Refused('This entry has no amount in rupees yet.' if not lines else 'A move between two of your accounts cannot be shared.')
    payee = db.execute('SELECT name FROM ledger.payees WHERE id=%s', (row['payee_id'],)).fetchone()
    return row | {'paise': lines[0]['paise'], 'title': payee['name'] if payee else row['payee_text'] or 'Unknown'}


def sort_as(db, me, entry_id, total, mine):
    """Writes the lines that balance a payment: my part in its category, and the rest as owed by others."""
    line = books.sorted_lines(db, entry_id)[0]
    category = books.category(db, books.TO_SORT)['id'] if line['between'] else line['category_id']
    db.execute('DELETE FROM ledger.postings WHERE entry_id=%s AND category_id IS NOT NULL', (entry_id,))
    for where, paise in ((category, mine), (books.category(db, books.BETWEEN)['id'], total - mine)):
        if paise:
            db.execute('INSERT INTO ledger.postings(entry_id,person_id,category_id,paise) VALUES (%s,%s,%s,%s)', (entry_id, me['id'], where, paise))
    db.execute('UPDATE ledger.entries SET updated_at=now() WHERE id=%s', (entry_id,))


def about(db, entry_id):
    """How one of my payments is shared, for its page."""
    split = db.execute('SELECT id FROM ledger.splits WHERE entry_id=%s', (entry_id,)).fetchone()
    if split:
        split['shares'] = db.execute("""SELECT h.person_id,h.guest_id,coalesce(g.name,p.name) AS name,p.color,h.paise FROM ledger.split_shares h
            LEFT JOIN ledger.guests g ON g.id=h.guest_id LEFT JOIN ledger.my_partners p ON p.id=h.person_id
            WHERE h.split_id=%s AND h.person_id IS DISTINCT FROM ledger.me() ORDER BY 3""", (split['id'],)).fetchall()
    back = db.execute("""SELECT b.id,coalesce(g.name,p.name) AS name FROM ledger.between b LEFT JOIN ledger.guests g ON g.id=b.guest_id
        LEFT JOIN ledger.my_partners p ON p.id=b.person_id WHERE b.what='paid_back' AND b.entry_id=%s""", (entry_id,)).fetchone()
    return {'split': split, 'paid_back': back}


@routes.get('')
def balances(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        people = db.execute("""SELECT p.id,p.name,p.color,false AS guest,coalesce(sum(b.paise),0)::bigint AS paise,max(b.day) AS last FROM ledger.my_partners p
              LEFT JOIN ledger.between b ON b.person_id=p.id GROUP BY 1,2,3 HAVING count(b.id)>0
            UNION ALL SELECT g.id,g.name,NULL,true,coalesce(sum(b.paise),0)::bigint,max(b.day) FROM ledger.guests g
              LEFT JOIN ledger.between b ON b.guest_id=g.id GROUP BY 1,2 ORDER BY 5 DESC,2,1""").fetchall()
        return {'people': people, 'owed': sum(p['paise'] for p in people if p['paise'] > 0), 'owing': -sum(p['paise'] for p in people if p['paise'] < 0)}


@routes.get('/choices')
def choices(me=Depends(signed_in), db=Depends(database)):
    """Who a payment can be split with."""
    with as_person(db, me):
        return {'people': db.execute('SELECT id,name,color FROM ledger.my_partners WHERE near ORDER BY name,id').fetchall(),
                'guests': db.execute('SELECT id,name FROM ledger.guests ORDER BY lower(name)').fetchall(),
                'groups': db.execute("""SELECT g.id,g.name,array_agg(p.id::text) AS people FROM ledger.groups g JOIN ledger.my_group_people p ON p.group_id=g.id
                    WHERE p.joined AND p.id<>%s GROUP BY g.id,g.name ORDER BY g.name,g.id""", (me['id'],)).fetchall()}


@routes.get('/with/{other_id}')
def history(other_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        other = db.execute('SELECT id,name,color,false AS guest FROM ledger.my_partners WHERE id=%s UNION ALL SELECT id,name,NULL,true FROM ledger.guests WHERE id=%s',
                           (other_id, other_id)).fetchone()
        if not other:
            raise HTTPException(404, 'You share nothing with them.')
        found = '%s IN (person_id,guest_id)'
        balance = db.execute(f'SELECT coalesce(sum(paise),0)::bigint AS paise FROM ledger.between WHERE {found}', (other_id,)).fetchone()['paise']
        items = db.execute(f"""SELECT id,what,mine,title,day,total,paise,entry_id FROM ledger.between WHERE {found}
            ORDER BY day DESC,created_at DESC,id LIMIT {MOST + 1}""", (other_id,)).fetchall()
        return {'other': other, 'paise': balance, 'items': items[:MOST], 'more': len(items) > MOST}


@routes.post('/entries/{entry_id}/split')
def split(entry_id: UUID, body: Split, me=Depends(signed_in), db=Depends(database)):
    """Splits a payment, or changes how it is split."""
    with as_person(db, me):
        lock(db)
        paid = payment(db, entry_id)
        total = -paid['paise']
        old = db.execute('SELECT id FROM ledger.splits WHERE entry_id=%s', (entry_id,)).fetchone()
        if total <= 0:
            raise books.Refused('Only a payment you made can be split.')
        if not old:
            lines = books.sorted_lines(db, entry_id)
            if len(lines) != 1 or lines[0]['kind'] != 'spending':
                raise books.Refused('Only spending can be split. Give this payment a spending category first.')
            if db.execute('SELECT 1 FROM ledger.settlements WHERE entry_id=%s', (entry_id,)).fetchone() or about(db, entry_id)['paid_back']:
                raise books.Refused('This payment pays somebody back, so it cannot be split.')
        shares = {}
        for share in body.shares:
            person, guest, name = who(db, me, share)
            if (person, guest) in shares:
                raise books.Refused(f'{name} is in the split twice.')
            shares[person, guest] = (share.paise, name)
        if body.mine + sum(paise for paise, _ in shares.values()) != total:
            raise books.Refused('The shares do not add up to the payment.')
        split_id = old['id'] if old else db.execute('INSERT INTO ledger.splits(owner_id,entry_id,title,day,paise) VALUES (%s,%s,%s,%s,%s) RETURNING id',
                                                   (me['id'], entry_id, paid['title'], paid['happened_on'], total)).fetchone()['id']
        there = {(r['person_id'], r['guest_id']) for r in db.execute('SELECT person_id,guest_id FROM ledger.split_shares WHERE split_id=%s', (split_id,)).fetchall()}
        wanted = {key: paise for key, (paise, _) in shares.items()} | ({(me['id'], None): body.mine} if body.mine else {})
        same = 'split_id=%s AND person_id IS NOT DISTINCT FROM %s::uuid AND guest_id IS NOT DISTINCT FROM %s::uuid'
        for key in there - wanted.keys():
            db.execute('DELETE FROM ledger.split_shares WHERE ' + same, (split_id, *key))
        for key, paise in wanted.items():
            if key in there:
                # Somebody who has left the group since then can stay in the split.
                db.execute('UPDATE ledger.split_shares SET paise=%s WHERE ' + same, (paise, split_id, *key))
                continue
            try:
                with db.transaction():
                    db.execute('INSERT INTO ledger.split_shares(split_id,owner_id,person_id,guest_id,paise) VALUES (%s,%s,%s,%s,%s)', (split_id, me['id'], *key, paise))
            except psycopg.errors.InsufficientPrivilege:
                raise books.Refused(f'{shares[key][1]} is no longer in one of your groups.') from None
        sort_as(db, me, entry_id, total, body.mine)
        record(db, me['id'], me['name'], 'entry_split', entry_id, mine=body.mine, others={name: paise for paise, name in shares.values()})
    return {'id': split_id}


@routes.post('/splits/{split_id}/remove')
def unsplit(split_id: UUID, me=Depends(signed_in), db=Depends(database)):
    """Nobody owes anything for it any more, and the whole payment is the payer's own again."""
    with as_person(db, me):
        lock(db)
        row = db.execute('SELECT s.entry_id,s.title,s.paise,e.state FROM ledger.splits s LEFT JOIN ledger.entries e ON e.id=s.entry_id WHERE s.id=%s', (split_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'That is not one of your splits.')
        if row['state'] == 'closed':
            raise books.Refused('This entry is closed.')
        if row['entry_id']:
            sort_as(db, me, row['entry_id'], row['paise'], row['paise'])
        db.execute('DELETE FROM ledger.splits WHERE id=%s', (split_id,))
        record(db, me['id'], me['name'], 'entry_unsplit', row['entry_id'] or split_id, title=row['title'])
    return {'ok': True}


@routes.post('/guest-paid')
def guest_paid(body: GuestPaid, me=Depends(signed_in), db=Depends(database)):
    """A guest has no ledger here, so what they paid for me is written down by me. A person here splits their own payment."""
    not_future(body.day)
    if body.mine > body.total:
        raise books.Refused('Your share is more than the whole payment.')
    with as_person(db, me):
        lock(db)
        person, guest, name = who(db, me, body)
        if person:
            raise books.Refused(f'{name} uses this app, so {name} splits it with you.')
        made = db.execute('INSERT INTO ledger.splits(owner_id,guest_paid_id,title,day,paise) VALUES (%s,%s,%s,%s,%s) RETURNING id',
                          (me['id'], guest, body.title.strip(), body.day, body.total)).fetchone()['id']
        db.execute('INSERT INTO ledger.split_shares(split_id,owner_id,person_id,paise) VALUES (%s,%s,%s,%s)', (made, me['id'], me['id'], body.mine))
        record(db, me['id'], me['name'], 'guest_paid', made, title=body.title.strip(), guest=name, paise=body.total, mine=body.mine)
    return {'id': made}


def add_back(db, me, person, guest, paise, day, entry_id=None):
    made = db.execute('INSERT INTO ledger.settlements(owner_id,person_id,guest_id,paise,day,entry_id) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id',
                      (me['id'], person, guest, paise, day, entry_id)).fetchone()['id']
    return made


@routes.post('/paid-back')
def paid_back(body: PaidBack, me=Depends(signed_in), db=Depends(database)):
    """Money paid back that is in no bank email, such as cash."""
    not_future(body.day)
    paise = body.paise if body.they_paid else -body.paise
    with as_person(db, me):
        lock(db)
        person, guest, name = who(db, me, body)
        if person and not body.another and db.execute('SELECT ledger.already_paid_back(%s,%s,%s) AS id', (person, paise, body.day)).fetchone()['id']:
            raise HTTPException(409, f'{name} has already recorded this amount around that day.')
        made = add_back(db, me, person, guest, paise, body.day)
        record(db, me['id'], me['name'], 'paid_back', made, other=name, paise=paise)
    return {'id': made}


@routes.post('/entries/{entry_id}/paid-back')
def entry_pays_back(entry_id: UUID, body: Other, me=Depends(signed_in), db=Depends(database)):
    """A payment in the ledger that settles up. If the other person has recorded it already, it is the same money and counts once."""
    with as_person(db, me):
        lock(db)
        paid = payment(db, entry_id)
        state = about(db, entry_id)
        if state['split'] or state['paid_back']:
            raise books.Refused('This payment is split.' if state['split'] else 'This payment already pays somebody back.')
        person, guest, name = who(db, me, body)
        theirs = person and db.execute('SELECT ledger.already_paid_back(%s,%s,%s) AS id', (person, paid['paise'], paid['happened_on'])).fetchone()['id']
        if theirs:
            db.execute('SELECT ledger.join_settlement(%s,%s)', (theirs, entry_id))
        else:
            add_back(db, me, person, guest, paid['paise'], paid['happened_on'], entry_id)
        # Money I get back is no income: it was never in my spending. What I pay back is my own share, so its category stays.
        lines = books.sorted_lines(db, entry_id)
        if paid['paise'] > 0 and len(lines) == 1:
            db.execute('DELETE FROM ledger.postings WHERE id=%s', (lines[0]['id'],))
            db.execute('INSERT INTO ledger.postings(entry_id,person_id,category_id,paise) VALUES (%s,%s,%s,%s)',
                       (entry_id, me['id'], books.category(db, books.BETWEEN)['id'], lines[0]['paise']))
            db.execute('UPDATE ledger.entries SET updated_at=now() WHERE id=%s', (entry_id,))
        record(db, me['id'], me['name'], 'entry_pays_back', entry_id, other=name)
    return {'ok': True}


def free_entry(db, me, entry_id):
    """A payment that no longer pays anybody back. Money in goes back to the pile to sort, unless the person filed it elsewhere."""
    lines = books.sorted_lines(db, entry_id)
    if len(lines) == 1 and lines[0]['between'] and lines[0]['paise'] < 0:
        db.execute('DELETE FROM ledger.postings WHERE id=%s', (lines[0]['id'],))
        db.execute('INSERT INTO ledger.postings(entry_id,person_id,category_id,paise) VALUES (%s,%s,%s,%s)',
                   (entry_id, me['id'], books.category(db, books.IN_TO_SORT)['id'], lines[0]['paise']))
        db.execute('UPDATE ledger.entries SET updated_at=now() WHERE id=%s', (entry_id,))


@routes.post('/paid-back/{settlement_id}/remove')
def not_paid_back(settlement_id: UUID, me=Depends(signed_in), db=Depends(database)):
    """Takes off what I recorded, or my payment from what the other person recorded."""
    with as_person(db, me):
        lock(db)
        mine = db.execute('SELECT entry_id,other_entry_id FROM ledger.settlements WHERE id=%s', (settlement_id,)).fetchone()
        theirs = None if mine else db.execute("SELECT entry_id FROM ledger.between WHERE id=%s AND what='paid_back' AND entry_id IS NOT NULL", (settlement_id,)).fetchone()
        if not mine and not theirs:
            raise HTTPException(404, 'You have not recorded that.')
        if mine and mine['other_entry_id']:
            raise books.Refused('The other person has linked a payment of theirs to this. They have to take that off first.')
        if mine:
            db.execute('DELETE FROM ledger.settlements WHERE id=%s', (settlement_id,))
        else:
            db.execute('SELECT ledger.join_settlement(%s,NULL)', (settlement_id,))
        entry_id = (mine or theirs)['entry_id']
        if entry_id:
            free_entry(db, me, entry_id)
        record(db, me['id'], me['name'], 'not_paid_back', entry_id or settlement_id)
    return {'ok': True}


@routes.patch('/guests/{guest_id}')
def rename_guest(guest_id: UUID, body: Name, me=Depends(signed_in), db=Depends(database)):
    name = ' '.join(body.name.split())
    with as_person(db, me):
        try:
            row = db.execute('UPDATE ledger.guests SET name=%s WHERE id=%s RETURNING id', (name, guest_id)).fetchone()
        except psycopg.errors.UniqueViolation:
            raise books.Refused('You already have a guest with that name.') from None
        if not row:
            raise HTTPException(404, 'That guest is not on your list.')
        record(db, me['id'], me['name'], 'guest_renamed', guest_id, name=name)
    return {'ok': True}


@routes.post('/guests/{guest_id}/remove')
def remove_guest(guest_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        try:
            row = db.execute('DELETE FROM ledger.guests WHERE id=%s RETURNING name', (guest_id,)).fetchone()
        except psycopg.errors.ForeignKeyViolation:
            raise books.Refused('This guest is in a split or has paid something back, so the name has to stay.') from None
        if not row:
            raise HTTPException(404, 'That guest is not on your list.')
        record(db, me['id'], me['name'], 'guest_removed', guest_id, name=row['name'])
    return {'ok': True}
