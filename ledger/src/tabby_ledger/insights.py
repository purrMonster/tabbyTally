"""Questions about one person's ledger, answered with sums from the database. Nothing here can write.

The API and the MCP server both call these, so a program and an assistant get the same numbers."""
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Annotated, Literal

from pydantic import Field

from . import ahead_api
from .books import Refused
from .database import acting_as

MOST_ROWS = 100
From = Annotated[date, Field(description='First day, such as 2027-01-01')]
To = Annotated[date, Field(description='Last day, which is included')]
Category = Annotated[str | None, Field(max_length=80, description='Only this category, by its exact name from overview')]
Rupees = Annotated[Decimal | None, Field(ge=0, le=10 ** 13, description='In rupees')]


@contextmanager
def reading_as(db, person_id):
    """One person's rows, as they are at one moment. PostgreSQL itself refuses every change until this ends."""
    with db.transaction():
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        with acting_as(db, person_id):
            yield db


def rupees(paise):
    """As text, so that no program rounds it."""
    return None if paise is None else f'{Decimal(paise) / 100:.2f}'


def categories(db):
    """What the signed-in person can choose from. Where two have the same name, the name says whose each one is."""
    rows = db.execute("""SELECT c.id,c.name,c.kind,c.to_sort,c.group_id,g.name AS group_name,c.person_id IS NOT NULL AS mine
        FROM ledger.categories c LEFT JOIN ledger.groups g ON g.id=c.group_id ORDER BY c.kind DESC,c.to_sort DESC,c.name,g.name NULLS FIRST""").fetchall()
    again = [r['name'].lower() for r in rows]
    return [r | dict(name=f"{r['name']} ({r['group_name'] or ('only me' if r['mine'] else 'built in')})") if again.count(r['name'].lower()) > 1 else r for r in rows]


def category_id(db, name):
    if name is None:
        return None
    found = next((c['id'] for c in categories(db) if c['name'].lower() == name.strip().lower()), None)
    if not found:
        raise Refused(f'There is no category called {name.strip()}. overview lists them all.')
    return found


def check_days(first, last):
    if last < first:
        raise Refused('The last day is before the first.')
    if (last - first).days > 3660:
        raise Refused('Ask for ten years at most.')


# One row for each payment that has been put in a category. Moves between accounts are never spending or money in.
SORTED = """FROM ledger.entries e JOIN ledger.postings p ON p.entry_id=e.id JOIN ledger.categories c ON c.id=p.category_id
 LEFT JOIN ledger.payees y ON y.id=e.payee_id
 LEFT JOIN LATERAL (SELECT a.name FROM ledger.postings q JOIN ledger.accounts a ON a.id=q.account_id WHERE q.entry_id=e.id ORDER BY q.paise LIMIT 1) a ON true
 WHERE e.state<>'removed'"""
PAYEE = "coalesce(y.name,nullif(e.payee_text,''),'Unknown')"
WAYS = dict(category='c.id::text', payee=PAYEE, account="coalesce(a.name,'Unknown')", month="to_char(e.happened_on,'YYYY-MM')",
            week="to_char(date_trunc('week',e.happened_on),'YYYY-MM-DD')", weekday="to_char(e.happened_on,'ID')", day='e.happened_on::text')
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
Kind = Annotated[Literal['spending', 'income'], Field(description='Money going out or coming in')]


def sums(db, first, last, by, kind='spending', category=None):
    """Paise and number of payments for each name. A refund lowers the spending of its category."""
    rows = db.execute(f"""SELECT {WAYS[by]} AS name,sum(CASE c.kind WHEN 'income' THEN -p.paise ELSE p.paise END)::bigint AS paise,
        count(DISTINCT e.id) AS payments {SORTED} AND c.kind=%(kind)s AND e.happened_on BETWEEN %(first)s AND %(last)s
        AND (%(category)s::uuid IS NULL OR c.id=%(category)s::uuid) GROUP BY 1 ORDER BY 1""",
                      dict(kind=kind, first=first, last=last, category=category)).fetchall()
    names = {str(c['id']): c['name'] for c in categories(db)} if by == 'category' else {}
    return [r | dict(name=WEEKDAYS[int(r['name']) - 1] if by == 'weekday' else names.get(r['name'], r['name'])) for r in rows]


def gaps(db, first, last):
    """What the sums leave out, so that nobody takes them for more than they are."""
    unsorted = db.execute(f"SELECT count(DISTINCT e.id) AS n,coalesce(sum(p.paise),0)::bigint AS paise {SORTED} AND c.to_sort AND c.kind='spending' AND e.happened_on BETWEEN %s AND %s",
                          (first, last)).fetchone()
    waiting = db.execute("""SELECT count(*) AS n FROM ledger.entries e WHERE foreign_minor IS NOT NULL AND state<>'removed' AND happened_on BETWEEN %s AND %s
        AND NOT EXISTS (SELECT 1 FROM ledger.postings p WHERE p.entry_id=e.id)""", (first, last)).fetchone()['n']
    start = db.execute("SELECT min(happened_on) AS day FROM ledger.entries WHERE state<>'removed'").fetchone()['day']
    return dict(spending_without_a_category=dict(payments=unsorted['n'], rupees=rupees(unsorted['paise'])),
                foreign_payments_not_counted=waiting, records_start_on=start, records_cover_the_whole_period=bool(start and start <= first and last <= ahead_api.now().date()))


def names_payees(who, by):
    if by == 'payee' and who['detail'] != 'payments':
        raise Refused('This key reads totals only, so it cannot say who was paid.')


def overview(db, who):
    """Start here. Says what the ledger holds, how complete it is, this month's totals, and the names of accounts and categories the other questions use."""
    today = ahead_api.now().date()
    first = today.replace(day=1)
    boxes = db.execute('SELECT enabled,last_scan_at,last_error_code FROM mailroom.my_mailboxes').fetchall()
    months = {kind: sum(r['paise'] for r in sums(db, first, today, 'month', kind)) for kind in ('spending', 'income')}
    return dict(
        today=today, currency='INR', timezone='Asia/Kolkata', this_month=dict(first_day=first, spent=rupees(months['spending']), money_in=rupees(months['income'])),
        completeness=gaps(db, first, today) | dict(
            emails_waiting_for_an_answer=db.execute("SELECT count(*) AS n FROM ledger.email_results WHERE result IN ('needs_look','suspicious')").fetchone()['n'],
            mailboxes=len(boxes), mailboxes_with_a_problem=sum(1 for b in boxes if b['last_error_code'] or not b['enabled']),
            mail_last_read_at=max((b['last_scan_at'] for b in boxes if b['last_scan_at']), default=None)),
        accounts=db.execute('SELECT name,bank,kind,closed FROM ledger.accounts ORDER BY closed,kind,name').fetchall(),
        categories=[dict(name=c['name'], kind=c['kind'], shared_with=c['group_name']) for c in categories(db)],
        this_key_reads='totals and single payments' if who['detail'] == 'payments' else 'totals only')


def totals(db, who, from_date: From, to_date: To,
           by: Annotated[Literal['category', 'payee', 'account', 'month', 'week', 'weekday', 'day'], Field(description='What to add up by')] = 'category',
           kind: Kind = 'spending', category: Category = None):
    """Spending or money in between two days, added up by category, payee, account, month, week, weekday or day."""
    names_payees(who, by)
    check_days(from_date, to_date)
    rows = sums(db, from_date, to_date, by, kind, category_id(db, category))
    whole = sum(r['paise'] for r in rows)
    if by in ('category', 'payee', 'account'):
        rows.sort(key=lambda r: (-r['paise'], r['name']))
    elif by == 'weekday':
        rows.sort(key=lambda r: WEEKDAYS.index(r['name']))
    # The newest days matter most when there are too many.
    kept = rows[-MOST_ROWS:] if by in ('month', 'week', 'day') else rows[:MOST_ROWS]
    return dict(from_date=from_date, to_date=to_date, kind=kind, by=by, category=category, total=rupees(whole),
                rows=[dict(name=r['name'], rupees=rupees(r['paise']), payments=r['payments'], percent=round(100 * r['paise'] / whole, 1) if whole > 0 else None) for r in kept],
                rows_left_out=len(rows) - len(kept), completeness=gaps(db, from_date, to_date))


def compare(db, who, from_date: From, to_date: To, before_from: Annotated[date, Field(description='First day of the earlier period')],
            before_to: Annotated[date, Field(description='Last day of the earlier period. Use periods of equal length')],
            by: Literal['category', 'payee', 'account'] = 'category', kind: Kind = 'spending'):
    """What changed between two periods, with the largest changes first. For a month that is not over, compare it with the same days of an earlier month."""
    names_payees(who, by)
    check_days(from_date, to_date)
    check_days(before_from, before_to)
    now, before = ({r['name']: r['paise'] for r in sums(db, a, b, by, kind)} for a, b in ((from_date, to_date), (before_from, before_to)))
    rows = sorted((dict(name=n, now=now.get(n, 0), before=before.get(n, 0)) for n in now.keys() | before.keys()), key=lambda r: (-abs(r['now'] - r['before']), r['name']))
    return dict(now=dict(from_date=from_date, to_date=to_date, days=(to_date - from_date).days + 1, total=rupees(sum(now.values())), completeness=gaps(db, from_date, to_date)),
                before=dict(from_date=before_from, to_date=before_to, days=(before_to - before_from).days + 1, total=rupees(sum(before.values())), completeness=gaps(db, before_from, before_to)),
                change=rupees(sum(now.values()) - sum(before.values())), by=by, kind=kind,
                rows=[dict(name=r['name'], now=rupees(r['now']), before=rupees(r['before']), change=rupees(r['now'] - r['before'])) for r in rows[:MOST_ROWS]],
                rows_left_out=max(0, len(rows) - MOST_ROWS))


def payments(db, who, from_date: From, to_date: To, text: Annotated[str | None, Field(max_length=100, description='Words in the payee or the note')] = None,
             category: Category = None, account: Annotated[str | None, Field(max_length=80, description='Only this account, by its exact name')] = None,
             at_least: Rupees = None, at_most: Rupees = None, order: Literal['newest', 'largest'] = 'newest',
             limit: Annotated[int, Field(ge=1, le=200)] = 50, skip: Annotated[int, Field(ge=0, le=100000)] = 0):
    """Single payments, moves and money in, with payee, category, account and note. For sums use totals: it counts every payment, this one gives a page at a time."""
    check_days(from_date, to_date)
    # strpos, not LIKE, so that % and _ are ordinary characters.
    rows = db.execute(f"""WITH found AS (SELECT DISTINCT ON (e.id) e.id,e.happened_on,e.happened_at,e.created_at,e.kind,e.note,e.foreign_minor,e.foreign_currency,{PAYEE} AS payee,
          m.paise,coalesce(m.name,f.name) AS account,c.id AS category_id,coalesce(c.to_sort,false) AS to_sort
         FROM ledger.entries e LEFT JOIN ledger.payees y ON y.id=e.payee_id LEFT JOIN ledger.accounts f ON f.id=e.foreign_account_id
         LEFT JOIN LATERAL (SELECT q.paise,a.name FROM ledger.postings q JOIN ledger.accounts a ON a.id=q.account_id WHERE q.entry_id=e.id ORDER BY q.paise LIMIT 1) m ON true
         LEFT JOIN ledger.postings p ON p.entry_id=e.id AND p.category_id IS NOT NULL LEFT JOIN ledger.categories c ON c.id=p.category_id
         WHERE e.state<>'removed' AND e.happened_on BETWEEN %(first)s AND %(last)s AND (%(category)s::uuid IS NULL OR c.id=%(category)s::uuid) ORDER BY e.id,c.kind='move')
        SELECT *,count(*) OVER () AS found FROM found WHERE (%(text)s::text IS NULL OR strpos(lower(payee||' '||note),lower(%(text)s))>0)
         AND (%(account)s::text IS NULL OR lower(account)=lower(%(account)s)) AND (%(least)s::numeric IS NULL OR abs(paise)>=%(least)s*100) AND (%(most)s::numeric IS NULL OR abs(paise)<=%(most)s*100)
        ORDER BY {'abs(paise) DESC NULLS LAST,' if order == 'largest' else ''}happened_on DESC,happened_at DESC NULLS LAST,created_at DESC,id LIMIT %(limit)s OFFSET %(skip)s""",
                      dict(first=from_date, last=to_date, category=category_id(db, category), text=text, account=account, least=at_least, most=at_most, limit=limit, skip=skip)).fetchall()
    names = {c['id']: c['name'] for c in categories(db)}
    return dict(found=rows[0]['found'] if rows else 0, skipped=skip, payments=[dict(
        day=r['happened_on'], payee=r['payee'], rupees=rupees(r['paise'] and abs(r['paise'])), direction=None if r['paise'] is None else 'out' if r['paise'] < 0 else 'in', kind=r['kind'],
        category=names.get(r['category_id']), needs_a_category=r['to_sort'], account=r['account'], note=r['note'],
        **(dict(foreign_amount=dict(smallest_units=r['foreign_minor'], currency=r['foreign_currency'])) if r['foreign_currency'] else {})) for r in rows])


RHYTHMS = (('week', 6, 8, 3, 365 / 7), ('month', 26, 35, 3, 12), ('quarter', 80, 100, 3, 4), ('year', 350, 380, 2, 1))


def repeats(db, who):
    """Payees paid at a steady rhythm in the last 13 months or so, such as subscriptions, with the usual amount and the cost of a year. It is worked out from dates only, so some will be habits, not contracts."""
    today = ahead_api.now().date()
    seen = {}
    for r in db.execute(f"SELECT {PAYEE} AS payee,e.happened_on AS day,sum(p.paise)::bigint AS paise {SORTED} AND c.kind='spending' AND p.paise>0 AND e.happened_on>=%s GROUP BY 1,2 ORDER BY 1,2",
                        (today - timedelta(days=400),)).fetchall():
        seen.setdefault(r['payee'], []).append(r)
    found = []
    for payee, rows in seen.items():
        steps = [(b['day'] - a['day']).days for a, b in zip(rows, rows[1:])]
        for every, least, most, times, a_year in RHYTHMS:
            # Three steps in four have to fit, so that one late payment does not hide a subscription.
            if len(rows) >= times and least <= median(steps) <= most and sum(least <= s <= most for s in steps) * 4 >= len(steps) * 3:
                amounts = [r['paise'] for r in rows]
                usual, following = round(median(amounts)), rows[-1]['day'] + timedelta(days=round(median(steps)))
                found.append((usual * a_year, dict(
                    payee=payee, every=every, usual=rupees(usual), lowest=rupees(min(amounts)), highest=rupees(max(amounts)), latest=rupees(amounts[-1]), times=len(rows),
                    last_day=rows[-1]['day'], next_expected=following, seems_to_have_stopped=(today - following).days > most - least + 7, cost_of_a_year=rupees(round(usual * a_year)))))
    return dict(since=today - timedelta(days=400), repeats=[row for _, row in sorted(found, key=lambda pair: -pair[0])[:MOST_ROWS]])


def limits(db, who):
    """The limits this person set for a week, a month or a year: what is used and what is left."""
    found = ahead_api.limit_rows(db)
    return dict(today=found['today'], limits=[dict(name=r['name'], every=r['every'], limit=rupees(r['paise']), spent_this_period=rupees(r['period']), counted_from=r['first'], counted_to=r['last'],
                                                   share=rupees(r['share']), used=rupees(r['used']), left=rupees(r['left']), state=r['state']) for r in found['limits']],
                how_to_read='share, used and left are for counted_from to counted_to: the week, or for a yearly limit the year. spent_this_period is for the whole week, month or year.',
                spending_without_a_category_this_week=dict(payments=found['unsorted']['n'], rupees=rupees(found['unsorted']['paise'])))


def balance_ahead(db, who, days: Annotated[int, Field(ge=7, le=120)] = 45):
    """Where each account's balance is heading, from a balance the person typed and the dates they planned. The careful line counts bills early and money in late."""
    found = ahead_api.forecast(db, days)
    names = {a['id']: a['name'] for a in found['accounts']}

    def heading(view):
        return dict(now=rupees(view['now']), least_to_keep=rupees(view['floor']), careful_lowest=dict(day=view['lowest']['day'], rupees=rupees(view['lowest']['paise'])),
                    likely_lowest=dict(day=view['likely_lowest']['day'], rupees=rupees(view['likely_lowest']['paise'])),
                    goes_under_on=view['short_on'], short_by=rupees(view['short_by']) if view['short_on'] else None)
    answer = dict(today=found['today'], days=days, accounts=[dict(name=a['name'], kind=a['kind']) | (dict(now=None, why='No balance has been typed for it yet.') if a['now'] is None else
                                                             heading(a) | dict(balance_typed_at=a['counted_at'], followed_by_email=a['followed'])) for a in found['accounts']],
                  together=found['together'] and heading(found['together']),
                  accounts_gone_quiet=[dict(account=q['account'], days_without_email=q['days'], longest_before=q['usual']) for q in found['quiet']])
    if who['detail'] == 'payments':
        answer['planned'] = [dict(day=i['day'], name=i['name'], kind=i['kind'], rupees=rupees(i['paise']), careful=rupees(i['careful']), state=i['state'], late=i['late'],
                                  account=names.get(i['account_id']), to_account=names.get(i['to_account_id']), note=i['note']) for i in found['items']]
    return answer


# The name each one has in the API and for an assistant, and whether it needs a key that reads single payments.
QUESTIONS = ((overview, False), (totals, False), (compare, False), (payments, True), (repeats, True), (limits, False), (balance_ahead, False))
