"""Shops whose order and receipt emails explain a payment, and what such an email says was paid."""
import re

from tabby_processing import normalize

# Whole domains, as for the banks: shops use many addresses. The kind points at one of the person's own
# categories, if they have one that fits. `word` tells two services of one company apart.
SHOPS = (
    # name, kind, domains, word
    ('Swiggy Instamart', 'groceries', ('instamart.in', 'swiggy.in', 'swiggy.com'), r'\binstamart\b'),
    ('Swiggy', 'eating', ('swiggy.in', 'swiggy.com'), None),
    ('Zomato', 'eating', ('zomato.com',), None),
    ('District', 'eating', ('district.in',), r'\b(?:dining|restaurant|table)\b'),
    ('District', 'fun', ('district.in',), None),
    ('Blinkit', 'groceries', ('blinkit.com', 'grofers.com'), None),
    ('Zepto', 'groceries', ('zeptonow.com', 'zepto.com'), None),
    ('BigBasket', 'groceries', ('bigbasket.com',), None),
    ('Uber', 'rides', ('uber.com',), None),
    ('Ola', 'rides', ('olacabs.com',), None),
    ('Rapido', 'rides', ('rapido.bike',), None),
    ('Amazon', 'shopping', ('amazon.in', 'amazon.com'), None),
    ('Flipkart', 'shopping', ('flipkart.com',), None),
    ('Myntra', 'shopping', ('myntra.com',), None),
    ('Nykaa', 'shopping', ('nykaa.com',), None),
    ('AJIO', 'shopping', ('ajio.com',), None),
    ('IKEA', 'shopping', ('ikea.com', 'ikea.in'), None),
    ('Croma', 'shopping', ('croma.com',), None),
    ('Tata 1mg', 'medicine', ('1mg.com',), None),
    ('Apollo', 'medicine', ('apollo247.com', 'apollopharmacy.in'), None),
    ('PharmEasy', 'medicine', ('pharmeasy.in',), None),
    ('Supertails', 'pets', ('supertails.com',), None),
    ('BookMyShow', 'fun', ('bookmyshow.com',), None),
    ('MakeMyTrip', 'travel', ('makemytrip.com',), None),
    ('Cleartrip', 'travel', ('cleartrip.com',), None),
    ('IRCTC', 'travel', ('irctc.co.in',), None),
    ('Booking.com', 'travel', ('booking.com',), None),
    ('Airbnb', 'travel', ('airbnb.com',), None),
    ('Airtel', 'bills', ('airtel.com',), None),
    ('Apple', 'subscriptions', ('email.apple.com',), r'app store|applecare|subscription|icloud|renew'),
    ('Apple', 'shopping', ('email.apple.com',), None),
)
# They write for other shops, whose name is the one shown as the sender.
CARRIERS = (('Shopify stores', 'shopifyemail.com'), ('Razorpay', 'razorpay.com'), ('PayU', 'payu.in'))
SENDERS = tuple(dict.fromkeys([(d, name.replace('Swiggy Instamart', 'Swiggy')) for name, _, domains, _ in SHOPS for d in domains]
                              + [(domain, name) for name, domain in CARRIERS]))
# Words in a person's own category names. Only a single fitting category is used.
KINDS = {'eating': r'eating|dining|restaurant|food delivery|takeaway|take-?out', 'groceries': r'grocer', 'rides': r'getting around|transport|commut|cabs?\M|taxi|rides?\M',
         'shopping': r'shopping', 'medicine': r'medic|pharmac|health', 'pets': r'\mpets?\M|\mcats?\M|\mdogs?\M', 'fun': r'entertain|movies|\mfun\M|going out',
         'travel': r'travel|\mtrips?\M|holiday', 'bills': r'\mbills?\M|utilit', 'subscriptions': r'subscription'}

MONEY = r'(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)(?![0-9])'
TOTAL = re.compile(r'(?P<before>[^\n]{0,14})\b(?:total|paid|amount (?:charged|payable)|net payable)\b(?P<between>[^0-9₹]{0,60}?)' + MONEY, re.I)
ANY = re.compile(MONEY, re.I)
NOT_TOTAL = re.compile(r'sav(?:ed|ings?)|discount|\boff\b|cashback|item|sub\W?$|refund|\btax(?:es)?\b|\bfees?\b', re.I)
ORDER = re.compile(r'\b(?:order|receipt|invoice|bill|trip|ride|booking|payment|purchase)\b', re.I)
NOT_PAID = re.compile(r'cancel|refund|credit.?note|return(?:ed|s)?\b|failed|unsuccessful|declined|pending|reminder|left (?:in|something)|in your cart', re.I)
# In an invoice the figures often have no rupee sign, and a row of a table ends with the sum.
PLAIN = re.compile(r'(?:(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)|(?<![0-9.,])([0-9][0-9,]*\.[0-9]{2}))(?![0-9]|\s*%)', re.I)
FINAL = re.compile(r'\b(?:grand total|total (?:invoice |bill )?(?:amount|value|payable|paid|due|fare)|(?:invoice|bill|order) (?:total|value|amount)|amount (?:payable|paid|due|charged)|'
                   r'net (?:payable|amount|total))\b', re.I)
TOTAL_ROW = re.compile(r'\btotal\b', re.I)
WITH_TAX = re.compile(r'\([^()\n]*\)|\bincl(?:usive|uding|\.)?(?: of)?(?: all)?(?: tax(?:es)?| gst)?', re.I)
NOT_FINAL = re.compile(r'sav(?:ed|ings?)|discount|cashback|items?\b|\bsub\W*$|refund|\b(?:tax(?:es|able)?|[csi]?gst|fees?|before|without|excl\w*|previous|last)\b', re.I)
DUE = re.compile(r'\bdue (?:date|on|by)\b|\bpay(?:ment)? (?:by|due)\b|\blast date\b', re.I)
INVOICE = re.compile(r'\b(?:invoice|bill|receipt)\b', re.I)
OFFER = re.compile(r'\boff\b|cashback|coupon|offers?\b|\bsale\b|\bdeals?\b|voucher', re.I)


def under(address, domain):
    host = (address or '').rpartition('@')[2].lower()
    return host == domain or host.endswith('.' + domain)


def listed(address):
    return any(under(address, domain) for domain, _ in SENDERS)


def paise(amount):
    whole, _, part = amount.replace(',', '').partition('.')
    return int(whole) * 100 + int((part + '00')[:2])


def totals(text):
    """What the email says was paid, in paise. Prices of single items are left out: they would match by accident."""
    found = [paise(m[3]) for m in TOTAL.finditer(text) if not NOT_TOTAL.search(m['before']) and not NOT_TOTAL.search(m['between'])]
    if not found and ORDER.search(text) and not OFFER.search(text):
        every = {paise(m[1]) for m in ANY.finditer(text)}
        found = list(every) if len(every) == 1 else []
    return sorted({amount for amount in found if amount > 0})[:6]


def invoice_totals(text):
    """The totals an invoice names, in paise. The final amount if it is called that, or else the row that sums up the table."""
    lines = [WITH_TAX.sub(' ', line) for line in text.split('\n')]
    lines = [line for line in lines if line.strip()]
    for label in (FINAL, TOTAL_ROW):
        found = set()
        for i, line in enumerate(lines):
            if not (m := label.search(line)):
                continue
            rest = line[m.end():]
            # The label alone on its line, with the figure under it.
            if not re.search(r'\w', re.sub(r'(?i)\b(?:rs|inr)\b', '', rest)) and i + 1 < len(lines) and PLAIN.fullmatch(lines[i + 1].strip()):
                rest = lines[i + 1]
            first = PLAIN.search(rest)
            if not first or NOT_FINAL.search(line[max(0, m.start() - 14):m.start()]) or NOT_FINAL.search(rest[:first.start()]) or len(rest[:first.start()].strip()) > 60:
                continue
            # Up to the next words, which start something else.
            row = re.split(r'[A-Za-z]{4,}', rest[first.start():])[0]
            found.add(paise(next(filter(None, list(PLAIN.finditer(row))[-1].groups()))))
        found.discard(0)
        if found:
            return sorted(found)[:6]
    return []


def read(email, address, name):
    """(shop, kind, amounts) of an order or receipt email, or None."""
    text = normalize.normalize(email, 200_000).text
    subject = email['subject'] or ''
    if not text or NOT_PAID.search(subject):
        return None
    amounts = totals(text)
    if not amounts and under(address, 'email.apple.com'):
        # Prices, taxes and what was paid, without a word for the last. Nothing on a receipt is more than that.
        amounts = sorted({paise(m[1]) for m in ANY.finditer(text)})[-1:]
    if not amounts:
        return None
    found = who(address, name, subject, text)
    return found and (*found, amounts)


def who(address, name, subject, text):
    """(shop, kind) of the sender, or None if it gives no name."""
    for shop, kind, domains, word in SHOPS:
        if any(under(address, d) for d in domains) and (not word or re.search(word, f'{address} {text}', re.I)):
            return shop, kind
    name = re.sub(r'\s+(?:via|on|by|from)\s+(?:razorpay|shopify)\b.*$', '', re.sub(r'\s+', ' ', name or '').strip(' "\''), flags=re.I)[:80]
    if not name or '@' in name or re.fullmatch(r'razorpay|shopify|payu\b.*|no-?reply|payments?|orders?|receipts?|billing', name, re.I):
        if not (found := re.search(r'\b(?i:payment|order|receipt|paid)\b.{0,30}?\b(?:to|for|from|at)\s+([A-Z][\w&.\' -]{2,40}?)(?:\s+(?:is|was|of|for)\b|[!,.]|$)', subject)):
            return None
        name = found[1]
    return name, 'carrier' if any(under(address, d) for _, d in CARRIERS) else 'other'


def names(shop, payee):
    """Whether the bank's wording is about this shop."""
    first = re.sub(r'[^A-Z0-9]', '', shop.replace('Swiggy Instamart', 'Swiggy').replace('Tata 1mg', '1mg').upper())
    said = re.sub(r'[^A-Z0-9]', '', (payee or '').upper())
    return len(first) >= 3 and (first in said or len(said) >= 6 and said in first or (first == 'SWIGGY' and 'BUNDL' in said))


# How banks write these shops. Stricter than `names`, because here there is no email that agrees: COLABA is not Ola.
# District is left out: its name is an ordinary word, and does not say whether it was a meal or a ticket.
# Swiggy's food payments say FOOD or nothing. The ones that say E COM are Instamart orders, checked against six months of statements.
QUICK = r'SWIGGY(?: PVT LTD)? ?(?:INSTA ?MART|E ?COM\b|GROCE)'
SAID = (('Swiggy Instamart', rf'\b{QUICK}|\bINSTAMART'), ('Swiggy', rf'\b(?!{QUICK})SWIGGY(?! ADD MONEY)|\bBUNDL\b'), ('Zomato', r'\bZOMATO'), ('Blinkit', r'\bBLINKIT|\bGROFERS'),
        ('Zepto', r'\bZEPTO'), ('BigBasket', r'\bBIG ?BASKET'), ('Uber', r'\bUBER(?: ?INDIA)?\b'), ('Ola', r'\bOLA ?CABS\b|^OLA$'), ('Rapido', r'\bRAPIDO\b'),
        ('Amazon', r'\bAMAZON'), ('Flipkart', r'\bFLIPKART'), ('Myntra', r'\bMYNTRA'), ('Nykaa', r'\bNYKAA'), ('AJIO', r'\bAJIO\b'), ('IKEA', r'\bIKEA\b'), ('Croma', r'\bCROMA\b'),
        ('Tata 1mg', r'\b(?:TATA ?)?1MG\b'), ('Apollo', r'\bAPOLLO ?(?:PHARMAC|247)'), ('PharmEasy', r'\bPHARMEASY'), ('Supertails', r'\bSUPERTAILS'),
        ('BookMyShow', r'\bBOOK ?MY ?SHOW'), ('MakeMyTrip', r'\bMAKE ?MY ?TRIP'), ('Cleartrip', r'\bCLEARTRIP'), ('IRCTC', r'\bIRCTC'), ('Booking.com', r'\bBOOKING ?COM\b'),
        ('Airbnb', r'\bAIRBNB'), ('Airtel', r'\bAIRTEL\b(?! PAYMENTS? BANK)'), ('Apple', r'\bAPPLE (?:MEDIA SERVICES|COM BILL)\b'))


# Money put into funds or shares is still the person's own. The clearing houses take it for every broker and fund.
INVESTED = re.compile(r'\b(?:INDIAN CLEARING CORP\w*|NSE CLEARING|NSCCL|ICCL|MUTUAL FUNDS?|ZERODHA|GROWW|UPSTOX|KUVERA|BSE STAR ?MF)\b')


def invested(payee):
    return bool(INVESTED.search(re.sub(r'[^A-Z0-9]+', ' ', re.sub(r'@\S+', ' ', payee or '').upper())))


def said_by_bank(payee):
    """(shop, kind) if the bank's wording names one shop and no other."""
    # What follows the @ of a UPI address is the payment app, not who was paid.
    said = re.sub(r'[^A-Z0-9]+', ' ', re.sub(r'@\S+', ' ', payee or '').upper()).strip()
    found = [shop for shop, words in SAID if re.search(words, said)]
    return (found[0], next(kind for name, kind, *_ in SHOPS if name == found[0])) if len(found) == 1 else None


def other_shop(shop, payee):
    """The bank names a different shop, so this email cannot be about that payment."""
    return not names(shop, payee) and any(names(name, payee) for name, *_ in SHOPS)
