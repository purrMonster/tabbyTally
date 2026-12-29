"""Short messages to meowGram: a payment has no bill, or a limit is passed.

Somebody who has signed in through the provider gets them in a private chat with the bot, which meowGram opens: both apps know
a person by the provider's id. The others' go to the group named by MEOWGRAM_CHANNEL (once a person has added the bot to it),
or else to the lounge that everybody reads. A private message never falls back to a shared room. Members can change, so
everywhere a message says who and how many, never a shop, an amount or a limit's name."""
import base64
from datetime import datetime, timedelta
import http.client
import json
import os
import urllib.error
import urllib.request

from . import ahead_api, reading
from .database import acting_as

URL = os.environ.get('MEOWGRAM_URL', '').strip().rstrip('/')
USER, PASSWORD = os.environ.get('MEOWGRAM_USER', '').strip(), os.environ.get('MEOWGRAM_PASSWORD', '').strip()
CHANNEL = os.environ.get('MEOWGRAM_CHANNEL', '').strip()  # a group's id; empty is the lounge
SITE = os.environ.get('WEB_URL', 'http://localhost:8790').rstrip('/')
# The order email often comes a few minutes after the bank's, so a new payment gets this long to find its bill.
SEARCH = timedelta(minutes=10)
MORNING, NIGHT, EVENING = 8, 23, 21
# After the first try, three more, this many seconds apart. Then it waits for the person, who can send it again.
WAITS, TEST_WAITS = (300, 1800, 7200), (15, 30, 60)  # somebody is looking at the page for a test

# A payment (e) that an email told of or somebody added, and that has no bill, no order email, no note, and nobody has said that there is none.
WANTS = """(e.state<>'removed' AND e.source<>'statement' AND e.note='' AND e.kind IN ('purchase','transfer')
 AND (EXISTS (SELECT 1 FROM ledger.postings q JOIN ledger.categories g ON g.id=q.category_id WHERE q.entry_id=e.id AND g.kind='spending' AND q.paise>0)
  OR e.kind='purchase' AND NOT EXISTS (SELECT 1 FROM ledger.postings q WHERE q.entry_id=e.id))
 AND NOT EXISTS (SELECT 1 FROM ledger.bills b WHERE b.entry_id=e.id) AND NOT EXISTS (SELECT 1 FROM ledger.receipts r WHERE r.entry_id=e.id)
 AND NOT EXISTS (SELECT 1 FROM ledger.asks k WHERE k.entry_id=e.id AND k.no_bill))"""
# Nobody is asked again about a payee they have explained once, if that was enough to sort the payment. The page still lists it.
KNOWN = """(EXISTS (SELECT 1 FROM ledger.entries w WHERE w.person_id=e.person_id AND w.payee_id=e.payee_id AND w.id<>e.id AND w.note<>'' AND w.state<>'removed')
 AND NOT EXISTS (SELECT 1 FROM ledger.postings q JOIN ledger.categories g ON g.id=q.category_id WHERE q.entry_id=e.id AND g.to_sort))"""
# At once, then after one day and after three.
DUE = f"""SELECT e.id,coalesce(a.asked,0) AS asked FROM ledger.entries e LEFT JOIN ledger.asks a ON a.entry_id=e.id
 WHERE e.person_id=%(person)s AND {WANTS} AND NOT {KNOWN} AND e.created_at>=%(since)s AND e.created_at<=%(found_by)s AND e.happened_on>=%(today)s::date-14
 AND CASE coalesce(a.asked,0) WHEN 0 THEN e.happened_on>=%(today)s::date-3 AND (%(evening)s OR
   coalesce((SELECT max(abs(q.paise)) FROM ledger.postings q WHERE q.entry_id=e.id AND q.account_id IS NOT NULL)>=%(below)s,true))
  WHEN 1 THEN a.last_asked<=%(now)s-interval '1 day' WHEN 2 THEN a.last_asked<=%(now)s-interval '2 days' ELSE false END"""


def says(name, what):
    return f"{' '.join(name.split())}: {what} {SITE}/#/reminders"


def write(db, person, now):
    """What this person should hear about now. Written down first, sent afterwards."""
    waiting = {r['kind'] for r in db.execute("SELECT kind FROM ledger.pings WHERE person_id=%s AND state='waiting'", (person['person_id'],)).fetchall()}

    def add(kind, text):
        db.execute('INSERT INTO ledger.pings(person_id,kind,text,created_at,next_try) VALUES (%s,%s,%s,%s,%s)', (person['person_id'], kind, says(person['name'], text), now, now))
    if person['bills'] and 'bills' not in waiting:
        due = db.execute(DUE, dict(person=person['person_id'], since=person['bills_since'], found_by=now - SEARCH, today=now.date(), now=now,
                                   evening=now.hour >= EVENING, below=person['evening_below'])).fetchall()
        if due:
            still = 'still ' if all(d['asked'] for d in due) else ''
            add('bills', f"1 payment {still}needs a bill or a note." if len(due) == 1 else f'{len(due)} payments {still}need a bill or a note.')
            db.execute("""INSERT INTO ledger.asks AS a (entry_id,person_id,asked,last_asked) SELECT unnest(%s::uuid[]),%s,1,%s
                ON CONFLICT (entry_id) DO UPDATE SET asked=a.asked+1,last_asked=excluded.last_asked""", ([d['id'] for d in due], person['person_id'], now))
    if person['limits'] and 'limits' not in waiting:
        with acting_as(db, person['person_id']):
            over = [r for r in ahead_api.limit_rows(db, now.date())['limits'] if r['state'] == 'over']
        new = [r for r in over if db.execute('INSERT INTO ledger.limit_pings(limit_id,person_id,first) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING limit_id',
                                             (r['id'], person['person_id'], r['first'])).fetchone()]
        if new:
            add('limits', 'a spending limit is passed.' if len(new) == 1 else f'{len(new)} spending limits are passed.')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # the password goes to the address that was set, and nowhere else


def said(error):
    """The word meowGram gives with a refusal. Without one, or with something else, the number has to do."""
    try:
        return str(json.loads(error.read(10_000))['error'])
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return ''


def room(ping):
    if ping['subject']:
        return {'recipient': ping['subject']}
    return {'channel_id': CHANNEL} if CHANNEL else {}


def post(ping):
    """(None, 0) when it is there, else what went wrong and the seconds to wait. None seconds: do not try again by itself."""
    waits = TEST_WAITS if ping['kind'] == 'test' else WAITS
    later = waits[ping['tries']] if ping['tries'] < len(waits) else None
    local = URL.startswith(('http://127.0.0.1:', 'http://localhost:'))
    if not USER or not PASSWORD or ':' in USER or not (URL.startswith('https://') or local):
        return 'not_set_up', later
    key = base64.b64encode(f'{USER}:{PASSWORD}'.encode()).decode()
    body = {'text_content': ping['text']} | room(ping)
    request = urllib.request.Request(URL + '/api/messages', json.dumps(body).encode(), {
        'Content-Type': 'application/json', 'Authorization': 'Basic ' + key, 'Idempotency-Key': f"tabbytally-{ping['id']}"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=5):
            return None, 0
    except urllib.error.HTTPError as error:
        with error:
            if error.code in (429, 503):
                asked = error.headers.get('Retry-After', '')
                return 'busy', max(min(int(asked), 3600), later) if later and asked.isascii() and asked.isdigit() else later
            # Both are final for this message. The next one is tried again, so whoever opens meowGram later gets that.
            if ping['subject'] and (why := {(403, 'recipient_unavailable'): 'no_chat', (400, 'invalid_body'): 'too_old'}.get((error.code, said(error)))):
                return why, None
            if error.code in (401, 403):
                return 'refused', later  # 403 with a group: the bot isn't in it (yet), which a person can fix
            return ('no_answer', later) if error.code >= 500 else ('not_accepted', None)
    except (OSError, http.client.HTTPException, ValueError):
        return 'no_answer', later


def send(db, now=None):
    now, sent = now or datetime.now(reading.LOCAL), 0
    for ping in db.execute("""SELECT g.id,g.kind,g.text,g.tries,p.oidc_subject AS subject FROM ledger.pings g JOIN ledger.people p ON p.id=g.person_id
            WHERE g.state='waiting' AND g.next_try<=%s ORDER BY g.created_at LIMIT 10""", (now,)).fetchall():
        problem, wait = post(ping)
        state = 'sent' if not problem else 'failed' if wait is None else 'waiting'
        db.execute('UPDATE ledger.pings SET state=%s,problem=%s,tries=tries+1,next_try=%s,sent_at=%s WHERE id=%s',
                   (state, problem, now + timedelta(seconds=wait or 0), None if problem else now, ping['id']))
        if problem and wait is not None:
            break  # the others would meet the same
        sent += not problem
    return sent


def look(db, now=None):
    """Once a minute. Quiet at night: what happened then is looked at in the morning."""
    now = now or datetime.now(reading.LOCAL)
    if not URL or not MORNING <= now.hour < NIGHT:
        return
    for person in db.execute('SELECT s.*,p.name FROM ledger.ping_settings s JOIN ledger.people p ON p.id=s.person_id WHERE s.bills OR s.limits').fetchall():
        with db.transaction():
            write(db, person, now)
