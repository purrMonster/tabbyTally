"""Connections. The person asking is set for one transaction and never carries over."""
from contextlib import contextmanager
import hashlib
from importlib import resources
import re

from psycopg.types.json import Jsonb
from tabby_processing.database import connect

LOCK = 734300


@contextmanager
def acting_as(db, person_id):
    with db.transaction():
        db.execute("SELECT set_config('tabby.person',%s,true)", (str(person_id),))
        yield db


def record(db, person_id, actor, action, target, **detail):
    db.execute('SELECT ledger.record(%s,%s,%s,%s,%s)', (person_id, actor, action, str(target), Jsonb(detail)))


def migrations():
    found = []
    for item in sorted(resources.files('tabby_ledger').joinpath('migrations').iterdir(), key=lambda p: p.name):
        if match := re.fullmatch(r'(\d{3})_[a-z0-9_]+\.sql', item.name):
            source = item.read_text(encoding='utf-8').replace('\r\n', '\n')
            found.append((int(match[1]), item.name, source, hashlib.sha256(source.encode()).hexdigest()))
    if [number for number, *_ in found] != list(range(1, len(found) + 1)):
        raise ValueError('Migrations must be numbered from 001 without gaps')
    return found


def migrate(db):
    applied = 0
    with db.transaction():
        db.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK,))
        db.execute("""CREATE TABLE IF NOT EXISTS public.tabby_ledger_migrations(
            id integer PRIMARY KEY, name text NOT NULL, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())""")
        done = {row['id']: row for row in db.execute('SELECT id,sha256 FROM public.tabby_ledger_migrations').fetchall()}
        known = migrations()
        if len(done) > len(known):
            raise ValueError('The database is newer than this program')
        for number, name, source, digest in known:
            if number in done:
                if done[number]['sha256'] != digest:
                    raise ValueError(f'Migration {name} changed after it was applied')
                continue
            db.execute(source)
            db.execute('INSERT INTO public.tabby_ledger_migrations(id,name,sha256) VALUES (%s,%s,%s)', (number, name, digest))
            applied += 1
    return applied
