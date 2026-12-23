from datetime import date
import io
import unittest

from tabby_ledger import compare, private_import, worker
from .support import DatabaseCase, mail, upi


def line(day, paise, reference=None):
    return dict(account='a', day=date(2026, 12, day), paise=paise, reference=reference, description='')


def entry(number, day, paise, reference=None):
    return dict(id=number, day=date(2026, 12, day), paise=paise, reference=reference, payee='x')


class Match(unittest.TestCase):
    def counts(self, *args):
        return {k: len(v) for k, v in compare.match(*args).items()}

    def test_references_win_over_equal_amounts(self):
        result = compare.match([line(5, -100, '2'), line(5, -100, '1')], [entry(1, 5, -100, '1'), entry(2, 5, -100, '2')])
        self.assertEqual({(l['reference'], e['id']) for l, e in result['found']}, {('1', 1), ('2', 2)})

    def test_every_outcome(self):
        lines = [line(5, -100, '1'), line(6, -200, '2'), line(7, -300), line(8, -400), line(9, 500)]
        entries = [entry(1, 5, -100, '1'), entry(2, 6, -250, '2'), entry(3, 8, -300), entry(4, 7, -999)]
        questions = [dict(minor=500, day=date(2026, 12, 9), direction='credit')]
        self.assertEqual(self.counts(lines, entries, questions), dict(found=2, wrong=1, waiting=1, missed=1, extra=1))

    def test_one_entry_never_covers_two_lines(self):
        self.assertEqual(self.counts([line(5, -100), line(5, -100)], [entry(1, 5, -100)])['missed'], 1)

    def test_different_references_are_different_payments(self):
        self.assertEqual(self.counts([line(5, -100, '7')], [entry(1, 5, -100, '8')]), dict(found=0, wrong=0, waiting=0, missed=1, extra=1))

    def test_far_apart_days_do_not_match(self):
        self.assertEqual(self.counts([line(5, -100), line(20, -5)], [entry(1, 15, -100)])['missed'], 2)


class WithLedger(DatabaseCase):
    def test_report(self):
        self.receive(mail(*upi()))
        worker.once(self.role('worker'))
        text = compare.report(self.db, 'asha', io.StringIO('account,date,amount,reference,description\nHDFC savings,2026-12-05,-450.00,0000600000000001,UPI SHOP\n'
                                                           'HDFC savings,2026-12-06,-20.00,,TEA\nUnknown,2026-12-06,-20.00,,TEA\n'))
        for part in ('| Found | 1 |', '| Missed | 1 |', '- 2026-12-06, -20.00, TEA', 'This account is not in the ledger yet.'):
            self.assertIn(part, text)

    def test_private_import_twice_adds_once_and_is_used(self):
        data = dict(people=[dict(name='Asha', categories=[dict(name='Tea', kind='spending')], accounts=[dict(name='HDFC savings', bank='HDFC Bank', kind='bank',
                    numbers=[dict(product='account', last4='1111')])], payees=[dict(name='Tea Stall', category='Tea', seen_as=['shop.one@okbank (SHOP ONE)'])])])
        first = private_import.load(self.db, data)
        self.assertEqual((first['categories'], first['payees'], first['accounts'], first['payee_keys']), (1, 1, 0, 3))
        self.assertEqual(set(private_import.load(self.db, data).values()), {0})
        self.receive(mail(*upi()))
        worker.once(self.role('worker'))
        self.assertEqual([l['name'] for l in self.lines()], ['HDFC savings', 'Tea'])
