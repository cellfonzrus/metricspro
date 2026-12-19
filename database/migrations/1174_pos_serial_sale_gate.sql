-- ════════════════════════════════════════════════════════════════════════════════════════════════
-- 1174 — A SERIAL IS A FACT ABOUT WHICH UNIT, AND THE CHECKOUT NEVER ASKED (index §POS-25)
--
-- OWNER ASK 2026-12-19: *"in case the sales rep just makes that receipt where the imei is in the
-- system but the code of that item is used it should be flagged the sales rep told not to make that
-- sale an offered the product which was related to that imei"* and *"everytime a sale is made and the
-- item is not in the inventory then the sales rep willhave to first receive then sell"*.
--
-- ★ THE MEASURED DEFECT. ★ `pos.apply_sale_item_inventory` (mig 725) moves a unit on its SERIAL alone:
--
--     UPDATE pos.inventory_serial SET status = 'sold' … WHERE serial_number = NEW.serial_number
--
-- It never asks whether the LINE names that serial's product, so scanning unit A's IMEI onto a line
-- that names product B flips A to sold and leaves B's own stock untouched. And when the serial names
-- no unit, its own comment is the whole policy: *"not found ⇒ unit wasn't tracked; the sale proceeds
-- (serials aren't validated at the register)"*. Measured live 2026-12-19: TWO sale lines have ever
-- carried a serial and BOTH were rung with the serial not in inventory.
--
-- WHAT THIS FILE CHANGES
--   1. `pos.products.serial_exempt` — the admin's per-item opt-out, the owner's own exception *"to
--      give a receipt to the customer"*. Default FALSE, so no existing product changes.
--   2. `pos.apply_sale_item_inventory` gains the question it never asked. The API gate
--      (`pos/serial_sale.py`) refuses first and says why; this is the last line of defence, for a
--      caller that reached `pos.checkout` without passing it.
--
-- ★ NO LOCKOUT ★ (index §22). The new refusals are gated on the ORG'S OWN DECLARATION
-- (`pos.pos_setting(org, store, 'track_serial_numbers')`, house value FALSE), read exactly the way
-- `allow_negative_inventory` has been read in this same function since mig 725. A tenant that has
-- declared nothing behaves BYTE-IDENTICALLY to today — which is the owner's own scoping: Boost and
-- Total run this as a secondary system. The ONE refusal that applies whatever the org declares is the
-- wrong-product case, because moving a unit the line does not name is not a policy, it is a wrong
-- answer: it corrupts two products' counts at once and the till has no way to notice.
--
-- MONEY / DATA: no row is written or deleted by this file. The function is replaced, the column is
-- added with a default. Nothing is backfilled: the two historical lines named above are already
-- written and this trigger fires on INSERT only. They are REPORTED by §11b's integrity report, never
-- rewritten here.
--
-- Idempotent, additive, re-runnable.
--
-- -- REVERT:
--   ALTER TABLE pos.products DROP COLUMN IF EXISTS serial_exempt;
--   -- and re-apply 725_pos_sales.sql's own CREATE OR REPLACE FUNCTION pos.apply_sale_item_inventory
--   -- to put the serial-blind movement back.
-- ════════════════════════════════════════════════════════════════════════════════════════════════

-- ── 1. the admin's per-item opt-out ───────────────────────────────────────────────────────────────
ALTER TABLE pos.products
  ADD COLUMN IF NOT EXISTS serial_exempt BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN pos.products.serial_exempt IS
  'OWNER ASK 2026-12-19 (index §POS-25): this item is not unit-tracked even while the company is — '
  '"the admin should be able to make a specific item to not be tracked even if the company says '
  'serial tracking, this is to give a receipt to the customer". Read ONLY through '
  'pos/serial_sale.asks_for_a_serial and the trigger below; never a second rule.';

-- Only serialised products can be exempt from serial tracking, and only a handful ever will be, so
-- the index is partial.
CREATE INDEX IF NOT EXISTS pos_products_serial_exempt_idx
  ON pos.products (org_id)
  WHERE serial_exempt;

-- ── 2. the movement asks which unit it is moving ──────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION pos.apply_sale_item_inventory()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pos, pg_temp
AS $$
DECLARE
  v_store   TEXT;
  v_allow   BOOLEAN;
  v_on_hand NUMERIC;
  v_serial  TEXT;
  v_tracks  BOOLEAN;
  v_exempt  BOOLEAN;
  v_unit    pos.inventory_serial%ROWTYPE;
  v_other   TEXT;
BEGIN
  SELECT s.store_code INTO v_store FROM pos.sales s WHERE s.id = NEW.sale_id;
  v_serial := btrim(COALESCE(NEW.serial_number, ''));

  IF v_serial <> '' THEN
    -- THE UNIT THIS SERIAL NAMES, in any status. "Sold already" and "never received" are different
    -- answers and the caller is told which; narrowing the lookup to live units here would collapse
    -- them back into one.
    SELECT * INTO v_unit
      FROM pos.inventory_serial i
     WHERE i.org_id = NEW.org_id
       -- BOTH columns, because a counter scans whichever of the two the box prints and the API gate
       -- (`_units_by_serial`) matches either. Asking only one here would answer "not in inventory"
       -- for a unit the gate had just called sellable — a refusal contradicting its own pre-flight.
       AND (btrim(i.serial_number) = v_serial OR btrim(COALESCE(i.imei, '')) = v_serial)
     ORDER BY (i.status IN ('in_stock', 'in_transit')) DESC, i.updated_at DESC NULLS LAST
     LIMIT 1;

    -- ★ THE WRONG-PRODUCT REFUSAL, which applies whatever the org declares. Moving a unit the line
    -- does not name corrupts two products' counts at once, and no setting makes that right.
    IF FOUND AND v_unit.product_id IS NOT NULL AND NEW.product_id IS NOT NULL
       AND v_unit.product_id <> NEW.product_id THEN
      SELECT p.short_name INTO v_other FROM pos.products p WHERE p.id = v_unit.product_id;
      RAISE EXCEPTION
        '% is % in inventory, not "%" — do not ring this sale; remove the line and add that item instead.',
        v_serial, COALESCE('"' || v_other || '"', 'another item'),
        COALESCE(NEW.description, 'this item');
    END IF;

    IF FOUND THEN
      -- Today's movement, unchanged, now that the unit is known to be this product's.
      UPDATE pos.inventory_serial i
         SET status = 'sold', sold_at = NOW(), sold_in_sale_id = NEW.sale_id, updated_at = NOW()
       WHERE i.id = v_unit.id
         AND i.status IN ('in_stock', 'in_transit');
    ELSE
      -- NOT IN INVENTORY. Refused only while the org has asked for its units to be tracked and this
      -- item is not the admin's declared exception — otherwise the sale proceeds exactly as it did
      -- before this migration. The API gate suspends the cart and offers to receive; by the time a
      -- caller reaches here it has gone round that gate, so the answer is a refusal, not a hold.
      v_tracks := COALESCE(
        (pos.pos_setting(NEW.org_id, v_store, 'track_serial_numbers') #>> '{}')::boolean, false);
      SELECT COALESCE(p.serial_exempt, false) INTO v_exempt
        FROM pos.products p WHERE p.id = NEW.product_id;
      IF v_tracks AND NOT COALESCE(v_exempt, false) THEN
        RAISE EXCEPTION
          '% is not in inventory — receive it against "%" first, then sell it.',
          v_serial, COALESCE(NEW.description, 'this item');
      END IF;
    END IF;

  ELSIF v_store IS NOT NULL THEN
    v_allow := COALESCE((pos.pos_setting(NEW.org_id, v_store, 'allow_negative_inventory') #>> '{}')::boolean, true);
    IF NOT v_allow THEN
      SELECT st.qty_on_hand INTO v_on_hand FROM pos.inventory_standard st
       WHERE st.org_id = NEW.org_id AND st.product_id = NEW.product_id AND st.store_code = v_store;
      IF COALESCE(v_on_hand, 0) - COALESCE(NEW.qty, 0) < 0 THEN
        RAISE EXCEPTION 'Not enough stock for "%" (% on hand) — selling below zero is disabled in POS Settings.',
          COALESCE(NEW.description, 'item'), COALESCE(v_on_hand, 0);
      END IF;
    END IF;
    UPDATE pos.inventory_standard st
       SET qty_on_hand = st.qty_on_hand - COALESCE(NEW.qty, 0), updated_at = NOW()
     WHERE st.org_id = NEW.org_id
       AND st.product_id = NEW.product_id
       AND st.store_code = v_store;
    -- negative quantities allowed by default: they surface count discrepancies instead of
    -- blocking a real cash sale.
  END IF;
  RETURN NEW;
END;
$$;

-- The trigger itself is unchanged (mig 725 created it); re-declared so this file is complete on its own.
DROP TRIGGER IF EXISTS apply_sale_item_inventory ON pos.sale_items;
CREATE TRIGGER apply_sale_item_inventory
  AFTER INSERT ON pos.sale_items
  FOR EACH ROW EXECUTE FUNCTION pos.apply_sale_item_inventory();

-- ── grants ────────────────────────────────────────────────────────────────────────────────────────
-- The backend reaches every relation through PostgREST; service_role only, because the browser never
-- reads a POS table directly and an anon grant would widen exposure rather than fix anything.
GRANT SELECT, INSERT, UPDATE, DELETE ON pos.products TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON pos.inventory_serial TO service_role;
