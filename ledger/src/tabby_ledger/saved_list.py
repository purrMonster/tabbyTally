"""Payees and categories from a list the person already keeps, as a JSON file. Read, shown, and used only as far as the person agrees.

The file is not stored. What the person has chosen in the app always wins over the file, and accounts in it are left alone."""
import re
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, ValidationError

from . import books, matching, reading, starting
from .access import as_person, database, signed_in
from .database import record
from .words import PLACES

routes = APIRouter(prefix='/api/starting/list')
MOST = 5000


class Payee(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r'\S')
    category: str | None = Field(default=None, max_length=60)
    seen_as: list[str] = Field(default=[], max_length=50)


class File(BaseModel):
    file: dict


class Group(BaseModel):
    name: str = Field(max_length=60)
    kind: str = Field(default='spending', pattern='^(spending|income|move)$')
    category_id: UUID | None = None
    payees: list[str] = Field(max_length=MOST)


class Use(BaseModel):
    payees: list[Payee] = Field(max_length=MOST)
    groups: list[Group] = Field(max_length=100)


def mine(me, file):
    """(payees, {category: kind}) of this person. The same file that `import` reads, or only the two lists."""
    people = [p for p in file.get('people') or [] if isinstance(p, dict)] or [file]
    named = [p for p in people if str(p.get('name', '')).split(' ')[0].casefold() in (me['name'].split(' ')[0].casefold(), me['username'].casefold())]
    with_payees = [p for p in people if p.get('payees')]
    chosen = next((p for p in named if p.get('payees')), None) or (with_payees[0] if len(with_payees) == 1 else None)
    if not chosen or not isinstance(chosen['payees'], list):
        raise books.Refused('This file has no list of payees for you.')
    if len(chosen['payees']) > MOST:
        raise books.Refused(f'This list has more than {MOST:,} payees.')
    try:
        payees = [Payee.model_validate(p) for p in chosen['payees']]
        kinds = {str(c['name']): str(c.get('kind', 'spending')) for source in [*(file.get('groups') or []), chosen, file] for c in source.get('categories') or []}
    except (ValidationError, KeyError, TypeError, AttributeError):
        raise books.Refused('This file is not in the form the app knows: a list of payees, each with a name and a category.') from None
    return list({p.name.strip().casefold(): p for p in payees}.values()), kinds


def keys(payee):
    """Every way to know this payee again. A statement runs its words together, as in upi-name-address@bank, so each part that could be the address counts."""
    found = []
    for text in [payee.name, *payee.seen_as]:
        text = text.strip()
        if '@' not in text:
            found += reading.payee_keys(text)
            continue
        name, _, bank = text.lower().partition('@')
        for start in [0, *(m.end() for m in re.finditer('-', name))]:
            # Four letters are what a bank leaves of a hidden address, and many shops share those.
            if len(name) - start >= 6 and (start == 0 or re.search('[0-9]', name[start:]) or '.' in name[start:]):
                address = f'{name[start:]}@{bank}'
                found += [k for k in reading.payee_keys(address) if k.startswith('upi:')] + reading.masks(address)
    return list(dict.fromkeys(found))


def plain(name):
    return re.sub(r'[^a-z0-9]+', ' ', name.lower().replace('&', ' and ')).strip()


def target(db, me, name, kind):
    """One of the person's categories that means the same, or None."""
    owned = [c for c in db.execute('SELECT id,name,kind,person_id,group_id FROM ledger.categories WHERE kind=%s AND NOT to_sort ORDER BY person_id IS NULL,group_id IS NULL', (kind,)).fetchall()
             if c['person_id'] or c['group_id'] or c['name'] == books.INVESTED]
    if same := next((c for c in owned if plain(c['name']) == plain(name)), None):
        return same
    # Bank fees and government fees have a word in common and nothing else.
    places = [words for key, (_, words) in PLACES.items() if key != 'fees' and re.search(re.sub(r'\\[mM]', r'\\b', words), name, re.I)]
    fits = [c for c in owned if re.search(re.sub(r'\\[mM]', r'\\b', places[0]), c['name'], re.I)] if len(places) == 1 and kind == 'spending' else []
    return fits[0] if len(fits) == 1 else None


def waiting(db, person_id):
    rows = db.execute(starting.WAITING).fetchall()
    back = matching.put_back(db, person_id, [r['id'] for r in rows])
    return [r for r in rows if r['id'] not in back]


def look(db, me, payees):
    """For each payee what the app has already: {name: dict(keys, owned, n, paise)}."""
    known = {r['name'].casefold(): r for r in db.execute("""SELECT p.id,p.name,c.name AS category,c.to_sort FROM ledger.payees p LEFT JOIN ledger.categories c ON c.id=p.category_id""").fetchall()}
    by_key = {r['key']: r for r in db.execute("""SELECT k.key,p.id,p.name,c.name AS category,c.to_sort FROM ledger.payee_keys k JOIN ledger.payees p ON p.id=k.payee_id
        LEFT JOIN ledger.categories c ON c.id=p.category_id""").fetchall()}
    found, owner, twice = {}, {}, set()
    for p in payees:
        own = keys(p)
        row = known.get(p.name.strip().casefold())
        if not row and own and all(k in by_key for k in own):
            row = by_key[own[0]]
        found[p.name] = dict(keys=own, owned=row, n=0, paise=0)
        for k in own:
            if owner.setdefault(k, p.name) != p.name:
                twice.add(k)
    for k in twice:
        # Two payees of the list behind one address: it tells neither.
        del owner[k]
    for r in waiting(db, me['id']):
        said = reading.payee_keys(reading.fuller(r['said'], r['payee_text']))
        name = next((n for n in found if r['payee'] and n.casefold() == r['payee'].casefold()), None) or (None if r['payee'] else next((owner[k] for k in said if k in owner), None))
        if not name and not r['payee'] and (long := next((k for k in said if k.startswith('name:') and len(k) >= 13), None)):
            fits = {n for k, n in owner.items() if len(k) >= 13 and k.startswith('name:') and (k.startswith(long) or long.startswith(k))}
            name = fits.pop() if len(fits) == 1 else None
        if name:
            found[name]['n'] += 1
            found[name]['paise'] += r['paise']
    return found, twice


def chosen(row):
    return row and row['category'] and not row['to_sort']


@routes.post('')
def see(body: File, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        payees, kinds = mine(me, body.file)
        found, _ = look(db, me, payees)
        groups, kept, unplaced, bare = {}, [], [], 0
        for p in payees:
            state = found[p.name]
            shown = dict(key=p.name, name=p.name, n=state['n'], paise=state['paise'])
            if not p.category:
                bare += 1
            elif chosen(state['owned']):
                kept.append(dict(name=state['owned']['name'], category=state['owned']['category'], listed=p.category))
            else:
                kind = kinds.get(p.category, 'spending')
                goal = target(db, me, p.category, kind)
                if kind == 'move' and not goal:
                    unplaced.append(shown)
                    continue
                key = str(goal['id']) if goal else 'new ' + p.category
                group = groups.setdefault(key, dict(key=key, name=goal['name'] if goal else p.category, category_id=goal and goal['id'], kind=kind, listed=[], payees=[]))
                group['payees'].append(shown)
                if p.category not in group['listed']:
                    group['listed'].append(p.category)
        for group in groups.values():
            group['payees'].sort(key=lambda p: (-p['n'], p['name'].casefold()))
        return dict(groups=sorted(groups.values(), key=lambda g: (-sum(p['n'] for p in g['payees']), -len(g['payees']), g['name'])), unplaced=unplaced, kept=kept, bare=bare,
                    payees=[p.model_dump(include={'name', 'seen_as'}) for p in payees if p.category])


@routes.post('/use')
def use(body: Use, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        db.execute('SELECT pg_advisory_xact_lock(734301)')
        listed = {p.name: p for p in body.payees}
        names = [n for g in body.groups for n in g.payees]
        if len(names) != len(set(names)) or not set(names) <= listed.keys():
            raise books.Refused('A payee can only be in one category.')
        found, twice = look(db, me, body.payees)
        made = added = payments = 0
        for group in body.groups:
            fresh = [n for n in group.payees if not chosen(found[n]['owned'])]
            if not fresh:
                continue
            category, new = starting.category_for(db, me, group, group.kind)
            made += new
            for n in fresh:
                row = found[n]['owned'] or db.execute('INSERT INTO ledger.payees(person_id,name) VALUES (%s,%s) ON CONFLICT (person_id,name) DO UPDATE SET name=excluded.name RETURNING id',
                                                      (me['id'], n.strip())).fetchone()
                db.execute('UPDATE ledger.payees SET category_id=%s WHERE id=%s', (category, row['id']))
                for key in found[n]['keys']:
                    if key not in twice:
                        db.execute('INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (me['id'], key, row['id']))
                added += 1
                payments += found[n]['n']
        record(db, me['id'], me['name'], 'saved_list_used', me['id'], made=made, payees=added)
        return dict(categories=made, payees=added, payments=payments)
