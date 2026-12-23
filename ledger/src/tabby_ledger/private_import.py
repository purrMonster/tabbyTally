"""Bring in people, accounts, categories and payees from a private JSON file.

The file never belongs in this repository. Running it again adds what is new and changes nothing a person has edited."""
from datetime import datetime

from . import reading, setup
from .database import record

PLAN = ('kind', 'paise', 'careful_paise', 'every', 'first_on', 'last_on', 'weekend', 'remind_days', 'note')
USUAL = dict(paise=None, careful_paise=None, every='month', last_on=None, weekend='same', remind_days=3, note='')


def load(db, data):
    counts = dict(people=0, categories=0, accounts=0, numbers=0, payees=0, payee_keys=0, balances=0, plans=0, limits=0)

    def add(kind, statement, values):
        row = db.execute(statement, values).fetchone()
        counts[kind] += row is not None
        return row

    with db.transaction():
        for item in data.get('categories', []):
            add('categories', 'INSERT INTO ledger.categories(name,kind) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING id', (item['name'], item['kind']))
        categories = {r['name']: r['id'] for r in db.execute('SELECT id,name FROM ledger.categories').fetchall()}
        for person in data.get('people', []):
            before = db.execute('SELECT count(*) AS n FROM ledger.people').fetchone()['n']
            who = setup.add_person(db, person['name'], person.get('color', 'blue'))
            counts['people'] += db.execute('SELECT count(*) AS n FROM ledger.people').fetchone()['n'] - before
            for account in person.get('accounts', []):
                add('accounts', """INSERT INTO ledger.accounts(person_id,name,bank,kind,closed) VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT DO NOTHING RETURNING id""", (who, account['name'], account['bank'], account['kind'], account.get('closed', False)))
                account_id = db.execute('SELECT id FROM ledger.accounts WHERE person_id=%s AND name=%s', (who, account['name'])).fetchone()['id']
                for number in account.get('numbers', []):
                    add('numbers', """INSERT INTO ledger.account_numbers(person_id,account_id,bank,product,last4) VALUES (%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING RETURNING last4""", (who, account_id, account['bank'], number['product'], number['last4']))
            for payee in person.get('payees', []):
                if payee.get('category') and payee['category'] not in categories:
                    raise ValueError('A payee uses a category that is not in the file')
                add('payees', """INSERT INTO ledger.payees(person_id,name,category_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                    (who, payee['name'], categories.get(payee.get('category'))))
                payee_id = db.execute('SELECT id FROM ledger.payees WHERE person_id=%s AND name=%s', (who, payee['name'])).fetchone()['id']
                for key in dict.fromkeys(k for text in [payee['name'], *payee.get('seen_as', [])] for k in reading.payee_keys(text)):
                    add('payee_keys', 'INSERT INTO ledger.payee_keys(person_id,key,payee_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING key',
                        (who, key, payee_id))
            coming(db, add, who, person, categories)
        record(db, None, 'setup', 'private_import', 'lists', **counts)
    return counts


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
        for category in limit['categories']:
            db.execute('INSERT INTO ledger.limit_categories(person_id,category_id,limit_id) VALUES (%s,%s,%s)', (who, categories[category], row['id']))
