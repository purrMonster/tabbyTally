"""Payments explained by a shop's email or by the other side of a transfer. When it is not clear, nothing happens."""
from datetime import datetime, timedelta
from unittest import mock

from tabby_ledger import books, database, matching, people, shops, worker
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

    def test_unclear_cases_stay_to_sort(self):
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

    def test_another_person_is_never_matched(self):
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

    def test_a_payment_service_gives_the_shop_in_the_subject(self):
        email = dict(capture_status='captured', subject='Payment successful for Blue Lamp', text_body='Amount paid ₹300.00', html_body='')
        self.assertEqual(shops.read(email, 'no-reply@razorpay.com', 'Payments'), ('Blue Lamp', 'carrier', [30000]))
