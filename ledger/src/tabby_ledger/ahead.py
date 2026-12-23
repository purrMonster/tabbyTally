"""What is coming, and what is left. Sums only: nothing in this file reads the database or the clock."""
from calendar import monthrange
from datetime import timedelta

DAY = timedelta(days=1)
STEP = {'month': 1, 'quarter': 3, 'year': 12}
# A payment seen in the ledger answers for a planned one this close to its day, when the amounts agree.
NEAR = timedelta(days=10)


def dates(plan, first, last):
    """Each (due date, day it really falls on) from first to last. The due date never moves, so it names that one time."""
    start, end = plan['first_on'], min(filter(None, (plan['last_on'], last + 3 * DAY)))
    n = 0
    while True:
        if plan['every'] == 'week':
            due = start + 7 * n * DAY
        elif plan['every'] == 'once':
            due = start
        else:
            month = start.year * 12 + start.month - 1 + STEP[plan['every']] * n
            year, month = month // 12, month % 12 + 1
            due = start.replace(year=year, month=month, day=min(start.day, monthrange(year, month)[1]))
        if due > end:
            return
        day = due
        if due.weekday() > 4 and plan['weekend'] != 'same':
            day = due - (due.weekday() - 4) * DAY if plan['weekend'] == 'before' else due + (7 - due.weekday()) * DAY
        if first <= day <= last:
            yield due, day
        if plan['every'] == 'once':
            return
        n += 1


def upcoming(plans, marks, seen, today, days):
    """Every dated item still open: late ones first, then what is due. `seen` is money that really moved, from the ledger."""
    last, found, used = today + days * DAY, [], set()
    for plan in plans:
        if plan['kind'] == 'everyday':
            continue
        # A date from before it was typed in is not a late payment.
        since = max(plan['created_on'], today - 45 * DAY)
        # Someone may have moved one of them to another day, in or out of this window.
        for due, usual in dates(plan, min(since, today) - 45 * DAY, last + 45 * DAY):
            mark = marks.get((plan['id'], due), {})
            day = mark.get('day') or usual
            if not (since <= day <= last) or (day < today and plan['kind'] == 'date' and day < today - 14 * DAY):
                continue
            changed = mark.get('paise') is not None
            likely = mark['paise'] if changed else plan['paise']
            careful = likely if changed or plan['careful_paise'] is None else plan['careful_paise']
            if plan['kind'] != 'in' and careful is not None:
                careful = max(careful, likely)
            found.append(dict(plan_id=plan['id'], due_on=due, day=day, name=plan['name'], kind=plan['kind'], every=plan['every'],
                              account_id=plan['account_id'], to_account_id=plan['to_account_id'], paise=likely, careful=careful, changed=changed,
                              state=mark.get('state', 'open'), marked_at=mark.get('marked_at'), late=day < today, note=plan['note'],
                              soon=today <= day <= today + plan['remind_days'] * DAY))
    found.sort(key=lambda item: (item['day'], item['name']))
    for item in found:
        if item['kind'] == 'date' or item['account_id'] is None:
            continue
        wanted = item['paise'] if item['kind'] == 'in' else -item['paise']
        near = [m for m in seen if m['id'] not in used and m['account_id'] == item['account_id'] and m['paise'] * wanted > 0
                and abs(m['paise'] - wanted) <= max(100, abs(wanted) // 50) and abs(m['day'] - item['day']) <= NEAR]
        if near:
            used.add(min(near, key=lambda m: abs(m['day'] - item['day']))['id'])
            item['state'] = 'seen'
    return found


def paid_by_hand(items, account):
    """What ticked payments took from a typed balance. Once bank emails cover the account, they do this instead."""
    if account['followed']:
        return 0
    total, counted = 0, account['counted_at']
    for item in items:
        if item['state'] != 'paid' or item['kind'] == 'date' or account['id'] not in (item['account_id'], item['to_account_id']):
            continue
        # A tick made before the balance was typed is already in it, and so is a payment from an earlier day.
        if item['day'] < account['counted_on'] or item['marked_at'] <= counted:
            continue
        total += item['paise'] if account['id'] == item['to_account_id'] or item['kind'] == 'in' else -item['paise']
    return total


def line(account, items, plans, today, days):
    """The balance at the end of each day. The careful line counts bills before money in, higher bills, and nothing that is late."""
    likely = careful = account['now']
    out, inn, safe_out, safe_in = ([0] * (days + 1) for _ in range(4))
    for item in items:
        if item['state'] != 'open' or item['kind'] == 'date':
            continue
        at = max(0, (item['day'] - today).days)
        if at > days:
            continue
        if item['account_id'] == account['id'] and item['kind'] != 'in':
            out[at] += item['paise']
            safe_out[at] += item['careful']
        elif account['id'] in (item['account_id'], item['to_account_id']):
            inn[at] += item['paise']
            safe_in[at] += 0 if item['late'] else item['careful'] if item['kind'] == 'in' else item['paise']
    for plan in plans:
        if plan['kind'] == 'everyday' and plan['account_id'] == account['id']:
            for at in range(1, days + 1):
                day = today + at * DAY
                if plan['first_on'] <= day <= (plan['last_on'] or day):
                    length = monthrange(day.year, day.month)[1]
                    out[at] += round(plan['paise'] / length)
                    safe_out[at] += round(max(plan['paise'], plan['careful_paise'] or 0) / length)
    points = []
    for at in range(days + 1):
        likely += inn[at] - out[at]
        low = careful - safe_out[at]
        careful = low + safe_in[at]
        points.append(dict(day=today + at * DAY, likely=likely, careful=low))
    return points


def summary(points, floor):
    lowest = min(points, key=lambda p: p['careful'])
    usual = min(points, key=lambda p: p['likely'])
    # The first time it goes under, until it comes back up. A later, deeper dip is a separate problem.
    first = next((n for n, p in enumerate(points) if p['careful'] < floor), None)
    stretch = [] if first is None else points[first:next((n for n in range(first, len(points)) if points[n]['careful'] >= floor), len(points))]
    dip = min(stretch, key=lambda p: p['careful']) if stretch else None
    return dict(points=points, floor=floor, lowest=dict(day=lowest['day'], paise=lowest['careful']),
                likely_lowest=dict(day=usual['day'], paise=usual['likely']), short_on=stretch[0]['day'] if dip else None, short_by=floor - dip['careful'] if dip else 0,
                dip=dict(day=dip['day'], paise=dip['careful']) if dip else None)


def total(spent, first, last):
    return sum(paise for day, paise in spent.items() if first <= day <= last)


def left(limit, spent, today):
    """What is left until Sunday. A monthly limit is shared out over the days it has left, so a heavy week makes the next one smaller."""
    monday = today - today.weekday() * DAY
    paise, every = limit['paise'], limit['every']
    if every == 'year':
        first, last = today.replace(month=1, day=1), today.replace(month=12, day=31)
        share, following = paise, None
        even = paise * ((today - first).days + 1) / ((last - first).days + 1)
    elif every == 'week':
        first, last, share, following = monday, monday + 6 * DAY, paise, paise
    else:
        start, end = today.replace(day=1), today.replace(day=monthrange(today.year, today.month)[1])
        first, last = max(monday, start), min(monday + 6 * DAY, end)
        rest = paise - total(spent, start, first - DAY)
        share = max(0, round(rest * ((last - first).days + 1) / ((end - first).days + 1)))
        if last < end:
            after = paise - total(spent, start, last)
            following = max(0, round(after * min(7, (end - last).days) / (end - last).days))
        else:
            following = round(paise * 7 / monthrange((end + DAY).year, (end + DAY).month)[1])
    used = total(spent, first, last)
    if used > share:
        state = 'over'
    elif every == 'year':
        state = 'close' if used > even + paise / 10 else 'fine'
    else:
        state = 'close' if used and used >= share * .75 else 'fine'
    weeks = [dict(first=monday - 7 * n * DAY, paise=total(spent, monday - 7 * n * DAY, monday - (7 * n - 6) * DAY)) for n in (4, 3, 2, 1)]
    start = today.replace(day=1) if every == 'month' else first
    return dict(first=first, last=last, period=total(spent, start, last), share=share, used=used, left=share - used, following=following, state=state, weeks=weeks,
                even=round(even) if every == 'year' else None)


def quiet(rows, today):
    """Accounts with no payment email for twice as long as ever before. A bank may have changed its emails."""
    found = []
    for row in rows:
        days = sorted(set(row['days']))
        if len(days) < 6:
            continue
        usual = max((b - a).days for a, b in zip(days, days[1:]))
        silent = (today - days[-1]).days
        if silent > max(7, 2 * usual):
            found.append(dict(account=row['name'], days=silent, usual=usual, last=days[-1]))
    return found
