"""Which banks to listen to, and whether an email really came from the one it names."""
from email import policy
from email.parser import BytesHeaderParser
import re

# Domains, not addresses: banks use several addresses and change them. `bank.in` is open only
# to banks licensed in India (RBI circular of 22 April 2025), so it covers every bank that has moved.
BANKS = (
    ('bank.in', 'Banks on .bank.in'),
    ('hdfcbank.net', 'HDFC Bank'), ('hdfcbank.com', 'HDFC Bank'),
    ('icicibank.com', 'ICICI Bank'),
    ('axisbank.com', 'Axis Bank'), ('axisbankmail.com', 'Axis Bank'), ('axisbankmail.in', 'Axis Bank'),
    ('sbi.co.in', 'State Bank of India'), ('sbicard.com', 'SBI Card'),
    ('federalbank.co.in', 'Federal Bank'),
    ('indusind.com', 'IndusInd Bank'),
    ('yesbank.in', 'YES Bank'),
)

# The server that wrote the check has to be the person's own mail provider.
CHECKERS = {'imap.purelymail.com': 'purelymail.com', 'imap.gmail.com': 'mx.google.com'}


def header_block(raw):
    raw = bytes(raw or b'')
    ends = [position for position in (raw.find(b'\r\n\r\n'), raw.find(b'\n\n')) if position >= 0]
    return raw[:min(ends) + 2] if ends else b''


def related(domain, other):
    domain, other = domain.lower().rstrip('.'), other.lower().rstrip('.')
    return domain == other or domain.endswith('.' + other) or other.endswith('.' + domain)


def check(headers, address, imap_host):
    """'pass', 'fail' or 'unknown', from the topmost result written by the mail provider."""
    checker = CHECKERS.get(imap_host.lower())
    if not checker or not address or '@' not in address:
        return 'unknown'
    message = BytesHeaderParser(policy=policy.compat32).parsebytes(headers)
    results = message.get_all('Authentication-Results') or []
    if not results:
        return 'unknown'
    # Only the topmost can be trusted: anything below arrived with the message.
    value = re.sub(r'\([^()]*\)', ' ', re.sub(r'\s+', ' ', str(results[0])))
    server, _, rest = value.partition(';')
    if server.strip().split(' ')[0].lower() != checker:
        return 'unknown'
    domain = address.rpartition('@')[2]
    parts = [part.strip() for part in rest.split(';')]
    dmarc = next((part[6:].split(' ')[0].lower() for part in parts if part.startswith('dmarc=')), None)
    if dmarc == 'pass':
        return 'pass'
    if dmarc not in (None, 'none'):
        return 'fail'
    for part in parts:
        if part.startswith('dkim=pass'):
            if any(related(domain, signer) for signer in re.findall(r'header\.[id]=@?([\w.-]+)', part)):
                return 'pass'
        elif part.startswith('spf=pass'):
            sender = re.search(r'smtp\.mailfrom=(?:[^@\s]*@)?([\w.-]+)', part)
            if sender and related(domain, sender[1]):
                return 'pass'
    return 'fail' if any(re.match(r'(spf|dkim)=(fail|softfail|permerror)', part) for part in parts) else 'unknown'
