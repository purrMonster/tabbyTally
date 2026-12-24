"""Finding payments in all months at once, and taking them along as a table."""
import csv
from datetime import date
import io
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from . import api
from .access import as_person, database, signed_in

routes = APIRouter(prefix='/api')
TEXT = "lower(concat_ws(' ',p.name,e.payee_text,e.note,c.name,x.account,e.reference,to_char(abs(x.paise)/100.0,'FM999999999999990.00')))"
ORDER = ' ORDER BY e.happened_on DESC,e.happened_at DESC NULLS LAST,e.created_at DESC'
MOST = 200


class Search(BaseModel):
    text: str = Field(default='', max_length=200)
    account: str | None = Field(default=None, max_length=200)
    category_id: UUID | None = None
    to_sort: bool = False


@routes.post('/search')
def search(body: Search, me=Depends(signed_in), db=Depends(database)):
    """A POST, so that what somebody looks for is in no address and no log."""
    words = [re.sub(r'[₹,]', '', w) if re.fullmatch(r'₹?[\d,]+(\.\d*)?', w) else w for w in body.text.lower().split()[:10]]
    where, values = ['true'], []
    for word in words:
        where.append(f'strpos({TEXT},%s)>0')
        values.append(word)
    if body.account:
        where.append('x.account=%s')
        values.append(body.account)
    if body.category_id:
        where.append('c.id=%s')
        values.append(body.category_id)
    if body.to_sort:
        where.append("c.to_sort AND e.state<>'removed'")
    found = api.ENTRY + ' WHERE ' + ' AND '.join(where)
    with as_person(db, me):
        size = db.execute(f"SELECT count(*) AS count,coalesce(sum(paise) FILTER (WHERE state<>'removed'),0)::bigint AS paise FROM ({found}) f", values).fetchone()
        return size | {'entries': db.execute(found + ORDER + f' LIMIT {MOST}', values).fetchall()}


def cell(value):
    """Shop names come from emails. Without the mark, a spreadsheet would run one that starts like a formula."""
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in '=+-@\t\r' and text else text


def rupees(paise):
    return '' if paise is None else f"{'-' if paise < 0 else ''}{abs(paise) // 100}.{abs(paise) % 100:02}"


@routes.get('/export.csv')
def export(first: date, last: date, me=Depends(signed_in), db=Depends(database)):
    if last < first:
        raise HTTPException(400, 'The last day is before the first.')
    with as_person(db, me):
        rows = db.execute(f"""SELECT f.*,(SELECT count(*) FROM ledger.bills b WHERE b.entry_id=f.id)+(SELECT count(*) FROM ledger.receipts r WHERE r.entry_id=f.id) AS bills
            FROM ({api.ENTRY} WHERE e.happened_on BETWEEN %s AND %s AND e.state<>'removed'{ORDER}) f""", (first, last)).fetchall()
    out = io.StringIO()
    table = csv.writer(out)
    table.writerow(['Date', 'Name', 'Rupees', 'My part', 'Account', 'Category', 'Note', 'Kind', 'Bank reference', 'Foreign amount', 'Currency', 'Name from the bank', 'Bills'])
    for r in rows:
        table.writerow([r['happened_on'], cell(r['payee']), rupees(r['paise']), rupees(r['my_share']), cell(r['account']), cell(r['category']), cell(r['note']), r['kind'].replace('_', ' '),
                        cell(r['reference']), rupees(r['foreign_minor']), r['foreign_currency'] or '', cell(r['payee_text']), r['bills']])
    # The mark at the start tells Excel that the text is UTF-8.
    return Response('\ufeff' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="tabbytally-{first}-to-{last}.csv"'})
