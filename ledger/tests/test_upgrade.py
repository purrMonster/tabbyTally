"""An update must not break what is there, and must bring its fixes to it. The database here starts as 0.1.0 left it."""
from datetime import datetime
from unittest import mock

from tabby_ledger import books, database, matching, people, pings, worker
from .support import IST, DatabaseCase, card, mail, upi

NOON = datetime(2026, 12, 6, 12, 0, tzinfo=IST)
ORIGINAL = 6  # 0.1.0 ended with this migration


class Upgrade(DatabaseCase):
    @classmethod
    def upgrade(cls, db):
        with mock.patch.object(database, 'migrations', return_value=database.migrations()[:ORIGINAL]):
            database.migrate(db)

    def old_results(self):
        """One payment that was entered, two that wait for an unknown card, one the person set aside."""
        paid, *waiting, refused = (self.receive(raw) for raw in (
            mail(*upi()), mail(*card(last4='8888')), mail(*card(last4='8888', at='15:00:00')), mail(*card(last4='9999'))))
        account = self.accounts[self.asha, '1111']
        event = dict(kind='purchase', bank='HDFC Bank', product='account', last4='1111', minor=45000, currency='INR', direction='debit',
                     day='2026-12-05', moment=None, payee='SHOP ONE', reference='600000000001')
        with self.db.transaction():
            entry = books.write(self.db, self.asha, event, account, source='email', actor='rules', note='mine')
        books.add_evidence(self.db, self.asha, entry, paid, account, event, 'rule')
        for email, result, reason, by, suggestion in ((paid, 'entry', 'rule', 'rules', None), (refused, 'set_aside', 'not_a_payment', 'person', None),
                                                      *((e, 'needs_look', 'account_not_known', 'rules', '{"last4":"8888"}') for e in waiting)):
            self.db.execute("""INSERT INTO ledger.email_results(email_id,person_id,result,reason,decided_by,suggestion,rules_version)
                VALUES (%s,%s,%s,%s,%s,%s,'old')""", (email, self.asha, result, reason, by, suggestion))
        self.db.execute("""UPDATE imap_receiver.mailboxes SET uid_validity=1,last_uid=4,initialized_at=now(),last_scan_at=now()""")
        return entry, waiting, refused

    def test_what_was_there_stays_and_gets_the_fixes(self):
        entry, waiting, refused = self.old_results()
        tables = ('ledger.entries', 'ledger.postings', 'ledger.evidence', 'ledger.accounts', 'ledger.audit', 'imap_receiver.emails', 'mailroom.logins')
        dump = lambda: {t: self.db.execute(f'SELECT to_jsonb(t) AS row FROM {t} t ORDER BY t::text').fetchall() for t in tables}
        before = dump()
        super().upgrade(self.db)
        for table, rows in dump().items():
            self.assertEqual([{k: v for k, v in r['row'].items() if k != 'added_by'} for r in rows], [r['row'] for r in before[table]], table)
        with database.acting_as(self.db, self.asha):
            box = self.db.execute('SELECT * FROM mailroom.my_mailboxes').fetchone()
        # Not counted yet, and nothing made up. The reader counts it at its next start: see test_mailroom.
        self.assertEqual((box['checked'], box['stored'], box['filed'], box['payments'], box['asking']), (None, 4, 4, 1, 2))
        service = self.role('worker')
        worker.catch_up(service)
        worker.once(service)
        self.assertEqual([self.result(e)['result'] for e in waiting], ['entry', 'entry'])
        self.assertEqual(self.result(refused)['reason'], 'not_a_payment')
        added = self.db.execute("SELECT name FROM ledger.accounts WHERE added_by='email'").fetchall()
        self.assertEqual(added, [{'name': 'HDFC Bank card 8888'}])
        self.assertEqual(self.db.execute('SELECT note FROM ledger.entries WHERE id=%s', (entry,)).fetchone()['note'], 'mine')
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
        # A payment from before can be split, and nothing is shared until somebody does it.
        self.assertEqual((self.count('ledger.splits'), self.count('ledger.guests'), self.count('ledger.settlements')), (0, 0, 0))
        # Nobody is written to about payments from before, and nothing at all goes out until somebody switches it on.
        self.assertEqual([self.count('ledger.' + t) for t in ('bills', 'asks', 'ping_settings', 'pings', 'limit_pings')], [0] * 5)
        with mock.patch.multiple(pings, URL='http://127.0.0.1:1', USER='bot', PASSWORD='x'):
            self.db.execute('INSERT INTO ledger.ping_settings(person_id,bills,limits) VALUES (%s,true,true)', (self.asha,))
            pings.look(service, NOON)
        self.assertEqual(self.count('ledger.pings'), 0)
        # Running the set-up again, as every start does, changes nothing.
        self.assertEqual(database.migrate(self.db), 0)
        # A mailbox from before can be purged like any other.
        with database.acting_as(self.db, self.asha):
            self.assertEqual(self.db.execute('SELECT * FROM mailroom.purge_size(%s)', (self.box[self.asha],)).fetchone(), {'emails': 4, 'payments': 3, 'bills': 0})


class NeverSorted(DatabaseCase):
    def test_payments_that_were_never_sorted_are_sorted_after_the_update(self):
        """People added before 0.6.1 had no category at all, so everything they spent stayed in To sort."""
        self.db.execute("INSERT INTO ledger.categories(name,kind,person_id) VALUES ('My own','spending',%s)", (self.ravi,))
        service = self.role('worker')
        for raw in (mail(*upi(payee='swiggy.stores@okbank (SWIGGY)')), mail(*upi('80.00', ref='600000000002'))):
            self.receive(raw)
        worker.once(service)
        self.db.execute('UPDATE imap_receiver.mailboxes SET uid_validity=1,last_uid=4,initialized_at=now(),last_scan_at=now()')
        categories = lambda person: {r['name'] for r in self.db.execute('SELECT name FROM ledger.categories WHERE person_id=%s', (person,)).fetchall()}
        sorting = lambda: {r['name'] for r in self.db.execute('SELECT c.name FROM ledger.postings p JOIN ledger.categories c ON c.id=p.category_id').fetchall()}
        self.assertEqual((categories(self.asha), sorting()), (set(), {'To sort'}))
        people.start_categories(self.db)
        self.assertEqual((categories(self.asha), categories(self.ravi)), (set(people.STARTING), {'My own'}))  # somebody with their own list keeps it
        self.assertEqual(matching.run(service, NOON), {'names': 1})
        self.assertEqual(sorting(), {'To sort', 'Eating out'})
        self.assertIsNone(self.db.execute('SELECT ledger.audit_break() AS broken').fetchone()['broken'])
