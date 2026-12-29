"""One email in, one decision out. Exact templates only; anything else is a question for a person."""
from dataclasses import dataclass, field
from datetime import datetime, time
import re
from zoneinfo import ZoneInfo

from tabby_processing import normalize, templates, validation

VERSION = 'reading-v4+' + templates.VERSION
LOCAL = ZoneInfo('Asia/Kolkata')
PRODUCTS = {'account': 'account', 'Credit Card': 'card', 'Card': 'card', 'Loan account': 'loan'}
BANK_NAMES = (('hdfc', 'HDFC Bank'), ('icici', 'ICICI Bank'), ('axis', 'Axis Bank'), ('sbicard', 'SBI Card'),
              ('sbi', 'State Bank of India'), ('federal', 'Federal Bank'), ('indusind', 'IndusInd Bank'), ('yes', 'YES Bank'))

NUMBER = r'(?P<amount>[0-9][0-9,]*(?:\.[0-9]{1,2})?)'
AMOUNT = re.compile(r'(?<![A-Za-z])(?P<currency>Rs\.?|INR|₹|USD|EUR|GBP|SGD|AED)\s*' + NUMBER, re.I)
OUT = r'debited|spent|withdrawn|charged|deducted|transaction of|used (?:for|at)|paid (?:to|towards|using|via)|payment of|sent'
IN = r'credited|received|refunded|deposited|reversed'
MOVED = re.compile(rf'\b(?:(?P<out>{OUT})|(?P<into>{IN}))\b', re.I)
NOT_YET = re.compile(r'\b(?:will be (?:debited|charged|deducted)|is due|due (?:date|on|by)|due for|upcoming|scheduled|mandate|'
                     r'to be debited|would be debited|autopay (?:set|registered))\b', re.I)
FAILED = re.compile(r'\b(?:declined|unsuccessful|failed|could not be (?:processed|completed))\b', re.I)
CODE = re.compile(r'\b(?:OTP|one[- ]time (?:password|pin)|verification code)\b', re.I)
OFFER = re.compile(r'\b(?:pre-?approved|cashback offer|exclusive offer|convert (?:your|this|it)|apply now|reward points? (?:expir|balance)|'
                   r'credit limit (?:increase|enhance)|upgrade)\b', re.I)
LAST4 = re.compile(r'(?:ending(?: (?:in|with))?|X{2,}|x{2,}|\*{2,}|a/c(?: no\.?)?|card(?: no\.?)?|account(?: no\.?)?)[\s:.-]*[Xx*]*([0-9]{4})\b')
DATES = ((re.compile(r'\b([0-3]\d-[01]\d-20\d\d)\b'), '%d-%m-%Y'), (re.compile(r'\b([0-3]\d/[01]\d/20\d\d)\b'), '%d/%m/%Y'),
         (re.compile(r'\b([0-3]\d-[01]\d-\d\d)\b'), '%d-%m-%y'), (re.compile(r'\b([0-3]\d/[01]\d/\d\d)\b'), '%d/%m/%y'),
         (re.compile(r'\b([0-3]\d-[A-Za-z]{3}-20\d\d)\b'), '%d-%b-%Y'), (re.compile(r'\b([0-3]\d [A-Za-z]{3},? 20\d\d)\b'), '%d %b %Y'))
PAYEE = re.compile(r'\b(?:at|towards|to|Info:)\s+(?!your\b|you\b|the\b)([A-Z0-9][^\n]{1,60}?)(?=\s+(?:on|dated|via|using|for|from|ref|with)\b|[.,;\n]|$)')


@dataclass
class Reading:
    result: str
    reason: str
    event: dict | None = None
    suggestion: dict | None = None
    inferred: list = field(default_factory=list)


def local(moment):
    return moment.astimezone(LOCAL) if moment else None


def payee_name(text):
    """The part of the bank's wording a person would recognise."""
    text = re.sub(r'\s+', ' ', text or '').strip(' .-')
    text = re.sub(r'(?<=\S)\s*\(VPA: [^)]*\)$', '', text)
    if match := re.fullmatch(r'(\S+@\S+)\s+\((.+)\)', text) or re.fullmatch(r'(\S+@\S+) (\S.*)', text):
        text = match[2]
    text = re.sub(r'^UPI-(?:\d+-)?', '', text, flags=re.I)
    return re.sub(r'^(?:RAZ|PYU|RSP|PAY|CAS|PTM|BIL)\*\s*', '', text, flags=re.I).strip()[:200]


def person(text):
    """A person's full name as letters only, to compare how two banks write it. Empty for one word, which is too little to know anybody by."""
    words = re.sub(r'[^A-Z]+', ' ', re.sub(r'^\s*(?:(?:MR|MRS|MS|MISS|DR|SHRI|SMT)\b[./\s]*)+', '', payee_name(text).upper())).split()
    return ' '.join(words) if len(words) > 1 and len(''.join(words)) >= 8 else ''


def hidden(text):
    """The UPI address in the bank's wording if the bank put stars over most of it."""
    match = re.search(r'[\w.+-]*\*[\w.*+-]*@[A-Za-z][\w.-]*', text or '')
    return match and match[0].lower()


def fuller(said, name):
    """The alert's own wording, with what a statement called the same payee if the alert hides it."""
    if not (said and name and hidden(said)) or hidden(name):
        return said or name
    return name if '@' in name else f'{hidden(said)} ({payee_name(name)})'


def tells(address):
    """Whether what is left of a hidden address still belongs to one payee. Payment services end the addresses of all their shops alike,
    so that netflix.payu and blinkit.payu are both ********payu. The end of a phone number or of a printed QR code is different for each."""
    tail, _, handle = address.rpartition('*')[2].partition('@')
    return len(tail) >= 4 and (bool(re.search('[0-9]', tail)) or handle.startswith(('pty', 'paytm')) and tail != 'aytm')


def masks(address):
    """How a bank that hides addresses would write this one, if that still tells who it is."""
    name, _, handle = address.lower().partition('@')
    masked = '*' * (len(name) - 4) + name[-4:] + '@' + handle
    return ['mask:' + masked] if len(name) > 4 and '*' not in name and tells(masked) else []


def payee_keys(text):
    """Ways to recognise the same payee again. The UPI address is the surest, so it comes first."""
    keys = []
    if address := hidden(text):
        # With its stars, because their number is part of what is known.
        if tells(address):
            keys.append('mask:' + address)
    elif match := re.search(r'[\w.+-]+@[A-Za-z][\w.-]*', text or ''):
        keys.append('upi:' + match[0].lower())
    name = payee_name(text)
    if name and '@' not in name:
        compact = re.sub(r'[^A-Z0-9]', '', name.upper())
        if len(compact) >= 3:
            keys.append('name:' + compact)
    return keys


def minor(amount, currency):
    return validation.money(amount.replace(',', ''), currency)


def bank_of(address, text=''):
    domain = (address or '').rpartition('@')[2]
    for sign, name in BANK_NAMES:
        if sign in domain:
            return name
    return next((name for _, name in BANK_NAMES if name in text), None)


def clock_time(event, day):
    """Card alerts carry a time to the second, which tells one purchase from the next."""
    clause = next((e['quote'] for e in event['evidence'] if e['field'] == 'transaction_amount'), '')
    match = re.search(r'\b([01]\d|2[0-3]):([0-5]\d):([0-5]\d)\b', clause)
    return datetime.combine(day, time(*map(int, match.groups())), LOCAL) if match else None


def from_template(text, arrived):
    matched = templates.parse(text, arrived.date().isoformat() if arrived else None)
    if not matched:
        return None
    facts, rule = matched
    event = facts['events'][0]
    if event['event_type'] == 'authorization':
        return Reading('heads_up', 'started_not_finished')
    inferred = []
    if event['transaction_date']:
        day = datetime.strptime(event['transaction_date'], '%Y-%m-%d').date()
        if arrived and not -1 <= (arrived.date() - day).days <= 31:
            return Reading('needs_look', 'date_far_from_email', suggestion=suggest(text, None, arrived))
    elif arrived and not any(e['field'] == 'transaction_date' for e in event['evidence']):
        day = arrived.date()
        inferred.append('date: the day the email arrived')
    else:
        return Reading('needs_look', 'date_unclear', suggestion=suggest(text, None, arrived))
    money = event['transaction_amount']
    kind = {'card_repayment': 'card_payment', 'income': 'money_in', 'cash_withdrawal': 'cash'}.get(event['event_type'], event['event_type'])
    if kind == 'transfer' and event['direction'] == 'credit':
        kind = 'money_in'
    return Reading('entry', rule, inferred=inferred, event=dict(
        kind=kind, bank=event['bank'], product=PRODUCTS[event['product']], last4=event['account_identifier'],
        minor=minor(money['amount'], money['currency']), currency=money['currency'], direction=event['direction'],
        day=day, moment=clock_time(event, day), payee=event['merchant'] or '', reference=event['reference']))


def as_suggestion(event):
    return dict(bank=event['bank'], product=event['product'], last4=event['last4'], minor=event['minor'],
                currency=event['currency'], direction=event['direction'], day=str(event['day']), payee=payee_name(event['payee']))


def suggest(text, address, arrived):
    """A first guess for the form a person fills in. It never becomes an entry by itself."""
    body = text.partition('\n\n')[2] or text
    moves = list(MOVED.finditer(body))
    amounts = [a for a in AMOUNT.finditer(body)
               if not re.search(r'(?:balance|limit|outstanding|due|available)[^.\n]{0,25}$', body[max(0, a.start() - 45):a.start()], re.I)]
    guess = dict(bank=bank_of(address, text), day=arrived.date().isoformat() if arrived else None)
    if moves and amounts:
        amount, move = min(((a, m) for a in amounts for m in moves), key=lambda pair: abs(pair[0].start() - pair[1].start()))
        currency = amount['currency'].upper().rstrip('.')
        currency = 'INR' if currency in ('RS', '₹') else currency
        try:
            guess.update(minor=minor(amount['amount'], currency), currency=currency)
        except ValueError:
            pass
        guess['direction'] = 'credit' if move['into'] else 'debit'
        nearby = body[max(0, min(amount.start(), move.start()) - 160):max(amount.end(), move.end()) + 240]
        if found := LAST4.search(nearby):
            guess['last4'] = found[1]
        if found := PAYEE.search(nearby):
            guess['payee'] = payee_name(found[1])
        for pattern, layout in DATES:
            if found := pattern.search(nearby):
                try:
                    day = datetime.strptime(found[1].replace(',', ''), layout).date()
                except ValueError:
                    continue
                if not arrived or -1 <= (arrived.date() - day).days <= 31:
                    guess['day'] = day.isoformat()
                    break
    return guess


def read(email, address, sender_check):
    """email: a stored message. sender_check: what the mail provider found."""
    arrived = local(email['message_date'] or email['internal_date'])
    if sender_check == 'fail':
        return Reading('suspicious', 'sender_check_failed')
    normal = normalize.normalize(email)
    if normal.issues:
        return Reading('needs_look', normal.issues[0])
    text = normal.text
    reading = from_template(text, arrived)
    if reading and reading.result == 'entry' and sender_check != 'pass':
        return Reading('needs_look', 'sender_not_checked', suggestion=as_suggestion(reading.event))
    if reading:
        return reading
    subject = text.partition('\n\n')[0]
    if re.search(r'\bstatement\b', subject, re.I):
        return Reading('heads_up', 'statement')
    moved, amount = MOVED.search(text), AMOUNT.search(text)
    if CODE.search(text) and not re.search(r'\b(?:has been|was|is) (?:debited|charged|credited|spent)\b', text, re.I):
        return Reading('set_aside', 'code')
    if not amount:
        return Reading('set_aside', 'no_amount')
    if FAILED.search(text):
        return Reading('set_aside', 'failed_payment')
    done = re.search(r'\b(?:has been|have been|was|is|were|successfully) (?:successfully )?(?:debited|credited|spent|charged|received|'
                     r'withdrawn|refunded|deducted|deposited|used)\b', text, re.I)
    if NOT_YET.search(text) and not done:
        return Reading('heads_up', 'coming_up')
    if not moved or (OFFER.search(text) and not done):
        return Reading('set_aside', 'notice_or_offer')
    return Reading('needs_look', 'format_not_known', suggestion=suggest(text, address, arrived))
