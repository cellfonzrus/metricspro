// WHICH VALUES A BOX-GATE FIELD OFFERS — the one home (index §CORE-110).
//
// THE DEFECT THIS REPLACES. The Sales Report derived this list in a top-level `useMemo` that read
// `accFields.categories` / `.products` / `.departments` straight off a piece of state whose initial
// value is `null` — the distinct-value lists only arrive when the Classification-settings modal is
// opened and `/commcalc/sales-fields` answers. A `useMemo` body runs on EVERY render, including the
// first, so the page threw `Cannot read properties of null` before a single byte of data had been
// fetched. Measured 2026-12-26 against all four live companies' own payloads: every one crashed, and
// the route's error boundary showed "This screen didn't load" with no digest (a client-side throw
// carries none), which is why the server logs were clean and `/health` was green throughout.
//
// THE CLASS, NOT THE INSTANCE: *a derivation that runs on every render may not assume that data which
// arrives later has already arrived.* The absence of the lists is a state this function ANSWERS
// ("nothing to offer yet"), never a state it trips over, so the argument is explicitly nullable and
// the caller cannot forget to handle it. `frontend/tools/render-time-null-deref-proof.mjs` fails the
// build if any component goes back to dereferencing a null-initialised state inside a render-time
// hook body or dependency array.
//
// AND IT NEVER OFFERS ANOTHER FIELD'S WORDS. The replaced code tested two field names and fell
// THROUGH to the department list for everything else, so a company gating on `catalog_category` or
// `sku` — both in the platform's own `GATE_FIELDS` allowlist — was handed department values that
// could not match the field being matched on. That is the per-tenant-vocabulary trap of the
// 2026-10-30 rule wearing a different hat: a list that looks like an answer and matches nothing.
// A field this payload carries no values for offers NOTHING, and the screen says so.

/** The distinct sale-line value lists served by `GET /commcalc/sales-fields`. */
export interface SalesFieldLists {
  departments?: unknown
  categories?: unknown
  products?: unknown
  [k: string]: unknown
}

/**
 * The `sales-fields` key each gate field reads its values from. A field absent from this map has no
 * value list in that payload (`catalog_category` comes from the catalog, `sku` from the item
 * record), so it offers nothing rather than another field's words.
 */
const VALUES_KEY: Record<string, keyof SalesFieldLists> = {
  department: 'departments',
  category: 'categories',
  product_desc: 'products',
}

const asStrings = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string' && x !== '') : []

/**
 * The values offered to tick for `field`.
 *
 * `fields` is REQUIRED and nullable on purpose: `null` / `undefined` means the distinct-value lists
 * have not been fetched yet, and the answer is an empty list — never a throw, and never the values
 * of some other field.
 */
export function boxGateValueOptions(field: string, fields: SalesFieldLists | null | undefined): string[] {
  if (!fields) return []
  const key = VALUES_KEY[field]
  if (!key) return []
  return asStrings(fields[key])
}

/** The gate fields this payload can offer values for — for tests and for any future picker. */
export const BOX_GATE_VALUE_FIELDS: readonly string[] = Object.keys(VALUES_KEY)
