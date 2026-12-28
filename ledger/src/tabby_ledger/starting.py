"""A person's first categories, worked out once from what they have already paid for.

It only proposes. Nothing is written until the person has seen the list and applies it, and no language model is used."""
import re
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from . import books, matching, people, reading, shops
from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api/starting')
# Fewer than this, and there is no pattern to see yet. The page itself always opens.
ENOUGH = 5
# key: the name of a new category, and what one the person already has would be called (as Postgres reads it).
PLACES = {
    'eating': ('Eating out', shops.KINDS['eating']), 'groceries': ('Groceries', shops.KINDS['groceries']), 'rides': ('Getting around', shops.KINDS['rides']),
    'shopping': ('Shopping', shops.KINDS['shopping']), 'medicine': ('Health', shops.KINDS['medicine']), 'pets': ('Pets', shops.KINDS['pets']),
    'fun': ('Entertainment', shops.KINDS['fun']), 'travel': ('Travel', shops.KINDS['travel']), 'loans': ('Loans and EMIs', r'\m(loans?|emis?)\M'),
    'bills': ('Bills', r'\mbills?\M|utilit'), 'fees': ('Bank fees', r'\mfees?\M|bank charges'), 'fuel': ('Fuel', r'fuel|petrol'),
    'subscriptions': ('Subscriptions', r'subscription'), 'insurance': ('Insurance', r'insurance'), 'home': ('Rent and home', r'\mrent\M|\mhome\M|\mhouse'),
    'care': ('Personal care', r'personal care|salon|grooming'), 'learning': ('Education', r'education|school|learning'),
}
# Whole words that say what a place sells. The first that fits counts, so a pet clinic is not a clinic for people.
# Left out because they say too little: STORES, TRADERS, ENTERPRISES, and HOTEL, which may be a room or a meal.
WORDS = tuple((key, re.compile(rf'\b(?:{words})\b')) for key, words in (
    ('pets', r'PETS?|VET|VETERINARY|AQUARIUM'),
    ('insurance', r'INSURANCE|ASSURANCE|LIC'),
    ('medicine', r'PHARMACY|PHARMA|MEDICALS?|MEDICOS?|CHEMISTS?|HOSPITALS?|CLINIC|DIAGNOSTICS?|DENTAL|PATHOLOGY'),
    ('fuel', r'PETROL|PETROLEUM|FUELS?|FILLING STATION|SERVICE STATION|HPCL|BPCL|IOCL|INDIAN ?OIL'),
    ('subscriptions', r'NETFLIX|SPOTIFY|HOTSTAR|JIOHOTSTAR|YOUTUBE|GOOGLE PLAY|ICLOUD|APPLE COM|SUBSCRIPTION'),
    ('bills', r'AIRTEL|JIO|VODAFONE|BSNL|BROADBAND|FIBERNET|RECHARGE|ELECTRICITY|BESCOM|MSEDCL|TANGEDCO|POWER|WATER BOARD|GAS'),
    ('eating', r'RESTAURANTS?|RESTRO|CAFE|COFFEE|BAKERY|BAKERS|PIZZA|PIZZERIA|BIRYANI|DHABA|TIFFINS?|SWEETS|KITCHEN|EATERY|CANTEEN|CHAI|JUICE|ICE ?CREAMS?|FOOD COURT'),
    ('groceries', r'SUPER ?MARKET|SUPER ?MART|HYPER ?MARKET|GROCER(?:Y|IES|S)?|KIRANA|PROVISIONS?|VEGETABLES?|FRUITS?|DAIRY|MILK|DMART'),
    ('rides', r'CABS?|TAXI|METRO RAIL|PARKING|FASTAG|TOLL|AUTO DRIVER'),
    ('travel', r'AIRLINES?|AIRWAYS|INDIGO|REDBUS|RAILWAYS?|TRAVELS'),
    ('fun', r'CINEMAS?|PVR|INOX|THEATRES?|GAMING'),
    ('care', r'SALON|SPA|BARBER|PARLOU?R|HAIR'),
    ('learning', r'SCHOOL|COLLEGE|UNIVERSITY|ACADEMY|TUITIONS?|COACHING'),
    ('home', r'RENT|HOUSING SOCIETY|APARTMENTS?|RESIDENTS WELFARE'),
    ('shopping', r'FASHIONS?|GARMENTS|TEXTILES|FOOTWEAR|ELECTRONICS|FURNITURE|DECATHLON'),
))
# Spending that waits, with everything that says what it was. A purchase in another currency has no rupees yet and is left out.
WAITING = """SELECT e.id,e.kind,e.payee_id,e.payee_text,p.name AS payee,p.category_id AS chosen,sum(l.paise)::bigint AS paise,
  (SELECT v.facts->>'payee' FROM ledger.evidence v WHERE v.entry_id=e.id ORDER BY v.facts->>'payee' DESC LIMIT 1) AS said,
  (SELECT min(r.kind) FROM ledger.receipts r WHERE r.entry_id=e.id) AS shop_kind
 FROM ledger.entries e JOIN ledger.postings l ON l.entry_id=e.id JOIN ledger.categories c ON c.id=l.category_id LEFT JOIN ledger.payees p ON p.id=e.payee_id
 WHERE c.to_sort AND c.kind='spending' AND e.state IN ('seen','confirmed') GROUP BY e.id,p.id"""


def place(payment, text):
    """Which of PLACES a payment belongs to, or None. The bank's kind is the surest, then a shop, then a word in the name."""
    if payment['kind'] in ('loan_payment', 'fee'):
        return 'loans' if payment['kind'] == 'loan_payment' else 'fees'
    if payment['shop_kind'] in shops.KINDS:
        return payment['shop_kind']
    if shop := shops.said_by_bank(text):
        return shop[1]
    # Not the UPI address: a person may bank with a wallet that has a telling name.
    words = re.sub(r'[^A-Z0-9]+', ' ', f"{payment['payee'] or ''} {reading.payee_name(text)}".upper())
    return next((key for key, found in WORDS if found.search(words)), None)


def waiting(db, person_id):
    """The payees behind To sort: {key: name, payments, place}. One name is one payee, as everywhere in the app."""
    rows = db.execute(WAITING).fetchall()
    back = matching.put_back(db, person_id, [r['id'] for r in rows])
    found, nameless = {}, 0
    for r in rows:
        if r['id'] in back:
            continue
        text = r['said'] or r['payee_text']
        shop = shops.said_by_bank(text)
        name = (r['payee'] or shop and shop[0] or reading.payee_name(text) or {'fee': 'Bank fees', 'loan_payment': 'Loan payment'}.get(r['kind'], ''))[:120]
        if not name:
            nameless += 1
            continue
        payee = found.setdefault(name.casefold(), dict(key=name.casefold(), name=name, payments=[], places=[], chosen=None, paise=0))
        payee['payments'].append(r)
        payee['paise'] += r['paise']
        payee['places'].append(place(r, text))
        payee['chosen'] = payee['chosen'] or r['chosen']
    return found, nameless


def unused(db, person_id):
    """Categories the app gave to begin with that nothing uses. One the person made has no such mark in the history."""
    return db.execute("""SELECT c.id,c.name FROM ledger.categories c WHERE c.person_id=%s AND c.kind='spending' AND c.name=ANY(%s)
        AND EXISTS (SELECT 1 FROM ledger.audit a WHERE a.person_id=%s AND a.action='categories_started')
        AND NOT EXISTS (SELECT 1 FROM ledger.audit a WHERE a.person_id=%s AND a.action='category_added' AND a.target=c.id::text)
        AND NOT EXISTS (SELECT 1 FROM ledger.postings p WHERE p.category_id=c.id) AND NOT EXISTS (SELECT 1 FROM ledger.payees p WHERE p.category_id=c.id)
        AND NOT EXISTS (SELECT 1 FROM ledger.limit_categories l WHERE l.category_id=c.id) AND NOT EXISTS (SELECT 1 FROM ledger.receipts r WHERE r.category_id=c.id)
        ORDER BY c.name""", (person_id, list(people.STARTING), person_id, person_id)).fetchall()


def settled(db, person_id):
    """Whether the person has applied this or said no. It is then not offered again, but can still be opened."""
    return db.execute("SELECT EXISTS (SELECT 1 FROM ledger.audit WHERE person_id=%s AND action IN ('categories_set_up','set_up_skipped')) AS yes", (person_id,)).fetchone()['yes']


def offered(db, person_id):
    if settled(db, person_id):
        return 0
    n = sum(len(p['payments']) for p in waiting(db, person_id)[0].values())
    return n if n >= ENOUGH else 0


def propose(db, person_id):
    payees, nameless = waiting(db, person_id)
    groups, rest = {}, []
    for payee in sorted(payees.values(), key=lambda p: (-len(p['payments']), -p['paise'], p['name'])):
        shown = dict(key=payee['key'], name=payee['name'], n=len(payee['payments']), paise=payee['paise'])
        kinds = set(payee['places'])
        # Two payments to one name that look like different things are for the person to tell apart.
        key = kinds.pop() if len(kinds) == 1 else None
        owned = None
        if payee['chosen']:
            owned = db.execute("SELECT id,name FROM ledger.categories WHERE id=%s AND kind='spending' AND NOT to_sort", (payee['chosen'],)).fetchone()
        elif key:
            mine = db.execute("""SELECT id,name FROM ledger.categories WHERE kind='spending' AND NOT to_sort AND name ~* %s AND (person_id=%s
                OR group_id IN (SELECT ledger.my_groups())) LIMIT 2""", (PLACES[key][1], person_id)).fetchall()
            if len(mine) > 1:
                key = None
            owned = mine[0] if len(mine) == 1 else None
        if not key and not owned:
            rest.append(shown)
            continue
        group = groups.setdefault(str(owned['id']) if owned else key, dict(key=str(owned['id']) if owned else key, name=owned['name'] if owned else PLACES[key][0],
                                                                         category_id=owned and owned['id'], payees=[]))
        group['payees'].append(shown)
    taken = {g['category_id'] for g in groups.values()}
    return dict(done=settled(db, person_id), nameless=nameless, unplaced=rest, unused=[c['name'] for c in unused(db, person_id) if c['id'] not in taken],
                reading=db.execute('SELECT EXISTS (SELECT 1 FROM mailroom.my_mailboxes WHERE waiting>0) AS yes').fetchone()['yes'],
                groups=sorted(groups.values(), key=lambda g: (-sum(p['paise'] for p in g['payees']), g['name'])))


class Group(BaseModel):
    name: str = Field(max_length=60)
    category_id: UUID | None = None
    payees: list[str] = Field(max_length=5000)


class Setup(BaseModel):
    groups: list[Group] = Field(max_length=100)
    remove_unused: bool = False


def category_for(db, me, group):
    if group.category_id:
        row = db.execute("SELECT id FROM ledger.categories WHERE id=%s AND kind='spending' AND NOT to_sort", (group.category_id,)).fetchone()
        if not row:
            raise books.Refused('One of these categories does not exist any more. Open the page again.')
        return row['id'], False
    name = re.sub(r'\s+', ' ', group.name).strip()
    if not name:
        raise books.Refused('Every category needs a name.')
    same = db.execute('SELECT id,kind,to_sort FROM ledger.categories WHERE lower(name)=lower(%s) ORDER BY person_id IS NULL LIMIT 1', (name,)).fetchone()
    if same and (same['kind'] != 'spending' or same['to_sort']):
        raise books.Refused(f'“{name}” is already used for something else. Choose another name.')
    if same:
        return same['id'], False
    made = db.execute("INSERT INTO ledger.categories(name,kind,person_id) VALUES (%s,'spending',%s) RETURNING id", (name, me['id'])).fetchone()['id']
    record(db, me['id'], me['name'], 'category_added', made, name=name)
    return made, True


def apply(db, me, setup):
    # The worker takes the same lock before it changes a payment, so neither waits for the other in a circle.
    db.execute('SELECT pg_advisory_xact_lock(734301)')
    payees, _ = waiting(db, me['id'])
    names = [key for g in setup.groups for key in g.payees]
    if len(names) != len(set(names)):
        raise books.Refused('A payee can only be in one category.')
    made = count = 0
    for group in setup.groups:
        # Somebody sorted in the meantime, in another window or by an email, is not here any more and stays as it is.
        chosen = [payees[key] for key in group.payees if key in payees]
        if not chosen:
            continue
        category, new = category_for(db, me, group)
        made += new
        for payee in chosen:
            for payment in payee['payments']:
                books.change(db, me['id'], me['name'], payment['id'], payee=None if payment['payee_id'] else payee['name'], category_id=category, remember=True)
                count += 1
    gone = []
    if setup.remove_unused:
        gone = unused(db, me['id'])
        db.execute('DELETE FROM ledger.categories WHERE id=ANY(%s)', ([c['id'] for c in gone],))
    record(db, me['id'], me['name'], 'categories_set_up', me['id'], made=made, payments=count, removed=[c['name'] for c in gone])
    return dict(categories=made, payments=count, removed=len(gone))


@routes.get('')
def see(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return propose(db, me['id'])


@routes.post('')
def use(body: Setup, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        return apply(db, me, body)


@routes.post('/skip')
def skip(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        record(db, me['id'], me['name'], 'set_up_skipped', me['id'])
    return {'ok': True}
