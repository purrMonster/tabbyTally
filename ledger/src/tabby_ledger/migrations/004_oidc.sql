-- Signing in through a provider such as Authelia. The provider's own number for a person decides who they are;
-- a username only counts once, for someone the script has marked with oidc_open.
ALTER TABLE ledger.people ADD oidc_issuer text, ADD oidc_subject text, ADD oidc_open boolean NOT NULL DEFAULT false,
 ADD CONSTRAINT people_oidc_whole CHECK ((oidc_issuer IS NULL) = (oidc_subject IS NULL)),
 ADD CONSTRAINT people_oidc_once UNIQUE (oidc_issuer, oidc_subject);
-- The web app cannot write to the list of people itself. NULL means that the username is taken.
CREATE FUNCTION ledger.open_account(new_username text, new_name text, new_color text) RETURNS uuid
 LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
 INSERT INTO ledger.people(username, name, color) VALUES (new_username, new_name, new_color)
 ON CONFLICT DO NOTHING RETURNING id $$;
