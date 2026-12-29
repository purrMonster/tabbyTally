"""Puts made-up emails and choices into a running installation, as somebody who has used it for a while. For update.sh."""
from datetime import datetime
from email.message import EmailMessage
import sys

from src.capture import parse_source, store_email
from tabby_ledger import database

NAME = 'asha@example.test'
GOOD = 'Authentication-Results: purelymail.com; dkim=pass header.d=hdfcbank.bank.in; dmarc=pass header.from=hdfcbank.bank.in\r\n'


def letters():
    upi = ('❗ You have done a UPI txn. Check details!', 'Dear Customer,\nRs.{0} is debited from your account ending 1111 towards VPA {1} on {2:%d-%m-%y}.\nUPI transaction reference no.: {3}.\nRegards,\nHDFC Bank')
    hidden = (upi[0], 'Dear Customer,\nRs. {0} has been debited from your RuPay Credit Card (ending 2222)\nPaid to {1}\nDate: {2:%d-%m-%y}\nUPI Transaction Reference Number: {3}.\nRegards,\nHDFC Bank')
    moved = ('View: Account update for your HDFC Bank A/c', 'HDFC BANK\nDear Customer,\nRs. {0} has been deducted from your Account No. ending in XX1111 for a Transfer to payee HDFC0000001 via HDFC Bank Online Banking.\nHDFC Bank')
    for month in (10, 11, 12):
        yield datetime(2026, month, 5, 11), upi, '5,000.00', 'fund@okbank (SAMPLE FUND)', '600000000077'
    yield datetime(2026, 12, 6, 11), hidden, '700.00', '********payu@hdfcbank', '600000000001'
    yield datetime(2026, 12, 7, 11), hidden, '465.00', '********payu@hdfcbank', '600000000002'
    yield datetime(2026, 12, 8, 11), upi, '90.00', 'shop.one@okbank (SHOP ONE)', '600000000003'
    yield datetime(2026, 12, 9, 11), moved, '7,200', '', ''


with database.connect() as db:
    asha = db.execute("SELECT id FROM ledger.people WHERE username='asha'").fetchone()['id']
    with database.acting_as(db, asha):
        box = db.execute("SELECT mailroom.add_mailbox('imap.purelymail.com',993,%s,'INBOX','x'::bytea,'2026-10-01') AS id", (NAME,)).fetchone()['id']
    for uid, (when, (subject, body), amount, payee, reference) in enumerate(letters(), 1):
        message = EmailMessage()
        when = when.astimezone()
        message['Subject'], message['From'], message['To'], message['Date'], message['Message-ID'] = subject, 'Bank <alerts@hdfcbank.bank.in>', NAME, when, f'<{uid}@example.test>'
        message.set_content(body.format(amount, payee, when, reference))
        raw = GOOD.encode() + message.as_bytes()
        store_email(db, box, 1, uid, len(raw), when, raw, parse_source(raw))
print('Emails are there', file=sys.stderr)
