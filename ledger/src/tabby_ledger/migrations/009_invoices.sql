-- PDFs that came with an email. An empty sha256 marks an email whose PDFs are not for reading, such as a bank's.
CREATE TABLE ledger.invoice_files (
 email_id uuid NOT NULL REFERENCES imap_receiver.emails(id) ON DELETE CASCADE,
 sha256 text NOT NULL CHECK (sha256 = '' OR sha256 ~ '^[0-9a-f]{64}$'),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL,
 state text NOT NULL CHECK (state IN ('read','no_total','locked','unreadable','too_big','not_for_reading')),
 -- The totals it names, in paise.
 amounts bigint[] NOT NULL DEFAULT '{}',
 PRIMARY KEY (email_id, sha256)
);
ALTER TABLE ledger.invoice_files ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON ledger.invoice_files USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me());

ALTER TABLE ledger.receipts
 -- It asks for a payment that is still to come, so the payment may follow weeks later.
 ADD COLUMN due boolean NOT NULL DEFAULT false,
 -- The person said it is not an invoice. It is kept, but not shown among them.
 ADD COLUMN hidden boolean NOT NULL DEFAULT false;

-- The stored message, only for its owner and only when it holds a PDF that was read as an invoice.
CREATE FUNCTION ledger.invoice_source(email uuid) RETURNS bytea LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT e.raw_email FROM imap_receiver.emails e JOIN mailroom.mailboxes m ON m.mailbox_id = e.mailbox_id
 WHERE e.id = email AND m.person_id = ledger.me()
  AND EXISTS (SELECT 1 FROM ledger.invoice_files f WHERE f.email_id = e.id AND f.sha256 <> '') $$;
