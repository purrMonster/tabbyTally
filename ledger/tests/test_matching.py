"""Payments explained by a shop's email or by the other side of a transfer. When it is not clear, nothing happens."""
from datetime import datetime, timedelta
from unittest import mock

from tabby_ledger import books, database, matching, people, shops, worker
from tabby_ledger.words import noted
from .support import IST, card, mail, upi
from .test_api import WebCase


def order(amount='450.00', *, sender='noreply@swiggy.in', name='Swiggy', when=datetime(2026, 12, 5, 14, 5, tzinfo=IST), subject='Your order is delivered',
          body=None, passed=True):
    host = sender.partition('@')[2]
    checks = f'purelymail.com; dkim={"pass" if passed else "fail"} header.d={host}; dmarc={"pass" if passed else "fail"} header.from={host}'
    return mail(subject, body or f'Thanks for your order.\nItem total Rs. 900.00\nDiscount Rs. 500.00\nDelivery fee Rs. 50.00\nOrder Total: Rs. {amount}', sender=sender,
                name=name, when=when, checks=checks)


def credited(amount='450.00', last4='5555', ref='600000000009', when=datetime(2026, 12, 5, 14, 4, tzinfo=IST)):
    return mail('View: Account update for your HDFC Bank A/c', f'Dear Customer,\nRs. {amount} has been successfully credited to your HDFC Bank account ending in {last4}.\n'
                f'Transaction Details:\na. Date: 05-12-26\nb. Sender: me@okbank\nc. UPI Reference No.: {ref}', when=when)


READ = 'UPDATE imap_receiver.mailboxes SET uid_validity=1,last_uid=0,initialized_at=now()'
SHOP = dict(payee='swiggy.stores@okbank (SWIGGY)')


class Matching(WebCase):
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        self.eating = self.asha_app.post('/api/categories', json={'name': 'Eating out', 'kind': 'spending'}).json()['id']

    def match(self, *mails, person=None):
        ids = self.file(*mails, person=person)
        found = matching.run(self.worker)
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        return ids, found

    def shown(self):
        return [(e['payee'], e['category']) for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries']]

    def one(self):
        return self.asha_app.get('/api/entries/' + self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']).json()

    def test_a_payment_is_named_and_sorted_by_its_order(self):
        ids, found = self.match(mail(*upi(**SHOP)), order())
        self.assertEqual((found, self.shown()), ({'receipts': 1}, [('Swiggy', 'Eating out')]))
        detail = self.one()
        self.assertEqual([(p['email_id'], p.get('shop')) for p in detail['proof']], [(ids[0], None), (ids[1], 'Swiggy')])
        self.assertEqual((detail['history'][-1]['actor'], detail['history'][-1]['action']), ('rules', 'entry_matched'))
        self.assertEqual(sum(l['paise'] for l in detail['lines']), 0)
        self.assertEqual(matching.run(self.worker), {})

    def test_the_order_may_be_read_first_and_from_another_mailbox(self):
        with database.acting_as(self.db, self.asha):
            other = self.db.execute("SELECT mailroom.add_mailbox('imap.purelymail.com',993,'all@example.test','INBOX','x'::bytea,'2026-12-01') AS id").fetchone()['id']
        self.db.execute(READ)
        with mock.patch.dict(self.box, {self.asha: other}):
            self.match(order())
        self.assertEqual(self.match(mail(*upi(**SHOP)))[1], {'receipts': 1})
        self.assertEqual(self.shown(), [('Swiggy', 'Eating out')])

    def test_nothing_is_matched_while_mail_is_still_being_read(self):
        self.db.execute('UPDATE mailroom.mailboxes SET waiting=10 WHERE person_id=%s', (self.asha,))
        self.assertEqual(self.match(mail(*upi(**SHOP)), order())[1], {})
        self.db.execute('UPDATE mailroom.mailboxes SET waiting=0')
        self.assertEqual(matching.run(self.worker), {'receipts': 1})

    def test_a_sender_switched_off_does_not_hold_matching_up(self):
        with database.acting_as(self.db, self.asha):
            for allowed in (True, False):
                self.db.execute("SELECT mailroom.set_sender('pixels.example','Pixel Prints',%s)", (allowed,))
        self.db.execute("INSERT INTO mailroom.look_backs(mailbox_id,sender_id) SELECT %s,id FROM mailroom.senders WHERE pattern='pixels.example'", (self.box[self.asha],))
        self.assertEqual(self.match(mail(*upi(**SHOP)), order())[1], {'receipts': 1})

    def test_a_driver_is_matched_only_at_the_same_moment(self):
        ride = lambda minutes: order('212.00', sender='noreply@uber.com', name='Uber Receipts', subject='Your trip', body='Total ₹212.00',
                                     when=datetime(2026, 12, 5, 14, 3, tzinfo=IST) + timedelta(minutes=minutes))
        paid = mail(*upi('212.00', 'someone@okbank (A DRIVER)'))
        self.assertEqual(self.match(paid, ride(180))[1], {})
        self.assertEqual(self.match(ride(4))[1], {'receipts': 1})
        self.assertEqual(self.shown(), [('Uber', 'To sort')])  # no category of theirs fits a ride

    @mock.patch.object(matching, 'sort_named', return_value=0)  # about the emails alone
    def test_unclear_cases_stay_to_sort(self, _):
        for name, mails in {
            'two payments, one order': [mail(*upi(**SHOP)), mail(*upi(ref='600000000002', **SHOP)), order()],
            'another amount': [mail(*upi(**SHOP)), order('451.00')],
            'only the price of an item': [mail(*upi('900.00', **SHOP)), order()],
            'two shops at once': [mail(*upi()), order(), order(sender='orders@zomato.com', name='Zomato')],
            'the bank names another shop': [mail(*upi(payee='zomato@okbank (ZOMATO)')), order()],
            'a week later': [mail(*upi(**SHOP)), order(when=datetime(2026, 12, 13, tzinfo=IST))],
            'a cancelled order': [mail(*upi(**SHOP)), order(subject='Your order was cancelled')],
            'a fake shop email': [mail(*upi(**SHOP)), order(passed=False)],
            'an offer': [mail(*upi(**SHOP)), order(subject='A treat', body='Flat Rs. 450 off on your next order')],
        }.items():
            with self.subTest(name):
                self.db.execute('TRUNCATE ledger.entries,ledger.email_results,ledger.receipts,ledger.payees,imap_receiver.emails CASCADE')
                self.assertEqual(self.match(*mails)[1], {})
                self.assertEqual({category for _, category in self.shown()}, {'To sort'})

    @mock.patch.object(matching, 'sort_named', return_value=0)  # about the emails alone
    def test_another_person_is_never_matched(self, _):
        self.file(mail(*upi(**SHOP)))
        self.assertEqual(self.match(order(), person=self.ravi)[1], {})

    def test_a_choice_by_the_person_stays(self):
        self.file(mail(*upi(**SHOP)))
        entry = self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']
        self.asha_app.post('/api/categories', json={'name': 'Gifts', 'kind': 'spending'})
        self.assertEqual(self.asha_app.patch('/api/entries/' + entry, json={'payee': 'Cake for Ravi', 'category_id': self.category('Gifts')}).status_code, 200)
        self.assertEqual(self.match(order())[1], {'receipts': 1})
        self.assertEqual(self.shown(), [('Cake for Ravi', 'Gifts')])
        self.assertEqual(len(self.one()['proof']), 2)

    def test_the_wrong_email_can_be_taken_off(self):
        ids, _ = self.match(mail(*upi(**SHOP)), order())
        entry = self.one()['entry']['id']
        path = f'/api/entries/{entry}/not-this-email'
        self.assertEqual(self.ravi_app.post(path, json={'email_id': ids[1]}).status_code, 400)
        self.assertEqual(self.asha_app.post(path, json={'email_id': ids[1]}).status_code, 200)
        self.assertEqual([c for _, c in self.shown()], ['To sort'])
        self.assertEqual((matching.run(self.worker), len(self.one()['proof'])), ({}, 1))

    def test_a_shop_without_a_category_is_sorted_once_the_person_chose_one(self):
        shop = dict(sender='orders@pixels.example', name='Pixel Prints')
        with database.acting_as(self.db, self.asha):
            self.db.execute("SELECT mailroom.set_sender('pixels.example','Pixel Prints',true)")
        paid = mail(*upi(payee='pixel.prints@okbank (PIXEL PRINTS)')), order(**shop)
        self.assertEqual(self.match(*paid)[1], {})  # its earlier emails are still being fetched
        self.db.execute('UPDATE mailroom.look_backs SET done_at=now()')
        self.assertEqual(matching.run(self.worker), {'receipts': 1})
        self.assertEqual(self.shown(), [('Pixel Prints', 'To sort')])
        self.db.execute("UPDATE ledger.payees SET category_id=%s WHERE name='Pixel Prints'", (self.eating,))
        self.assertEqual(matching.run(self.worker), {'receipts': 1})
        self.assertEqual(self.shown(), [('Pixel Prints', 'Eating out')])

    def test_a_transfer_between_own_accounts(self):
        self.assertEqual(self.match(mail(*upi(payee='me@okbank (ASHA)', ref='600000000009')), credited())[1], {'moves': 1})
        self.assertEqual({c for _, c in self.shown()}, {books.MOVES})
        detail = self.one()
        self.assertEqual(abs(detail['move']['paise']), 45000)
        self.assertEqual(self.ravi_app.post(f"/api/entries/{detail['entry']['id']}/not-a-transfer").status_code, 400)
        self.assertEqual(self.asha_app.post(f"/api/entries/{detail['entry']['id']}/not-a-transfer").status_code, 200)
        self.assertEqual({c for _, c in self.shown()}, {'To sort', 'Money in, to sort'})
        self.assertEqual(matching.run(self.worker), {})

    def test_equal_amounts_with_different_references_are_not_a_transfer(self):
        self.assertEqual(self.match(mail(*upi(ref='600000000001')), credited(ref='600000000002'))[1], {})

    def test_a_second_order_for_another_shop_does_not_join(self):
        self.match(mail(*upi(**SHOP)), order())
        self.assertEqual(self.match(order(sender='orders@zomato.com', name='Zomato'))[1], {})

    def test_a_purge_and_a_deleted_account_take_the_links_along(self):
        self.match(mail(*upi(**SHOP)), order(), mail(*upi('70.00', 'me@okbank (ASHA)', ref='600000000009')), credited('70.00'))
        self.assertEqual((self.count('ledger.receipts'), self.count('ledger.own_moves')), (1, 1))
        with database.acting_as(self.db, self.asha):
            self.db.execute('SELECT mailroom.purge(%s)', (self.box[self.asha],))
        self.assertEqual([self.count(t) for t in ('ledger.receipts', 'ledger.own_moves', 'ledger.entries')], [0, 0, 0])

    def test_people_from_before_get_the_shops_and_their_older_emails(self):
        self.db.execute("DELETE FROM mailroom.senders WHERE pattern IN ('swiggy.in','zomato.com')")
        self.db.execute("INSERT INTO mailroom.senders(person_id,pattern,name,allowed) VALUES (%s,'zomato.com','Mine',false)", (self.asha,))
        self.db.execute('DELETE FROM mailroom.look_backs')
        people.add_new_senders(self.db)
        people.add_new_senders(self.db)
        self.assertEqual(self.db.execute("SELECT name,allowed FROM mailroom.senders WHERE pattern='zomato.com' AND person_id=%s", (self.asha,)).fetchall(),
                         [dict(name='Mine', allowed=False)])
        backs = self.db.execute("SELECT s.pattern FROM mailroom.look_backs b JOIN mailroom.senders s ON s.id=b.sender_id WHERE s.person_id=%s", (self.asha,)).fetchall()
        self.assertEqual([b['pattern'] for b in backs], ['swiggy.in'])
        self.assertEqual(self.db.execute("SELECT count(DISTINCT person_id) AS n FROM mailroom.senders WHERE pattern='swiggy.in'").fetchone()['n'], 2)

    def test_shop_emails_read_by_the_version_before_are_read_again(self):
        ids = self.file(order(), mail(*upi(**SHOP)))
        self.db.execute('DELETE FROM ledger.receipts')
        self.db.execute("UPDATE ledger.email_results SET result='needs_look',reason='format_not_known',rules_version='reading-v1+x' WHERE email_id=%s", (ids[0],))
        worker.catch_up(self.worker)
        worker.once(self.worker)
        self.assertEqual((matching.run(self.worker), self.shown()), ({'receipts': 1}, [('Swiggy', 'Eating out')]))
        self.assertEqual(self.result(ids[0])['reason'], 'receipt')
        self.assertEqual(self.count('ledger.entries'), 1)


class Amounts(WebCase):
    def test_what_was_paid(self):
        for text, wanted in (('Order Total: Rs. 1,234.50', [123450]), ('Item total ₹900\nGrand Total ₹450', [45000]), ('Total savings: Rs. 80\nTotal paid ₹20', [2000]),
                             ('Sub total ₹90\nTotal\n₹100.00', [10000]), ('Your receipt\n₹99', [9900]), ('Your receipt\n₹99\n₹98', []), ('Total 450', [])):
            self.assertEqual(shops.totals(text), wanted, text)

    def test_receipts_of_airtel_apple_and_payu(self):
        read = lambda sender, name, subject, body: shops.read(dict(capture_status='captured', subject=subject, text_body=body, html_body=''), sender, name)
        self.assertEqual(read('update@airtel.com', 'Airtel', "Here's your Airtel payment receipt!", 'We have received a payment of Rs 412.50 for your Bill Payment. Please find the payment receipt attached.'), ('Airtel', 'bills', [41250]))
        apple = 'Tax invoice\nSample Cloud\n%s\n₹118.00\nSubtotal\n₹100.00\nSGST charged at 9%%\n₹9.00\nCGST charged at 9%%\n₹9.00\nasha@okbank\n₹118.00'
        self.assertEqual(read('no_reply@email.apple.com', 'Apple', 'Your receipt from Apple.', apple % 'App Store'), ('Apple', 'subscriptions', [11800]))
        self.assertEqual(read('no_reply@email.apple.com', 'Apple', 'Your invoice from Apple.', apple % 'A cable'), ('Apple', 'shopping', [11800]))
        self.assertIsNone(read('store@email.apple.com', 'Apple', 'Your receipt from Apple Sample Road', 'Thank you for shopping at the Apple Store.'))
        for name in ('PayU', 'PayU Payment Update'):
            self.assertEqual(read('payment-report@payu.in', name, 'Your Order at Blue Lamp Pvt Ltd is successful', 'Rs. 300.00 Paid to Blue Lamp Pvt Ltd\nvia upi on 05 Dec 2026 02:03 PM\nBank Reference Number\n600000000001'),
                             ('Blue Lamp Pvt Ltd', 'carrier', [30000]))

    def test_a_payment_service_gives_the_shop_in_the_subject(self):
        email = dict(capture_status='captured', subject='Payment successful for Blue Lamp', text_body='Amount paid ₹300.00', html_body='')
        self.assertEqual(shops.read(email, 'no-reply@razorpay.com', 'Payments'), ('Blue Lamp', 'carrier', [30000]))


class Starting(WebCase):
    """Somebody who was only added, as on a new installation, and what the bank's own words are enough for."""
    def setUp(self):
        super().setUp()
        self.worker = self.role('worker')
        self.db.execute(READ)
        people.start_categories(self.db)

    def run_later(self, hours=4):
        found = matching.run(self.worker, datetime(2026, 12, 5, 14, 3, tzinfo=IST) + timedelta(hours=hours))
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        return found

    def shown(self):
        return sorted((e['payee'], e['category']) for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries'])

    def first(self):
        return self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']

    def test_every_kind_of_shop_has_exactly_one_starting_category(self):
        # Except subscriptions: those are for people who made such a category themselves.
        for kind in shops.KINDS.keys() - {'subscriptions'}:
            self.assertIsNotNone(matching.fitting_category(self.db, self.asha, None, kind), kind)
        self.assertIsNotNone(books.loans(self.db, self.asha))

    def test_somebody_new_gets_categories_and_an_order_is_sorted(self):
        new = people.add(self.db, 'meera')
        names = lambda: [r['name'] for r in self.db.execute('SELECT name FROM ledger.categories WHERE person_id=%s ORDER BY name', (new,)).fetchall()]
        self.assertEqual(names(), sorted(people.STARTING))
        people.start_categories(self.db)
        self.assertEqual(names(), sorted(people.STARTING))
        self.file(mail(*upi(**SHOP)), order())
        self.assertEqual(self.run_later(), {'receipts': 1})
        self.assertEqual(self.shown(), [('Swiggy', 'Eating out')])

    def test_the_banks_name_for_a_shop_is_enough_without_an_email(self):
        self.file(mail(*upi(**SHOP)))
        self.assertEqual((self.run_later(1), self.shown()), ({}, [('SWIGGY', 'To sort')]))  # its order email may still come
        self.assertEqual((self.run_later(), self.shown()), ({'names': 1}, [('Swiggy', 'Eating out')]))
        self.assertEqual(self.run_later(), {})

    def test_a_remembered_name_also_sorts_the_earlier_payments(self):
        self.file(mail(*upi()), mail(*upi('90.00', ref='600000000002')), mail(*upi('70.00', 'other@okbank (OTHER)', ref='600000000003')))
        health = self.category('Health')
        one = next(e['id'] for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries'] if e['paise'] == -45000)
        self.asha_app.patch('/api/entries/' + one, json={'payee': 'Corner shop', 'category_id': health, 'remember': True})
        self.assertEqual(self.run_later(1), {'names': 1})
        self.assertEqual(self.shown(), [('Corner shop', 'Health'), ('Corner shop', 'Health'), ('OTHER', 'To sort')])

    def test_what_a_person_put_back_stays_there(self):
        ids = self.file(mail(*upi(**SHOP)), order())
        self.run_later()
        entry = self.first()
        self.asha_app.post(f'/api/entries/{entry}/not-this-email', json={'email_id': ids[1]})
        self.assertEqual((self.run_later(), [c for _, c in self.shown()]), ({}, ['To sort']))
        self.db.execute('TRUNCATE ledger.entries,ledger.email_results,ledger.receipts,ledger.payees,imap_receiver.emails CASCADE')
        self.file(mail(*upi(**SHOP)))
        self.run_later()
        self.asha_app.patch('/api/entries/' + self.first(), json={'category_id': self.category('To sort')})
        self.assertEqual((self.run_later(), [c for _, c in self.shown()]), ({}, ['To sort']))

    def write(self, note, paise=-45000, **more):
        """What the entry sheet sends: the note, with everything else as it was."""
        entry = next(e for e in self.asha_app.get('/api/entries?month=2026-12').json()['entries'] if e['paise'] == paise)
        sent = self.asha_app.patch('/api/entries/' + entry['id'], json=dict(payee=entry['payee'], category_id=entry['category_id'], note=note, remember=True) | more)
        self.assertEqual(sent.status_code, 200, sent.text)
        return entry['id']

    def test_a_note_sorts_the_payment_and_the_payee_from_then_on(self):
        self.file(mail(*upi(payee='ravi.k@okbank (RAVI K)')), mail(*upi('90.00', 'ravi.k@okbank (RAVI K)', ref='600000000002')))
        entry = self.write('Milk for December')
        self.assertEqual((self.run_later(0), self.shown()), ({'names': 2}, [('RAVI K', 'Groceries')] * 2))
        last = self.asha_app.get('/api/entries/' + entry).json()['history'][-1]
        self.assertEqual((last['action'], last['detail']['by_note'], last['detail']['remembered']), ('entry_sorted', True, True))
        self.file(mail(*upi('70.00', 'ravi.k@okbank (RAVI K)', ref='600000000003')))
        self.assertEqual(self.shown(), [('RAVI K', 'Groceries')] * 3)  # at once, without another note

    def test_a_note_from_an_older_version_counts_too(self):
        self.file(mail(*upi(payee='ravi.k@okbank (RAVI K)')), mail(*upi('90.00', 'ravi.k@okaxis (RAVI K)', ref='600000000002')))
        self.write('dinner', category_id=None, payee=None, remember=False)
        self.assertEqual(self.run_later(0), {'names': 1})
        # Somebody else with the same name is not that payee.
        self.assertEqual(self.shown(), [('RAVI K', 'Eating out'), ('RAVI K', 'To sort')])

    def test_a_note_may_name_a_category_and_its_own_words_come_first(self):
        self.asha_app.post('/api/categories', json={'name': 'Football', 'kind': 'spending'})
        self.file(mail(*upi(payee='ravi.k@okbank (RAVI K)')), mail(*upi('90.00', 'ravi.k@okbank (RAVI K)', day='04-12-26', ref='600000000002')))
        self.write('football, and lunch after')
        self.write('petrol for the trip, health check', -9000)
        self.run_later(0)
        self.assertEqual(self.shown(), [('RAVI K', 'Football'), ('RAVI K', 'Health')])
        # With several notes at once the newest payment teaches, and what is learned stays: one odd payment does not change where the payee goes.
        self.file(mail(*upi('70.00', 'ravi.k@okbank (RAVI K)', ref='600000000003')))
        self.assertEqual(sorted(c for _, c in self.shown()), ['Football', 'Football', 'Health'])

    def test_a_note_that_does_not_say_leaves_it_to_the_person(self):
        self.file(mail(*upi()), mail(*upi('90.00', 'b@okbank (B SHOP)', ref='600000000002')), mail(*upi('70.00', 'c@okbank (C SHOP)', ref='600000000003')))
        self.write('as agreed')
        self.write('lunch and medicine', -9000)
        self.write('diesel', -7000)  # there is no category for fuel yet
        self.assertEqual(self.run_later(0), {})
        self.assertEqual({c for _, c in self.shown()}, {'To sort'})
        self.asha_app.post('/api/categories', json={'name': 'Fuel', 'kind': 'spending'})
        self.assertEqual(self.run_later(0), {'names': 1})

    def test_a_note_does_not_undo_what_a_person_chose(self):
        self.file(mail(*upi()))
        entry = self.write('lunch', category_id=self.category('Health'))
        self.assertEqual((self.run_later(0), self.shown()), ({}, [('SHOP ONE', 'Health')]))
        self.asha_app.patch('/api/entries/' + entry, json={'category_id': self.category('To sort')})
        self.assertEqual((self.run_later(0), self.shown()), ({}, [('SHOP ONE', 'To sort')]))

    def test_what_notes_say(self):
        for note, place in {'milk': 'groceries', 'Lunch with team': 'eating', 'maid, December': 'home', 'phone bill': 'bills', 'haircut': 'care', 'cab + metro': 'rides',
                            'milkshake': None, 'milk and medicine': None, 'loan to a friend': None, '': None}.items():
            self.assertEqual(noted(note), place, note)

    def test_only_a_name_that_is_surely_the_shop_counts(self):
        for said, shop in {'SWIGGY': 'Swiggy', 'Swiggy Instamart': 'Swiggy Instamart', 'BUNDL TECHNOLOGIES': 'Swiggy', 'UBER INDIA SYSTEMS': 'Uber', 'zeptonow': 'Zepto',
                           'OLACABS': 'Ola', 'AMAZON PAY INDIA': 'Amazon', 'WWW SWIGGY IN': 'Swiggy', 'APOLLO PHARMACY': 'Apollo', 'IRCTC UTS': 'IRCTC', 'TATA 1MG': 'Tata 1mg',
                           'COLABA STORES': None, 'CHOLA FINANCE': None, 'KUBERA TRADERS': None, 'DISTRICT CLUB': None, 'APOLLO TYRES': None, 'SWIGGY AND ZOMATO': None,
                           'A DRIVER': None, '': None}.items():
            found = shops.said_by_bank(said)
            self.assertEqual(found and found[0], shop, said)
