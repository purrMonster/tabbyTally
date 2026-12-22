CREATE SCHEMA ledger;
CREATE SCHEMA mailroom;

-- Who is asking. Empty means nobody, and nobody sees nothing.
CREATE FUNCTION ledger.me() RETURNS uuid LANGUAGE sql STABLE
 AS $$ SELECT nullif(current_setting('tabby.person', true), '')::uuid $$;

CREATE TABLE ledger.people (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 60),
 color text NOT NULL DEFAULT 'blue' CHECK (color IN ('blue','orange')),
 password_hash text,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE ledger.invites (
 token_hash text PRIMARY KEY,
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 expires_at timestamptz NOT NULL,
 used_at timestamptz
);
CREATE TABLE ledger.sessions (
 token_hash text PRIMARY KEY,
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL
);

CREATE TABLE mailroom.mailboxes (
 mailbox_id uuid PRIMARY KEY REFERENCES imap_receiver.mailboxes(id),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 start_date date NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
-- Sealed with the reader's public key. Whoever writes a login cannot read it back.
CREATE TABLE mailroom.logins (
 account_id uuid PRIMARY KEY REFERENCES imap_receiver.accounts(id),
 sealed bytea NOT NULL,
 saved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE mailroom.senders (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 pattern text NOT NULL CHECK (pattern = lower(pattern) AND pattern ~ '^([^@\s"\\]+@)?[a-z0-9-]+(\.[a-z0-9-]+)+$'),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
 allowed boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (person_id, pattern)
);
CREATE TABLE mailroom.unlisted_senders (
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 address text NOT NULL,
 display_name text NOT NULL,
 messages integer NOT NULL DEFAULT 1,
 first_seen timestamptz NOT NULL DEFAULT now(),
 last_seen timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (person_id, address)
);
CREATE TABLE mailroom.look_backs (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 mailbox_id uuid NOT NULL REFERENCES imap_receiver.mailboxes(id),
 sender_id uuid NOT NULL REFERENCES mailroom.senders(id),
 after_uid bigint NOT NULL DEFAULT 0,
 done_at timestamptz
);

CREATE TABLE ledger.accounts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
 bank text NOT NULL,
 kind text NOT NULL CHECK (kind IN ('bank','card','loan','wallet','cash')),
 closed boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (person_id, name),
 UNIQUE (id, person_id)
);
-- One account can answer to several numbers: replaced cards, add-on cards, a debit card.
CREATE TABLE ledger.account_numbers (
 person_id uuid NOT NULL,
 account_id uuid NOT NULL,
 bank text NOT NULL,
 product text NOT NULL CHECK (product IN ('account','card','loan')),
 last4 text NOT NULL CHECK (last4 ~ '^[0-9]{4}$'),
 PRIMARY KEY (person_id, bank, product, last4),
 FOREIGN KEY (account_id, person_id) REFERENCES ledger.accounts(id, person_id)
);

CREATE TABLE ledger.categories (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 60),
 kind text NOT NULL CHECK (kind IN ('spending','income','move')),
 -- Entries here still need a person to say what they were.
 to_sort boolean NOT NULL DEFAULT false
);
INSERT INTO ledger.categories(name,kind,to_sort) VALUES
 ('To sort','spending',true), ('Money in, to sort','income',true),
 ('Moves to match','move',false), ('Between the two of you','move',false);

CREATE TABLE ledger.payees (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
 category_id uuid REFERENCES ledger.categories(id),
 UNIQUE (person_id, name),
 UNIQUE (id, person_id)
);
CREATE TABLE ledger.payee_keys (
 person_id uuid NOT NULL,
 key text NOT NULL,
 payee_id uuid NOT NULL,
 PRIMARY KEY (person_id, key),
 FOREIGN KEY (payee_id, person_id) REFERENCES ledger.payees(id, person_id)
);

CREATE TABLE ledger.entries (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 happened_on date NOT NULL,
 happened_at timestamptz,
 kind text NOT NULL CHECK (kind IN ('purchase','money_in','refund','transfer','card_payment','loan_payment','fee','cash')),
 state text NOT NULL DEFAULT 'seen' CHECK (state IN ('seen','confirmed','closed','removed')),
 payee_id uuid,
 payee_text text NOT NULL DEFAULT '' CHECK (length(payee_text) <= 200),
 reference text,
 note text NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
 -- A foreign purchase has no rupee lines until the statement gives the amount.
 foreign_minor bigint CHECK (foreign_minor > 0),
 foreign_currency text CHECK (foreign_currency ~ '^[A-Z]{3}$' AND foreign_currency <> 'INR'),
 foreign_account_id uuid,
 source text NOT NULL CHECK (source IN ('email','person')),
 removed_reason text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (id, person_id),
 CHECK ((foreign_minor IS NULL) = (foreign_currency IS NULL)),
 CHECK ((state = 'removed') = (removed_reason IS NOT NULL)),
 FOREIGN KEY (payee_id, person_id) REFERENCES ledger.payees(id, person_id),
 FOREIGN KEY (foreign_account_id, person_id) REFERENCES ledger.accounts(id, person_id)
);
CREATE INDEX entries_by_day ON ledger.entries(person_id, happened_on DESC, id);

CREATE TABLE ledger.postings (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 entry_id uuid NOT NULL,
 person_id uuid NOT NULL,
 account_id uuid,
 category_id uuid REFERENCES ledger.categories(id),
 paise bigint NOT NULL CHECK (paise <> 0 AND abs(paise) <= 9000000000000000),
 CHECK ((account_id IS NULL) <> (category_id IS NULL)),
 FOREIGN KEY (entry_id, person_id) REFERENCES ledger.entries(id, person_id),
 FOREIGN KEY (account_id, person_id) REFERENCES ledger.accounts(id, person_id)
);
CREATE INDEX postings_by_entry ON ledger.postings(entry_id);
CREATE INDEX postings_by_account ON ledger.postings(account_id);

-- Checked when the transaction ends, so an entry can be rewritten but never left unbalanced.
CREATE FUNCTION ledger.check_balance() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path = pg_catalog AS $$
DECLARE target uuid; total numeric; line_count integer; is_foreign boolean;
BEGIN
 IF TG_TABLE_NAME = 'entries' THEN target := NEW.id;
 ELSIF TG_OP = 'DELETE' THEN target := OLD.entry_id;
 ELSE target := NEW.entry_id; END IF;
 SELECT foreign_minor IS NOT NULL INTO is_foreign FROM ledger.entries WHERE id = target;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT coalesce(sum(paise),0), count(*) INTO total, line_count FROM ledger.postings WHERE entry_id = target;
 IF total <> 0 THEN RAISE EXCEPTION 'entry does not add up to zero' USING ERRCODE = 'check_violation'; END IF;
 IF line_count < 2 AND NOT (is_foreign AND line_count = 0) THEN
  RAISE EXCEPTION 'entry needs at least two lines' USING ERRCODE = 'check_violation'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER entries_balance AFTER INSERT OR UPDATE ON ledger.entries
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger.check_balance();
CREATE CONSTRAINT TRIGGER postings_balance AFTER INSERT OR UPDATE OR DELETE ON ledger.postings
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger.check_balance();

-- What was decided about every stored email. A row here means the email has been dealt with.
CREATE TABLE ledger.email_results (
 email_id uuid PRIMARY KEY REFERENCES imap_receiver.emails(id),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 result text NOT NULL CHECK (result IN ('entry','repeat','heads_up','set_aside','needs_look','suspicious')),
 reason text NOT NULL,
 suggestion jsonb,
 rules_version text NOT NULL,
 decided_by text NOT NULL DEFAULT 'rules' CHECK (decided_by IN ('rules','person')),
 processed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX email_results_open ON ledger.email_results(person_id) WHERE result IN ('needs_look','suspicious');

-- After a new account or number: let the worker try the emails that were waiting for it.
CREATE FUNCTION ledger.read_again() RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
 WITH gone AS (DELETE FROM ledger.email_results WHERE person_id = ledger.me() AND decided_by = 'rules'
  AND result = 'needs_look' AND reason = 'account_not_known' RETURNING 1) SELECT count(*) FROM gone $$;

CREATE TABLE ledger.evidence (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL,
 entry_id uuid NOT NULL,
 email_id uuid NOT NULL REFERENCES imap_receiver.emails(id),
 rule text NOT NULL,
 facts jsonb NOT NULL,
 account_id uuid NOT NULL,
 minor bigint NOT NULL,
 currency text NOT NULL,
 reference text,
 happened_at timestamptz,
 UNIQUE (email_id),
 FOREIGN KEY (entry_id, person_id) REFERENCES ledger.entries(id, person_id),
 FOREIGN KEY (account_id, person_id) REFERENCES ledger.accounts(id, person_id)
);
CREATE INDEX evidence_same_event ON ledger.evidence(account_id, currency, minor);

-- Every line carries the fingerprint of the one before it.
CREATE TABLE ledger.audit (
 id bigint PRIMARY KEY,
 at timestamptz NOT NULL,
 person_id uuid,
 actor text NOT NULL,
 action text NOT NULL,
 target text NOT NULL,
 detail jsonb NOT NULL,
 previous text NOT NULL,
 fingerprint text NOT NULL
);
CREATE FUNCTION ledger.audit_fingerprint(a ledger.audit) RETURNS text LANGUAGE sql STABLE
 SET timezone = 'UTC' SET datestyle = 'ISO' AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(a.id, to_char(a.at,'YYYY-MM-DD"T"HH24:MI:SS.US'), a.person_id,
  a.actor, a.action, a.target, a.detail, a.previous)::text, 'UTF8')), 'hex') $$;
CREATE FUNCTION ledger.record(whose uuid, who text, what text, on_what text, more jsonb) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE line ledger.audit;
BEGIN
 -- Held to the end of the transaction, so the chain has one order.
 PERFORM pg_advisory_xact_lock(734301);
 SELECT coalesce(max(id),0) INTO line.id FROM ledger.audit;
 SELECT coalesce((SELECT fingerprint FROM ledger.audit WHERE id = line.id), '') INTO line.previous;
 line.id := line.id + 1; line.at := clock_timestamp(); line.person_id := whose; line.actor := who;
 line.action := what; line.target := on_what; line.detail := more;
 line.fingerprint := ledger.audit_fingerprint(line);
 INSERT INTO ledger.audit SELECT line.*;
END $$;
-- The first broken line, or nothing.
CREATE FUNCTION ledger.audit_break() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT min(id) FROM (SELECT a.id, a.fingerprint <> ledger.audit_fingerprint(a) AS changed,
  a.previous <> coalesce(lag(a.fingerprint) OVER (ORDER BY a.id), '') AS unlinked,
  a.id <> row_number() OVER (ORDER BY a.id) AS gap FROM ledger.audit a) c WHERE changed OR unlinked OR gap $$;

-- Each person sees their own rows. The worker files mail for both.
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ledger.accounts','ledger.account_numbers','ledger.payees','ledger.payee_keys','ledger.entries',
  'ledger.postings','ledger.email_results','ledger.evidence','ledger.audit','mailroom.mailboxes','mailroom.senders',
  'mailroom.unlisted_senders'] LOOP
  EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY own ON %s USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me())', t);
 END LOOP;
END $$;

-- The web app reaches mail only through these views and functions, one person at a time.
CREATE VIEW ledger.my_emails WITH (security_barrier) AS
 SELECT e.id, e.subject, e.from_addresses, e.message_date, e.internal_date, e.text_body, e.html_body, e.capture_status
 FROM imap_receiver.emails e JOIN mailroom.mailboxes m ON m.mailbox_id = e.mailbox_id WHERE m.person_id = ledger.me();
CREATE VIEW mailroom.my_mailboxes WITH (security_barrier) AS
 SELECT m.id, a.username, a.imap_host AS host, a.imap_port AS port, m.folder_path AS folder, a.enabled, r.start_date,
  m.last_scan_at, m.last_error_code, m.initialized_at, l.saved_at AS login_saved_at,
  (SELECT count(*) FROM imap_receiver.emails e WHERE e.mailbox_id = m.id) AS stored,
  EXISTS (SELECT 1 FROM mailroom.look_backs b WHERE b.mailbox_id = m.id AND b.done_at IS NULL) AS looking_back
 FROM imap_receiver.mailboxes m JOIN imap_receiver.accounts a ON a.id = m.account_id
 JOIN mailroom.mailboxes r ON r.mailbox_id = m.id LEFT JOIN mailroom.logins l ON l.account_id = a.id
 WHERE r.person_id = ledger.me();

CREATE FUNCTION mailroom.add_mailbox(host text, port integer, username text, folder text, sealed_login bytea, since date)
 RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE account uuid := gen_random_uuid(); box uuid;
BEGIN
 IF ledger.me() IS NULL THEN RAISE EXCEPTION 'nobody is signed in' USING ERRCODE = 'insufficient_privilege'; END IF;
 IF EXISTS (SELECT 1 FROM imap_receiver.accounts a JOIN imap_receiver.mailboxes m ON m.account_id = a.id
  JOIN mailroom.mailboxes r ON r.mailbox_id = m.id WHERE lower(a.username) = lower(add_mailbox.username)
  AND a.imap_host = host AND m.folder_path = folder) THEN
  RAISE EXCEPTION 'mailbox is already connected' USING ERRCODE = 'unique_violation'; END IF;
 INSERT INTO imap_receiver.accounts(id,name,imap_host,imap_port,username,credential_ref,enabled)
  VALUES (account, username, host, port, username, 'mailroom:' || account, true);
 INSERT INTO imap_receiver.mailboxes(account_id,folder_path) VALUES (account, folder) RETURNING id INTO box;
 INSERT INTO mailroom.mailboxes(mailbox_id,person_id,start_date) VALUES (box, ledger.me(), since);
 INSERT INTO mailroom.logins(account_id,sealed) VALUES (account, sealed_login);
 RETURN box;
END $$;
CREATE FUNCTION mailroom.my_account(box uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT m.account_id FROM imap_receiver.mailboxes m JOIN mailroom.mailboxes r ON r.mailbox_id = m.id
 WHERE m.id = box AND r.person_id = ledger.me() $$;
CREATE FUNCTION mailroom.replace_login(box uuid, sealed_login bytea) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
 SET search_path = pg_catalog AS $$
DECLARE account uuid := mailroom.my_account(box);
BEGIN
 IF account IS NULL THEN RETURN false; END IF;
 INSERT INTO mailroom.logins(account_id,sealed) VALUES (account, sealed_login)
  ON CONFLICT (account_id) DO UPDATE SET sealed = excluded.sealed, saved_at = clock_timestamp();
 UPDATE imap_receiver.accounts SET enabled = true WHERE id = account;
 UPDATE imap_receiver.mailboxes SET last_error_code = NULL WHERE id = box;
 RETURN true;
END $$;
CREATE FUNCTION mailroom.pause(box uuid, paused boolean) RETURNS boolean LANGUAGE sql SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 UPDATE imap_receiver.accounts SET enabled = NOT paused WHERE id = mailroom.my_account(box) RETURNING true $$;
CREATE FUNCTION mailroom.disconnect(box uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
 SET search_path = pg_catalog AS $$
DECLARE account uuid := mailroom.my_account(box);
BEGIN
 IF account IS NULL THEN RETURN false; END IF;
 UPDATE imap_receiver.accounts SET enabled = false WHERE id = account;
 DELETE FROM mailroom.logins WHERE account_id = account;
 RETURN true;
END $$;
-- Allowing a sender also asks the reader to go back for the mail it passed over.
CREATE FUNCTION mailroom.set_sender(address text, label text, allow boolean) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
 SET search_path = pg_catalog AS $$
DECLARE sender uuid;
BEGIN
 IF ledger.me() IS NULL THEN RAISE EXCEPTION 'nobody is signed in' USING ERRCODE = 'insufficient_privilege'; END IF;
 INSERT INTO mailroom.senders AS s (person_id,pattern,name,allowed) VALUES (ledger.me(), lower(address), label, allow)
  ON CONFLICT (person_id,pattern) DO UPDATE SET allowed = excluded.allowed, name = excluded.name RETURNING s.id INTO sender;
 DELETE FROM mailroom.unlisted_senders u WHERE u.person_id = ledger.me() AND (u.address = lower(set_sender.address)
  OR split_part(u.address,'@',2) = lower(set_sender.address)
  OR split_part(u.address,'@',2) LIKE '%.' || lower(set_sender.address));
 IF allow THEN
  INSERT INTO mailroom.look_backs(mailbox_id,sender_id)
   SELECT mailbox_id, sender FROM mailroom.mailboxes WHERE person_id = ledger.me();
 END IF;
 RETURN sender;
END $$;
