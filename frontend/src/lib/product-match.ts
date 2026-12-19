/**
 * THE browser's answer to "does this product match what the cashier typed" (§POS-24).
 *
 * The server decides this in `backend/app/modules/pos/product_filters.py`, and the register page
 * kept TWO private copies of a narrower rule: the picker's client-side fallback filter and the
 * quick-scan Enter handler. Both read `short_name` and `upc` only, so a cashier who typed a product
 * CODE was told there was no such product — the same defect the server had, reached by a different
 * road. Both now dereference this module, and `harness_pos_product_search_code.py` fails the build
 * if a third copy appears.
 *
 * Keep the rules here in step with the Python module: a plain number is a code (exactly, or as the
 * start of one), anything else is text matched against the name and the UPC.
 */

/** How many digits a typed number may carry and still be a catalog code. Past this it is a barcode
 *  (a UPC, an ICCID, an IMEI) and keeps matching the UPC and the name as it always did. Mirrors
 *  `product_filters.CODE_SEARCH_MAX_DIGITS`. */
export const CODE_SEARCH_MAX_DIGITS = 9

export type MatchableProduct = {
  product_code?: number | null
  short_name: string
  full_name?: string | null
  upc?: string | null
}

/**
 * The digits a search names a PRODUCT CODE with, or '' when it names none.
 *
 * A code is the whole search and nothing else, carries no leading zero (no row stores one) and is
 * ASCII — the same three refusals the server makes, for the same reasons.
 */
export function codeDigits(search: string | null | undefined): string {
  const s = (search ?? '').trim()
  if (!s || s.length > CODE_SEARCH_MAX_DIGITS) return ''
  if (!/^[0-9]+$/.test(s)) return ''
  if (s[0] === '0') return ''
  return s
}

/** True when the product's code IS the typed number or BEGINS with it. */
export function codeMatches(p: MatchableProduct, search: string | null | undefined): boolean {
  const d = codeDigits(search)
  if (!d) return false
  if (p.product_code === null || p.product_code === undefined) return false
  return String(p.product_code).startsWith(d)
}

/** True when the product's name, full name or UPC contains the typed text, ignoring case. */
export function textMatches(p: MatchableProduct, search: string | null | undefined): boolean {
  const s = (search ?? '').trim().toLowerCase()
  if (!s) return true
  return (p.short_name ?? '').toLowerCase().includes(s)
    || (p.full_name ?? '').toLowerCase().includes(s)
    || (p.upc ?? '').toLowerCase().includes(s)
}

/** THE match: a blank search matches everything, otherwise the code or the text. */
export function productMatches(p: MatchableProduct, search: string | null | undefined): boolean {
  if (!(search ?? '').trim()) return true
  return codeMatches(p, search) || textMatches(p, search)
}

/**
 * The product a SCAN or an Enter in the quick box names, or null.
 *
 * A scan is an exact identifier, so an exact UPC wins, then an exact product code; only then does it
 * fall back to the same match the picker uses. Without the code step, typing a catalog number and
 * pressing Enter opened the picker on a search that could not find it either.
 */
export function scanMatch<T extends MatchableProduct>(products: readonly T[],
                                                      typed: string | null | undefined): T | null {
  const q = (typed ?? '').trim()
  if (!q) return null
  const byUpc = products.find(p => (p.upc ?? '') === q)
  if (byUpc) return byUpc
  const d = codeDigits(q)
  if (d) {
    const byCode = products.find(p => String(p.product_code ?? '') === d)
    if (byCode) return byCode
  }
  return products.find(p => productMatches(p, q)) ?? null
}
