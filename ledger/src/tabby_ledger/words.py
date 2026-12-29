"""Words that say what a payment was for: in the name of a payee, or in a note by the person."""
import re

from . import shops

# key: the name of a new category, and what one the person already has would be called (as Postgres reads it).
PLACES = {
    'eating': ('Eating out', shops.KINDS['eating']), 'groceries': ('Groceries', shops.KINDS['groceries']), 'rides': ('Getting around', shops.KINDS['rides']),
    'shopping': ('Shopping', shops.KINDS['shopping']), 'medicine': ('Health', shops.KINDS['medicine']), 'pets': ('Pets', shops.KINDS['pets']),
    'fun': ('Entertainment', shops.KINDS['fun']), 'travel': ('Travel', shops.KINDS['travel']), 'loans': ('Loans and EMIs', r'\m(loans?|emis?)\M'),
    'bills': ('Bills', shops.KINDS['bills']), 'fees': ('Bank fees', r'\mfees?\M|bank charges'), 'fuel': ('Fuel', r'fuel|petrol'),
    'subscriptions': ('Subscriptions', shops.KINDS['subscriptions']), 'insurance': ('Insurance', r'insurance'), 'home': ('Rent and home', r'\mrent\M|\mhome\M|\mhouse'),
    'care': ('Personal care', r'personal care|salon|grooming'), 'learning': ('Education', r'education|school|learning'),
}
# Whole words that say what a place sells. The first that fits counts, so a pet clinic is not a clinic for people.
# Left out because they say too little: STORES, TRADERS, ENTERPRISES, and HOTEL, which may be a room or a meal.
WORDS = tuple((key, re.compile(rf'\b(?:{words})\b')) for key, words in (
    ('pets', r'PETS?|VET|VETERINARY|AQUARIUM'),
    ('insurance', r'INSURANCE|ASSURANCE|LIC'),
    ('medicine', r'PHARMACY|PHARMA|MEDICALS?|MEDICOS?|CHEMISTS?|HOSPITALS?|CLINIC|DIAGNOSTICS?|DENTAL|PATHOLOGY'),
    ('fuel', r'PETROL|PETROLEUM|FUELS?|FILLING STATION|SERVICE STATION|HPCL|BPCL|IOCL|INDIAN ?OIL'),
    ('subscriptions', r'NETFLIX|SPOTIFY|HOTSTAR|JIOHOTSTAR|YOUTUBE|GOOGLE PLAY|ICLOUD|APPLE COM|SUBSCRIPTION'),
    ('bills', r'AIRTEL|JIO|VODAFONE|BSNL|BROADBAND|FIBERNET|RECHARGE|ELECTRICITY|BESCOM|MSEDCL|TANGEDCO|POWER|WATER BOARD|GAS'),
    ('eating', r'RESTAURANTS?|RESTRO|CAFE|COFFEE|BAKERY|BAKERS|PIZZA|PIZZERIA|BIRYANI|DHABA|TIFFINS?|SWEETS|KITCHEN|EATERY|CANTEEN|CHAI|JUICE|ICE ?CREAMS?|FOOD COURT'),
    ('groceries', r'SUPER ?MARKET|SUPER ?MART|HYPER ?MARKET|GROCER(?:Y|IES|S)?|KIRANA|PROVISIONS?|VEGETABLES?|FRUITS?|DAIRY|MILK|DMART'),
    ('rides', r'CABS?|TAXI|METRO RAIL|PARKING|FASTAG|TOLL|AUTO DRIVER'),
    ('travel', r'AIRLINES?|AIRWAYS|INDIGO|REDBUS|RAILWAYS?|TRAVELS'),
    ('fun', r'CINEMAS?|PVR|INOX|THEATRES?|GAMING'),
    ('care', r'SALON|SPA|BARBER|PARLOU?R|HAIR'),
    ('learning', r'SCHOOL|COLLEGE|UNIVERSITY|ACADEMY|TUITIONS?|COACHING'),
    ('home', r'RENT|HOUSING SOCIETY|APARTMENTS?|RESIDENTS WELFARE'),
    ('shopping', r'FASHIONS?|GARMENTS|TEXTILES|FOOTWEAR|ELECTRONICS|FURNITURE|DECATHLON'),
))
# Only in a note, where the person says what it was. In a name they mean little: COOK is a surname, METRO a shop.
NOTED = tuple((key, re.compile(rf'\b(?:{words})\b')) for key, words in (
    ('eating', r'FOOD|LUNCH|DINNER|BREAKFAST|SNACKS?|MEALS?|TEA'),
    ('groceries', r'VEGGIES|EGGS|RATION'),
    ('rides', r'AUTO|RICKSHAW|METRO|BUS|RIDE'),
    ('medicine', r'MEDICINES?|DOCTOR|DENTIST'),
    ('bills', r'INTERNET|WI ?FI|(?:PHONE|MOBILE|WATER|POWER) BILL'),
    ('fuel', r'DIESEL'), ('fun', r'MOVIES?|CONCERT'), ('care', r'HAIRCUT'), ('travel', r'FLIGHTS?'), ('loans', r'EMI'),
    ('home', r'MAID|COOK|HOUSE ?HELP|CLEANER'), ('shopping', r'CLOTHES|SHOES'), ('learning', r'COURSE|SCHOOL FEES?'),
))


def noted(note):
    """The one place a note speaks of, or None if it names none or several."""
    said = re.sub(r'[^A-Z0-9]+', ' ', (note or '').upper())
    found = {key for key, words in WORDS + NOTED if words.search(said)}
    return found.pop() if len(found) == 1 else None
