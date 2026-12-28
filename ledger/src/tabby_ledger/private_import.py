"""Bring in people, groups, accounts, categories and payees from a private JSON file.

The file never belongs in this repository. Running it again adds what is new and changes nothing a person has edited."""
from datetime import datetime

from . import people, reading
from .database import record

PLAN = ('kind', 'paise', 'careful_paise', 'every', 'first_on', 'last_on', 'weekend', 'remind_days', 'note')
USUAL = dict(paise=None, careful_paise=None, every='month', last_on=None, weekend='same', remind_days=3, note='')


def load(db, data):
    if data.get('categories'):
        raise ValueError('Put the categories inside a group or a person')
    counts = dict(people=0, groups=0, categories=0, accounts=0, numbers=0, payees=0, payee_keys=0, balances=0, plans=0, limits=0)

    def add(kind, statement, values):
        row = db.execute(statement, values).fetchone()
        counts[kind] += row is not None
        return row

    def add_categories(owner, whose, items):
        for item in items:
            add('categories', f'INSERT INTO ledger.categories({owner},name,kind) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id',
                (whose, item['name'], item['kind']))

    with db.transaction():
        ids = {}
        for person in data.get('people', []):
            ids[person['name']], new = the_person(db, person)
            counts['people'] += new
        for item in data.get('groups', []):
            row = db.execute('SELECT id FROM ledger.groups WHERE ref=%s', (item['name'],)).fetchone()
            # Who is in a group is set once. Someone who has left is not put back by the next start.
            group = row['id'] if row else people.make_group(db, item['name'], [ids[name] for name in item['people']], ref=item['name'])
            counts['groups'] += not row
            if db.execute('SELECT 1 FROM ledger.group_members WHERE group_id=%s AND joined_at IS NOT NULL LIMIT 1', (group,)).fetchone():
                add_categories('group_id', group, item.get('categories', []))
        for person in data.get('people', []):
            who = ids[person['name']]
            add_categories('person_id', who, person.get('categories', []))
            listed = {c['name'] for source in [person, *(g for g in data.get('groups', []) if person['name'] in g['people'])] for c in source.get('categories', [])}
            # Their own come last, so theirs win where a group has the same name.
            categories = {r['name']: r['id'] for r in db.execute("""SELECT id,name FROM ledger.categories WHERE person_id=%s
                OR group_id IN (SELECT group_id FROM ledger.group_members WHERE person_id=%s AND joined_at IS NOT NULL)
                ORDER BY person_id IS NOT NULL,id""", (who, who)).fetchall()}
            for account in person.get('accounts', []):
                add('accounts', """INSERT INTO ledger.accounts(person_id,name,bank,kind,closed) VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT DO NOTHING RETURNING id""", (who, account['name'], account['bank'], account['kind'], account.get('closed', False)))
                account_id = db.execute('SELECT id FROM ledger.accounts WHERE person_id=%s AND name=%s', (who, account['name'])).fetchone()['id']
                for number in account.get('numbers', []):
                    add('numbers', """INSERT INTO ledger.account_numbers(person_id,account_id,bank,product,last4) VALUES (%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING RETURNING last4""", (who, account_id, account['bank'], number['product'], number['last4']))
            for payee in person.get('payees', []):
                if payee.get('category') and payee['category'] not in listed and payee['category'] not in categories:
                    raise ValueError('A payee uses a category that is not in the file')
                add('payees', """INSERT INTO ledger.payees(person_id,name,category_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                    (who, payee['name'], categories.get(payee.get('category'))))
                payee_id = db.execute('SELECT id FROM ledger.payees WHERE person_id=%s AND name=%s', (who, payee['name'])).fetchone()['id']
                for key in dict.fromkeys(k for text in [payee['name'], *payee.get('seen_as', [])] for k in reading.payee_keys(text)):
                    add('payee_keys', 'INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING key',
                        (who, key, payee_id))
            coming(db, add, who, person, categories)
        people.start_categories(db)
        record(db, None, 'setup', 'private_import', 'lists', **counts)
    return counts


def the_person(db, item):
    """Known by what this file calls them, whatever they are called in the app by now."""
    row = db.execute('SELECT id FROM ledger.people WHERE ref=%s', (item['name'],)).fetchone()
    if row:
        return row['id'], False
    user = people.username(item.get('username') or people.from_name(item['name']))
    row = db.execute('UPDATE ledger.people SET ref=%s WHERE username=%s RETURNING id', (item['name'], user)).fetchone()
    return (row['id'], False) if row else (people.add(db, user, item['name'], item.get('color'), ref=item['name'], start=False), True)


def coming(db, add, who, person, categories):
    """Balances, dates and limits to start from. Anything the person already has, or once removed, is left alone."""
    accounts = {r['name']: r['id'] for r in db.execute('SELECT id,name FROM ledger.accounts WHERE person_id=%s', (who,)).fetchall()}
    for balance in person.get('balances', []):
        account = accounts[balance['account']]
        if not db.execute('SELECT 1 FROM ledger.balances WHERE account_id=%s LIMIT 1', (account,)).fetchone():
            add('balances', 'INSERT INTO ledger.balances(person_id,account_id,paise,counted_at) VALUES (%s,%s,%s,%s) RETURNING id',
                (who, account, balance['paise'], datetime.fromisoformat(balance['counted_at'])))
    for plan in person.get('plans', []):
        if db.execute('SELECT 1 FROM ledger.plans WHERE person_id=%s AND name=%s LIMIT 1', (who, plan['name'])).fetchone():
            continue
        values = USUAL | plan
        add('plans', f"INSERT INTO ledger.plans(person_id,name,account_id,to_account_id,{','.join(PLAN)}) VALUES (%s,%s,%s,%s,{','.join(['%s'] * len(PLAN))}) RETURNING id",
            (who, plan['name'], accounts[plan['account']] if plan.get('account') else None, accounts[plan['to_account']] if plan.get('to_account') else None,
             *(values[key] for key in PLAN)))
    # Limits come as one set. Once a person has any, theirs stay as they are.
    if db.execute('SELECT 1 FROM ledger.limits WHERE person_id=%s LIMIT 1', (who,)).fetchone():
        return
    for limit in person.get('limits', []):
        row = add('limits', 'INSERT INTO ledger.limits(person_id,name,paise,every) VALUES (%s,%s,%s,%s) RETURNING id',
                  (who, limit['name'], limit['paise'], limit['every']))
        for category in filter(None, map(categories.get, limit['categories'])):
            db.execute('INSERT INTO ledger.limit_categories(person_id,category_id,limit_id) VALUES (%s,%s,%s)', (who, category, row['id']))
