"""Puts right what earlier versions got wrong by themselves. Runs whenever the worker starts, and finds nothing the second time.

A name or category that a person gave to one payment is never touched. One they confirmed for a whole list of payments at once is,
because the list showed them the app's wrong name."""
import re

from . import books, matching, reading, shops
from .database import record

WRONGLY_FOOD = re.compile(shops.QUICK, re.I)


def by_hand(db, person_id):
    """Payments whose name or category the person chose, or taught with a note."""
    rows = db.execute("""SELECT id,action,target,detail FROM ledger.audit WHERE person_id=%s AND action IN ('entry_changed','entry_sorted','categories_set_up') ORDER BY id""", (person_id,)).fetchall()
    # Setting up categories writes one line for each new category and each payment, then this one, and nobody else can write in between.
    together = [(r['id'] - r['detail'].get('made', 0) - r['detail'].get('payments', 0), r['id']) for r in rows if r['action'] == 'categories_set_up']
    return {r['target'] for r in rows if r['action'] == 'entry_sorted' and r['detail'].get('by_note')
            or r['action'] == 'entry_changed' and r['detail'].keys() & {'payee', 'category'} and not any(first <= r['id'] < last for first, last in together)}


def keys(db, person_id, chosen):
    """Older versions dropped the stars of a hidden address and took its last four letters for the whole of it."""
    gone = 0
    for old in db.execute("""SELECT k.key,k.payee_id,p.name FROM ledger.payee_keys k JOIN ledger.payees p ON p.id=k.payee_id WHERE k.person_id=%s
            AND (k.key ~ '^upi:[^@]{4}@' OR k.key ~ '^name:SWIGGY')""", (person_id,)).fetchall():
        if old['key'].startswith('name:'):
            if old['name'] != 'Swiggy' or not re.search('ECOM|INSTAMART|GROCE', old['key']):
                continue
            seen = []
        else:
            seen = db.execute("""SELECT v.entry_id,v.facts->>'payee' AS said FROM ledger.evidence v JOIN ledger.entries e ON e.id=v.entry_id
                WHERE v.person_id=%s AND e.payee_id=%s AND position(%s IN lower(v.facts->>'payee'))>0""", (person_id, old['payee_id'], '*' + old['key'][4:])).fetchall()
            if not seen:
                continue
        db.execute('DELETE FROM ledger.payee_keys WHERE person_id=%s AND key=%s', (person_id, old['key']))
        gone += 1
        masks = {k for s in seen for k in reading.payee_keys(s['said']) if k.startswith('mask:')}
        if len(masks) > 1:
            masks = {k for s in seen if str(s['entry_id']) in chosen for k in reading.payee_keys(s['said']) if k.startswith('mask:')}
        for key in masks:
            db.execute('INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (person_id, key, old['payee_id']))
    return gone


def names(db, person_id, chosen):
    """Payments that got their name only from such an address, or a grocery order that was called food."""
    count = 0
    for e in db.execute("""SELECT e.id,e.payee_id,e.payee_text,p.name,(SELECT v.facts->>'payee' FROM ledger.evidence v WHERE v.entry_id=e.id ORDER BY v.facts->>'payee' DESC LIMIT 1) AS said
            FROM ledger.entries e JOIN ledger.payees p ON p.id=e.payee_id WHERE e.person_id=%s AND e.state IN ('seen','confirmed')
            AND NOT EXISTS (SELECT 1 FROM ledger.receipts r WHERE r.entry_id=e.id AND r.shop=p.name)""", (person_id,)).fetchall():
        said = e['said'] or e['payee_text']
        # The bank's statement, or the person, has named what the alert hid.
        named = reading.hidden(e['said']) and e['payee_text'] and not reading.hidden(e['payee_text'])
        if named or str(e['id']) in chosen:
            continue
        if reading.hidden(said):
            if db.execute('SELECT 1 FROM ledger.payee_keys WHERE person_id=%s AND payee_id=%s AND key=ANY(%s)', (person_id, e['payee_id'], reading.payee_keys(said))).fetchone():
                continue
        elif e['name'] != 'Swiggy' or not WRONGLY_FOOD.search(re.sub(r'[^A-Za-z0-9]+', ' ', said)):
            continue
        db.execute('UPDATE ledger.entries SET payee_id=NULL,updated_at=now() WHERE id=%s', (e['id'],))
        line = books.sorted_lines(db, e['id'])
        changed = {}
        if len(line) == 1 and not line[0]['to_sort'] and not line[0]['between'] and line[0]['kind'] != 'move':
            to = books.category(db, books.TO_SORT if line[0]['paise'] > 0 else books.IN_TO_SORT)
            matching.move_to(db, person_id, e['id'], to['id'])
            changed = dict(category=[line[0]['name'], to['name']])
        record(db, person_id, 'rules', 'entry_corrected', e['id'], was=e['name'], **changed)
        count += 1
    return count


def run(db):
    counts = dict(keys=0, names=0)
    for person in db.execute('SELECT id FROM ledger.people').fetchall():
        with db.transaction():
            db.execute('SELECT pg_advisory_xact_lock(734301)')
            chosen = by_hand(db, person['id'])
            counts['keys'] += keys(db, person['id'], chosen)
            counts['names'] += names(db, person['id'], chosen)
    return {name: n for name, n in counts.items() if n}
