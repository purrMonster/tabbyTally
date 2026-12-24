-- What an order or receipt email said was paid, and the payment it explains.
CREATE TABLE ledger.receipts (
 email_id uuid PRIMARY KEY REFERENCES imap_receiver.emails(id) ON DELETE CASCADE,
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 shop text NOT NULL CHECK (length(shop) BETWEEN 1 AND 80),
 kind text NOT NULL,
 amounts bigint[] NOT NULL,
 arrived timestamptz NOT NULL,
 entry_id uuid,
 -- The category this email gave the payment. Set once, so a later change by the person stays.
 category_id uuid REFERENCES ledger.categories(id) ON DELETE SET NULL,
 sorted boolean NOT NULL DEFAULT false,
 -- The person said it is about something else. It is never used again.
 refused boolean NOT NULL DEFAULT false,
 FOREIGN KEY (entry_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE SET NULL (entry_id)
);
CREATE INDEX receipts_by_entry ON ledger.receipts(entry_id);
CREATE INDEX receipts_open ON ledger.receipts(person_id) WHERE entry_id IS NULL AND NOT refused;

-- Money that left one of a person's accounts and arrived in another.
CREATE TABLE ledger.own_moves (
 out_id uuid NOT NULL,
 in_id uuid NOT NULL,
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 refused boolean NOT NULL DEFAULT false,
 PRIMARY KEY (out_id, in_id),
 FOREIGN KEY (out_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE CASCADE,
 FOREIGN KEY (in_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX own_moves_out ON ledger.own_moves(out_id) WHERE NOT refused;
CREATE UNIQUE INDEX own_moves_in ON ledger.own_moves(in_id) WHERE NOT refused;

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ledger.receipts','ledger.own_moves'] LOOP
  EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY own ON %s USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me())', t);
 END LOOP;
END $$;

-- Whether more mail is on its way for this person. A mailbox that cannot be read does not hold up the others.
CREATE FUNCTION ledger.mail_coming(whose uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT EXISTS (SELECT 1 FROM mailroom.mailboxes r JOIN imap_receiver.mailboxes m ON m.id = r.mailbox_id
  JOIN imap_receiver.accounts a ON a.id = m.account_id JOIN mailroom.logins l ON l.account_id = a.id
  WHERE r.person_id = whose AND a.enabled AND m.last_error_code IS NULL AND (m.initialized_at IS NULL OR coalesce(r.waiting,0) > 0
   OR EXISTS (SELECT 1 FROM mailroom.look_backs b JOIN mailroom.senders s ON s.id = b.sender_id
    WHERE b.mailbox_id = m.id AND b.done_at IS NULL AND s.allowed))) $$;
