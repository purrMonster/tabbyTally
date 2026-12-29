"""Database logins for the services. Run by the setup step only."""
from pathlib import Path

from psycopg import sql

READER, WORKER, WEB = 'imap_receiver_runtime', 'tabby_worker', 'tabby_web'
OWNED = ('ledger.accounts', 'ledger.account_numbers', 'ledger.payees', 'ledger.payee_keys', 'ledger.entries',
         'ledger.postings', 'ledger.email_results', 'ledger.evidence', 'ledger.audit', 'mailroom.mailboxes',
         'mailroom.senders', 'mailroom.unlisted_senders', 'ledger.deleted_numbers', 'ledger.receipts',
         'ledger.own_moves', 'ledger.invoice_files', 'ledger.categories', 'ledger.group_members',
         'ledger.bills', 'ledger.asks', 'ledger.ping_settings', 'ledger.pings', 'ledger.limit_pings')


def login(db, role, password_file):
    password = Path(password_file).read_text(encoding='utf-8').strip()
    if len(password) < 32 or not password.isascii() or not password.isalnum():
        raise ValueError('Service passwords need at least 32 letters and digits')
    row = db.execute('SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls AS unsafe FROM pg_roles WHERE rolname=%s',
                     (role,)).fetchone()
    if row and row['unsafe']:
        raise ValueError('An existing service login has too many rights')
    if not row:
        db.execute(sql.SQL('CREATE ROLE {}').format(sql.Identifier(role)))
    db.execute("SET LOCAL password_encryption='scram-sha-256'")
    db.execute(sql.SQL('ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD {}')
               .format(sql.Identifier(role), sql.Literal(password)))


def policy(db, table, role):
    name = role + '_all'
    schema, relation = table.split('.')
    db.execute(sql.SQL('DROP POLICY IF EXISTS {} ON {}').format(sql.Identifier(name), sql.Identifier(schema, relation)))
    db.execute(sql.SQL('CREATE POLICY {} ON {} TO {} USING (true) WITH CHECK (true)').format(
        sql.Identifier(name), sql.Identifier(schema, relation), sql.Identifier(role)))


def provision(db, worker_password_file, web_password_file):
    with db.transaction():
        login(db, WORKER, worker_password_file)
        login(db, WEB, web_password_file)
        for role in (READER, WORKER, WEB):
            name = sql.Identifier(role)
            for kind in ('TABLES', 'SEQUENCES', 'FUNCTIONS'):
                db.execute(sql.SQL('REVOKE ALL ON ALL {} IN SCHEMA ledger,mailroom FROM {},PUBLIC').format(sql.SQL(kind), name))
            db.execute(sql.SQL('GRANT USAGE ON SCHEMA mailroom TO {}').format(name))
            # Row rules call this for every login, the reader included.
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION ledger.me() TO {}').format(name))
        for role in (WORKER, WEB):
            db.execute(sql.SQL('GRANT USAGE ON SCHEMA ledger TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION ledger.record(uuid,text,text,text,jsonb), ledger.audit_break(), ledger.my_groups() TO {}')
                       .format(sql.Identifier(role)))

        # Reader: the only one that can see a sealed login.
        db.execute(f'GRANT SELECT ON mailroom.mailboxes,mailroom.logins,mailroom.senders,mailroom.look_backs TO {READER}')
        db.execute(f'GRANT UPDATE(checked,waiting) ON mailroom.mailboxes TO {READER}')
        db.execute(f'GRANT UPDATE(after_uid,done_at) ON mailroom.look_backs TO {READER}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE ON mailroom.unlisted_senders TO {READER}')
        for table in ('mailroom.mailboxes', 'mailroom.senders', 'mailroom.unlisted_senders'):
            policy(db, table, READER)

        # Worker: files mail for everybody. Cannot change mail, logins or people.
        db.execute(f'GRANT USAGE ON SCHEMA imap_receiver TO {WORKER}')
        db.execute(f'GRANT SELECT ON imap_receiver.emails TO {WORKER}')
        db.execute(f'GRANT SELECT(id,account_id) ON imap_receiver.mailboxes TO {WORKER}')
        db.execute(f'GRANT SELECT(id,imap_host) ON imap_receiver.accounts TO {WORKER}')
        db.execute(f'GRANT SELECT ON mailroom.mailboxes,mailroom.senders TO {WORKER}')
        # The provider's id for a person says which private chat is theirs.
        db.execute(f'GRANT SELECT(id,name,oidc_subject) ON ledger.people TO {WORKER}')
        db.execute(f'GRANT SELECT ON ledger.accounts,ledger.account_numbers,ledger.categories,ledger.group_members,ledger.payees,ledger.payee_keys TO {WORKER}')
        db.execute(f'GRANT SELECT ON ledger.deleted_numbers TO {WORKER}')
        db.execute(f'GRANT INSERT ON ledger.accounts,ledger.account_numbers TO {WORKER}')
        db.execute(f'GRANT SELECT,INSERT ON ledger.entries,ledger.postings,ledger.evidence TO {WORKER}')
        db.execute(f'GRANT DELETE ON ledger.evidence TO {WORKER}')
        # Matching names and sorts what is still to sort. Amounts, days and accounts stay out of its reach.
        db.execute(f'GRANT UPDATE(payee_id,updated_at) ON ledger.entries TO {WORKER}')
        db.execute(f'GRANT DELETE ON ledger.postings TO {WORKER}')
        db.execute(f'GRANT INSERT ON ledger.payees TO {WORKER}')
        # A note by the person also says where later payments to that payee go.
        db.execute(f'GRANT UPDATE(category_id) ON ledger.payees TO {WORKER}')
        db.execute(f'GRANT INSERT,DELETE ON ledger.payee_keys TO {WORKER}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE ON ledger.receipts,ledger.own_moves TO {WORKER}')
        db.execute(f'GRANT EXECUTE ON FUNCTION ledger.mail_coming(uuid) TO {WORKER}')
        db.execute(f'GRANT SELECT(email_id,content_type,filename) ON imap_receiver.attachments TO {WORKER}')
        db.execute(f'GRANT SELECT,INSERT ON ledger.invoice_files TO {WORKER}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON ledger.email_results TO {WORKER}')
        # Messages. It learns that a bill is there, not what is in it.
        db.execute(f'GRANT SELECT(id,person_id,entry_id) ON ledger.bills TO {WORKER}')
        db.execute(f'GRANT SELECT ON ledger.ping_settings,ledger.limits,ledger.limit_categories TO {WORKER}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE ON ledger.asks,ledger.pings TO {WORKER}')
        db.execute(f'GRANT SELECT,INSERT ON ledger.limit_pings TO {WORKER}')
        # Only to leave alone what a person has put back.
        db.execute(f'GRANT SELECT(id,person_id,action,target,detail) ON ledger.audit TO {WORKER}')
        policy(db, 'ledger.audit', WORKER)
        for table in OWNED:
            if table not in ('mailroom.unlisted_senders', 'ledger.audit'):
                policy(db, table, WORKER)

        # Web app: the signed-in person's rows. No access to stored mail except through the view.
        db.execute(f'GRANT SELECT ON ledger.people,ledger.categories,ledger.my_emails,mailroom.my_mailboxes TO {WEB}')
        db.execute(f'GRANT UPDATE(password_hash,name,color,oidc_issuer,oidc_subject,oidc_open) ON ledger.people TO {WEB}')
        # Only their own, and only one that nothing uses: every other table that names a category refuses.
        db.execute(f'GRANT INSERT,DELETE ON ledger.categories TO {WEB}')
        db.execute('DROP POLICY IF EXISTS unused ON ledger.categories')
        db.execute(f'CREATE POLICY unused ON ledger.categories FOR DELETE TO {WEB} USING (person_id=ledger.me())')
        # The rules on these two tables decide which rows: see migration 003.
        db.execute(f'GRANT SELECT,UPDATE(name) ON ledger.groups TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE(joined_at),DELETE ON ledger.group_members TO {WEB}')
        db.execute(f'GRANT SELECT ON ledger.my_group_people,ledger.my_invitations TO {WEB}')
        db.execute(f'GRANT EXECUTE ON FUNCTION ledger.make_group(text),ledger.leave_group(uuid),ledger.open_account(text,text,text) TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON ledger.sessions,ledger.invites TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE ON ledger.accounts,ledger.account_numbers,ledger.payees,ledger.payee_keys,ledger.entries TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,DELETE ON ledger.postings TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT ON ledger.evidence TO {WEB}')
        db.execute(f'GRANT SELECT,UPDATE(result,reason,decided_by) ON ledger.email_results TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE ON ledger.plans,ledger.plan_marks TO {WEB}')
        db.execute(f'GRANT SELECT,DELETE ON ledger.deleted_numbers TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT ON ledger.balances TO {WEB}')
        db.execute(f'GRANT SELECT,UPDATE(entry_id,refused,hidden,sorted,category_id) ON ledger.receipts TO {WEB}')
        db.execute(f'GRANT SELECT ON ledger.invoice_files TO {WEB}')
        db.execute(f'GRANT EXECUTE ON FUNCTION ledger.invoice_source(uuid) TO {WEB}')
        db.execute(f'GRANT SELECT,UPDATE(refused) ON ledger.own_moves TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,DELETE ON ledger.statements,ledger.statement_lines TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT ON ledger.statement_skips TO {WEB}')
        db.execute(f'GRANT EXECUTE ON FUNCTION ledger.statement_emails(text[]),ledger.statement_source(uuid,text[]) TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,DELETE ON ledger.bills TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE(no_bill) ON ledger.asks TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE ON ledger.ping_settings TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT(person_id,kind,text) ON ledger.pings TO {WEB}')
        # To send one again. What it says and whose it is stay as they were written.
        db.execute(f'GRANT UPDATE(state,problem,tries,next_try) ON ledger.pings TO {WEB}')
        # Shared costs. What others recorded is read through the views only.
        db.execute(f'GRANT SELECT,INSERT,UPDATE(name),DELETE ON ledger.guests TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE(title),DELETE ON ledger.splits TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,UPDATE(paise),DELETE ON ledger.split_shares TO {WEB}')
        db.execute(f'GRANT SELECT,INSERT,DELETE ON ledger.settlements TO {WEB}')
        db.execute(f'GRANT SELECT ON ledger.between,ledger.my_partners TO {WEB}')
        db.execute(f'''GRANT EXECUTE ON FUNCTION ledger.can_split_with(uuid),ledger.can_settle_with(uuid),
            ledger.already_paid_back(uuid,bigint,date),ledger.join_settlement(uuid,uuid) TO {WEB}''')
        db.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON ledger.limits,ledger.limit_categories TO {WEB}')
        db.execute(f'GRANT SELECT ON ledger.backups,ledger.briefing_keys TO {WEB}')
        # The fingerprint of a key can be written but not read back, and nothing about a key can be changed.
        db.execute(f'GRANT SELECT(id,person_id,name,detail,created_at,expires_at,last_used_at),INSERT,DELETE ON ledger.assistant_keys TO {WEB}')
        db.execute(f'GRANT EXECUTE ON FUNCTION ledger.key_holder(text) TO {WEB}')
        db.execute(f'GRANT SELECT ON ledger.audit,mailroom.senders,mailroom.unlisted_senders TO {WEB}')
        db.execute(f"""GRANT EXECUTE ON FUNCTION ledger.read_again(),mailroom.add_mailbox(text,integer,text,text,bytea,date),
            mailroom.replace_login(uuid,bytea),mailroom.pause(uuid,boolean),mailroom.disconnect(uuid),mailroom.purge(uuid),mailroom.purge_size(uuid),ledger.delete_account(uuid),
            mailroom.set_sender(text,text,boolean) TO {WEB}""")
