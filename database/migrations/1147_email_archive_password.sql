-- 1147_email_archive_password.sql
-- A SUPPLIER THAT EMAILS A STATEMENT SENDS IT IN A PASSWORD-PROTECTED ARCHIVE, AND THAT PASSWORD
-- HAS NOWHERE TO LIVE.
--
-- Owner, 2026-12-07, verbatim: "i added a billing invoice as a email ingest from the ups billing
-- which will come every week in a zip pdf file with a password, password is ****, create a way of
-- reconciling these in the system so they can be reviewed".
--
-- WHAT THIS ADDS, AND WHY IT IS ONE COLUMN AND NOT A TABLE. The platform already unwrapped `.zip`
-- attachments; what it could not do was open a SEALED one, because "the password of the archives
-- this mailbox receives" was a fact with no home. It is a fact about the MAILBOX — one sender, one
-- standing password, carried in the covering message — so it belongs on the mailbox's own config
-- row (mig 075 keyed it on (org_id, account), which is why a tenant with two senders has two rows
-- and two passwords without anything here being per-supplier).
--
-- IT IS A CREDENTIAL, AND IT IS REGISTERED AS ONE. app/modules/core/portal_secret.py (index
-- §CORE-03) is the ONE home for "which stored columns hold a credential", and this column is named
-- there in the same change. That registration, not this file, is what makes it:
--   * ENCRYPTED AT REST — every writer goes through `portal_secret.seal_row`, so the value is
--     stored as `enc:v1:<token>` wherever FIELD_ENCRYPTION_KEY is configured; and
--   * STRIPPED FROM EVERY API READ — `router._strip_pw` now derives the columns it removes FROM
--     that registry instead of naming `password` by hand, so a screen is told only
--     `has_archive_password`.
-- Those are two different controls and neither replaces the other. `harness_portal_secret_lock.py`
-- fails the build if a credential column exists in the schema and is not registered, which is how
-- this column came to be written here at all.
--
-- A PASSWORD IS NOT A SETTING A SCREEN CAN BLANK BY ACCIDENT. The save writes this column only when
-- a value is SUPPLIED, exactly as it already does for the mailbox password, because the editor
-- re-saves a config it read back and that read never contains the credential.
--
-- DUPLICATE CHECK (the build gate — index §16/§17 and the §CORE-03 registry were searched):
--   · commcalc.email_sweep_config.password (mig 075) — the MAILBOX's own login. A different secret
--     for a different system: one opens the inbox, one opens a file that arrived in it. Reused as
--     the pattern, not as the column.
--   · commcalc.data_source.password / totp_secret (migs 083 + 955) — a PORTAL login. The UPS
--     Billing source row is one of these and is untouched: the email route needs no portal, which
--     is the point, because that source has sat on `needs_2fa` since it was created.
--   · commcalc.ftp_sweep_config.password (the FTP sibling) — the FTP sweep has no archive path at
--     all today, so it gets no column until it does. Stated so it reads as a decision, not an
--     omission.
--   · storeops.platform_billing_connector.credential — the platform's OWN vendor tokens. A
--     different direction entirely.
--   REUSED with no new relation: commcalc.email_sweep_config itself, `portal_secret.TABLES`, and
--   `app/core/crypto`'s `enc:v1:` envelope (so a row written before this and one written after
--   coexist in the column and both read correctly).
--
-- NOT MONEY-TOUCHING: adds one nullable text column. No row is read, rewritten or recomputed, and
-- until an operator types a password the sweep behaves exactly as it does today — except that it
-- now SAYS an archive is sealed instead of reporting it as empty.
--
-- REVERT: ALTER TABLE commcalc.email_sweep_config DROP COLUMN IF EXISTS archive_password;
--         NOTIFY pgrst, 'reload schema';

alter table commcalc.email_sweep_config
  add column if not exists archive_password text;

comment on column commcalc.email_sweep_config.archive_password is
  'The password of password-protected ARCHIVE attachments this mailbox receives (owner 2026-12-07). A CREDENTIAL: registered in app/modules/core/portal_secret.py, so it is sealed on write as enc:v1:<token> and stripped from every API read (a screen sees only has_archive_password). Written only when supplied — a blank save never erases it. Null means the sweep will REPORT a sealed attachment it cannot open rather than silently treating it as an archive with nothing in it.';

-- The backend reaches every relation through PostgREST; this table already carries its grant from
-- mig 075 and a new COLUMN inherits the table's. Re-granted anyway so this file is complete on its
-- own (idempotent, and service_role only — the browser never reads this table).
grant select, insert, update, delete on commcalc.email_sweep_config to service_role;

notify pgrst, 'reload schema';
select '1147 complete — a mailbox can hold the password of the sealed archives it receives, as a registered credential'
       as status;
