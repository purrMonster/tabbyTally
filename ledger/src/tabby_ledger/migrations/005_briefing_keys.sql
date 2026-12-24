-- One key per person that opens /api/briefing and nothing else. Only its fingerprint is kept, and only the script makes one.
CREATE TABLE ledger.briefing_keys (
 person_id uuid PRIMARY KEY REFERENCES ledger.people(id),
 token_hash text NOT NULL UNIQUE,
 made_at timestamptz NOT NULL DEFAULT now()
);
