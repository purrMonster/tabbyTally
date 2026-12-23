-- Keys that let a program, such as an AI assistant, read one person's ledger. Only a fingerprint of each key is kept.
CREATE TABLE ledger.assistant_keys (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
 token_hash text NOT NULL UNIQUE,
 -- 'totals' leaves out everything that names a single payment.
 detail text NOT NULL CHECK (detail IN ('totals','payments')),
 created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 last_used_at timestamptz
);
ALTER TABLE ledger.assistant_keys ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON ledger.assistant_keys USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me());
-- Whose key it is has to be known before anybody can be acted for, so this one question goes past the rule above.
CREATE FUNCTION ledger.key_holder(hash text) RETURNS TABLE (id uuid, name text, detail text)
 LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
 UPDATE ledger.assistant_keys k SET last_used_at = now() FROM ledger.people p
 WHERE k.token_hash = hash AND k.expires_at > now() AND p.id = k.person_id RETURNING p.id, p.name, k.detail $$;
