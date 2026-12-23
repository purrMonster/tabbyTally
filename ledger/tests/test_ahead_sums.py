"""The sums behind the balance ahead and the weekly number, with no database."""
from datetime import date, datetime, timedelta, timezone
import unittest

from tabby_ledger import ahead

D = date.fromisoformat


def plan(**changes):
    return dict(id='p', name='Rent', kind='bill', account_id='a', to_account_id=None, paise=1000, careful_paise=None, every='month', first_on=D('2026-12-05'),
                last_on=None, weekend='same', remind_days=3, note='', created_on=D('2026-12-01')) | changes


def account(now=10000, **changes):
    return dict(id='a', now=now, followed=False, counted_on=D('2026-12-20'), counted_at=datetime(2026, 12, 20, 12, tzinfo=timezone.utc)) | changes


class Dates(unittest.TestCase):
    def days(self, plan, first, last):
        return [str(day) for _, day in ahead.dates(plan, D(first), D(last))]

    def test_a_month_end_stays_at_the_month_end(self):
        self.assertEqual(self.days(plan(first_on=D('2026-12-31')), '2027-01-01', '2027-04-30'), ['2027-01-31', '2027-02-28', '2027-03-31', '2027-04-30'])

    def test_pay_on_the_last_working_day(self):
        self.assertEqual(self.days(plan(first_on=D('2026-12-31'), weekend='before'), '2026-12-25', '2027-05-31'),
                         ['2026-12-31', '2027-01-29', '2027-02-26', '2027-03-31', '2027-04-30', '2027-05-31'])

    def test_a_weekend_bill_can_wait_for_monday(self):
        self.assertEqual(self.days(plan(first_on=D('2027-01-10'), every='once', weekend='after'), '2027-01-01', '2027-01-31'), ['2027-01-11'])

    def test_other_steps_and_the_last_one(self):
        self.assertEqual(self.days(plan(every='quarter', last_on=D('2027-06-05')), '2026-12-01', '2027-12-31'), ['2026-12-05', '2027-03-05', '2027-06-05'])
        self.assertEqual(self.days(plan(every='year', first_on=D('2024-02-29')), '2026-01-01', '2028-12-31'), ['2026-02-28', '2027-02-28', '2028-02-29'])
        self.assertEqual(self.days(plan(every='week'), '2026-12-10', '2026-12-26'), ['2026-12-12', '2026-12-19', '2026-12-26'])


class Coming(unittest.TestCase):
    today = D('2026-12-23')

    def items(self, plans, marks=None, seen=(), days=30):
        return ahead.upcoming(plans, marks or {}, seen, self.today, days)

    def test_late_ones_are_asked_but_not_ones_from_before_they_were_typed(self):
        late = plan(first_on=D('2026-11-20'), created_on=D('2026-12-10'))
        self.assertEqual([(str(i['day']), i['late']) for i in self.items([late])], [('2026-12-20', True), ('2027-01-20', False)])

    def test_a_payment_seen_in_the_ledger_answers_once(self):
        two = [plan(id='p', first_on=D('2026-12-22')), plan(id='q', name='Water', first_on=D('2026-12-22'))]
        seen = [dict(id='e', account_id='a', paise=-1010, day=D('2026-12-21'))]
        self.assertEqual(sorted(i['state'] for i in self.items(two, seen=seen, days=10)), ['open', 'seen'])
        for other in (dict(paise=1000), dict(paise=-1200), dict(account_id='b'), dict(day=D('2026-12-05'))):
            self.assertEqual([i['state'] for i in self.items(two[:1], seen=[seen[0] | other], days=10)], ['open'], other)

    def test_one_time_can_change_amount_and_day(self):
        mark = {('p', D('2027-01-05')): dict(state='open', paise=700, day=D('2027-01-08'), marked_at=None)}
        item, = self.items([plan(careful_paise=1500, first_on=D('2027-01-05'))], mark, days=20)
        self.assertEqual((item['paise'], item['careful'], str(item['day']), str(item['due_on'])), (700, 700, '2027-01-08', '2027-01-05'))

    def test_the_two_lines(self):
        plans = [plan(id='pay', kind='in', paise=5000, careful_paise=4000, every='once', first_on=D('2026-12-25')),
                 plan(id='rent', paise=9000, careful_paise=9500, every='once', first_on=D('2026-12-25')),
                 plan(id='late', kind='in', paise=300, every='once', first_on=D('2026-12-20')),
                 plan(id='food', kind='everyday', paise=3100)]
        points = ahead.line(account(), self.items(plans), plans, self.today, 3)
        self.assertEqual([p['likely'] for p in points], [10300, 10200, 6100, 6000])
        # Bills leave before pay arrives, and late money is not counted on.
        self.assertEqual([p['careful'] for p in points], [10000, 9900, 300, 4200])
        view = ahead.summary(points, 5000)
        self.assertEqual((str(view['lowest']['day']), view['lowest']['paise'], str(view['short_on']), view['short_by']), ('2026-12-25', 300, '2026-12-25', 4700))

    def test_only_the_first_dip_sets_what_is_needed_now(self):
        days = [dict(day=self.today + timedelta(days=n), likely=0, careful=value) for n, value in enumerate((9000, 4000, 4500, 8000, 1000))]
        view = ahead.summary(days, 5000)
        self.assertEqual((view['short_by'], str(view['short_on']), view['dip']['paise'], view['lowest']['paise']), (1000, '2026-12-24', 4000, 1000))

    def test_a_move_leaves_one_account_and_reaches_the_other(self):
        move = [plan(kind='move', to_account_id='b', every='once', first_on=D('2026-12-24'))]
        ends = [ahead.line(account(id=which), self.items(move), move, self.today, 2)[-1]['careful'] for which in 'ab']
        self.assertEqual(ends, [9000, 11000])

    def test_a_ticked_payment_moves_a_typed_balance_once(self):
        def paid(day, hour=13):
            return self.items([plan(every='once', first_on=D('2026-12-21'))], {('p', D('2026-12-21')): dict(
                state='paid', paise=None, day=D(day), marked_at=datetime(2026, 12, 22, hour, tzinfo=timezone.utc))})
        self.assertEqual(ahead.paid_by_hand(paid('2026-12-21'), account()), -1000)
        self.assertEqual(ahead.paid_by_hand(paid('2026-12-19'), account()), 0)
        self.assertEqual(ahead.paid_by_hand(paid('2026-12-21'), account(followed=True)), 0)
        typed_later = account(counted_on=D('2026-12-22'), counted_at=datetime(2026, 12, 22, 18, tzinfo=timezone.utc))
        self.assertEqual(ahead.paid_by_hand(paid('2026-12-22'), typed_later), 0)


class Limits(unittest.TestCase):
    def left(self, paise, every, spent, today):
        return ahead.left(dict(paise=paise, every=every), {D(day): amount for day, amount in spent.items()}, D(today))

    def test_a_week_is_monday_to_sunday(self):
        view = self.left(1000, 'week', {'2027-01-10': 900, '2027-01-11': 200, '2027-01-17': 100}, '2027-01-13')
        self.assertEqual((view['left'], view['following'], view['state'], str(view['last'])), (700, 1000, 'fine', '2027-01-17'))
        self.assertEqual([w['paise'] for w in view['weeks']], [0, 0, 0, 900])

    def test_a_heavy_week_makes_the_next_one_smaller(self):
        # January 2027 starts on a Friday: three days, then four full weeks.
        self.assertEqual(self.left(3100, 'month', {}, '2027-01-02')['share'], 300)
        view = self.left(3100, 'month', {'2027-01-02': 700, '2027-01-05': 900}, '2027-01-06')
        self.assertEqual((view['share'], view['left'], view['state'], view['following']), (600, -300, 'over', 500))

    def test_nothing_left_in_the_month(self):
        view = self.left(1000, 'month', {'2027-01-03': 1500}, '2027-01-20')
        self.assertEqual((view['share'], view['left'], view['following'], view['state']), (0, 0, 0, 'fine'))

    def test_the_last_days_of_a_month_look_to_the_next(self):
        view = self.left(2800, 'month', {}, '2027-01-31')
        self.assertEqual((str(view['last']), view['following']), ('2027-01-31', 700))

    def test_a_yearly_pot(self):
        view = self.left(36500, 'year', {'2027-01-10': 5000}, '2027-01-31')
        self.assertEqual((view['left'], view['even'], view['state']), (31500, 3100, 'fine'))
        self.assertEqual(self.left(36500, 'year', {'2027-01-10': 7000}, '2027-01-31')['state'], 'close')
        self.assertEqual(self.left(36500, 'year', {'2027-01-10': 37000}, '2027-01-31')['state'], 'over')


class Quiet(unittest.TestCase):
    def test_only_an_unusual_silence(self):
        today = D('2027-02-01')
        busy = [today - timedelta(days=n) for n in range(12, 40, 4)]
        self.assertEqual([(r['days'], r['usual']) for r in ahead.quiet([dict(name='Card', days=busy)], today)], [(12, 4)])
        self.assertEqual(ahead.quiet([dict(name='Card', days=busy[:3]), dict(name='Bank', days=[*busy, today - timedelta(days=5)])], today), [])
