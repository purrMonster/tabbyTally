-- How far the reader is with a mailbox. Empty until it has counted, so a mailbox from before this shows no made-up numbers.
ALTER TABLE mailroom.mailboxes ADD COLUMN checked integer CHECK (checked >= 0), ADD COLUMN waiting integer CHECK (waiting >= 0);
CREATE OR REPLACE VIEW mailroom.my_mailboxes WITH (security_barrier) AS
 SELECT m.id, a.username, a.imap_host AS host, a.imap_port AS port, m.folder_path AS folder, a.enabled, r.start_date,
  m.last_scan_at, m.last_error_code, m.initialized_at, l.saved_at AS login_saved_at,
  (SELECT count(*) FROM imap_receiver.emails e WHERE e.mailbox_id = m.id) AS stored,
  EXISTS (SELECT 1 FROM mailroom.look_backs b WHERE b.mailbox_id = m.id AND b.done_at IS NULL) AS looking_back,
  r.checked, r.waiting, f.filed, f.payments, f.asking
 FROM imap_receiver.mailboxes m JOIN imap_receiver.accounts a ON a.id = m.account_id
 JOIN mailroom.mailboxes r ON r.mailbox_id = m.id LEFT JOIN mailroom.logins l ON l.account_id = a.id
 CROSS JOIN LATERAL (SELECT count(*) AS filed, count(*) FILTER (WHERE x.result IN ('entry','repeat')) AS payments,
   count(*) FILTER (WHERE x.result IN ('needs_look','suspicious')) AS asking
  FROM ledger.email_results x JOIN imap_receiver.emails e ON e.id = x.email_id WHERE e.mailbox_id = m.id) f
 WHERE r.person_id = ledger.me();

-- Payments leave together with what they were made from. The history keeps its lines: it could not show tampering otherwise.
CREATE FUNCTION ledger.drop_entries(gone uuid[]) RETURNS void LANGUAGE sql SET search_path = pg_catalog AS $$
 DELETE FROM ledger.evidence WHERE entry_id = ANY (gone);
 DELETE FROM ledger.postings WHERE entry_id = ANY (gone);
 DELETE FROM ledger.entries WHERE id = ANY (gone) $$;

-- Accounts the app added by itself can go again with the mailbox they came from.
ALTER TABLE ledger.accounts ADD COLUMN added_by text NOT NULL DEFAULT 'person' CHECK (added_by IN ('person','email'));
-- Numbers of accounts a person deleted, so that the next email does not bring them back.
CREATE TABLE ledger.deleted_numbers (
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 bank text NOT NULL,
 product text NOT NULL,
 last4 text NOT NULL,
 PRIMARY KEY (person_id, bank, product, last4)
);
ALTER TABLE ledger.deleted_numbers ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON ledger.deleted_numbers USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me());

-- Payments known only from this mailbox. One that another mailbox also told about stays.
CREATE FUNCTION mailroom.only_from(box uuid) RETURNS SETOF uuid LANGUAGE sql STABLE SET search_path = pg_catalog AS $$
 SELECT v.entry_id FROM ledger.evidence v JOIN imap_receiver.emails e ON e.id = v.email_id
 GROUP BY v.entry_id HAVING bool_and(e.mailbox_id = box) $$;
CREATE FUNCTION mailroom.purge_size(box uuid) RETURNS TABLE (emails bigint, payments bigint) LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT (SELECT count(*) FROM imap_receiver.emails WHERE mailbox_id = box), (SELECT count(*) FROM mailroom.only_from(box))
 WHERE mailroom.my_account(box) IS NOT NULL $$;
CREATE FUNCTION mailroom.purge(box uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE login uuid := mailroom.my_account(box); gone uuid[];
BEGIN
 IF login IS NULL THEN RETURN false; END IF;
 -- Waits for a batch the reader is storing, then for an entry the worker is writing. Always in this order.
 PERFORM 1 FROM imap_receiver.accounts WHERE id = login FOR UPDATE;
 PERFORM 1 FROM imap_receiver.mailboxes WHERE id = box FOR UPDATE;
 PERFORM pg_advisory_xact_lock(734301);
 PERFORM 1 FROM imap_receiver.emails WHERE mailbox_id = box FOR UPDATE;
 gone := ARRAY(SELECT mailroom.only_from(box));
 PERFORM ledger.drop_entries(gone);
 DELETE FROM ledger.evidence v USING imap_receiver.emails e WHERE e.id = v.email_id AND e.mailbox_id = box;
 DELETE FROM ledger.email_results r USING imap_receiver.emails e WHERE e.id = r.email_id AND e.mailbox_id = box;
 DELETE FROM imap_receiver.attachments t USING imap_receiver.emails e WHERE e.id = t.email_id AND e.mailbox_id = box;
 DELETE FROM imap_receiver.emails WHERE mailbox_id = box;
 DELETE FROM mailroom.look_backs WHERE mailbox_id = box;
 DELETE FROM mailroom.mailboxes WHERE mailbox_id = box;
 DELETE FROM imap_receiver.mailboxes WHERE id = box;
 DELETE FROM mailroom.logins WHERE account_id = login;
 DELETE FROM imap_receiver.accounts WHERE id = login;
 DELETE FROM mailroom.unlisted_senders u WHERE u.person_id = ledger.me()
  AND NOT EXISTS (SELECT 1 FROM mailroom.mailboxes m WHERE m.person_id = ledger.me());
 -- Accounts the app had added and nothing uses any more.
 WITH unused AS (SELECT a.id FROM ledger.accounts a WHERE a.person_id = ledger.me() AND a.added_by = 'email'
   AND NOT EXISTS (SELECT 1 FROM ledger.postings p WHERE p.account_id = a.id)
   AND NOT EXISTS (SELECT 1 FROM ledger.entries e WHERE e.foreign_account_id = a.id)
   AND NOT EXISTS (SELECT 1 FROM ledger.evidence v WHERE v.account_id = a.id)
   AND NOT EXISTS (SELECT 1 FROM ledger.balances b WHERE b.account_id = a.id)
   AND NOT EXISTS (SELECT 1 FROM ledger.plans n WHERE a.id IN (n.account_id, n.to_account_id))),
  numbers AS (DELETE FROM ledger.account_numbers n USING unused u WHERE n.account_id = u.id)
 SELECT array_agg(id) INTO gone FROM unused;
 DELETE FROM ledger.accounts WHERE id = ANY (gone);
 RETURN true;
END $$;

CREATE FUNCTION ledger.delete_account(account uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE gone uuid[];
BEGIN
 PERFORM 1 FROM ledger.accounts WHERE id = account AND person_id = ledger.me() FOR UPDATE;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM pg_advisory_xact_lock(734301);
 gone := ARRAY(SELECT e.id FROM ledger.entries e WHERE e.foreign_account_id = account
  OR EXISTS (SELECT 1 FROM ledger.postings p WHERE p.entry_id = e.id AND p.account_id = account));
 -- Their emails stay, so adding the number again brings the payments back.
 UPDATE ledger.email_results SET result = 'set_aside', reason = 'account_deleted', suggestion = NULL, decided_by = 'rules'
  WHERE email_id IN (SELECT v.email_id FROM ledger.evidence v WHERE v.entry_id = ANY (gone));
 PERFORM ledger.drop_entries(gone);
 INSERT INTO ledger.deleted_numbers SELECT n.person_id, n.bank, n.product, n.last4 FROM ledger.account_numbers n
  WHERE n.account_id = account ON CONFLICT DO NOTHING;
 DELETE FROM ledger.account_numbers WHERE account_id = account;
 DELETE FROM ledger.balances WHERE account_id = account;
 DELETE FROM ledger.plan_marks k USING ledger.plans n WHERE n.id = k.plan_id AND account IN (n.account_id, n.to_account_id);
 DELETE FROM ledger.plans WHERE account IN (account_id, to_account_id);
 DELETE FROM ledger.accounts WHERE id = account;
 RETURN true;
END $$;
CREATE OR REPLACE FUNCTION ledger.read_again() RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
 WITH gone AS (DELETE FROM ledger.email_results WHERE person_id = ledger.me() AND decided_by = 'rules'
  AND reason IN ('account_not_known','account_deleted') RETURNING 1) SELECT count(*) FROM gone $$;
