"""First start and every upgrade. Safe to run again: it only adds what is missing."""
from . import auth, senders
from .database import record


def add_person(db, name, color='blue'):
    """A person with the usual banks already on their sender list."""
    with db.transaction():
        row = db.execute('SELECT id FROM ledger.people WHERE name=%s', (name,)).fetchone()
        if row:
            return row['id']
        person = db.execute('INSERT INTO ledger.people(name,color) VALUES (%s,%s) RETURNING id', (name, color)).fetchone()['id']
        for pattern, label in senders.BANKS:
            db.execute('INSERT INTO mailroom.senders(person_id,pattern,name) VALUES (%s,%s,%s)', (person, pattern, label))
        record(db, person, 'setup', 'person_added', person)
        return person


def invite(db, name):
    with db.transaction():
        row = db.execute('SELECT id FROM ledger.people WHERE name=%s', (name,)).fetchone()
        if not row:
            raise ValueError('No such person')
        token = auth.invite(db, row['id'])
        record(db, row['id'], 'setup', 'invited', row['id'])
        return token
