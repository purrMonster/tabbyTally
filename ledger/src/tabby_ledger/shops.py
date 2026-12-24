"""Shops whose order and receipt emails explain a payment, and what such an email says was paid."""
import re

from tabby_processing import normalize

# Whole domains, as for the banks: shops use many addresses. The kind points at one of the person's own
# categories, if they have one that fits. `word` tells two services of one company apart.
SHOPS = (
    # name, kind, domains, word
    ('Swiggy Instamart', 'groceries', ('swiggy.in', 'swiggy.com'), r'\binstamart\b'),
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
)
# They write for other shops, whose name is the one shown as the sender.
CARRIERS = (('Shopify stores', 'shopifyemail.com'), ('Razorpay', 'razorpay.com'))
SENDERS = tuple(dict.fromkeys([(d, name.replace('Swiggy Instamart', 'Swiggy')) for name, _, domains, _ in SHOPS for d in domains]
                              + [(domain, name) for name, domain in CARRIERS]))
# Words in a person's own category names. Only a single fitting category is used.
KINDS = {'eating': r'eating|dining|restaurant|food delivery|takeaway|take-?out', 'groceries': r'grocer', 'rides': r'getting around|transport|commut|cabs?\M|taxi|rides?\M',
         'shopping': r'shopping', 'medicine': r'medic|pharmac|health', 'pets': r'\mpets?\M|\mcats?\M|\mdogs?\M', 'fun': r'entertain|movies|\mfun\M|going out',
         'travel': r'travel|\mtrips?\M|holiday'}

MONEY = r'(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)(?![0-9])'
TOTAL = re.compile(r'(?P<before>[^\n]{0,14})\b(?:total|paid|amount (?:charged|payable)|net payable)\b(?P<between>[^0-9₹]{0,60}?)' + MONEY, re.I)
ANY = re.compile(MONEY, re.I)
NOT_TOTAL = re.compile(r'sav(?:ed|ings?)|discount|\boff\b|cashback|item|sub\W?$|refund|\btax(?:es)?\b|\bfees?\b', re.I)
ORDER = re.compile(r'\b(?:order|receipt|invoice|bill|trip|ride|booking|payment|purchase)\b', re.I)
NOT_PAID = re.compile(r'cancel|refund|return(?:ed|s)?\b|failed|unsuccessful|declined|pending|reminder|left (?:in|something)|in your cart', re.I)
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


def read(email, address, name):
    """(shop, kind, amounts) of an order or receipt email, or None."""
    text = normalize.normalize(email, 200_000).text
    subject = email['subject'] or ''
    if not text or NOT_PAID.search(subject):
        return None
    amounts = totals(text)
    if not amounts:
        return None
    for shop, kind, domains, word in SHOPS:
        if any(under(address, d) for d in domains) and (not word or re.search(word, f'{address} {text}', re.I)):
            return shop, kind, amounts
    name = re.sub(r'\s+(?:via|on|by|from)\s+(?:razorpay|shopify)\b.*$', '', re.sub(r'\s+', ' ', name or '').strip(' "\''), flags=re.I)[:80]
    if not name or '@' in name or re.fullmatch(r'razorpay|shopify|no-?reply|payments?|orders?|receipts?|billing', name, re.I):
        if not (found := re.search(r'\b(?i:payment|order|receipt|paid)\b.{0,30}?\b(?:to|for|from|at)\s+([A-Z][\w&.\' -]{2,40}?)(?:\s+(?:is|was|of|for)\b|[!,.]|$)', subject)):
            return None
        name = found[1]
    return name, 'carrier' if any(under(address, d) for _, d in CARRIERS) else 'other', amounts


def names(shop, payee):
    """Whether the bank's wording is about this shop."""
    first = re.sub(r'[^A-Z0-9]', '', shop.replace('Swiggy Instamart', 'Swiggy').replace('Tata 1mg', '1mg').upper())
    said = re.sub(r'[^A-Z0-9]', '', (payee or '').upper())
    return len(first) >= 3 and (first in said or len(said) >= 6 and said in first or (first == 'SWIGGY' and 'BUNDL' in said))


def other_shop(shop, payee):
    """The bank names a different shop, so this email cannot be about that payment."""
    return not names(shop, payee) and any(names(name, payee) for name, *_ in SHOPS)
