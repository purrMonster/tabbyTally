"""What an email is taken to mean. No database."""
from datetime import datetime
import unittest

from src.capture import parse_source
from tabby_ledger import reading, senders
from .support import BAD, GOOD, IST, card, mail, upi


def read(subject, body, checked='pass', sender='alerts@hdfcbank.bank.in', **kwargs):
    raw = mail(subject, body, sender=sender, **kwargs)
    return reading.read(dict(parse_source(raw), internal_date=None), sender, checked)


class SenderCheck(unittest.TestCase):
    ADDRESS = 'alerts@hdfcbank.bank.in'

    def check(self, header, host='imap.purelymail.com', address=None):
        return senders.check(b'Authentication-Results: ' + header.encode() + b'\r\n', address or self.ADDRESS, host)

    def test_pass_and_fail(self):
        self.assertEqual(self.check(GOOD), 'pass')
        self.assertEqual(self.check(BAD), 'fail')

    def test_header_written_by_the_sender_is_not_believed(self):
        self.assertEqual(self.check('evil.example; dmarc=pass header.from=hdfcbank.bank.in'), 'unknown')
        both = (b'Authentication-Results: purelymail.com; dmarc=fail header.from=hdfcbank.bank.in\r\n'
                b'Authentication-Results: purelymail.com; dmarc=pass header.from=hdfcbank.bank.in\r\n')
        self.assertEqual(senders.check(both, self.ADDRESS, 'imap.purelymail.com'), 'fail')

    def test_text_in_brackets_cannot_fake_a_pass(self):
        self.assertEqual(self.check('purelymail.com; dmarc=fail (dmarc=pass; dmarc=pass) header.from=hdfcbank.bank.in'), 'fail')

    def test_no_policy_falls_back_to_a_matching_signature(self):
        self.assertEqual(self.check('purelymail.com; dkim=pass header.d=hdfcbank.bank.in; dmarc=none'), 'pass')
        self.assertEqual(self.check('purelymail.com; dkim=pass header.d=evil.example; spf=fail smtp.mailfrom=evil.example; dmarc=none'), 'fail')
        self.assertEqual(self.check('purelymail.com; dkim=pass header.d=evil.example; dmarc=none'), 'unknown')

    def test_a_shared_ending_is_not_the_same_bank(self):
        self.assertEqual(self.check('purelymail.com; dkim=pass header.d=other.bank.in; dmarc=none'), 'unknown')

    def test_missing_header_and_unknown_provider(self):
        self.assertEqual(senders.check(b'', self.ADDRESS, 'imap.purelymail.com'), 'unknown')
        self.assertEqual(self.check(GOOD, host='imap.other.example'), 'unknown')
        self.assertEqual(self.check('mx.google.com; dmarc=pass (p=REJECT) header.from=hdfcbank.bank.in', host='imap.gmail.com'), 'pass')


class Reading(unittest.TestCase):
    def test_upi_payment(self):
        found = read(*upi())
        self.assertEqual((found.result, found.reason), ('entry', 'hdfc_upi_v1'))
        self.assertEqual((found.event['minor'], found.event['last4'], str(found.event['day'])), (45000, '1111', '2026-12-05'))
        self.assertEqual(reading.payee_name(found.event['payee']), 'SHOP ONE')

    def test_card_payment_keeps_the_time(self):
        found = read(*card())
        self.assertEqual(found.event['moment'], datetime(2026, 12, 5, 14, 2, 11, tzinfo=IST))
        self.assertEqual((found.event['minor'], found.event['kind'], found.event['product']), (123450, 'purchase', 'card'))

    def test_foreign_amount_stays_foreign(self):
        self.assertEqual(read(*card(amount='20.00', currency='USD')).event['currency'], 'USD')

    def test_known_format_from_unchecked_sender_asks(self):
        found = read(*upi(), checked='unknown')
        self.assertEqual((found.result, found.reason, found.suggestion['minor']), ('needs_look', 'sender_not_checked', 45000))

    def test_fake_sender_is_never_an_entry(self):
        self.assertEqual(read(*upi(), checked='fail').result, 'suspicious')

    def test_unknown_format_offers_a_first_guess(self):
        found = read('Transaction alert', 'Dear Customer, INR 899.00 spent on your Sample Card ending 7777 at BOOK SHOP on 04-12-2026. '
                     'Available limit: INR 50,000.00', sender='alerts@axis.bank.in')
        self.assertEqual((found.result, found.reason), ('needs_look', 'format_not_known'))
        guess = found.suggestion
        self.assertEqual((guess['minor'], guess['direction'], guess['last4'], guess['payee'], guess['day'], guess['bank']),
                         (89900, 'debit', '7777', 'BOOK SHOP', '2026-12-04', 'Axis Bank'))

    def test_changed_wording_of_a_known_alert_asks(self):
        subject, body = upi()
        self.assertEqual(read(subject, body.replace('towards VPA', 'to the VPA')).result, 'needs_look')

    def test_mail_that_is_not_a_payment(self):
        for subject, body, result, reason in (
                ('Your OTP', '123456 is your OTP for a transaction of Rs. 500.00 at SHOP.', 'set_aside', 'code'),
                ('Declined', 'Your transaction of Rs. 500.00 at SHOP was declined.', 'set_aside', 'failed_payment'),
                ('Autopay', 'Rs. 500.00 will be debited from your account on 07-12-2026 for SAMPLE.', 'heads_up', 'coming_up'),
                ('Your December statement', 'Total due Rs. 9,000.00. Payment received Rs. 100.00', 'heads_up', 'statement'),
                ('Hello', 'Visit our new branch.', 'set_aside', 'no_amount'),
                ('Offer', 'You are pre-approved for a loan of Rs. 5,00,000.', 'set_aside', 'notice_or_offer')):
            with self.subTest(subject):
                found = read(subject, body)
                self.assertEqual((found.result, found.reason), (result, reason))

    def test_payment_that_mentions_a_code_or_due_date_still_asks(self):
        self.assertEqual(read('Alert', 'Rs. 500.00 has been debited from a/c XX1111. Never share your OTP.').result, 'needs_look')
        self.assertEqual(read('Alert', 'Rs. 500.00 was debited for your bill due on 07-12-2026.').result, 'needs_look')

    def test_empty_and_huge_mail_asks(self):
        self.assertEqual(read('Alert', '').result, 'needs_look')
        self.assertEqual(read('Alert', 'x' * 30000).result, 'needs_look')

    def test_payee_keys(self):
        self.assertEqual(reading.payee_keys('shop.one@okbank (SHOP ONE)'), ['upi:shop.one@okbank', 'name:SHOPONE'])
        self.assertEqual(reading.payee_keys('RAZ*Sample Foods'), ['name:SAMPLEFOODS'])
        self.assertEqual(reading.payee_keys(''), [])
