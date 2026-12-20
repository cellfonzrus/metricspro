// THE browser home for "may this line be sold with this serial" (§POS-26, owner 2026-12-19:
// *"everytime a sale is made and the item is not in the inventory then the sales rep will have to
// first receive then sell … in case the sales rep just makes that receipt where the imei is in the
// system but the code of that item is used it should be flagged"*).
//
// ★ THE ANSWER IS NOT COMPUTED HERE. ★ It is computed once, server-side, in
// `backend/app/modules/pos/serial_sale.py`, and BOTH the courtesy pre-flight
// (`POST /pos/sales/serial-check`) and the money path (`POST /pos/sales/checkout`) call that same
// function over the same rows. This file asks, and reads the answer. Nothing here decides whether a
// serial is required, which unit a scan names, or what the rep is told — a second opinion in the
// browser is exactly the drift the house forbids, and the browser is never the control besides.
//
// WHY A FILE OF ITS OWN, rather than three fetches inside the register page. The refusal arrives
// through TWO doors — the pre-flight the rep sees while scanning, and the checkout that enforces it
// when the pre-flight was skipped, stale or raced — and the screen must render both the same way.
// Shaping them separately is how one door grows a button the other lacks.
import { api } from '@/lib/client'

/** One refused line, exactly `serial_sale.blockers()["reasons"]`. */
export interface SerialReason {
  verdict: string
  serial: string
  product_id: string
  message: string
  /** The item this scan REALLY is, when the refusal is a wrong product and that row was readable. */
  offer_product_id?: string | null
  /** What to receive, when the remedy is a trip to the receiving screen. */
  receive?: { product_id: string; serial_number: string } | null
}

export interface SerialCheck {
  lines: unknown[]
  blocked: boolean
  /** True when a refusal's remedy is a trip to another screen, so the cart has to survive it. */
  suspend: boolean
  reasons: SerialReason[]
  message: string
  tracks_serials: boolean
}

/** The answer for a cart nothing stops. Also what an unreachable pre-flight resolves to: ★ NO
 *  LOCKOUT ★ — a courtesy call that cannot be made must never stop a cash sale, because the money
 *  path re-asks the same question and mig 1175's trigger asks it a third time inside the
 *  transaction. */
export const NO_SERIAL_BLOCK: SerialCheck = {
  lines: [], blocked: false, suspend: false, reasons: [], message: '', tracks_serials: false,
}

/** The fields the pre-flight needs from a cart line — the product it names and the value scanned
 *  onto it. A line with NO serial is kept on purpose: an unscanned tracked item is itself one of
 *  the refusals, so dropping it would hide the answer. */
export function serialLines(
  // The index signature is the point: a cart line carries a dozen other fields and exactly two of
  // them are the pre-flight's business. Sending the whole line would make the courtesy call a
  // second description of the sale.
  cart: readonly { product_id: string; serial_number?: string | null; [key: string]: unknown }[]
    | undefined,
): { product_id: string; serial_number: string }[] {
  return (cart || []).map(it => ({ product_id: it.product_id, serial_number: it.serial_number || '' }))
}

/** Is it worth asking? Yes when the company tracks its units, and yes when anything was scanned
 *  even where it does not — a scan naming ANOTHER item is refused whatever the company declared,
 *  because that refusal protects the customer from the wrong box rather than the stock count. */
export function askSerialCheck(
  cart: readonly { serial_number?: string | null }[] | undefined,
  tracksSerials: boolean,
): boolean {
  const lines = cart || []
  if (!lines.length) return false
  return tracksSerials || lines.some(it => (it.serial_number || '').trim() !== '')
}

/** What to receive before this sale can be rung, or null when no refusal asks for a receive. */
export function receiveFirst(check: SerialCheck | null | undefined):
  { product_id: string; serial_number: string } | null {
  for (const r of check?.reasons || []) {
    if (r.receive?.serial_number) return r.receive
  }
  return null
}

/** The item a scanned IMEI really belongs to, when a refusal named one. */
export function offeredProductId(check: SerialCheck | null | undefined): string | null {
  for (const r of check?.reasons || []) {
    if (r.offer_product_id) return String(r.offer_product_id)
  }
  return null
}

/** Lift a checkout failure into the SAME shape the pre-flight answers in — or null, so every other
 *  failure stays an ordinary error with its ordinary message. */
export function serialCheckFromError(err: unknown): SerialCheck | null {
  const detail = (err as { detail?: unknown } | null)?.detail
  if (!detail || typeof detail !== 'object') return null
  const d = detail as Record<string, unknown>
  if (d.code !== 'serial_blocked') return null
  const reasons = Array.isArray(d.reasons) ? (d.reasons as SerialReason[]) : []
  return {
    lines: [], blocked: true, suspend: d.suspend === true, reasons,
    message: typeof d.message === 'string' ? d.message : 'This cart cannot be sold as it stands.',
    tracks_serials: true,
  }
}

/** Ask the pre-flight. Never throws: an unreachable courtesy call answers "nothing stops it". */
export async function fetchSerialCheck(
  storeCode: string | null | undefined,
  cart: readonly { product_id: string; serial_number?: string | null }[] | undefined,
): Promise<SerialCheck> {
  try {
    const r = await api('/api/v1/pos/sales/serial-check', {
      method: 'POST',
      body: JSON.stringify({ store_code: storeCode || '', items: serialLines(cart) }),
    })
    return { ...NO_SERIAL_BLOCK, ...(r as Partial<SerialCheck>) }
  } catch {
    return NO_SERIAL_BLOCK
  }
}

export interface SerialLookup {
  serial: string
  found: boolean
  sellable?: boolean
  unit: { id?: string; product_id?: string; status?: string; store_code?: string } | null
  product: { id?: string; short_name?: string; retail_price?: number } | null
  message: string
}

/** SCAN TO PULL: which item is this IMEI? Throws, because here the rep ASKED a question and a
 *  silent "not found" would read as "not in inventory" — two different answers. */
export async function fetchBySerial(serial: string, storeCode: string | null | undefined): Promise<SerialLookup> {
  const q = `serial=${encodeURIComponent(serial)}&store_code=${encodeURIComponent(storeCode || '')}`
  return await api(`/api/v1/pos/inventory/by-serial?${q}`) as SerialLookup
}
