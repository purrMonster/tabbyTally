-- Bank statements a person has read in. The file itself and its password are not kept, only the lines.
ALTER TABLE ledger.entries DROP CONSTRAINT entries_source_check;
ALTER TABLE ledger.entries ADD CONSTRAINT entries_source_check CHECK (source IN ('email','person','statement'));

CREATE TABLE ledger.statements (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 account_id uuid NOT NULL,
 -- Where it came from, if it came by email.
 email_id uuid REFERENCES imap_receiver.emails(id) ON DELETE SET NULL,
 name text NOT NULL CHECK (length(name) <= 200),
 sha256 text NOT NULL,
 first_day date NOT NULL,
 last_day date NOT NULL CHECK (last_day >= first_day),
 opening bigint NOT NULL,
 closing bigint NOT NULL,
 added_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (id, person_id),
 UNIQUE (person_id, sha256),
 FOREIGN KEY (account_id, person_id) REFERENCES ledger.accounts(id, person_id) ON DELETE CASCADE
);

CREATE TABLE ledger.statement_lines (
 statement_id uuid NOT NULL,
 number integer NOT NULL,
 person_id uuid NOT NULL,
 day date NOT NULL,
 moment timestamptz,
 paise bigint NOT NULL,
 text text NOT NULL,
 entry_id uuid,
 -- added: the entry comes from this line. completed: it gave the rupees of a foreign payment. found: the entry was there.
 how text NOT NULL CHECK (how IN ('added','completed','found')),
 -- What the entry said before this line gave it a name.
 was text,
 PRIMARY KEY (statement_id, number),
 FOREIGN KEY (statement_id, person_id) REFERENCES ledger.statements(id, person_id) ON DELETE CASCADE,
 FOREIGN KEY (entry_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE SET NULL (entry_id)
);
CREATE INDEX statement_lines_by_entry ON ledger.statement_lines(entry_id);

-- Emailed statements the person does not want to be asked about.
CREATE TABLE ledger.statement_skips (
 email_id uuid PRIMARY KEY REFERENCES imap_receiver.emails(id) ON DELETE CASCADE,
 person_id uuid NOT NULL REFERENCES ledger.people(id)
);

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['statements','statement_lines','statement_skips'] LOOP
  EXECUTE format('ALTER TABLE ledger.%I ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY own ON ledger.%I USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me())', t);
 END LOOP;
END $$;

-- The person's own emails from a bank, called a statement, with a PDF, that passed the sender check.
CREATE FUNCTION ledger.statement_emails(banks text[]) RETURNS TABLE (email_id uuid, subject text, sender text, arrived timestamptz) LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT e.id, e.subject, lower(e.from_addresses->0->>'address'), e.internal_date
 FROM imap_receiver.emails e JOIN mailroom.mailboxes m ON m.mailbox_id = e.mailbox_id JOIN ledger.email_results r ON r.email_id = e.id
 WHERE m.person_id = ledger.me() AND r.result NOT IN ('suspicious','repeat') AND e.subject ~* '\mstatement\M' AND e.subject !~* 'year.?end'
  AND EXISTS (SELECT 1 FROM unnest(banks) AS bank WHERE split_part(lower(e.from_addresses->0->>'address'),'@',2) = bank
   OR split_part(lower(e.from_addresses->0->>'address'),'@',2) LIKE '%.'||bank)
  AND EXISTS (SELECT 1 FROM imap_receiver.attachments t WHERE t.email_id = e.id AND (lower(t.content_type) = 'application/pdf' OR lower(t.filename) LIKE '%.pdf')) $$;
CREATE FUNCTION ledger.statement_source(email uuid, banks text[]) RETURNS bytea LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT e.raw_email FROM imap_receiver.emails e WHERE e.id = email AND e.id IN (SELECT s.email_id FROM ledger.statement_emails(banks) s) $$;
