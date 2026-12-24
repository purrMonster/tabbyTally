-- Shared costs: one payment split with people here or with guests, and what everybody has paid back.
-- Whoever records something owns it. The other person reads a few facts about it through ledger.between, and nothing else.

-- Somebody without an account, under any name. Each person has their own guests, and nobody else learns of them.
CREATE TABLE ledger.guests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 owner_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL CHECK (name = btrim(name) AND length(name) BETWEEN 1 AND 60),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (id, owner_id)
);
CREATE UNIQUE INDEX guests_once ON ledger.guests(owner_id, lower(name));

CREATE TABLE ledger.splits (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 owner_id uuid NOT NULL REFERENCES ledger.people(id),
 -- The owner's payment. Empty when a guest paid, or when the payment was deleted later: what is owed does not go with it.
 entry_id uuid UNIQUE,
 guest_paid_id uuid,
 title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
 day date NOT NULL,
 paise bigint NOT NULL CHECK (paise BETWEEN 1 AND 9000000000000000),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (id, owner_id),
 CHECK (entry_id IS NULL OR guest_paid_id IS NULL),
 FOREIGN KEY (entry_id, owner_id) REFERENCES ledger.entries(id, person_id) ON DELETE SET NULL (entry_id),
 FOREIGN KEY (guest_paid_id, owner_id) REFERENCES ledger.guests(id, owner_id)
);
CREATE INDEX splits_by_owner ON ledger.splits(owner_id);
-- The owner's own share is a row too, unless they paid only for others. When a guest paid, it is the only row.
CREATE TABLE ledger.split_shares (
 split_id uuid NOT NULL,
 owner_id uuid NOT NULL,
 person_id uuid REFERENCES ledger.people(id),
 guest_id uuid,
 paise bigint NOT NULL CHECK (paise > 0),
 CHECK ((person_id IS NULL) <> (guest_id IS NULL)),
 UNIQUE (split_id, person_id),
 UNIQUE (split_id, guest_id),
 FOREIGN KEY (split_id, owner_id) REFERENCES ledger.splits(id, owner_id) ON DELETE CASCADE,
 FOREIGN KEY (guest_id, owner_id) REFERENCES ledger.guests(id, owner_id)
);
CREATE INDEX split_shares_by_person ON ledger.split_shares(person_id);
CREATE INDEX split_shares_by_guest ON ledger.split_shares(guest_id);

-- Money paid back. Above zero the other one paid the owner, below zero the owner paid them.
CREATE TABLE ledger.settlements (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 owner_id uuid NOT NULL REFERENCES ledger.people(id),
 person_id uuid REFERENCES ledger.people(id),
 guest_id uuid,
 paise bigint NOT NULL CHECK (paise <> 0 AND abs(paise) <= 9000000000000000),
 day date NOT NULL,
 -- The same money in the ledger of each side, where known.
 entry_id uuid UNIQUE,
 other_entry_id uuid UNIQUE,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK ((person_id IS NULL) <> (guest_id IS NULL)),
 CHECK (person_id <> owner_id),
 FOREIGN KEY (guest_id, owner_id) REFERENCES ledger.guests(id, owner_id),
 FOREIGN KEY (entry_id, owner_id) REFERENCES ledger.entries(id, person_id) ON DELETE SET NULL (entry_id),
 FOREIGN KEY (other_entry_id, person_id) REFERENCES ledger.entries(id, person_id) ON DELETE SET NULL (other_entry_id)
);
CREATE INDEX settlements_by_owner ON ledger.settlements(owner_id);
CREATE INDEX settlements_by_person ON ledger.settlements(person_id);

-- Checked when the transaction ends: the shares of a payment are the whole payment.
CREATE FUNCTION ledger.check_shares() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE target uuid; whole bigint; guest_paid boolean; shared numeric;
BEGIN
 IF TG_TABLE_NAME = 'splits' THEN target := NEW.id;
 ELSIF TG_OP = 'DELETE' THEN target := OLD.split_id;
 ELSE target := NEW.split_id; END IF;
 SELECT paise, guest_paid_id IS NOT NULL INTO whole, guest_paid FROM ledger.splits WHERE id = target;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT coalesce(sum(paise),0) INTO shared FROM ledger.split_shares WHERE split_id = target;
 IF shared > whole OR shared = 0 OR (shared <> whole AND NOT guest_paid) THEN
  RAISE EXCEPTION 'shares do not add up to the payment' USING ERRCODE = 'check_violation'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER splits_add_up AFTER INSERT OR UPDATE ON ledger.splits
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger.check_shares();
CREATE CONSTRAINT TRIGGER shares_add_up AFTER INSERT OR UPDATE OR DELETE ON ledger.split_shares
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger.check_shares();

-- Everything between me and one other, seen from my side: above zero they owe me, below zero I owe them.
-- For a payment somebody else made it gives the shop, the day, the total and my share. Not the account, the note, the
-- email, the category, or who else had a share. "entry_id" is only ever my own payment.
CREATE VIEW ledger.between WITH (security_barrier) AS
 SELECT s.id, 'split'::text AS what, true AS mine, h.person_id, h.guest_id, coalesce(p.name, nullif(e.payee_text,''), s.title) AS title,
  s.day, s.paise AS total, h.paise AS paise, s.entry_id, s.created_at
 FROM ledger.splits s JOIN ledger.split_shares h ON h.split_id = s.id AND h.person_id IS DISTINCT FROM s.owner_id
 LEFT JOIN ledger.entries e ON e.id = s.entry_id LEFT JOIN ledger.payees p ON p.id = e.payee_id
 WHERE s.owner_id = ledger.me() AND s.guest_paid_id IS NULL AND e.state IS DISTINCT FROM 'removed'
 UNION ALL
 SELECT s.id, 'split', true, NULL, s.guest_paid_id, s.title, s.day, s.paise, -h.paise, NULL, s.created_at
 FROM ledger.splits s JOIN ledger.split_shares h ON h.split_id = s.id AND h.person_id = s.owner_id
 WHERE s.owner_id = ledger.me() AND s.guest_paid_id IS NOT NULL
 UNION ALL
 SELECT s.id, 'split', false, s.owner_id, NULL, coalesce(p.name, nullif(e.payee_text,''), s.title), s.day, s.paise, -h.paise, NULL, s.created_at
 FROM ledger.splits s JOIN ledger.split_shares h ON h.split_id = s.id AND h.person_id = ledger.me()
 LEFT JOIN ledger.entries e ON e.id = s.entry_id LEFT JOIN ledger.payees p ON p.id = e.payee_id
 WHERE s.owner_id <> ledger.me() AND s.guest_paid_id IS NULL AND e.state IS DISTINCT FROM 'removed'
 UNION ALL
 SELECT t.id, 'paid_back', true, t.person_id, t.guest_id, NULL, t.day, abs(t.paise), -t.paise, t.entry_id, t.created_at
 FROM ledger.settlements t LEFT JOIN ledger.entries e ON e.id = t.entry_id
 WHERE t.owner_id = ledger.me() AND e.state IS DISTINCT FROM 'removed'
 UNION ALL
 SELECT t.id, 'paid_back', false, t.owner_id, NULL, NULL, t.day, abs(t.paise), t.paise, t.other_entry_id, t.created_at
 FROM ledger.settlements t LEFT JOIN ledger.entries e ON e.id = t.entry_id
 WHERE t.person_id = ledger.me() AND e.state IS DISTINCT FROM 'removed';

-- The people here I can split with, and those I still have something open with after one of us left the group.
CREATE FUNCTION ledger.can_split_with(who uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT who <> ledger.me() AND EXISTS (SELECT 1 FROM ledger.group_members m WHERE m.person_id = who AND m.joined_at IS NOT NULL
  AND m.group_id IN (SELECT ledger.my_groups())) $$;
CREATE FUNCTION ledger.can_settle_with(who uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT ledger.can_split_with(who) OR EXISTS (SELECT 1 FROM ledger.between b WHERE b.person_id = who) $$;
CREATE VIEW ledger.my_partners WITH (security_barrier) AS
 SELECT p.id, p.name, p.color, ledger.can_split_with(p.id) AS near FROM ledger.people p WHERE ledger.can_settle_with(p.id);

ALTER TABLE ledger.guests ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.splits ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.split_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.settlements ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON ledger.guests USING (owner_id = ledger.me()) WITH CHECK (owner_id = ledger.me());
CREATE POLICY own ON ledger.splits USING (owner_id = ledger.me()) WITH CHECK (owner_id = ledger.me());
CREATE POLICY seen ON ledger.split_shares FOR SELECT USING (owner_id = ledger.me());
CREATE POLICY changed ON ledger.split_shares FOR UPDATE USING (owner_id = ledger.me()) WITH CHECK (owner_id = ledger.me());
CREATE POLICY dropped ON ledger.split_shares FOR DELETE USING (owner_id = ledger.me());
CREATE POLICY added ON ledger.split_shares FOR INSERT WITH CHECK (owner_id = ledger.me()
 AND (person_id IS NULL OR person_id = ledger.me() OR ledger.can_split_with(person_id)));
CREATE POLICY seen ON ledger.settlements FOR SELECT USING (owner_id = ledger.me());
CREATE POLICY dropped ON ledger.settlements FOR DELETE USING (owner_id = ledger.me());
CREATE POLICY added ON ledger.settlements FOR INSERT WITH CHECK (owner_id = ledger.me() AND other_entry_id IS NULL
 AND (person_id IS NULL OR ledger.can_settle_with(person_id)));

-- Both sides may record the same money. This finds what the other one recorded, from my side of it, when I have not put it with a payment yet.
CREATE FUNCTION ledger.already_paid_back(who uuid, amount bigint, on_day date) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT t.id FROM ledger.settlements t LEFT JOIN ledger.entries e ON e.id = t.entry_id
 WHERE t.owner_id = who AND t.person_id = ledger.me() AND t.paise = -amount AND t.other_entry_id IS NULL
  AND e.state IS DISTINCT FROM 'removed' AND abs(t.day - on_day) <= 3 ORDER BY abs(t.day - on_day), t.created_at LIMIT 1 $$;
CREATE FUNCTION ledger.join_settlement(which uuid, payment uuid) RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
 UPDATE ledger.settlements t SET other_entry_id = payment WHERE t.id = which AND t.person_id = ledger.me()
  AND (payment IS NULL) <> (t.other_entry_id IS NULL)
  AND (payment IS NULL OR EXISTS (SELECT 1 FROM ledger.entries e WHERE e.id = payment AND e.person_id = ledger.me())) RETURNING true $$;

-- As in 007, and a shared payment leaves its name behind, because the others still owe their part.
CREATE OR REPLACE FUNCTION ledger.drop_entries(gone uuid[]) RETURNS void LANGUAGE sql SET search_path = pg_catalog AS $$
 UPDATE ledger.splits s SET title = coalesce(p.name, nullif(e.payee_text,''), s.title) FROM ledger.entries e
  LEFT JOIN ledger.payees p ON p.id = e.payee_id WHERE e.id = s.entry_id AND e.id = ANY (gone);
 DELETE FROM ledger.evidence WHERE entry_id = ANY (gone);
 DELETE FROM ledger.postings WHERE entry_id = ANY (gone);
 DELETE FROM ledger.entries WHERE id = ANY (gone) $$;
