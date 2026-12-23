"""Any number of people and groups: who sees what, the script that adds them, and the upgrade from the first version."""
import io
import os
from types import SimpleNamespace
from unittest import mock

import psycopg
from psycopg import sql
from src import migrate as reader_migrate
from tabby_ledger import cli, database, people, private_import
from .support import DatabaseCase, mail, upi
from .test_api import PASSWORD, WebCase


def groups_seed(*names):
    return dict(people=[dict(name='Asha', payees=[dict(name='Shop One', category='Groceries')]), dict(name='Ravi')],
                groups=[dict(name=n, people=['Asha', 'Ravi'], categories=[dict(name='Groceries', kind='spending'), dict(name='Pets', kind='spending')]) for n in names])


class Pages(WebCase):
    def names(self, app):
        return {c['name'] for c in app.get('/api/lists').json()['categories']}

    def make(self, app, name, *invited):
        group = app.post('/api/groups', json={'name': name}).json()['id']
        for browser, username in invited:
            self.assertEqual(app.post(f'/api/groups/{group}/people', json={'username': username}).status_code, 200)
            self.assertEqual(browser.post(f'/api/groups/{group}/answer', json={'join': True}).status_code, 200)
        return group

    def test_no_names_before_signing_in(self):
        self.assertEqual(self.browser().get('/api/hello').json()['me'], None)
        self.assertNotIn('asha', self.browser().get('/api/hello').text.lower())
        wrong = [self.browser().post('/api/sign-in', json={'username': u, 'password': 'not it at all'}) for u in ('asha', 'nobody')]
        self.assertEqual(wrong[0].json(), wrong[1].json())
        self.assertEqual([w.status_code for w in wrong], [401, 401])

    def test_many_people_and_overlapping_groups(self):
        apps = {}
        for name in ('zoya', 'kabir', 'meera'):
            people.add(self.db, name)
            apps[name] = self.join(name.capitalize())
        self.assertEqual(len({r['color'] for r in self.db.execute('SELECT color FROM ledger.people').fetchall()}), 5)
        home = self.make(self.asha_app, 'Home', (self.ravi_app, 'ravi'))
        trip = self.make(self.asha_app, 'Trip', (apps['zoya'], 'Zoya'), (apps['kabir'], 'kabir'))
        self.assertEqual(self.asha_app.post('/api/categories', json={'name': 'Milk', 'group_id': home}).status_code, 200)
        self.assertEqual(self.asha_app.post('/api/categories', json={'name': 'Boats', 'group_id': trip}).status_code, 200)
        self.assertEqual(self.asha_app.post('/api/categories', json={'name': 'Secret hobby'}).status_code, 200)
        self.assertLessEqual({'Milk', 'Boats', 'Secret hobby'}, self.names(self.asha_app))
        self.assertEqual({'Milk', 'Boats', 'Secret hobby'} & self.names(self.ravi_app), {'Milk'})
        self.assertEqual({'Milk', 'Boats', 'Secret hobby'} & self.names(apps['zoya']), {'Boats'})
        self.assertEqual({'Milk', 'Boats', 'Secret hobby'} & self.names(apps['meera']), set())
        self.assertEqual(apps['meera'].get('/api/groups').json(), {'groups': [], 'invitations': []})
        for text in (self.ravi_app.get('/api/groups').text, self.ravi_app.get('/api/lists').text):
            for hidden in ('Trip', 'Zoya', 'zoya', 'kabir', 'Meera'):
                self.assertNotIn(hidden, text)

    def test_a_stranger_cannot_touch_a_group(self):
        home = self.make(self.asha_app, 'Home')
        ravi = self.ravi_app
        self.assertEqual(ravi.patch(f'/api/groups/{home}', json={'name': 'Mine'}).status_code, 404)
        self.assertEqual(ravi.post(f'/api/groups/{home}/people', json={'username': 'ravi'}).status_code, 404)
        self.assertEqual(ravi.post(f'/api/groups/{home}/answer', json={'join': True}).status_code, 404)
        self.assertEqual(ravi.post(f'/api/groups/{home}/leave').status_code, 404)
        self.assertEqual(ravi.post('/api/categories', json={'name': 'Sneaky', 'group_id': home}).status_code, 404)
        web = self.role('web')
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), database.acting_as(web, self.ravi):
            web.execute('INSERT INTO ledger.group_members(group_id,person_id,invited_by,joined_at) VALUES (%s,%s,%s,now())', (home, self.ravi, self.ravi))
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), database.acting_as(web, self.ravi):
            web.execute('SELECT ledger.take_out(%s,%s)', (home, self.asha))

    def test_an_invitation_shows_nothing_until_it_is_accepted(self):
        home = self.make(self.asha_app, 'Home')
        self.asha_app.post('/api/categories', json={'name': 'Milk', 'group_id': home})
        self.assertEqual(self.asha_app.post(f'/api/groups/{home}/people', json={'username': 'nobody'}).status_code, 400)
        self.assertEqual(self.asha_app.post(f'/api/groups/{home}/people', json={'username': 'ravi'}).status_code, 200)
        self.assertEqual(self.asha_app.post(f'/api/groups/{home}/people', json={'username': 'ravi'}).status_code, 400)
        waiting = [{'id': home, 'name': 'Home', 'invited_by': 'Asha'}]
        self.assertEqual(self.ravi_app.get('/api/groups').json(), {'groups': [], 'invitations': waiting})
        self.assertEqual(self.ravi_app.get('/api/today').json()['invitations'], waiting)
        self.assertNotIn('Milk', self.names(self.ravi_app))
        self.assertEqual(self.ravi_app.patch(f'/api/groups/{home}', json={'name': 'x'}).status_code, 404)
        self.assertEqual(self.asha_app.post(f'/api/groups/{home}/people/{self.ravi}/withdraw').status_code, 200)
        self.assertEqual(self.ravi_app.post(f'/api/groups/{home}/answer', json={'join': True}).status_code, 404)
        self.asha_app.post(f'/api/groups/{home}/people', json={'username': 'ravi'})
        self.assertEqual(self.ravi_app.post(f'/api/groups/{home}/answer', json={'join': False}).status_code, 200)
        self.assertEqual(self.ravi_app.get('/api/groups').json()['invitations'], [])

    def test_leaving_keeps_every_record_and_total(self):
        home = self.make(self.asha_app, 'Home', (self.ravi_app, 'ravi'))
        milk = self.asha_app.post('/api/categories', json={'name': 'Milk', 'group_id': home}).json()['id']
        self.asha_app.post('/api/categories', json={'name': 'Unused', 'group_id': home})
        self.file(mail(*upi()))
        self.file(mail(*upi(last4='4444', ref='600000000002')), person=self.ravi)
        entry = self.asha_app.get('/api/entries?month=2026-12').json()['entries'][0]['id']
        self.assertEqual(self.asha_app.patch(f'/api/entries/{entry}', json={'category_id': milk, 'remember': True}).status_code, 200)
        self.assertEqual(self.asha_app.post('/api/limits', json={'name': 'Milk', 'amount': '500', 'every': 'month', 'category_ids': [milk]}).status_code, 200)
        before = self.asha_app.get('/api/entries?month=2026-12').json()['totals']
        self.assertEqual(self.asha_app.post(f'/api/groups/{home}/leave').json(), {'kept': 1})
        after = self.asha_app.get('/api/entries?month=2026-12').json()['totals']
        self.assertEqual((after['spent'], [(c['name'], c['paise']) for c in after['categories']]), (before['spent'], [(c['name'], c['paise']) for c in before['categories']]))
        self.assertNotEqual(after['categories'][0]['id'], milk)
        self.assertEqual(len(self.asha_app.get('/api/limits').json()['limits'][0]['category_ids']), 1)
        self.assertEqual({'Milk', 'Unused'} & self.names(self.asha_app), {'Milk'})
        self.assertEqual({'Milk', 'Unused'} & self.names(self.ravi_app), {'Milk', 'Unused'})
        self.assertEqual(self.db.execute('SELECT ledger.audit_break() AS n').fetchone()['n'], None)
        self.assertEqual(self.ravi_app.post(f'/api/groups/{home}/leave').json(), {'kept': 0})
        self.assertEqual(self.count('ledger.categories WHERE group_id IS NOT NULL'), 0)
        self.assertEqual(people.groups(self.db), [])

    def test_equal_names_say_whose_they_are(self):
        self.asha_app.post('/api/categories', json={'name': 'Milk'})
        home = self.make(self.ravi_app, 'Home')
        self.ravi_app.post('/api/categories', json={'name': 'Milk', 'group_id': home})
        self.assertIn('Milk', self.names(self.ravi_app))
        self.ravi_app.post(f'/api/groups/{home}/people', json={'username': 'asha'})
        self.asha_app.post(f'/api/groups/{home}/answer', json={'join': True})
        self.assertEqual({n for n in self.names(self.asha_app) if 'Milk' in n}, {'Milk (Home)', 'Milk (only me)'})
        self.assertEqual(self.asha_app.post('/api/categories', json={'name': 'milk'}).status_code, 400)

    def test_change_own_name_colour_and_password(self):
        self.assertEqual(self.asha_app.patch('/api/me', json={'name': 'Asha K', 'color': 'teal'}).status_code, 200)
        self.assertEqual(self.asha_app.patch('/api/me', json={'name': 'Asha K', 'color': 'beige'}).status_code, 400)
        me = self.asha_app.get('/api/hello').json()['me']
        self.assertEqual((me['username'], me['name'], me['color']), ('asha', 'Asha K', 'teal'))
        second = self.browser()
        second.post('/api/sign-in', json={'username': 'asha', 'password': PASSWORD})
        self.assertEqual(self.asha_app.post('/api/password', json={'current': 'wrong', 'password': 'another made-up one'}).status_code, 400)
        self.assertEqual(self.asha_app.post('/api/password', json={'current': PASSWORD, 'password': 'short'}).status_code, 422)
        self.assertEqual(self.asha_app.post('/api/password', json={'current': PASSWORD, 'password': 'another made-up one'}).status_code, 200)
        self.assertEqual((self.asha_app.get('/api/today').status_code, second.get('/api/today').status_code), (200, 401))
        self.assertEqual(self.browser().post('/api/sign-in', json={'username': 'asha', 'password': PASSWORD}).status_code, 401)


class Script(DatabaseCase):
    def run_it(self, *words, typed=''):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch('sys.argv', ['tabby-ledger', 'people', *words]), mock.patch('sys.stdin', io.StringIO(typed)), \
                mock.patch('sys.stdout', out), mock.patch('sys.stderr', err):
            try:
                cli.main()
            except SystemExit as stop:
                return stop.code or 0, out.getvalue() + err.getvalue()
        return 0, out.getvalue() + err.getvalue()

    def test_add_people_passwords_and_groups(self):
        code, said = self.run_it('add', 'Zoya', 'Zoya B', typed=PASSWORD + '\n')
        self.assertEqual(code, 0, said)
        self.assertNotIn(PASSWORD, said)
        self.assertTrue(people.find(self.db, 'zoya')['ready'])
        code, said = self.run_it('add', 'kabir', '--link')
        self.assertIn('/#/join/', said)
        self.assertFalse(people.find(self.db, 'kabir')['ready'])
        self.assertEqual(self.run_it('group', 'Flat 4', 'zoya', 'kabir')[0], 0)
        self.assertEqual(self.run_it('group', 'flat 4', 'asha')[0], 0)
        self.assertEqual(self.run_it('rename-group', 'Flat 4', 'Flat 5')[0], 0)
        self.assertIn('Flat 5: asha, kabir, zoya', self.run_it()[1])
        self.assertEqual(self.run_it('leave-group', 'Flat 5', 'asha')[0], 0)
        self.assertIn('Flat 5: kabir, zoya', self.run_it()[1])
        self.assertEqual(self.run_it('lock', 'zoya')[0], 0)
        self.assertFalse(people.find(self.db, 'zoya')['ready'])

    def test_mistakes_change_nothing(self):
        before = self.count('ledger.people'), self.count('ledger.audit')
        for words, typed in ((('add', 'asha'), PASSWORD), (('add', 'two words'), PASSWORD), (('add', 'zoya'), 'short'), (('add',), PASSWORD), (('password', 'nobody'), PASSWORD),
                             (('group', 'Home', 'asha', 'nobody'), ''), (('leave-group', 'Home', 'asha'), ''), (('rename-group', 'Home', 'x'), ''), (('lock', 'nobody'), '')):
            code, said = self.run_it(*words, typed=typed + '\n')
            self.assertEqual(code, 1, (words, said))
            self.assertNotIn('Traceback', said)
        self.assertEqual((self.count('ledger.people'), self.count('ledger.audit')), before)

    def test_typed_twice_when_there_is_a_keyboard(self):
        from tabby_ledger import people_cli
        with mock.patch('sys.stdin', SimpleNamespace(isatty=lambda: True)), mock.patch.object(people_cli, 'getpass', side_effect=['short', PASSWORD, 'different', PASSWORD, PASSWORD]):
            self.assertEqual(people_cli.new_password('asha'), PASSWORD)


class Import(DatabaseCase):
    def test_renamed_or_left_stays_that_way(self):
        first = private_import.load(self.db, groups_seed('Home'))
        self.assertEqual((first['people'], first['groups'], first['categories'], first['payees']), (0, 1, 2, 1))
        self.assertEqual(set(private_import.load(self.db, groups_seed('Home')).values()), {0})
        group = people.group(self.db, 'Home')['id']
        people.rename_group(self.db, group, 'Flat 4')
        self.db.execute("UPDATE ledger.people SET name='Asha K' WHERE id=%s", (self.asha,))
        self.assertEqual(set(private_import.load(self.db, groups_seed('Home')).values()), {0})
        self.assertEqual(people.take_out(self.db, group, self.asha), 1)
        self.assertEqual(set(private_import.load(self.db, groups_seed('Home')).values()), {0})
        self.assertEqual(people.group(self.db, 'Flat 4')['people'], ['ravi'])
        people.take_out(self.db, group, self.ravi)
        self.assertEqual(set(private_import.load(self.db, groups_seed('Home')).values()), {0})
        self.assertEqual(people.groups(self.db), [])

    def test_the_old_shape_is_refused(self):
        with self.assertRaises(ValueError):
            private_import.load(self.db, dict(categories=[dict(name='x', kind='spending')]))

    def test_a_loan_goes_to_the_persons_own_loan_category(self):
        from tabby_ledger import books
        self.assertEqual(books.other_side(self.db, self.asha, 'loan_payment', 'debit', None)['name'], 'To sort')
        for person, name in ((self.asha, 'Home loan'), (self.ravi, 'EMIs')):
            self.db.execute("INSERT INTO ledger.categories(name,kind,person_id) VALUES (%s,'spending',%s)", (name, person))
        self.assertEqual(books.other_side(self.db, self.asha, 'loan_payment', 'debit', None)['name'], 'Home loan')
        self.assertEqual(books.other_side(self.db, self.ravi, 'loan_payment', 'debit', None)['name'], 'EMIs')
        self.db.execute("INSERT INTO ledger.categories(name,kind,person_id) VALUES ('Car loan','spending',%s)", (self.asha,))
        self.assertEqual(books.other_side(self.db, self.asha, 'loan_payment', 'debit', None)['name'], 'To sort')


class Upgrade(DatabaseCase):
    """The first version knew two people by name, two colours and one list of categories."""
    def old(self, *names):
        name = self.name + '_old'
        with psycopg.connect(dbname=self.environment['PGDATABASE'], autocommit=True, **self.server) as db:
            db.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(name)))
            db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        patch = mock.patch.dict(os.environ, PGDATABASE=name)
        patch.start()
        self.addCleanup(patch.stop)
        db = database.connect()
        self.addCleanup(db.close)
        reader_migrate.migrate(db)
        every = database.migrations()
        with mock.patch.object(database, 'migrations', lambda: every[:2]):
            database.migrate(db)
        for n, person in enumerate(names):
            db.execute('INSERT INTO ledger.people(name,color,password_hash) VALUES (%s,%s,%s)', (person, ('blue', 'orange')[n % 2], f'kept {n}'))
        db.execute("INSERT INTO ledger.categories(name,kind) VALUES ('Groceries','spending'),('Salary','income')")
        self.assertEqual(database.migrate(db), len(every) - 2)
        return db

    def test_two_people_keep_their_list_and_passwords(self):
        db = self.old('Asha', 'Ravi')
        self.assertEqual([tuple(r.values()) for r in db.execute('SELECT username,name,color,password_hash,ref FROM ledger.people ORDER BY username').fetchall()],
                         [('asha', 'Asha', 'blue', 'kept 0', 'Asha'), ('ravi', 'Ravi', 'plum', 'kept 1', 'Ravi')])
        self.assertEqual([(g['name'], g['people']) for g in people.groups(db)], [('Shared', ['asha', 'ravi'])])
        self.assertEqual(db.execute('SELECT count(*) AS n FROM ledger.categories WHERE group_id IS NOT NULL').fetchone()['n'], 2)
        self.assertEqual(db.execute("SELECT count(*) AS n FROM ledger.categories WHERE name='Between people'").fetchone()['n'], 1)

    def test_names_that_make_the_same_username(self):
        db = self.old('Asha K', 'asha-k', '\u0906\u0936\u093e')
        self.assertEqual({r['username'] for r in db.execute('SELECT username FROM ledger.people').fetchall()}, {'asha-k', 'asha-k-2', 'person'})

    def test_one_person_keeps_the_list_alone(self):
        db = self.old('Asha')
        self.assertEqual(db.execute('SELECT count(*) AS n FROM ledger.categories WHERE person_id IS NOT NULL').fetchone()['n'], 2)
        self.assertEqual(people.groups(db), [])

