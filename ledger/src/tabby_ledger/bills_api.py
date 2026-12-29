"""Bills added by hand, the payments that still want one, and the settings for messages about them."""
from datetime import datetime, timedelta
import hashlib
import re
from urllib.parse import quote, unquote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import ahead_api, api, books, pings, reading
from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api')
BIGGEST, MOST, DAYS = 10 << 20, 10, 14


class Pings(BaseModel):
    bills: bool
    limits: bool
    evening_below: str | None = Field(default=None, pattern=ahead_api.RUPEES)


def kind_of(data):
    """From the first bytes. The name and what the browser says can both be wrong."""
    if data.startswith(b'%PDF-'):
        return 'application/pdf'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    raise books.Refused('Add a photo (JPEG, PNG or WebP) or a PDF.')


async def upload(request: Request):
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > BIGGEST:
            raise HTTPException(413, 'That file is over 10 MB. Take a smaller photo.')
    return bytes(data)


def about(db, entry_id):
    return {'bills': db.execute('SELECT id,name,kind,octet_length(data) AS bytes,added_at FROM ledger.bills WHERE entry_id=%s ORDER BY added_at', (entry_id,)).fetchall(),
            'wants_bill': db.execute(f'SELECT {pings.WANTS} AS yes FROM ledger.entries e WHERE e.id=%s', (entry_id,)).fetchone()['yes']}


def mine(db, entry_id):
    if not db.execute('SELECT 1 FROM ledger.entries WHERE id=%s FOR UPDATE', (entry_id,)).fetchone():
        raise HTTPException(404, 'That entry is not in your ledger.')


@routes.post('/entries/{entry_id}/bills')
def add_bill(entry_id: UUID, request: Request, me=Depends(signed_in), data: bytes = Depends(upload), db=Depends(database)):
    kind = kind_of(data)
    name = re.sub(r'[\x00-\x1f\x7f/\\]', '_', unquote(request.headers.get('x-file-name', ''))).strip()[-120:].strip() or 'Bill'
    with as_person(db, me):
        mine(db, entry_id)
        if db.execute('SELECT count(*) AS n FROM ledger.bills WHERE entry_id=%s', (entry_id,)).fetchone()['n'] >= MOST:
            raise books.Refused(f'A payment can have up to {MOST} bills.')
        row = db.execute("""INSERT INTO ledger.bills(person_id,entry_id,name,kind,sha256,data) VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (entry_id,sha256) DO NOTHING RETURNING id""", (me['id'], entry_id, name, kind, hashlib.sha256(data).hexdigest(), data)).fetchone()
        if row:
            record(db, me['id'], me['name'], 'bill_added', entry_id, file=name)
    return {'ok': True}


@routes.get('/bills/{bill_id}')
def bill(bill_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        row = db.execute('SELECT name,kind,data FROM ledger.bills WHERE id=%s', (bill_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'That bill is not in your ledger.')
    # Photos can be shown on the page. A PDF is only ever a download, so nothing in it runs as part of this site.
    how = 'attachment' if row['kind'] == 'application/pdf' else 'inline'
    plain = re.sub(r'[^A-Za-z0-9._ -]', '_', row['name'])
    return Response(row['data'], media_type=row['kind'], headers={'Content-Disposition': f"{how}; filename=\"{plain}\"; filename*=UTF-8''{quote(row['name'], safe='')}"})


@routes.post('/bills/{bill_id}/remove')
def remove_bill(bill_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        row = db.execute('DELETE FROM ledger.bills WHERE id=%s RETURNING entry_id,name', (bill_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'That bill is not in your ledger.')
        record(db, me['id'], me['name'], 'bill_removed', row['entry_id'], file=row['name'])
    return {'ok': True}


@routes.post('/entries/{entry_id}/no-bill')
def no_bill(entry_id: UUID, me=Depends(signed_in), db=Depends(database)):
    """A full answer. This payment is never asked about again."""
    with as_person(db, me):
        mine(db, entry_id)
        db.execute('INSERT INTO ledger.asks(entry_id,person_id,no_bill) VALUES (%s,%s,true) ON CONFLICT (entry_id) DO UPDATE SET no_bill=true', (entry_id, me['id']))
        record(db, me['id'], me['name'], 'no_bill', entry_id)
    return {'ok': True}


def since():
    return datetime.now(reading.LOCAL).date() - timedelta(days=DAYS)


def wanted(db):
    return db.execute(f'SELECT count(*) AS n FROM ledger.entries e WHERE e.happened_on>=%s AND {pings.WANTS}', (since(),)).fetchone()['n']


@routes.get('/reminders')
def reminders(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        chosen = db.execute('SELECT bills,limits,evening_below FROM ledger.ping_settings').fetchone()
        return {'payments': db.execute(api.ENTRY + f' WHERE e.happened_on>=%s AND {pings.WANTS} ORDER BY e.happened_on DESC,e.happened_at DESC NULLS LAST,e.created_at DESC', (since(),)).fetchall(),
                'limits': [r for r in ahead_api.limit_rows(db)['limits'] if r['state'] == 'over'],
                'days': DAYS, 'possible': bool(pings.URL),
                'private': db.execute('SELECT oidc_subject IS NOT NULL AS yes FROM ledger.people WHERE id=%s', (me['id'],)).fetchone()['yes'], 'settings': chosen or {'bills': False, 'limits': False, 'evening_below': None},
                'pings': db.execute('SELECT id,kind,text,state,problem,created_at,next_try,sent_at FROM ledger.pings ORDER BY created_at DESC LIMIT 20').fetchall()}


@routes.put('/pings')
def set_pings(body: Pings, me=Depends(signed_in), db=Depends(database)):
    below = ahead_api.paise(body.evening_below) if body.evening_below else None
    with as_person(db, me):
        db.execute("""INSERT INTO ledger.ping_settings AS s (person_id,bills,limits,evening_below) VALUES (%s,%s,%s,%s) ON CONFLICT (person_id) DO UPDATE
            SET bills_since=CASE WHEN excluded.bills AND NOT s.bills THEN now() ELSE s.bills_since END,bills=excluded.bills,limits=excluded.limits,evening_below=excluded.evening_below""",
                   (me['id'], body.bills, body.limits, below or None))
        record(db, me['id'], me['name'], 'pings_set', me['id'], bills=body.bills, limits=body.limits, evening_below=below or None)
    return {'ok': True}


# The id stays, and meowGram keeps one message for each id: a message that did arrive is never posted twice.
AGAIN = "UPDATE ledger.pings SET state='waiting',problem=NULL,tries=0,next_try=now()"


@routes.post('/pings/test')
def test_ping(me=Depends(signed_in), db=Depends(database)):
    if not pings.URL:
        raise books.Refused('meowGram is not connected to this app yet.')
    with as_person(db, me):
        db.execute('SELECT 1 FROM ledger.people WHERE id=%s FOR NO KEY UPDATE', (me['id'],))
        # One that is still waiting starts afresh, so that nobody is left waiting for it.
        if db.execute(AGAIN + " WHERE kind='test' AND state='waiting' RETURNING id").fetchone():
            return {'ok': True}
        if db.execute("SELECT 1 FROM ledger.pings WHERE kind='test' AND created_at>now()-interval '10 seconds'").fetchone():
            raise books.Refused('A test message was sent a moment ago. Wait ten seconds.')
        db.execute("INSERT INTO ledger.pings(person_id,kind,text) VALUES (%s,'test',%s)", (me['id'], pings.says(me['name'], 'this is a test message.')))
    return {'ok': True}


@routes.post('/pings/{ping_id}/again')
def send_again(ping_id: UUID, me=Depends(signed_in), db=Depends(database)):
    if not pings.URL:
        raise books.Refused('meowGram is not connected to this app yet.')
    with as_person(db, me):
        if not db.execute(AGAIN + " WHERE id=%s AND state<>'sent' RETURNING id", (ping_id,)).fetchone():
            raise books.Refused('This message has been sent, or it is not yours.')
    return {'ok': True}
