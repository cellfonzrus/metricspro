-- 1150_connector_registry_trade_in_return.sql
-- THE TRADE-IN RETURN CONNECTOR GETS ITS DOOR, IN THE SAME CHANGE THAT MAKES IT DISPATCHABLE.
--
-- WHY THIS FILE EXISTS AT ALL. Mig 1084 fixed a class: "the platform can dispatch this feed" and "a
-- tenant can FIND this feed" had been two unrelated facts, so two feeds shipped dispatchable and
-- doorless. commcalc.connector_registry (mig 1014) is what fills the processor picker on the
-- portal-login form, what gives the Connectors page its cards, and what `_connector_label` reads for
-- a connector's name — with no row, the kind cannot be CHOSEN, and a login row sitting on
-- processor = 'other' stamps "scraper for 'other' not wired yet" and stops.
-- `harness_connector_scope_lock.py` §I fails the build when a `_SOURCE_SCRAPERS` key is not a
-- registry key, which is why this row ships in the same PR as the dispatcher rather than six weeks
-- later.
--
-- WHY A FIFTH MIGRATION rather than an edit to 1014/1084/1099/1117. All four are applied. The mirror
-- in `connector_registry.HOUSE_CONNECTORS` declares `MIGRATIONS` as a LIST in apply order and the
-- lock concatenates their seeds, so a new house connector APPENDS a file and never edits an applied
-- one.
--
-- NO HOST, deliberately. This is a connector KIND, not a vendor: the portal's address is a value on
-- the tenant's own commcalc.data_source row. A host here would be the single vendor spelling this
-- registry exists to keep out of the codebase (RULE TWO). applies_to_pos / applies_to_carrier are
-- both '{}' (ANY) because any tenant that takes trade-ins owes the devices back, whatever POS or
-- carrier it declared — which is the 2026-10-30 "every feature is for every tenant" rule, applied at
-- the scope rather than asserted in prose.
--
-- NOT MONEY-TOUCHING, AND IT TURNS NOTHING ON. One row in a registry of names and scopes. No rate,
-- plan, payout or calculation input is read or written, no schedule is registered, no credential is
-- touched, and no feed starts pulling: a pull still needs a tenant to create its own login row and
-- authenticate once.
--
-- REVERT: DELETE FROM commcalc.connector_registry
--           WHERE org_id = '00000000-0000-0000-0000-000000000001'
--             AND key = 'trade_in_return';
--         NOTIFY pgrst, 'reload schema';

INSERT INTO commcalc.connector_registry (org_id, key, aliases, label, host, kind, applies_to_pos, applies_to_carrier,
  defined_by, sort_order, notes) VALUES
  ('00000000-0000-0000-0000-000000000001', 'trade_in_return', '{}', 'Trade-in returns (device logistics portal)', NULL, 'portal', '{}', '{}', 'house', 170, 'A portal that publishes the traded-in handsets a store still has to send back, pulled so a rep sees the devices they owe and their deadline before it passes (index §COMMCALC-108). The address, the report list, the date filters and the column vocabulary are declared per tenant on its own login row. Device-side only: the money a trade-in earns is index §COMMCALC-01.')
-- DO NOTHING, not DO UPDATE, for the reason mig 1014's own seed states: a re-run must never overwrite
-- a scope an operator has since narrowed or widened. Still idempotent — a second run inserts nothing.
ON CONFLICT (org_id, key) DO NOTHING;

NOTIFY pgrst, 'reload schema';
SELECT '1150 complete — the trade-in return connector kind is now offerable; nothing is turned on and no feed pulls until a tenant declares its own login' AS status;
