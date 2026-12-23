-- Money and dates a person knows are coming. Nothing here is a ledger entry; entries record only what happened.
CREATE TABLE ledger.plans (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
 -- 'everyday' is an amount a month spread over its days. 'date' is only a reminder.
 kind text NOT NULL CHECK (kind IN ('in','bill','card','loan','move','everyday','date')),
 account_id uuid,
 to_account_id uuid,
 paise bigint CHECK (paise >= 0 AND paise <= 9000000000000000),
 -- The careful line uses this instead: more for a bill, less for money coming in.
 careful_paise bigint CHECK (careful_paise >= 0 AND careful_paise <= 9000000000000000),
 every text NOT NULL CHECK (every IN ('once','week','month','quarter','year')),
 first_on date NOT NULL,
 last_on date,
 weekend text NOT NULL DEFAULT 'same' CHECK (weekend IN ('same','before','after')),
 remind_days integer NOT NULL DEFAULT 3 CHECK (remind_days BETWEEN 0 AND 90),
 note text NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
 created_at timestamptz NOT NULL DEFAULT now(),
 removed_at timestamptz,
 UNIQUE (id, person_id),
 CHECK ((kind = 'date') = (paise IS NULL)),
 CHECK (kind <> 'date' OR (account_id IS NULL AND careful_paise IS NULL)),
 CHECK ((kind = 'move') = (to_account_id IS NOT NULL)),
 CHECK (kind <> 'move' OR (account_id IS NOT NULL AND account_id <> to_account_id)),
 CHECK (kind <> 'everyday' OR every = 'month'),
 CHECK (last_on >= first_on),
 FOREIGN KEY (account_id, person_id) REFERENCES ledger.accounts(id, person_id),
 FOREIGN KEY (to_account_id, person_id) REFERENCES ledger.accounts(id, person_id)
);
-- What a person said about one time only: this month's amount, another day, paid, or not happening.
CREATE TABLE ledger.plan_marks (
 plan_id uuid NOT NULL,
 person_id uuid NOT NULL,
 due_on date NOT NULL,
 state text NOT NULL CHECK (state IN ('open','paid','skipped')),
 paise bigint CHECK (paise >= 0 AND paise <= 9000000000000000),
 day date,
 marked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY (plan_id, due_on),
 FOREIGN KEY (plan_id, person_id) REFERENCES ledger.plans(id, person_id)
);
-- A balance somebody read off their bank app. The newest one is where the line starts.
CREATE TABLE ledger.balances (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL,
 account_id uuid NOT NULL,
 paise bigint NOT NULL CHECK (abs(paise) <= 9000000000000000),
 counted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY (account_id, person_id) REFERENCES ledger.accounts(id, person_id)
);
CREATE INDEX balances_newest ON ledger.balances(account_id, counted_at DESC);
-- The least that should stay in an account.
ALTER TABLE ledger.accounts ADD floor_paise bigint NOT NULL DEFAULT 500000 CHECK (floor_paise BETWEEN 0 AND 9000000000000000);

CREATE TABLE ledger.limits (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
 paise bigint NOT NULL CHECK (paise > 0 AND paise <= 9000000000000000),
 every text NOT NULL CHECK (every IN ('week','month','year')),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (person_id, name),
 UNIQUE (id, person_id)
);
-- A category counts towards one limit only, so nothing is counted twice.
CREATE TABLE ledger.limit_categories (
 person_id uuid NOT NULL,
 category_id uuid NOT NULL REFERENCES ledger.categories(id),
 limit_id uuid NOT NULL,
 PRIMARY KEY (person_id, category_id),
 FOREIGN KEY (limit_id, person_id) REFERENCES ledger.limits(id, person_id) ON DELETE CASCADE
);

-- One line for each copy the backup script saved and opened again. It holds nothing about anybody's money.
CREATE TABLE ledger.backups (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 taken_at timestamptz NOT NULL DEFAULT now(),
 file text NOT NULL,
 bytes bigint NOT NULL,
 checked boolean NOT NULL
);

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ledger.plans','ledger.plan_marks','ledger.balances','ledger.limits','ledger.limit_categories'] LOOP
  EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY own ON %s USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me())', t);
 END LOOP;
END $$;
