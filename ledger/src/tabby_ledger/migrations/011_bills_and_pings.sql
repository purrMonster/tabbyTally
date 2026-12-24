-- Bills a person adds by hand, which payments still want one, and the short messages sent about them.

-- A photo or a PDF. It is stored as it came and never opened here: only its first bytes are looked at.
CREATE TABLE ledger.bills (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 entry_id uuid NOT NULL,
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
 kind text NOT NULL CHECK (kind IN ('application/pdf','image/jpeg','image/png','image/webp')),
 sha256 text NOT NULL,
 data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 10485760),
 added_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (entry_id, sha256),
 FOREIGN KEY (entry_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE CASCADE
);

-- How often somebody was asked about a payment, and whether they said that there is no bill.
CREATE TABLE ledger.asks (
 entry_id uuid PRIMARY KEY,
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 asked smallint NOT NULL DEFAULT 0,
 last_asked timestamptz,
 no_bill boolean NOT NULL DEFAULT false,
 FOREIGN KEY (entry_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE CASCADE
);

-- Off until the person switches it on, because everybody in the chat room reads the messages.
CREATE TABLE ledger.ping_settings (
 person_id uuid PRIMARY KEY REFERENCES ledger.people(id),
 bills boolean NOT NULL DEFAULT false,
 limits boolean NOT NULL DEFAULT false,
 -- Payments below this wait for one message in the evening. Empty: every payment at once.
 evening_below bigint CHECK (evening_below > 0),
 -- Payments entered before this are never asked about in a message.
 bills_since timestamptz NOT NULL DEFAULT now()
);

-- Every message, written before it is sent. Its id goes along, so that a second try cannot post it twice.
CREATE TABLE ledger.pings (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 kind text NOT NULL CHECK (kind IN ('bills','limits','test')),
 text text NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
 state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','sent','failed')),
 problem text,
 tries integer NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT now(),
 next_try timestamptz NOT NULL DEFAULT now(),
 sent_at timestamptz
);
CREATE INDEX pings_waiting ON ledger.pings(next_try) WHERE state = 'waiting';
CREATE INDEX pings_by_person ON ledger.pings(person_id, created_at);

-- One message for each limit and period.
CREATE TABLE ledger.limit_pings (
 limit_id uuid NOT NULL,
 person_id uuid NOT NULL,
 first date NOT NULL,
 PRIMARY KEY (limit_id, first),
 FOREIGN KEY (limit_id, person_id) REFERENCES ledger.limits(id, person_id) ON DELETE CASCADE
);

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['bills','asks','ping_settings','pings','limit_pings'] LOOP
  EXECUTE format('ALTER TABLE ledger.%I ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY own ON ledger.%I USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me())', t);
 END LOOP;
END $$;

-- A purge now also takes bills that were added by hand, and those cannot be read again. The question before it says how many.
DROP FUNCTION mailroom.purge_size(uuid);
CREATE FUNCTION mailroom.purge_size(box uuid) RETURNS TABLE (emails bigint, payments bigint, bills bigint) LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT (SELECT count(*) FROM imap_receiver.emails WHERE mailbox_id = box), (SELECT count(*) FROM mailroom.only_from(box)),
  (SELECT count(*) FROM ledger.bills WHERE entry_id IN (SELECT mailroom.only_from(box)))
 WHERE mailroom.my_account(box) IS NOT NULL $$;
