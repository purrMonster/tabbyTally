"""What a bank statement says: whose account, which days, and every line. Only one whose lines add up to its own totals is used.

Each layout here was learnt from real statements. Two of them print something that is not true: ICICI hides a second set of amounts under
the visible ones, and Axis exchanges the headings of money in and money out. Adding up is what finds that out."""
import csv
from dataclasses import dataclass, field
from datetime import date, datetime
import io
import re

from . import reading


class Unread(ValueError):
    """Safe to show to the person."""


@dataclass
class Line:
    day: date
    paise: int  # money out is negative
    text: str
    moment: datetime | None = None
    references: list = field(default_factory=list)  # the surest first
    kind: str = ''
    payee: str = ''
    foreign: tuple | None = None

    @property
    def reference(self):
        return self.references[0] if self.references else None


@dataclass
class Statement:
    bank: str
    product: str  # 'card' or 'account', as in ledger.account_numbers
    last4: str
    first: date
    last: date
    opening: int  # what was owed is negative on a card too
    closing: int
    lines: list


NUMBER = r'-?[0-9][0-9,]*\.[0-9]{2}'
CITY = re.compile(r'[\s,]*(?:BENGALURU|BANGALORE|MUMBAI|NEW ?DELHI|DELHI|GURGAON|GURUGRAM|NOIDA|HYDERABAD|CHENNAI|KOLKATA|PUNE|AHMEDABAD|GUWAHATI|KOCHI|JAIPUR|INTERNET)(?:\s*[A-Z]{1,2})?$', re.I)


def paise(text):
    return round(float(text.replace(',', '')) * 100)


def spaces(text):
    return re.sub(r'\s+', ' ', text).strip()


def on(text, *forms):
    for form in forms:
        try:
            return datetime.strptime(text.strip(), form).date()
        except ValueError:
            continue
    raise Unread('A date on this statement is not one the app knows.')


def at(day, clock):
    """Midnight means that the bank gave no time."""
    if not clock or clock.startswith('00:00'):
        return None
    hour, minute, *second = map(int, clock.split(':'))
    return datetime(day.year, day.month, day.day, hour, minute, second[0] if second else 0, tzinfo=reading.LOCAL)


def rupees(amount):
    return f'₹{abs(amount) / 100:,.2f}'


def must(found, stated, what):
    if abs(found - stated) > 1:
        raise Unread(f'The lines the app can read add up to {rupees(found)} of {what}, but the statement says {rupees(stated)}. Nothing was used.')


# What is different each month, so that the same fee, instalment or deposit is recognised the next time.
COUNTED = ((r'^(IGST|[CS]GST)\b.*', r'\1'), (r'(EMI ?,.*?)(?: NBR?:[0-9]+)?,[0-9] ?[0-9]{10,}$', r'\1'), (r'^(CASHBACK FOR REDEMPTION) OF .*', r'\1'), (r'^(EMI [0-9]+) CHQ .*', r'\1'),
           (r'^((?:IB )?FD .*?|SWEEP.*?|INT\. ON .*?) ?- ?[0-9]{10,}.*', r'\1'), (r'^SB:[0-9]+:Int\.Pd.*|^INTEREST PAID TILL .*', 'INTEREST PAID'), (r'^UPI-?LITE.*', 'UPI LITE'))


def plain(name):
    name = spaces(name)
    for form, short in COUNTED:
        name = re.sub(form, short, name)
    return name


def on_card(line):
    """What kind of payment a line on a card statement is, and who it was to."""
    said = line.text
    if match := re.search(r'\(Ref# ?([A-Z0-9]+)\)$', said):
        said = said[:match.start()].strip()
    if match := re.match(r'(?:EMI )?UPI-(?:([0-9]{12})-)?(.+)$', said, re.I):
        if match[1]:
            line.references.append(match[1])
            # The bank puts a space after the eighth letter and the country at the end.
            name = re.sub(r'\s+IN$', '', match[2])
            said = name[:8] + name[9:] if name[8:9] == ' ' else name
        else:
            said = match[2]
    if line.paise > 0:
        line.kind = 'card_payment' if re.search(r'\bpayment\b.*(?:net ?banking|received|thank)|^MB PAYMENT|\bCC PAYMENT\b|\bcredit card payment|\bautopay\b|payment received', said, re.I) else \
            'money_in' if re.search(r'cash ?back', said, re.I) else 'refund'
    else:
        line.kind = 'card_payment' if re.match(r'EXC PYT REFUND', said) else \
            'loan_payment' if re.search(r'EMI\b.*(?:PRIN|INT|LOAN PRECL)', said, re.I) else \
            'fee' if re.search(r'^[ICS]?GST\b|\bfee\b|mark-?up|finance charge|late payment|reversal|surcharge|\binterest\b', said, re.I) else 'purchase'
    line.payee = plain(CITY.sub('', spaces(said)) if line.kind in ('purchase', 'refund') else said)
    return line


def on_account(line):
    said = line.text
    # A bank's own number for one transfer has twelve digits, and its alert gives the same one.
    line.references = list(dict.fromkeys(re.findall(r'(?<![0-9])[0-9]{12}(?![0-9])', said) + line.references))
    out, name = line.paise < 0, said
    kind = 'transfer' if out else 'money_in'
    if match := re.match(r'UPI-(.+?)-([^-@\s]+(?:-[^@\s]+?)?@[A-Z0-9.]+)-', said, re.I):
        # In the words of an alert, so that the same address is the same payee.
        who = re.sub(r'^AUTOPAY(?:-|$)', '', spaces(match[1]))
        name = f'{match[2].lower()} ({who})' if who else match[2].lower()
    elif match := re.match(r'(?:UPI/P2[AM]/[0-9]+|MOB/TPFT|IMPS/P2A/[0-9]+)/([^/]*[A-Za-z][^/]*)/', said):
        name = match[1]
    elif match := re.match(r'UPI-(?!LITE)(.+?)-', said) or re.match(r'[0-9]{10,16}-TPT-.+-([^-]+)$', said) or re.match(r'[0-9]{10,16} NET BANKING SI ?- ?(.+)$', said):
        name = match[1]
    elif match := re.match(r'(?:NEFT|RTGS) [CD]R-[A-Z0-9]+-(.+?)(?:-|$)', said):
        name = match[1]
    elif match := re.match(r'IMPS-[0-9]+-(.+?)-', said):
        name = match[1]
    elif match := re.match(r'ACH [CD]- (.+?)-', said):
        name = match[1]
    elif match := re.match(r'POS (?:[0-9X]+ )?(?:[0-9]+ )?(?:[0-9]{2}[A-Z]{3}[0-9] ?[0-9] ?[0-9:]{8} )?(.+)$', said):
        name, kind = re.sub(r'^(?:BANGALORE|MUMBAI|DELHI|HYDERABAD|CHENNAI|KOLKATA|PUNE|GUWAHATI) ', '', match[1]), 'purchase' if out else 'refund'
    if re.match(r'UPIRET|.*\bREV(?:ERSAL|-UPI)\b', said) and not out:
        kind = 'refund'
    elif re.search(r'\bBILLPAY DR\b.*[0-9]{4,6}X+[0-9]{4}|credit ?card payment|^EXC PYMT\b', said, re.I):
        kind = 'card_payment'
    elif re.match(r'EMI [0-9]+ CHQ|MB/Loan', said):
        kind = 'loan_payment'
    elif re.match(r'(?:ATW|NWD|EAW|ATM)\b|.*\bCASH W(?:DL|ITHDRAWAL)', said):
        kind = 'cash'
    elif out and re.search(r'\bchgs?\b|\bcharges?\b|\bfee\b', said, re.I) and not said.startswith('UPI'):
        kind = 'fee'
    line.kind, line.payee = kind, plain(name)
    return line


def hdfc_card(text):
    """The PDF, by email or from the bank's site."""
    lines = []
    for m in re.finditer(r'^([0-9]{2}/[0-9]{2}/[0-9]{4}) ?\| ?([0-9]{2}:[0-9]{2}) (.+?)(?: ([A-Z]{3}) ([0-9,]+\.[0-9]{2}))?\s*(\+)?\s*[C₹] ?(' + NUMBER + r')(?: \S)?\s*$', text, re.M):
        day, amount = on(m[1], '%d/%m/%Y'), paise(m[7])
        lines.append(Line(day, amount if m[6] else -amount, spaces(m[3]), at(day, m[2]), foreign=(m[4], paise(m[5])) if m[4] else None))
    card = re.search(r'\b[0-9]{4,6}X{4,8}([0-9]{4})\b', text)
    period = re.search(r'([0-9]{2} [A-Z][a-z]{2}, [0-9]{4}) - ([0-9]{2} [A-Z][a-z]{2}, [0-9]{4})', text)
    totals = re.search(r'FINANCE CHARGES\s*\n\s*' + r'\s+'.join([r'[C₹] ?(' + NUMBER + ')'] * 4), text)
    if not (card and period and totals):
        raise Unread('This looks like an HDFC Bank card statement, but not in a form the app knows.')
    before, paid, spent, charges = (paise(totals[n]) for n in range(1, 5))
    out = -sum(l.paise for l in lines if l.paise < 0)
    must(sum(l.paise for l in lines if l.paise > 0), paid, 'payments and credits')
    # Interest has a line of its own. Whether the total of purchases counts it depends on the card.
    must(out, spent + charges if charges and abs(out - spent) > 1 else spent, 'purchases')
    return Statement('HDFC Bank', 'card', card[1], on(period[1], '%d %b, %Y'), on(period[2], '%d %b, %Y'), -before, paid - before - out, [on_card(l) for l in lines])


def hdfc_card_csv(text):
    lines, seen = [], {}
    rows = [[c.strip() for c in row.split('~|~')] for row in text.splitlines()]
    for n, row in enumerate(rows):
        if len(row) >= 6 and (m := re.fullmatch(r'([0-9]{2}/[0-9]{2}/[0-9]{4})(?: ([0-9:]{8}))?', row[2])) and re.fullmatch(NUMBER, row[4]):
            day, amount = on(m[1], '%d/%m/%Y'), paise(row[4])
            lines.append(Line(day, amount if row[5].lower() == 'cr' else -amount, spaces(row[3]), at(day, m[2])))
        elif len(row) == 2:
            seen[row[0]] = row[1]
        elif row[0].startswith('Opening Bal') and 'totals' not in seen and n + 1 < len(rows):
            seen['totals'] = [c for c in rows[n + 1] if re.fullmatch(NUMBER, c)]
    card = re.search(r'Card No: [0-9X ]*([0-9]{4})\b', text)
    if not card or len(seen.get('totals', [])) != 5 or 'Statement Date' not in seen:
        raise Unread('This looks like an HDFC Bank card statement, but not in a form the app knows.')
    before, paid, spent, charges, _ = map(paise, seen['totals'])
    out, last = -sum(l.paise for l in lines if l.paise < 0), on(seen['Statement Date'], '%d/%m/%Y')
    must(sum(l.paise for l in lines if l.paise > 0), paid, 'payments and credits')
    must(out, spent + charges if charges and abs(out - spent) > 1 else spent, 'purchases')
    first = date(last.year - (last.month == 1), (last.month - 2) % 12 + 1, min(last.day + 1, 28))
    return Statement('HDFC Bank', 'card', card[1], first, last, -before, paid - before - out, [on_card(l) for l in lines])


def icici_digits(text):
    """How this statement writes its amounts: (what one looks like, the letter of each digit).
    Some have plain digits. Others show ten letters in a row for 1 to 9 and 0, not always the same ten, and then the plain digits are hidden and are other amounts."""
    limit = re.search(r'^Credit Limit \(Including cash\) Available Credit[^\n]*\n`([0-9A-Z,]+\.[0-9A-Z]{2}) `', text, re.M)
    # A credit limit is in whole rupees, so it ends with the letter for 0.
    if not limit or limit[1][-1] != limit[1][-2] or limit[1][-1].isalpha() and limit[1][-1] < 'J':
        raise Unread('This looks like an ICICI Bank card statement, but not in a form the app knows.')
    if limit[1][-1].isdigit():
        return r'(?<![0-9,.-])[0-9][0-9,]*\.[0-9]{2}', {}
    first = ord(limit[1][-1]) - 9
    letters = f'[{chr(first)}-{chr(first + 9)}'
    return rf'{letters}]{letters},]*\.{letters}]{{2}}', str.maketrans({first + n: str((n + 1) % 10) for n in range(10)})


def icici_card(text):
    """The PDF, by email or from the bank's site."""
    shown, digits = icici_digits(text)
    starts = r'^[0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{10,12} '
    lines = []
    for block in re.split(r'(?m)(?=' + starts + ')', text):
        # A row may be broken over lines. It ends at its amount, and the hidden copy of the row has none in letters.
        if m := re.match(r'([0-9]{2}/[0-9]{2}/[0-9]{4}) [0-9]{10,12} ((?:.|\n){1,200}?)[ \n](-?[0-9]+)(?: [^\n]*?)? ?(' + shown + r')( CR)?[ ]*$', block, re.M):
            amount = paise(m[4].translate(digits))
            lines.append(Line(on(m[1], '%d/%m/%Y'), amount if m[5] else -amount, spaces(m[2])))
    cards = re.findall(r'^([0-9]{4})X{8}([0-9]{4})$', text, re.M)
    period = re.search(r'Statement period : ([A-Z][a-z]+ [0-9]{1,2}, [0-9]{4}) to ([A-Z][a-z]+ [0-9]{1,2}, [0-9]{4})', text)
    totals = re.search(r'^' + ' '.join([r'`(' + shown + r')( CR)?'] * 4) + r'\s*$', text[text.find('Previous Balance'):], re.M)
    # A card that was replaced has its last lines before those of the new one.
    numbers = [last4 for first4, last4 in cards if first4 != '0000']
    if not (numbers and period and totals):
        raise Unread('This looks like an ICICI Bank card statement, but not in a form the app knows.')
    before, spent, cash, paid = (paise(totals[n].translate(digits)) * (-1 if totals[n + 1] else 1) for n in (1, 3, 5, 7))
    out, into = -sum(l.paise for l in lines if l.paise < 0), sum(l.paise for l in lines if l.paise > 0)
    must(out, spent + cash, 'purchases')
    must(into, paid, 'payments and credits')
    return Statement('ICICI Bank', 'card', numbers[-1], on(period[1], '%B %d, %Y'), on(period[2], '%B %d, %Y'), -before, into - before - out,
                     [on_card(l) for l in lines])


def axis_card(text):
    lines = []
    for m in re.finditer(r"^([0-9]{2} [A-Z][a-z]{2} '[0-9]{2}) (.+?) ₹ ?(" + NUMBER + r') (Debit|Credit)\s*$', text, re.M):
        lines.append(Line(on(m[1], "%d %b '%y"), paise(m[3]) * (1 if m[4] == 'Credit' else -1), spaces(re.sub(r', Ref# \w+$', '', m[2]))))
    card = re.search(r'Credit Card Number: [0-9]{4}X+([0-9]{4})', text)
    due, before = (re.search(label + r'\s*₹ ?(' + NUMBER + ')', text) for label in ('Total Payment Due', 'Opening Balance'))
    if not (card and due and before and lines):
        raise Unread('This looks like an Axis Bank card statement, but not in a form the app knows.')
    # It has no totals for each direction, only what was owed before and after.
    closing = -paise(before[1]) + sum(l.paise for l in lines)
    if abs(closing + paise(due[1])) > 1:
        raise Unread(f'The lines the app can read leave {rupees(closing)} owed, but the statement says {rupees(paise(due[1]))}. Nothing was used.')
    return Statement('Axis Bank', 'card', card[1], min(l.day for l in lines), max(l.day for l in lines), -paise(before[1]), closing, [on_card(l) for l in lines])


def running(rows, opening=None):
    """Lines whose balance after each payment is given. The balance alone says which way the money went."""
    lines, balance = [], opening
    for n, (day, text, amount, after, references) in enumerate(rows):
        if balance is None:
            # Nothing before the first line, so its own words have to say. The rest does not depend on it.
            balance = after - amount if re.search(r'\bCR\b|/CR/|Int\.?Pd|INTEREST PAID|SALARY', text, re.I) else after + amount
            opening = balance
        if after - balance not in (amount, -amount):
            raise Unread(f'The balance of {rupees(after)} on {day:%-d %B %Y} does not follow from the line before it. Nothing was used.')
        lines.append(Line(day, after - balance, spaces(text), references=references))
        balance = after
    if not lines:
        raise Unread('The app found no payments in this statement.')
    return lines, opening, balance


def hdfc_account(text):
    """The text file from the bank's site. Its columns have fixed places."""
    rows, more = [], None
    for raw in re.split(r'\r?\n|\r', text):
        if m := re.match(r'([0-9]{2}/[0-9]{2}/[0-9]{2})  (.{40})  (.{16})  [0-9/]{8}  (.{18})  (.{18})  (.{18})', raw.ljust(140)):
            amounts = [c.strip() for c in m.groups()[3:]]
            if not re.fullmatch(NUMBER, amounts[2]) or bool(amounts[0]) == bool(amounts[1]):
                raise Unread('A line of this statement is not in a form the app knows.')
            number = m[3].strip().lstrip('0')
            more = [on(m[1], '%d/%m/%y'), m[2], paise(amounts[0] or amounts[1]), paise(amounts[2]), [number] if number else []]
            rows.append(more)
        elif more and re.match(r' {10}\S', raw) and '**Continue**' not in raw:
            # Words are cut at forty letters wherever they are, so the pieces belong together as they are.
            more[1] = more[1].ljust(len(more[1])) + raw[10:50]
        elif raw.strip():
            more = None
    account = re.search(r'Account No\s*:\s*[0-9X]*([0-9]{4})\b', text)
    period = re.search(r'Statement From\s*:\s*([0-9/]{10})\s*To\s*:\s*([0-9/]{10})', text)
    ends = re.search(r'Opening Balance.*?\n\s*(' + NUMBER + r')\s+(' + NUMBER + r')\s+(' + NUMBER + r')\s+(' + NUMBER + ')', text, re.S)
    if not (account and period):
        raise Unread('This looks like an HDFC Bank account statement, but not in a form the app knows.')
    lines, opening, closing = running(rows, paise(ends[1]) if ends else None)
    if ends:
        must(closing, paise(ends[4]), 'closing balance')
    return Statement('HDFC Bank', 'account', account[1], on(period[1], '%d/%m/%Y'), on(period[2], '%d/%m/%Y'), opening, closing, [on_account(l) for l in lines])


def axis_account(text):
    rows = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 6 and re.fullmatch(r'[0-9]{2}-[0-9]{2}-[0-9]{4}', row[0].strip()):
            # From the end, because a name may have a comma in it.
            amounts = [c.strip() for c in row[-4:-1]]
            if not re.fullmatch(NUMBER, amounts[2]) or bool(amounts[0]) == bool(amounts[1]):
                raise Unread('A line of this statement is not in a form the app knows.')
            rows.append((on(row[0], '%d-%m-%Y'), ','.join(row[2:-4]), paise(amounts[0] or amounts[1]), paise(amounts[2]), []))
    account = re.search(r'Statement of Account No - [0-9X]*([0-9]{4}) for the period \(From : ([0-9-]{10})\s+To : ([0-9-]{10})\)', text)
    if not account:
        raise Unread('This looks like an Axis Bank account statement, but not in a form the app knows.')
    lines, opening, closing = running(rows)
    return Statement('Axis Bank', 'account', account[1], on(account[2], '%d-%m-%Y'), on(account[3], '%d-%m-%Y'), opening, closing, [on_account(l) for l in lines])


FORMS = ((r'HDFC Bank Credit Card|HDFC BANK CREDIT CARD', hdfc_card), (r'~\|~', hdfc_card_csv), (r'ICICI Bank Credit Card', icici_card),
         (r'Axis Bank [^\n]*Credit Card Monthly Statement', axis_card), (r'HDFC BANK Ltd\.[\s\S]{0,4000}Withdrawal Amt', hdfc_account), (r'Statement of Account No - [\s\S]{0,300}Tran Date,CHQNO', axis_account))


def read(text):
    for mark, form in FORMS:
        if re.search(mark, text):
            found = form(text)
            if not found.lines:
                raise Unread('This statement has no payments on it.')
            return found
    raise Unread('The app does not know this kind of statement yet. It reads card statements from HDFC Bank, ICICI Bank and Axis Bank, the text file of an HDFC Bank account, and the CSV of an Axis Bank account.')
