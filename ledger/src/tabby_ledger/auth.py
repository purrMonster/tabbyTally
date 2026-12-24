"""The app's own sign-in: a username, a password, and one-time links to choose one. The other way in is in oidc.py."""
import hashlib
import hmac
import secrets
import time

from .database import acting_as

HOURS = 24 * 30
COST = dict(n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f'scrypt${salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, **COST).hex()}'


def password_ok(password, stored):
    # The same work is done when there is no password, so timing says nothing.
    _, salt, wanted = (stored or f'scrypt${"00" * 16}${"00" * 32}').split('$')
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **COST).hex()
    return hmac.compare_digest(actual, wanted) and bool(stored)


def invite(db, person_id, hours=24 * 7):
    token = secrets.token_urlsafe(24)
    db.execute('DELETE FROM ledger.invites WHERE person_id=%s AND used_at IS NULL', (person_id,))
    db.execute("INSERT INTO ledger.invites(token_hash,person_id,expires_at) VALUES (%s,%s,now()+%s*interval '1 hour')",
               (fingerprint(token), person_id, hours))
    return token


def invited(db, token):
    return db.execute("""SELECT p.id,p.username,p.name FROM ledger.invites i JOIN ledger.people p ON p.id=i.person_id
        WHERE i.token_hash=%s AND i.used_at IS NULL AND i.expires_at>now()""", (fingerprint(token),)).fetchone()


def end_all(db, person_id):
    """Signs out every browser and ends every assistant's key."""
    with acting_as(db, person_id):
        db.execute('DELETE FROM ledger.sessions WHERE person_id=%s', (person_id,))
        db.execute('DELETE FROM ledger.assistant_keys WHERE person_id=%s', (person_id,))


def start_session(db, person_id, hours=HOURS):
    token = secrets.token_urlsafe(32)
    db.execute('DELETE FROM ledger.sessions WHERE expires_at<now()')
    db.execute("INSERT INTO ledger.sessions(token_hash,person_id,expires_at) VALUES (%s,%s,now()+%s*interval '1 hour')",
               (fingerprint(token), person_id, hours))
    return token


def person_for(db, token):
    if not token:
        return None
    return db.execute("""SELECT p.id,p.username,p.name,p.color,p.password_hash IS NOT NULL AS has_password FROM ledger.sessions s JOIN ledger.people p ON p.id=s.person_id
        WHERE s.token_hash=%s AND s.expires_at>now()""", (fingerprint(token),)).fetchone()


class Throttle:
    """Five wrong passwords, then a wait that doubles up to an hour."""
    def __init__(self):
        self.failures = {}

    def wait(self, who):
        count, last = self.failures.get(who, (0, 0))
        pause = min(3600, 30 * 2 ** (count - 5)) if count >= 5 else 0
        return max(0, int(last + pause - time.monotonic()) + 1) if pause and time.monotonic() < last + pause else 0

    def failed(self, who):
        if len(self.failures) > 2000:
            # Made-up usernames must not fill the memory. Nobody waits longer than an hour.
            self.failures = {k: v for k, v in self.failures.items() if v[1] > time.monotonic() - 3600}
        self.failures[who] = (self.failures.get(who, (0, 0))[0] + 1, time.monotonic())

    def passed(self, who):
        self.failures.pop(who, None)
