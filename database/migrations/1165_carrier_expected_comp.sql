-- 1165_carrier_expected_comp.sql — ONE DECLARED HOME for "what should the carrier pay US", keyed per
-- org x carrier x product x payment component x effective date, plus the per-carrier PRODUCT
-- AVAILABILITY declaration that says which products a carrier even has (index §COMMCALC-130).
--
-- OWNER ASK 2026-12-15: *"Then we need to have e place where the expected commission should be set
-- up for each carrier let us do that for all products offered like activations upgrades , tablet s,
-- home internet , xfinity , starlink etc based on which product is avaibke with which carrier , and
-- the same should be back wired into boost without changing anything so the data does not move on
-- the boost front"*.
--
-- WHAT EXISTED, AND WHY THIS IS NOT A SECOND COPY (the duplicate check is a build gate, owner
-- directive 2026-09-02). Searched `docs/SYSTEM_DATA_FLOW_INDEX.md` for every mechanism that answers
-- "what is the carrier supposed to pay":
--   · `commcalc.comp_rates` — THE existing expected-commission rate card, and the only one. Keyed
--     (comp_type, plan_category, effective_date) with NO CARRIER COLUMN and no product column, read
--     by exactly one function (`discrepancy_engine._get_rate`). It is the thing this extends; it is
--     NOT duplicated, it is kept in place as the LEGACY STORE and dereferenced through the same one
--     home, so not a single Boost figure moves (proved byte-for-byte in
--     `backend/harness_carrier_expected_comp.py` §B).
--   · `commcalc/expected_commission.py` + `/expected-commission/*` (mig 258, index §6190) — a
--     DIFFERENT fact wearing a similar name: the installment LADDER, what the carrier is expected to
--     pay over the MONTHS of a sale's life, per period. It consumes a rate; it does not declare one.
--     Not touched, not duplicated; it may dereference this home when it needs a rate.
--   · `commcalc.carrier_category_map` (mig 038) — maps a carrier's raw statement category to one of
--     four canonical components. It names components; it holds no amounts. Reused as the reason this
--     file does not invent a component vocabulary: `component_key` is the tenant's own statement
--     word, exactly as that table's `raw_category` is.
--   · `commcalc.payout_config.custom_spiffs` / `commission_plan` — the PAY-THE-REP side. The
--     opposite direction of money and deliberately a different home.
--   · `commcalc.installment_category.CATEGORY_KEYS` (mig 245) — the house's device/product-class
--     vocabulary (phone / tablet / watch / home_internet / sim / accessory). The seeded catalog keys
--     below REUSE that spelling rather than coining a second one;
--     `harness_carrier_expected_comp.py` §E fails the build if the two ever drift.
--
-- THE CLASS, NOT THE INSTANCE (owner directive 2026-09-20). The general fact that was wrong is not
-- "Boost's rate card has no carrier column". It is that THE EXPECTED SIDE OF COMMISSION HAD ONE
-- UNKEYED TABLE: a rate could not say which carrier owes it or which product it is for, so a
-- platform with four carriers could hold exactly one carrier's rates and every other tenant's rate
-- card was empty (live on 2026-12-15: house 20 rows, LuxeLink 1 dead row, Vzone 0, UPS Store 0) —
-- and the editor was carrier-GATED to one tenant on top of that. Fixed for every tenant at once.
--
-- THREE RELATIONS, EACH ANSWERING EXACTLY ONE QUESTION:
--   1) `carrier_product_catalog`  — WHAT a product is called on this platform (the pick-list).
--   2) `carrier_product_availability` — WHICH of those products a given carrier actually has, per
--      org x carrier. NOTHING IS SEEDED HERE FOR ANY TENANT. Nothing declared means nothing
--      identified and the surface SAYS so (owner directive 2026-10-30) — there is no house default
--      behind it, because a default here would be one tenant's product mix wearing another's name.
--   3) `carrier_expected_comp` — WHAT the carrier should pay, per org x carrier x product x
--      component x effective date.
--
-- NULL MEANS "ANY", EXACTLY AS `comp_rates.plan_category` ALREADY DOES. `carrier_id IS NULL` = any
-- carrier, `product_key IS NULL` = any product this carrier has, `plan_category IS NULL` = any
-- category. That is not a new idea invented for this table: it is the semantics the live reader
-- already implements, and it is WHY the legacy rows adapt into this shape with no behaviour change —
-- a `comp_rates` row IS a (carrier NULL, product NULL) row of this table.
--
-- MONEY-TOUCHING: a declared rate is what a claim is sized from. SURFACED FOR OWNER APPROVAL, NOT
-- APPLIED. The code degrades correctly without it: every read goes through
-- `commcalc/carrier_expected_comp.py`, which falls back to the legacy `comp_rates` store when the
-- new tables are absent or hold no row for the org, so every figure on every surface is unchanged
-- until an admin declares something. The optional backfill that copies the legacy rows into the new
-- table is a SEPARATE file and a separate decision.
--
-- Additive, idempotent, numbered. Every relation grants to service_role in this same file
-- (house rule, index §CORE-13) — service_role ONLY, because the browser never reads these tables.
--
-- REVERT:
--   drop table if exists commcalc.carrier_expected_comp;
--   drop table if exists commcalc.carrier_product_availability;
--   drop table if exists commcalc.carrier_product_catalog;
--   (nothing else is altered; `commcalc.comp_rates` is untouched by this file.)

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 1) The product pick-list. One row per product word this platform knows.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
create table if not exists commcalc.carrier_product_catalog (
  id           uuid primary key default gen_random_uuid(),
  org_id       uuid not null,
  product_key  text not null,
  label        text not null,
  sort_order   int  not null default 100,
  is_active    boolean not null default true,
  notes        text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  updated_by   text,
  unique (org_id, product_key)
);

comment on table commcalc.carrier_product_catalog is
  'THE PICK-LIST of product words for the expected-commission rate card (§COMMCALC-130). A row says
   only WHAT a product is called, never which carrier has it (that is
   carrier_product_availability) and never what it pays (that is carrier_expected_comp). Rows on the
   house org are the PLATFORM list every tenant may pick from; a tenant adds its own rows for
   anything the platform list does not name, and its own row for a key wins. The device-class keys
   here are spelled exactly as commcalc/installment_category.CATEGORY_KEYS spells them, so the rate
   card and the device classifier can never mean two different things by the same word;
   harness_carrier_expected_comp.py §E fails the build if they drift. A CATALOG ENTRY IS NOT AN
   AVAILABILITY DECLARATION: offering a word to pick is not a claim that any carrier sells it.';

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 2) WHICH PRODUCTS A CARRIER HAS — the declaration, per org x carrier. Seeded for nobody.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
create table if not exists commcalc.carrier_product_availability (
  id            uuid primary key default gen_random_uuid(),
  org_id        uuid not null,
  carrier_id    uuid not null,
  product_key   text not null,
  is_available  boolean not null default true,
  notes         text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  updated_by    text,
  unique (org_id, carrier_id, product_key)
);
create index if not exists cpa_lookup
  on commcalc.carrier_product_availability (org_id, carrier_id);

comment on table commcalc.carrier_product_availability is
  'WHICH PRODUCTS THIS CARRIER ACTUALLY HAS, declared per org x carrier (§COMMCALC-130). This is the
   fact the editor offers products from, so a carrier is never shown a product it does not sell.
   THERE IS NO HOUSE DEFAULT AND THERE MUST NEVER BE ONE (owner directive 2026-10-30): a product mix
   is a tenant''s own statement about its own carrier, and a default here would answer one tenant''s
   question with another tenant''s words. An org x carrier with no rows has DECLARED NOTHING, which
   is reported in those words on every surface and is NOT the same as "this carrier sells nothing".
   is_available = false is a declared NO (the carrier was considered and does not have it), which is
   different again from no row at all. Read ONLY through commcalc/carrier_expected_comp.py.';

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 3) THE RATE CARD — what the carrier should pay us.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
create table if not exists commcalc.carrier_expected_comp (
  id               uuid primary key default gen_random_uuid(),
  org_id           uuid not null,
  carrier_id       uuid,                                   -- NULL = any carrier (the legacy shape)
  product_key      text,                                   -- NULL = any product this carrier has
  component_key    text not null,                          -- the carrier's own payment-component word
  plan_category    text,                                   -- NULL = any category
  rate_type        text not null default 'flat',
  value            numeric(14,4) not null,
  duration_months  int,
  effective_date   date not null,
  notes            text,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  updated_by       text,
  constraint carrier_expected_comp_rate_type_ck
    check (rate_type in ('pct_mrc', 'flat')),
  constraint carrier_expected_comp_duration_ck
    check (duration_months is null or duration_months >= 1)
);

-- NULLS NOT DISTINCT so that "any carrier / any product / any category" is ONE row and not an
-- unbounded family of identical ones. Postgres 15+; Supabase is well past it.
create unique index if not exists carrier_expected_comp_key
  on commcalc.carrier_expected_comp
     (org_id, carrier_id, product_key, component_key, plan_category, effective_date)
  nulls not distinct;
create index if not exists cec_lookup
  on commcalc.carrier_expected_comp (org_id, carrier_id, component_key, effective_date desc);

comment on table commcalc.carrier_expected_comp is
  'WHAT THE CARRIER SHOULD PAY US — the one declared home of expected commission (§COMMCALC-130),
   keyed org x carrier x product x payment component x effective date. The EARNED side (what the
   carrier actually paid) is raw_payment_detail / the statement recon; the PAY-THE-REP side is
   commission_plan + payout_config. This table is only the expectation, and the gap between it and
   the earned side is what commcalc/discrepancy_engine.py reports.
   NULL MEANS ANY, exactly as commcalc.comp_rates.plan_category already means it: carrier_id NULL =
   any carrier, product_key NULL = any product that carrier has, plan_category NULL = any category.
   RESOLUTION, in ONE place (commcalc/carrier_expected_comp.resolve): keep every row whose component
   matches and whose carrier / product / plan_category each either match or are NULL and whose
   effective_date is on or before the as-of date, then take the LATEST effective_date. That is
   byte-for-byte the rule the live reader already applied to comp_rates, which is why adopting this
   table moves no figure.
   duration_months and rate_type are DECLARED HERE AND READ BY THE CALLER: the legacy reader ignored
   both (the month window was hardcoded in the engine body and flat-vs-percent was implicit in the
   call site). That is REPORTED, not silently changed, by §COMMCALC-130 — this migration gives the
   facts a home; teaching the engine to obey them is a money move and its own decision.
   commcalc.comp_rates remains the LEGACY STORE and is read through the same module, so an org that
   has declared nothing here is answered exactly as before.';

comment on column commcalc.carrier_expected_comp.component_key is
  'The PAYMENT COMPONENT this rate is for, in the carrier''s own words (what the statement calls the
   line it pays): an activation bounty, an upgrade bounty, a residual, a reimbursement. It is the
   tenant''s vocabulary and never a platform enum, for the same reason
   commcalc.carrier_category_map.raw_category is not one. A PRODUCT is what was sold (a tablet, home
   internet); a COMPONENT is what the carrier pays for it. Both are needed, which is why both are in
   the key.';

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 4) The PLATFORM pick-list, seeded on the house org only. Not an availability claim for anybody.
--    Device-class keys are spelled as installment_category.CATEGORY_KEYS spells them.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
insert into commcalc.carrier_product_catalog (org_id, product_key, label, sort_order, notes)
values
  ('00000000-0000-0000-0000-000000000001', 'phone',         'Phones',                      10,
   'Device class; same key as installment_category.CATEGORY_KEYS.'),
  ('00000000-0000-0000-0000-000000000001', 'tablet',        'Tablets',                     20,
   'Device class; same key as installment_category.CATEGORY_KEYS.'),
  ('00000000-0000-0000-0000-000000000001', 'watch',         'Watches / connected devices', 30,
   'Device class; same key as installment_category.CATEGORY_KEYS.'),
  ('00000000-0000-0000-0000-000000000001', 'home_internet', 'Home internet',               40,
   'Device class; same key as installment_category.CATEGORY_KEYS.'),
  ('00000000-0000-0000-0000-000000000001', 'sim',           'SIM / SIM kits',              50,
   'Device class; same key as installment_category.CATEGORY_KEYS.'),
  ('00000000-0000-0000-0000-000000000001', 'accessory',     'Accessories',                 60,
   'Device class; same key as installment_category.CATEGORY_KEYS.'),
  ('00000000-0000-0000-0000-000000000001', 'xfinity',       'Xfinity internet kit',        70,
   'The KIT SALE only. A prepaid refill is a bill payment and is not this product — measured
    2026-12-14, 4,338 refill lines against 524 real kit lines on one tenant (§COMMCALC-125).'),
  ('00000000-0000-0000-0000-000000000001', 'starlink',      'Starlink / satellite',        80,
   'Declared here so a rate can exist. Measured 2026-12-14: no sales feed carries a Starlink line at
    all, so nothing matches it automatically yet (§COMMCALC-125).')
on conflict (org_id, product_key) do nothing;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 5) A migration grants what it creates (house rule, index §CORE-13). service_role ONLY.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
grant select, insert, update, delete on commcalc.carrier_product_catalog to service_role;
grant select, insert, update, delete on commcalc.carrier_product_availability to service_role;
grant select, insert, update, delete on commcalc.carrier_expected_comp to service_role;

-- VERIFICATION (safe to run on its own; expects 3 rows, then 8 catalog rows, then 0 availability
-- rows and 0 rate rows — nothing is declared for anybody until an admin declares it):
SELECT table_name FROM information_schema.tables
 WHERE table_schema = 'commcalc'
   AND table_name IN ('carrier_product_catalog', 'carrier_product_availability',
                      'carrier_expected_comp')
 ORDER BY table_name;
SELECT count(*) AS catalog_rows FROM commcalc.carrier_product_catalog;
SELECT count(*) AS availability_rows FROM commcalc.carrier_product_availability;
SELECT count(*) AS rate_rows FROM commcalc.carrier_expected_comp;
