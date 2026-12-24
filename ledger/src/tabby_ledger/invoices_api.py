"""The Invoices page: what came by email, the payment each belongs to, and what is missing on either side."""
import re
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import api, invoices, matching
from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api/invoices')

FILES = """(SELECT coalesce(json_agg(json_build_object('sha256',f.sha256,'name',f.name,'state',f.state) ORDER BY f.name),'[]')
  FROM ledger.invoice_files f WHERE f.email_id=r.email_id AND f.sha256<>'') AS files"""
INVOICE = f"""SELECT r.email_id,r.shop,r.amounts,r.arrived,(r.arrived AT TIME ZONE 'Asia/Kolkata')::date AS day,r.due,r.hidden,m.subject,m.from_addresses->0->>'address' AS sender,{FILES},
  e.id AS entry_id,coalesce(p.name,nullif(e.payee_text,'')) AS payee,e.happened_on AS paid_on,
  (SELECT q.paise FROM ledger.postings q WHERE q.entry_id=e.id AND q.account_id IS NOT NULL ORDER BY q.paise LIMIT 1) AS paid
 FROM ledger.receipts r JOIN ledger.my_emails m ON m.id=r.email_id LEFT JOIN ledger.entries e ON e.id=r.entry_id LEFT JOIN ledger.payees p ON p.id=e.payee_id"""


class Entry(BaseModel):
    entry_id: UUID


class Hidden(BaseModel):
    hidden: bool


@routes.get('')
def month(month: str, me=Depends(signed_in), db=Depends(database)):
    first, after = api.month_range(month)
    with as_person(db, me):
        found = db.execute(INVOICE + """ WHERE (r.arrived AT TIME ZONE 'Asia/Kolkata')::date>=%s AND (r.arrived AT TIME ZONE 'Asia/Kolkata')::date<%s
            ORDER BY r.arrived DESC""", (first, after)).fetchall()
        payments = db.execute(api.ENTRY + """ WHERE e.happened_on>=%s AND e.happened_on<%s AND e.state<>'removed' AND e.kind IN ('purchase','transfer')
            AND c.kind='spending' AND coalesce(x.paise,-1)<0 AND NOT EXISTS (SELECT 1 FROM ledger.receipts r WHERE r.entry_id=e.id)
            AND NOT EXISTS (SELECT 1 FROM ledger.bills b WHERE b.entry_id=e.id)
            ORDER BY e.happened_on DESC,e.happened_at DESC NULLS LAST,e.created_at DESC""", (first, after)).fetchall()
        return {'invoices': [i for i in found if not i['hidden']], 'aside': [i for i in found if i['hidden']], 'payments': payments}


def one(db, email_id):
    row = db.execute(INVOICE + ' WHERE r.email_id=%s', (email_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'That invoice is not in your mailboxes.')
    return row


@routes.get('/{email_id}/choices')
def choices(email_id: UUID, me=Depends(signed_in), db=Depends(database)):
    """Payments it could be for: the same amount first, then the nearest day. A bill is paid later, a receipt comes after."""
    with as_person(db, me):
        invoice = one(db, email_id)
        return db.execute(api.ENTRY + """ WHERE e.state<>'removed' AND x.paise<0 AND e.happened_on BETWEEN %(day)s::date-10 AND %(day)s::date+45
            ORDER BY (-x.paise=ANY(%(amounts)s::bigint[])) DESC,abs(e.happened_on-%(day)s::date),e.created_at DESC LIMIT 30""",
                          {'day': invoice['day'], 'amounts': invoice['amounts']}).fetchall()


@routes.post('/{email_id}/payment')
def link(email_id: UUID, body: Entry, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        one(db, email_id)
        matching.link(db, me['id'], me['name'], email_id, body.entry_id)
    return {'ok': True}


@routes.post('/{email_id}/hidden')
def hide(email_id: UUID, body: Hidden, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('UPDATE ledger.receipts SET hidden=%s WHERE email_id=%s AND entry_id IS NULL RETURNING email_id', (body.hidden, email_id)).fetchone():
            raise HTTPException(404, 'That is not one of your invoices without a payment.')
        record(db, me['id'], me['name'], 'invoice_hidden' if body.hidden else 'invoice_shown', email_id)
    return {'ok': True}


@routes.get('/{email_id}/files/{sha256}')
def file(email_id: UUID, sha256: str, me=Depends(signed_in), db=Depends(database)):
    """The PDF as it arrived. Always a download, so that nothing in it runs as part of this site."""
    with as_person(db, me):
        known = db.execute("SELECT name FROM ledger.invoice_files WHERE email_id=%s AND sha256=%s AND sha256<>''", (email_id, sha256)).fetchone()
        raw = known and db.execute('SELECT ledger.invoice_source(%s) AS raw', (email_id,)).fetchone()['raw']
    found = invoices.pdfs(raw).get(sha256) if raw else None
    if not found:
        raise HTTPException(404, 'That file is not in your mailboxes.')
    plain = re.sub(r'[^A-Za-z0-9._ -]', '_', known['name'])
    return Response(found[1], media_type='application/pdf',
                    headers={'Content-Disposition': f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(known['name'], safe='')}"})
