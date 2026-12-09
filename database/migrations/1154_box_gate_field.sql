-- 1154_box_gate_field.sql
--
-- WHICH SALE-LINE FIELD CARRIES A COMPANY'S DEVICE SIGNAL (index §COMMCALC-113)
--
-- WHY. "Is this sale line a phone / a box" has been answered since migration 218 by matching a
-- company's declared `accessory_config.box_departments` values against ONE HARD-WIRED ROW FIELD:
-- the POS `department` column. That is a house assumption about every company's FEED SHAPE, and
-- measured live on 2026-12-09 it is false for one of the four companies on the platform.
--
--   | company   | feed rows | declared box values            | lines read as a phone |
--   |-----------|-----------|--------------------------------|-----------------------|
--   | house     |   151,589 | its own 3 POS labels           |                 6,366 |
--   | second    |    58,799 | its own 5 POS labels           |                 7,718 |
--   | THIRD     |    57,153 | a COPY of the house's 3 labels |                 *** 0 |
--   | fourth    |        98 | none declared at all           |                     0 |
--
-- The third company's feed is a CARRIER PRICE SHEET, not a POS till export: all 57,153 of its rows
-- carry the single department value `Activations (Price Sheet)`, and the device identity lives in a
-- '>>'-delimited CATEGORY PATH. So its declaration matched ZERO rows and 3,805 real phone lines
-- worth $3,854,265.89 read as "no phone sold", in silence. The platform's ONE DEVICE CLASSIFIER
-- already named every one of those lines correctly (phone / tablet / watch, and nothing for rate
-- plans, financing rows and BYOD); only the department gate threw the answer away before the
-- classifier ever ran. A department list CANNOT express that company's devices at all.
--
-- AND THE CLASS BEHIND THE INSTANCE, which is why the existing `box_departments_declared` column
-- could not catch it: that company HAD a declaration, so every surface saw basis `declared` and
-- trusted it. A DECLARATION NOBODY MEASURES AGAINST THE FEED IS NOT A DECLARATION. The fit is now
-- measured and shown on the mapping screen (`device_vocabulary.measure_fit`), because presence of a
-- mapping was being taken as evidence that it worked and zero is a plausible-looking answer.
--
-- WHAT THIS ADDS. Two columns on the per-org classification row that already holds the values, so
-- a caller gets both halves of the declaration from the ONE read it already does
-- (`router._accessory_config`). No new table and no new relation — the values and the field they
-- are matched on are one fact with one home.
--
--   · `box_gate_field` — which sale-line field the values are matched on. NULL inherits the house
--     gate (`department`), so EVERY company's box count is byte-identical after this migration.
--   · `box_gate_op`    — how they are matched. NULL inherits `equals`, which is what every
--     company's declaration means today.
--
-- Both are resolved through an ALLOWLIST of the platform's OWN row field names and operators
-- (`device_vocabulary.GATE_FIELDS` / `GATE_OPS`), which is the one place this repo defines them —
-- the same field vocabulary `installment_category.line_matches` already matches rules on, so the
-- gate and the classifier can never disagree about what a field name means.
--
-- RULE TWO. These are platform FIELD NAMES, never a company's words, which is why a house default
-- is the permitted kind here. The VALUES remain the company's own declaration with NO default:
-- nothing declared means nothing identified, and the surface says so (owner directive 2026-10-30).
-- No carrier, company or department spelling appears in this file as something code matches on.
--
-- MONEY. This migration moves NO figure by itself: every column defaults to the behaviour already
-- in force. Declaring a non-default gate for a company changes that company's box counts, and on
-- the one company that needs it there is no per-box rate and no productivity multiplier, so no
-- pay moves. The one company whose pay DOES ride on boxes (a 0.75x / 1.00x / 1.15x multiplier off
-- boxes per 100 scheduled hours) already declares correctly and is untouched.
--
-- IDEMPOTENT. ADDITIVE. Safe to run more than once.
--
-- REVERT:
--   alter table commcalc.accessory_config drop column if exists box_gate_field;
--   alter table commcalc.accessory_config drop column if exists box_gate_op;
--   -- Dropping these returns every company to the hard-wired `department` gate. The company whose
--   -- devices are identified by its category path then reads zero phones again.

alter table commcalc.accessory_config
    add column if not exists box_gate_field text,
    add column if not exists box_gate_op    text;

comment on column commcalc.accessory_config.box_gate_field is
    'Which sale-line field box_departments values are matched on (index §COMMCALC-113). NULL = the '
    'house gate, the POS department column. Allowlisted by device_vocabulary.GATE_FIELDS; a company '
    'whose devices are identified by a category path declares ''category'' here.';

comment on column commcalc.accessory_config.box_gate_op is
    'How box_departments values are matched on box_gate_field (index §COMMCALC-113). NULL = '
    '''equals'', which is what every company''s declaration meant before this column existed. '
    'Allowlisted by device_vocabulary.GATE_OPS; a path-shaped field wants ''contains''.';

-- The backend reaches every relation through PostgREST, and this table is already granted; the
-- grant is repeated because a column added to an existing relation inherits the relation's grants
-- and CLAUDE.md requires the grant to travel with the change that touches the relation.
grant select, insert, update, delete on commcalc.accessory_config to service_role;
