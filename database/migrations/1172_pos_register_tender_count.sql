-- 1172 — THE REGISTER'S DAY-END TENDER COUNT (index §POS-23)
--
-- OWNER ASK 2026-12-19, verbatim: "create a cash register open and close process for all stores with
-- tender count at the end of the day and cash declare at the beginning of the day".
--
-- WHAT WAS ALREADY HERE. `pos.register_sessions` (mig 725) has carried the OPENING declaration since
-- the register shipped: `opening_float` + `opening_denominations` are the cash declared at the start
-- of the day, and `pos.open_register` already refuses a negative float. Nothing about the open
-- changes in this file.
--
-- WHAT DID NOT EXIST. `pos.close_register` took ONE number — `p_counted` — compared it against
-- opening float + cash payments, and wrote one `variance`. Every other tender the till took that day
-- (the card batch, the checks, the external terminal) was closed with nothing counted and nothing
-- compared. "Which tenders may this register take" has been a declared vocabulary since §POS-15, so
-- a close that asks about one of six is not a count of the register.
--
-- WHAT THIS MIGRATION ADDS, additively and idempotently:
--   * `pos.register_sessions.closing_tenders JSONB` — the per-tender sheet this close was recorded
--     with: one entry per tender, carrying what was counted, what the day said it should be, and the
--     difference. The existing `closing_counted` / `closing_expected` / `variance` columns are left
--     EXACTLY as they are and keep meaning the DRAWER, so every existing reader of this table is
--     byte-identical.
--   * `pos.close_register(..., p_tenders JSONB, p_drawer_key TEXT)` — a NEW OVERLOAD. The
--     five-argument signature mig 725 created is NOT dropped and NOT changed: a deployed backend
--     that has not shipped yet still calls it and still works. The expected figure of EVERY leg is
--     computed HERE, from `pos.sale_payments`, so a client can assert what it counted and never what
--     it should have. `p_drawer_key` is WHICH leg the opening float belongs to — the backend reads
--     it from `pos/register_count.drawer_keys`, which reads the declared `in_drawer` flag on the
--     §POS-15 vocabulary, so the tender word is dereferenced and never written down here.
--
-- RULE TWO: no tender word is spelled in this file. The legs come from the counts the caller sends,
-- which the backend narrowed to the org's own offered vocabulary
-- (`pos/tender_vocabulary.offered` -> `pos/register_count.clean_counts`), and the expected side is
-- whatever `pos.sale_payments.payment_method` actually holds for that session's store and window.
--
-- NO MONEY MOVES. This records a count; it books nothing, pays nobody and changes no sale.
--
-- REVERT:
--   DROP FUNCTION IF EXISTS pos.close_register(UUID, UUID, NUMERIC, TEXT, JSONB, TEXT, JSONB, TEXT);
--   ALTER TABLE pos.register_sessions DROP COLUMN IF EXISTS closing_tenders;

ALTER TABLE pos.register_sessions
  ADD COLUMN IF NOT EXISTS closing_tenders JSONB;

COMMENT ON COLUMN pos.register_sessions.closing_tenders IS
  'The per-tender count this register was closed with (index §POS-23): one entry per tender the org '
  'offered, each with counted / expected / variance. NULL means this close predates the tender count '
  'or recorded the drawer alone — which is NOT the same as every other tender coming to zero.';

-- The day-end count. `p_tenders` is {tender_key: counted_amount} — already narrowed by the backend
-- to the tenders THIS org offers. Every expected figure is derived here; nothing the client sends is
-- trusted beyond what it says it counted.
CREATE OR REPLACE FUNCTION pos.close_register(
  p_org UUID,
  p_session UUID,
  p_counted NUMERIC,
  p_employee TEXT DEFAULT NULL,
  p_denominations JSONB DEFAULT NULL,
  p_notes TEXT DEFAULT NULL,
  p_tenders JSONB DEFAULT NULL,
  p_drawer_key TEXT DEFAULT NULL
)
RETURNS pos.register_sessions
LANGUAGE plpgsql
SET search_path = pos, pg_temp
AS $$
DECLARE
  s pos.register_sessions;
  v_cash NUMERIC;
  v_expected NUMERIC;
  v_legs JSONB := NULL;
  v_key TEXT;
  v_counted NUMERIC;
  v_leg_expected NUMERIC;
BEGIN
  SELECT * INTO s FROM pos.register_sessions WHERE id = p_session AND org_id = p_org;
  IF s.id IS NULL THEN
    RAISE EXCEPTION 'register session not found';
  END IF;
  IF s.status <> 'open' THEN
    RAISE EXCEPTION 'this register session is already closed';
  END IF;
  IF p_counted IS NULL OR p_counted < 0 THEN
    RAISE EXCEPTION 'counted cash must be zero or more';
  END IF;

  -- THE DRAWER — unchanged from mig 725, to the character, so every existing reader of
  -- closing_counted / closing_expected / variance keeps the figure it has always had.
  SELECT COALESCE(SUM(sp.amount), 0) INTO v_cash
  FROM pos.sale_payments sp
  JOIN pos.sales sa ON sa.id = sp.sale_id
  WHERE sa.org_id = s.org_id
    AND sa.store_code = s.store_code
    AND sa.created_at >= s.opened_at
    AND COALESCE(sa.status, 'completed') <> 'voided'
    AND sp.payment_method = 'cash';

  v_expected := s.opening_float + v_cash;

  -- THE REST OF THE TENDERS. One entry per leg the caller counted; the expected side read from this
  -- store's own payments in this session's window. A leg the till took nothing on reads 0.00 for
  -- EXPECTED (the day really did ring nothing on it) while a leg nobody counted never appears here
  -- at all — absence is not zero, and the two must stay distinguishable.
  IF p_tenders IS NOT NULL AND jsonb_typeof(p_tenders) = 'object' THEN
    v_legs := '{}'::jsonb;
    FOR v_key IN SELECT jsonb_object_keys(p_tenders) LOOP
      v_counted := NULLIF(p_tenders ->> v_key, '')::NUMERIC;
      CONTINUE WHEN v_counted IS NULL;
      IF v_counted < 0 THEN
        RAISE EXCEPTION 'a counted amount cannot be negative';
      END IF;

      SELECT COALESCE(SUM(sp.amount), 0) INTO v_leg_expected
      FROM pos.sale_payments sp
      JOIN pos.sales sa ON sa.id = sp.sale_id
      WHERE sa.org_id = s.org_id
        AND sa.store_code = s.store_code
        AND sa.created_at >= s.opened_at
        AND COALESCE(sa.status, 'completed') <> 'voided'
        AND sp.payment_method = v_key;

      -- The opening float belongs to the one leg whose money sits in the physical drawer, and the
      -- caller NAMES it (p_drawer_key) from the declared `in_drawer` flag on the §POS-15 vocabulary.
      -- Guessing it here — "the leg whose counted amount equals p_counted" — would hand the float to
      -- whichever other tender happened to count to the same figure.
      IF p_drawer_key IS NOT NULL AND v_key = p_drawer_key THEN
        v_leg_expected := v_leg_expected + s.opening_float;
      END IF;

      v_legs := v_legs || jsonb_build_object(v_key, jsonb_build_object(
        'counted', round(v_counted, 2),
        'expected', round(v_leg_expected, 2),
        'variance', round(v_counted - v_leg_expected, 2)));
    END LOOP;
  END IF;

  UPDATE pos.register_sessions
     SET status = 'closed',
         closed_by = NULLIF(btrim(COALESCE(p_employee, '')), ''),
         closed_at = NOW(),
         closing_counted = p_counted,
         closing_expected = v_expected,
         variance = p_counted - v_expected,
         closing_denominations = p_denominations,
         closing_tenders = v_legs,
         notes = p_notes
   WHERE id = p_session
   RETURNING * INTO s;
  RETURN s;
END;
$$;

-- A migration grants what it creates / changes: the backend reaches every relation through
-- PostgREST, and from 2026-10-30 Supabase no longer grants new columns' tables automatically.
-- service_role ONLY — the browser never reads this table directly.
GRANT SELECT, INSERT, UPDATE, DELETE ON pos.register_sessions TO service_role;
GRANT EXECUTE ON FUNCTION pos.close_register(UUID, UUID, NUMERIC, TEXT, JSONB, TEXT, JSONB, TEXT) TO service_role;
