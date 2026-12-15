// WHICH MANAGER IS THIS ROW UNDER — the ONE browser home for the generalized Manager report filter.
//
// OWNER DIRECTIVE 2026-12-14: every report under the Sales, MTD and Finance groups gets one more
// filter — Manager — and picking a manager shows the people under them (and their stores, where the
// report is store-grained). ONE control for DM / market manager / regional manager, because those
// are one question asked at three rungs of one tree; a control per title would be per-tenant code
// by another name (RULE TWO).
//
// WHY THE PICK IS RESOLVED INTO THE STORE AND PEOPLE SELECTIONS, rather than matched as a fourth
// dimension of its own. Every report surface on this platform already honours `stores` and `reps` —
// the client fold does (`matchesStandardFilter`), the exporters do (what-you-see-is-what-exports),
// and the server-folded reports take them as query parameters. Resolving the manager into those two
// vocabularies therefore reaches EVERY report through machinery that already exists, cannot widen
// anything (it only ever adds a narrowing), and is visible to the reader: picking a manager ticks
// that manager's stores and people in the pickers beside it, so nobody has to guess what the filter
// did. A fourth private dimension would have to be taught to each of those consumers one at a time,
// which is exactly the duplicate-path defect the house rules forbid.
//
// The option list itself is the SERVER's (`GET /core/filter-options` → `managers`), already bounded
// to what the caller may see and derived from explicit `storeops.org_managers` assignments — never
// from `employees.org_unit_id`, which is a PLACEMENT and not a statement of responsibility.
//
// PURE: no React, no fetch. Proven by `frontend/prove_manager_filter.mjs`, which drives this module.
import type { StandardFilterValue } from './standard-filters'

export type ManagerOption = {
  id: string
  label: string
  sublabel?: string
  /** Every spelling of every store this manager covers, already bounded by the server. */
  stores: string[]
  /** The people under them — home store UNION where they actually worked — with alias spellings. */
  reps: string[]
  /** THE SAME PEOPLE, BY `employee_id`. Most reports print a person's NAME and match on the list
   *  above; a few are keyed on the id (the CRM activity report prints that column verbatim), and a
   *  name compared with an id matches NOTHING — a control offered on such a report would be silent,
   *  which is worse than a control that is absent. Optional: a server that has not been upgraded
   *  yet simply sends none, and the name match is unchanged. */
  rep_ids?: string[]
  /** The markets of the stores above. Several reports are MARKET-grained (a market column and no
   *  store column at all), and judging a market cell against store spellings would empty every one
   *  of them. Derived server-side from the bounded store set, so it names no market the caller may
   *  not read. */
  markets?: string[]
  store_count?: number
  rep_count?: number
  market_count?: number
}

export type ManagerReach = { stores: string[]; reps: string[]; repIds: string[]; markets: string[] }

/** What a surface says when the tenant has named no manager at all. A blank dropdown reads as a
 *  broken feature; this names the setup step instead. Kept in step with the server's own note by
 *  `prove_manager_filter.mjs`, which reads both. */
export const NO_MANAGERS_NOTE =
  'No manager assignments exist for this company yet, so there is nobody to filter by. ' +
  'An administrator assigns managers to org units under Configuration → Org chart.'

const norm = (v: unknown): string => (v == null ? '' : String(v)).trim()
const fold = (v: unknown): string => norm(v).toLowerCase()

function uniq(values: Iterable<string>): string[] {
  const seen = new Map<string, string>()
  for (const v of values) {
    const s = norm(v)
    if (s && !seen.has(fold(s))) seen.set(fold(s), s)
  }
  return [...seen.values()].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()))
}

/** THE UNION of the picked managers' coverage. Several managers picked = their union, because the
 *  question a reader asks with two names ticked is "these two teams", not "stores both of them
 *  manage" (several live managers share an identical span, so an intersection would also read as a
 *  single manager half the time). An id nobody offered contributes nothing — it cannot invent a
 *  store, which is what stops a typed URL from widening anything. */
export function managerReach(options: ManagerOption[] | undefined, picked: string[] | undefined): ManagerReach {
  const want = new Set((picked || []).map(fold).filter(Boolean))
  const stores: string[] = []
  const reps: string[] = []
  const repIds: string[] = []
  const markets: string[] = []
  for (const o of options || []) {
    if (!want.has(fold(o?.id))) continue
    stores.push(...(o.stores || []))
    reps.push(...(o.reps || []))
    repIds.push(...(o.rep_ids || []))
    markets.push(...(o.markets || []))
  }
  return { stores: uniq(stores), reps: uniq(reps), repIds: uniq(repIds), markets: uniq(markets) }
}

/** True when a manager is picked but their coverage resolves to NOTHING the caller may read. The
 *  report must then come back EMPTY — never full. This is the falsy-empty-set trap of
 *  `core.scope.bounded_markets`, in the browser: "may see nothing" and "nothing was asked" are two
 *  facts, and an empty store list means the first one here. */
export function managerPickIsEmpty(sel: StandardFilterValue | undefined): boolean {
  const picked = (sel?.managers || []).filter(Boolean)
  if (!picked.length) return false
  return !(sel?.stores || []).length && !(sel?.reps || []).length
    && !(sel?.markets || []).length
}

/** THE PICK, APPLIED. Returns a new filter value whose `managers` is the pick and whose `stores` /
 *  `reps` are that pick's reach.
 *
 *  A store the user had already ticked is KEPT when it is inside the reach — picking a manager
 *  after narrowing to one of their stores must not undo the narrowing — and dropped when it is not,
 *  because a manager's report may not show a store they do not manage. Clearing the pick clears
 *  both lists: they were the manager's, and leaving nineteen stores ticked behind a removed chip is
 *  how a reader ends up mis-reading a report. Pure. */
export function applyManagerPick(sel: StandardFilterValue, options: ManagerOption[] | undefined,
                                 picked: string[]): StandardFilterValue {
  const ids = uniq(picked || [])
  // `storeKeys` travels with `stores` ALWAYS, never through the spread: it is the store pick
  // resolved into every spelling (§CORE-43's fold), so a value left over from a store the reader
  // ticked BEFORE choosing a manager would keep narrowing to that store under the manager's name.
  if (!ids.length) return { ...sel, managers: [], stores: [], storeKeys: [], reps: [], repKeys: [], markets: [] }
  const reach = managerReach(options, ids)
  const inReach = new Set(reach.stores.map(fold))
  const keptStores = (sel.stores || []).filter(s => inReach.has(fold(s)))
  const inMarkets = new Set(reach.markets.map(fold))
  const keptMarkets = (sel.markets || []).filter(m => inMarkets.has(fold(m)))
  return {
    ...sel,
    managers: ids,
    stores: keptStores.length ? uniq(keptStores) : reach.stores,
    // A manager's `stores` are ALREADY every spelling the roster knows of their stores (the server
    // composes them that way), so the resolution is the pick itself — stated rather than left
    // absent, so that no earlier store pick's spellings survive here.
    storeKeys: keptStores.length ? uniq(keptStores) : reach.stores,
    reps: reach.reps,
    // `repKeys` is to `reps` what `storeKeys` is to `stores`: the pick resolved into every
    // identifier a report may be keyed on — the names AND the employee ids behind them. Set here
    // always, never through the spread, for the same reason.
    repKeys: uniq([...reach.reps, ...reach.repIds]),
    // The markets are set too, because a market-grained report carries no store column to narrow;
    // a market the user had already picked survives only when the manager covers it.
    markets: keptMarkets.length ? uniq(keptMarkets) : reach.markets,
  }
}

/** The dropdown's own options, with the coverage stated on each row. A reader picking "Ismail"
 *  deserves to know it means nineteen stores before the report redraws. */
export function managerSelectOptions(options: ManagerOption[] | undefined):
    { id: string; label: string; sublabel: string }[] {
  return (options || [])
    .filter(o => norm(o?.id))
    .map(o => {
      const bits: string[] = []
      if (norm(o.sublabel)) bits.push(norm(o.sublabel))
      const sc = o.store_count ?? (o.stores || []).length
      const rc = o.rep_count ?? (o.reps || []).length
      if (sc) bits.push(`${sc} store${sc === 1 ? '' : 's'}`)
      if (rc) bits.push(`${rc} ${rc === 1 ? 'person' : 'people'}`)
      return { id: norm(o.id), label: norm(o.label) || norm(o.id), sublabel: bits.join(' · ') }
    })
}

/** Is a row's store / rep inside the picked managers' reach? For the shared report frame, whose
 *  rows are columns rather than a declared accessor set. Both absent (the page carries neither a
 *  store nor a person column) = the filter CANNOT answer, and the caller must not offer it — see
 *  `managerFilterApplies`. */
export function rowUnderManager(reach: ManagerReach,
                                row: { store?: unknown; rep?: unknown; market?: unknown }): boolean {
  const stores = new Set(reach.stores.map(fold))
  // The ids count as rep keys here too: a ReportShell report whose person column holds an
  // `employee_id` must be judged against the ids, or every one of its rows reads as another
  // manager's and the report comes back empty.
  const reps = new Set([...reach.reps, ...(reach.repIds || [])].map(fold))
  const markets = new Set((reach.markets || []).map(fold))
  const hasStore = row.store !== undefined && norm(row.store) !== ''
  const hasRep = row.rep !== undefined && norm(row.rep) !== ''
  const hasMarket = row.market !== undefined && norm(row.market) !== ''
  if (hasRep && !reps.has(fold(row.rep))) return false
  if (hasStore && !stores.has(fold(row.store))) return false
  // A MARKET CELL IS JUDGED AGAINST MARKETS, NEVER AGAINST STORE SPELLINGS. Judged only when the
  // row carries no store of its own: on a row that has both, the store is the finer fact and a
  // market match would re-admit the market's other stores.
  if (!hasStore && hasMarket && !markets.has(fold(row.market))) return false
  if (!hasRep && !hasStore && !hasMarket) return false   // nothing to judge → not this manager's row
  return true
}

/** May this surface offer the Manager control at all? Only where it can answer the question — it
 *  needs a store column or a person column. The same posture as the bar's sort and "show inactive"
 *  controls: a control that cannot change what is on screen must not be offered, because a filter
 *  that silently does nothing is worse than no filter at all. */
export function managerFilterApplies(hasStore: boolean, hasRep: boolean,
                                     hasMarket = false): boolean {
  return !!(hasStore || hasRep || hasMarket)
}

/** The part of `GET /core/filter-options` this module's callers read. Declared so that unpacking
 *  the server's answer does not need an `any` at each call site, and so the shape is written down
 *  ONCE: three surfaces fetch these options (the filter bar's roster call, the same bar's
 *  default-on call, and the report frame's), and three private unpackings of one payload is the
 *  duplicate defect the house rules forbid. */
export type ManagerOptionsPayload = {
  managers?: unknown
  managers_note?: string
  unreached_stores?: unknown
}

type RawManager = {
  id?: unknown; label?: unknown; sublabel?: unknown
  stores?: unknown; reps?: unknown; rep_ids?: unknown; markets?: unknown
  store_count?: unknown; rep_count?: unknown; market_count?: unknown
}

const strList = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(x => String(x ?? '')).filter(Boolean) : []
const num = (v: unknown): number | undefined => (typeof v === 'number' ? v : undefined)

/** Read the served manager options, keeping only what is well formed. A manager with no id cannot
 *  be picked and so is not offered; everything else degrades to an empty list rather than throwing,
 *  because these options must never be able to blank a report page. */
export function managerOptionsFrom(payload: ManagerOptionsPayload | null | undefined): ManagerOption[] {
  const raw = payload?.managers
  if (!Array.isArray(raw)) return []
  const out: ManagerOption[] = []
  for (const r of raw as RawManager[]) {
    const id = String(r?.id ?? '')
    if (!id) continue
    out.push({
      id,
      label: String(r?.label ?? id),
      sublabel: r?.sublabel ? String(r.sublabel) : '',
      stores: strList(r?.stores),
      reps: strList(r?.reps),
      rep_ids: strList(r?.rep_ids),
      markets: strList(r?.markets),
      store_count: num(r?.store_count),
      rep_count: num(r?.rep_count),
      market_count: num(r?.market_count),
    })
  }
  return out
}
