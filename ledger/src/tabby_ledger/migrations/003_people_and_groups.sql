-- Any number of people. The username is what they sign in with; the name is only what the app calls them.
-- "ref" is what the private start file calls a person or a group, so that renaming one in the app does not add it again.
ALTER TABLE ledger.people DROP CONSTRAINT people_name_key, DROP CONSTRAINT people_color_check,
 ADD username text, ADD ref text UNIQUE, ADD CONSTRAINT people_color_check CHECK (color ~ '^[a-z]{3,12}$');
UPDATE ledger.people SET ref = name, color = CASE color WHEN 'orange' THEN 'plum' ELSE color END;
DO $$ DECLARE p record; base text; found text; n integer; BEGIN
 FOR p IN SELECT id, name FROM ledger.people ORDER BY created_at, name LOOP
  base := coalesce(nullif(trim(BOTH '-' FROM left(regexp_replace(lower(p.name), '[^a-z0-9]+', '-', 'g'), 30)), ''), 'person');
  found := base; n := 1;
  WHILE EXISTS (SELECT 1 FROM ledger.people WHERE username = found) LOOP n := n + 1; found := base || '-' || n; END LOOP;
  UPDATE ledger.people SET username = found WHERE id = p.id;
 END LOOP;
END $$;
ALTER TABLE ledger.people ALTER username SET NOT NULL, ADD UNIQUE (username),
 ADD CONSTRAINT people_username_check CHECK (username ~ '^[a-z0-9][a-z0-9._-]{0,39}$');

-- A home, a family, a trip: the people in it choose the name. A person can be in several, or in none.
CREATE TABLE ledger.groups (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 60),
 ref text UNIQUE,
 created_at timestamptz NOT NULL DEFAULT now()
);
-- Without joined_at it is an invitation, which gives no access to anything.
CREATE TABLE ledger.group_members (
 group_id uuid NOT NULL REFERENCES ledger.groups(id),
 person_id uuid NOT NULL REFERENCES ledger.people(id),
 invited_by uuid REFERENCES ledger.people(id),
 joined_at timestamptz,
 PRIMARY KEY (group_id, person_id)
);
CREATE INDEX group_members_by_person ON ledger.group_members(person_id);
CREATE FUNCTION ledger.my_groups() RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT group_id FROM ledger.group_members WHERE person_id = ledger.me() AND joined_at IS NOT NULL $$;

-- A category belongs to one person, to one group, or (with neither) to the app itself.
ALTER TABLE ledger.categories DROP CONSTRAINT categories_name_key,
 ADD person_id uuid REFERENCES ledger.people(id), ADD group_id uuid REFERENCES ledger.groups(id),
 ADD CONSTRAINT categories_one_owner CHECK (person_id IS NULL OR group_id IS NULL),
 ADD CONSTRAINT categories_to_sort_is_ours CHECK (NOT to_sort OR (person_id IS NULL AND group_id IS NULL));
UPDATE ledger.categories SET name = 'Between people' WHERE name = 'Between the two of you';
-- Until now everybody shared one list. It becomes the list of one group with everybody in it, or stays with the only person there is.
DO $$ DECLARE mine uuid[]; everybody integer; shared uuid; BEGIN
 SELECT array_agg(id) INTO mine FROM ledger.categories
  WHERE name NOT IN ('To sort', 'Money in, to sort', 'Moves to match', 'Between people');
 SELECT count(*) INTO everybody FROM ledger.people;
 IF mine IS NULL THEN RETURN; END IF;
 IF everybody = 0 THEN DELETE FROM ledger.categories WHERE id = ANY(mine);
 ELSIF everybody = 1 THEN UPDATE ledger.categories SET person_id = (SELECT id FROM ledger.people) WHERE id = ANY(mine);
 ELSE
  INSERT INTO ledger.groups(name, ref) VALUES ('Shared', 'Shared') RETURNING id INTO shared;
  INSERT INTO ledger.group_members(group_id, person_id, joined_at) SELECT shared, id, now() FROM ledger.people;
  UPDATE ledger.categories SET group_id = shared WHERE id = ANY(mine);
 END IF;
END $$;
CREATE UNIQUE INDEX categories_once ON ledger.categories
 (coalesce(person_id, group_id, '00000000-0000-0000-0000-000000000000'), kind, lower(name));
CREATE INDEX postings_by_category ON ledger.postings(category_id);

ALTER TABLE ledger.groups ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.group_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.categories ENABLE ROW LEVEL SECURITY;
CREATE POLICY seen ON ledger.groups FOR SELECT USING (id IN (SELECT ledger.my_groups()));
CREATE POLICY renamed ON ledger.groups FOR UPDATE USING (id IN (SELECT ledger.my_groups()));
CREATE POLICY seen ON ledger.group_members FOR SELECT USING (person_id = ledger.me() OR group_id IN (SELECT ledger.my_groups()));
CREATE POLICY invited ON ledger.group_members FOR INSERT
 WITH CHECK (joined_at IS NULL AND invited_by = ledger.me() AND group_id IN (SELECT ledger.my_groups()));
CREATE POLICY answered ON ledger.group_members FOR UPDATE USING (person_id = ledger.me()) WITH CHECK (person_id = ledger.me());
-- Only an invitation can be taken back this way. Leaving goes through leave_group, which keeps the person's records whole.
CREATE POLICY withdrawn ON ledger.group_members FOR DELETE
 USING (joined_at IS NULL AND (person_id = ledger.me() OR group_id IN (SELECT ledger.my_groups())));
-- The last line can only matter for a payment filed in the very moment its owner left a group: a total must never lose it.
CREATE POLICY seen ON ledger.categories FOR SELECT USING ((person_id IS NULL AND group_id IS NULL) OR person_id = ledger.me()
 OR group_id IN (SELECT ledger.my_groups())
 OR EXISTS (SELECT 1 FROM ledger.postings p WHERE p.category_id = categories.id AND p.person_id = ledger.me()));
CREATE POLICY added ON ledger.categories FOR INSERT WITH CHECK (person_id = ledger.me() OR group_id IN (SELECT ledger.my_groups()));

-- Names and colours of the people in my groups. This is all one person learns about another.
CREATE VIEW ledger.my_group_people WITH (security_barrier) AS
 SELECT m.group_id, p.id, p.username, p.name, p.color, m.joined_at IS NOT NULL AS joined
 FROM ledger.group_members m JOIN ledger.people p ON p.id = m.person_id WHERE m.group_id IN (SELECT ledger.my_groups());
CREATE VIEW ledger.my_invitations WITH (security_barrier) AS
 SELECT m.group_id AS id, g.name, p.name AS invited_by FROM ledger.group_members m JOIN ledger.groups g ON g.id = m.group_id
 LEFT JOIN ledger.people p ON p.id = m.invited_by WHERE m.person_id = ledger.me() AND m.joined_at IS NULL;

CREATE FUNCTION ledger.make_group(called text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE made uuid;
BEGIN
 IF ledger.me() IS NULL THEN RAISE EXCEPTION 'nobody is signed in' USING ERRCODE = 'insufficient_privilege'; END IF;
 INSERT INTO ledger.groups(name) VALUES (btrim(called)) RETURNING id INTO made;
 INSERT INTO ledger.group_members(group_id, person_id, invited_by, joined_at) VALUES (made, ledger.me(), ledger.me(), now());
 RETURN made;
END $$;

-- Somebody leaves a group. They keep a copy of the shared categories they used, so no past payment loses its place.
-- Gives back how many were copied, or nothing if they were not in the group.
CREATE FUNCTION ledger.take_out(which uuid, who uuid) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE c record; own uuid; copied integer := 0;
BEGIN
 PERFORM 1 FROM ledger.groups WHERE id = which FOR UPDATE;
 DELETE FROM ledger.group_members WHERE group_id = which AND person_id = who;
 IF NOT FOUND THEN RETURN NULL; END IF;
 FOR c IN SELECT k.id, k.name, k.kind FROM ledger.categories k WHERE k.group_id = which AND (
   EXISTS (SELECT 1 FROM ledger.postings p WHERE p.category_id = k.id AND p.person_id = who)
   OR EXISTS (SELECT 1 FROM ledger.payees p WHERE p.category_id = k.id AND p.person_id = who)
   OR EXISTS (SELECT 1 FROM ledger.limit_categories l WHERE l.category_id = k.id AND l.person_id = who)) LOOP
  SELECT k.id INTO own FROM ledger.categories k WHERE k.person_id = who AND k.kind = c.kind AND lower(k.name) = lower(c.name);
  IF NOT FOUND THEN
   INSERT INTO ledger.categories(name, kind, person_id) VALUES (c.name, c.kind, who) RETURNING id INTO own;
   copied := copied + 1;
  END IF;
  UPDATE ledger.postings SET category_id = own WHERE category_id = c.id AND person_id = who;
  UPDATE ledger.payees SET category_id = own WHERE category_id = c.id AND person_id = who;
  -- A category counts towards one limit only, so where both are used the person's own one stays.
  DELETE FROM ledger.limit_categories l WHERE l.category_id = c.id AND l.person_id = who
   AND EXISTS (SELECT 1 FROM ledger.limit_categories o WHERE o.category_id = own AND o.person_id = who);
  UPDATE ledger.limit_categories SET category_id = own WHERE category_id = c.id AND person_id = who;
 END LOOP;
 IF NOT EXISTS (SELECT 1 FROM ledger.group_members WHERE group_id = which AND joined_at IS NOT NULL) THEN
  -- Nobody is left. The empty row stays so that the private start file does not bring the group back.
  DELETE FROM ledger.group_members WHERE group_id = which;
  DELETE FROM ledger.categories k WHERE k.group_id = which
   AND NOT EXISTS (SELECT 1 FROM ledger.postings p WHERE p.category_id = k.id)
   AND NOT EXISTS (SELECT 1 FROM ledger.payees p WHERE p.category_id = k.id)
   AND NOT EXISTS (SELECT 1 FROM ledger.limit_categories l WHERE l.category_id = k.id);
 END IF;
 RETURN copied;
END $$;
CREATE FUNCTION ledger.leave_group(which uuid) RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT ledger.take_out(which, ledger.me()) $$;
