"""Hold the ledger against a bank statement: found, missed, wrong and extra, per account.

The statement is a CSV with the columns account, date (YYYY-MM-DD), amount (rupees, money out negative),
and optionally reference and description. It is only read; nothing in the ledger changes."""
import csv
from datetime import date, timedelta
from decimal import Decimal

DAYS = 3


def plain(reference):
    return (reference or '').strip().upper().lstrip('0') or None


def statement(handle):
    rows = []
    for row in csv.DictReader(handle):
        paise = Decimal(row['amount'].replace(',', '')) * 100
        if paise != paise.to_integral_value():
            raise ValueError('An amount in the statement has more than two decimals')
        rows.append(dict(account=row['account'], day=date.fromisoformat(row['date']), paise=int(paise),
                         reference=plain(row.get('reference')), description=row.get('description') or ''))
    return rows


def ledger(db, person, account, first, last):
    return db.execute("""SELECT e.id,e.happened_on AS day,p.paise,e.reference,coalesce(y.name,e.payee_text) AS payee,e.foreign_currency
        FROM ledger.entries e JOIN ledger.people h ON h.id=e.person_id
        LEFT JOIN ledger.postings p ON p.entry_id=e.id AND p.account_id IS NOT NULL
        JOIN ledger.accounts a ON a.id=coalesce(p.account_id,e.foreign_account_id) LEFT JOIN ledger.payees y ON y.id=e.payee_id
        WHERE h.name=%s AND a.name=%s AND e.state<>'removed' AND e.happened_on BETWEEN %s AND %s ORDER BY e.happened_on,e.id""",
                      (person, account, first - timedelta(days=DAYS), last + timedelta(days=DAYS))).fetchall()


def asked(db, person):
    """Amounts in emails the app is still asking about, so a gap can be told apart from a question."""
    return db.execute("""SELECT (r.suggestion->>'minor')::bigint AS minor,(r.suggestion->>'day')::date AS day,r.suggestion->>'direction' AS direction
        FROM ledger.email_results r JOIN ledger.people h ON h.id=r.person_id
        WHERE h.name=%s AND r.result='needs_look' AND r.suggestion ? 'minor' AND r.suggestion ? 'day'""", (person,)).fetchall()


def match(lines, entries, questions=()):
    left, found, wrong, rest = list(entries), [], [], []
    # The bank's own reference is certain, so those pairs are settled before anything is matched by amount and day.
    for line in lines:
        same = next((e for e in left if line['reference'] and plain(e['reference']) == line['reference']), None)
        if same:
            left.remove(same)
            (found if same['paise'] == line['paise'] else wrong).append((line, same))
        else:
            rest.append(line)
    pairs = sorted(((abs((line['day'] - e['day']).days), i, line, e) for i, line in enumerate(rest) for e in left
                    if e['paise'] == line['paise'] and not (line['reference'] and e['reference'] and line['reference'].isdigit() and e['reference'].isdigit())),
                   key=lambda pair: pair[:2])
    used_lines, used_entries = set(), set()
    for gap, i, line, entry in pairs:
        if gap <= DAYS and i not in used_lines and entry['id'] not in used_entries:
            used_lines.add(i)
            used_entries.add(entry['id'])
            found.append((line, entry))
    missed, waiting, open_questions = [], [], list(questions)
    for i, line in enumerate(rest):
        if i in used_lines:
            continue
        question = next((q for q in open_questions if q['minor'] == abs(line['paise']) and (q['direction'] == 'credit') == (line['paise'] > 0)
                         and abs((q['day'] - line['day']).days) <= DAYS), None)
        if question:
            open_questions.remove(question)
        (waiting if question else missed).append(line)
    first, last = min(l['day'] for l in lines), max(l['day'] for l in lines)
    extra = [e for e in left if e['id'] not in used_entries and first <= e['day'] <= last]
    return dict(found=found, wrong=wrong, waiting=waiting, missed=missed, extra=extra)


def report(db, person, handle):
    lines, text = statement(handle), []
    questions = asked(db, person)
    for account in dict.fromkeys(line['account'] for line in lines):
        mine = [line for line in lines if line['account'] == account]
        first, last = min(l['day'] for l in mine), max(l['day'] for l in mine)
        if not db.execute('SELECT 1 FROM ledger.accounts a JOIN ledger.people p ON p.id=a.person_id WHERE p.name=%s AND a.name=%s',
                          (person, account)).fetchone():
            text += [f'## {account}', 'This account is not in the ledger yet.', '']
            continue
        result = match(mine, ledger(db, person, account, first, last), questions)
        text += [f'## {account}, {first} to {last}', '', '| | Count |', '|---|---:|', f'| On the statement | {len(mine)} |',
                 f"| Found | {len(result['found'])} |", f"| Waiting for your answer | {len(result['waiting'])} |",
                 f"| Missed | {len(result['missed'])} |", f"| Wrong amount | {len(result['wrong'])} |", f"| Only in the ledger | {len(result['extra'])} |", '']
        for title, rows in (('Missed', [(l['day'], l['paise'], l['description']) for l in result['missed']]),
                            ('Waiting for your answer', [(l['day'], l['paise'], l['description']) for l in result['waiting']]),
                            ('Wrong amount', [(l['day'], l['paise'], f"{l['description']} (ledger has {(e['paise'] or 0) / 100:,.2f})") for l, e in result['wrong']]),
                            ('Only in the ledger', [(e['day'], e['paise'], f"{e['payee']}{' (waiting for a rupee amount)' if e['paise'] is None else ''}") for e in result['extra']])):
            if rows:
                text += [f'{title}:', '', *(f"- {day}, {'no rupee amount' if paise is None else f'{paise / 100:,.2f}'}, {what}" for day, paise, what in rows), '']
    return '\n'.join(text)
