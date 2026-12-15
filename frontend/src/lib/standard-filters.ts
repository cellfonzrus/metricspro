// Standard universal report filters (RULE FIVE, §3d) — the PURE logic behind <StandardFilterBar>.
// Core set: period (month OR date-range) · store(s) multi · market · rep/employee(s) multi. This module
// holds ONLY framework-free functions (no React) so it is unit-provable (scratchpad/prove_standard_filters.mjs)
// and reused identically by every report surface that adopts the bar. Filtering is client-side over the rows
// a page already loaded (which are already org-scoped by the caller's JWT) — what-you-see-is-what-exports.

// SORTING IS NOT RE-DERIVED HERE. `lib/table-sort` has been the one home for "how two cells compare"
// and "what a header click does next" since OWNER DIRECTIVE 2026-08-10; this module only gives that
// rule a place in the shared bar (index §CORE-28). A second comparator would drift from the headers.
import { nextSort, sortRows, type SortState } from './table-sort'
// WHO IS STILL ACTIVE IS NOT RE-DERIVED HERE either (owner directive 2026-11-14, §CORE-45).
// `lib/roster-visibility` is the ONE home for "is this store / this person active" — NULL means
// active, and the string 'false' does not. This module only gives that rule a place in the shared
// bar, so every adopting report honours the directive by declaring one accessor.
import { rosterIsActive } from './roster-visibility'
// WHICH SPELLINGS ARE ONE STORE IS NOT RE-DERIVED HERE either (owner directive 2026-12-14).
// `lib/store-market` has been the browser's one home for folding a store key since §CORE-43; the
// store pick is resolved into every spelling of the stores it names by `storePickKeys`, and all
// this module needs from it is that module's own comparison form.
import { squashStore } from './store-market'
// WHICH MANAGER'S WORLD IS NOT RE-DERIVED HERE either (owner directive 2026-12-14). A manager pick
// is resolved into this value's `stores`/`reps` by `lib/manager-filter` — the ONE home for the
// coverage fold, shared with the report frame — and all this module needs from it is the one
// question an empty set cannot answer by itself: was nothing picked, or may this caller see nothing?
import { managerPickIsEmpty } from './manager-filter'

export type { SortState } from './table-sort'

export type StandardFilterValue = {
  /** 'YYYY-MM' (month mode) or 'YYYY-MM-DD' (range start / single day). '' = no period filter. */
  period?: string
  /** 'YYYY-MM-DD' range end (inclusive). Only meaningful in range mode. */
  periodTo?: string
  /** A DAY WINDOW INSIDE A MONTH (owner ask 2026-12-15, 'month-range' mode). On a report FILED by
   *  month — the MA Overview cross-check compares against a carrier report stored per month — the
   *  month must stay in `period`, because it selects WHICH stored report is being cross-checked.
   *  So the days get fields of their own rather than borrowing `period`/`periodTo`, whose meaning
   *  in range mode is the start and end THEMSELVES. Absent / '' = the whole month, which is what
   *  every existing adopter has. */
  dayFrom?: string
  /** 'YYYY-MM-DD' day-window end (inclusive). See `dayFrom`. */
  dayTo?: string
  stores: string[]
  /** THE PICK, RESOLVED INTO EVERY SPELLING (owner directive 2026-12-14). `stores` remains exactly
   *  what the reader ticked — the canonical label per physical store, which is what the control
   *  renders and what an export's scope footer must print. This field carries the same stores as
   *  the roster's other spellings of them (`B-60TH`, `1 S 60th street`), so a report whose rows
   *  carry a carrier code still matches a pick made by address. ABSENT means "not resolved, compare
   *  the pick itself", which is what every adopter did before; PRESENT AND EMPTY means the roster
   *  bound none of the picked spellings, which empties the report rather than widening it. */
  storeKeys?: string[]
  markets: string[]
  reps: string[]
  /** THE PEOPLE PICK, RESOLVED INTO EVERY IDENTIFIER A REPORT MAY BE KEYED ON (owner directive
   *  2026-12-14): the names above AND the `employee_id`s behind them, which is what a manager pick
   *  fills. `reps` stays what the reader ticked. ABSENT means "compare the pick itself"; the
   *  `sel.reps.length` guard still decides whether a people filter exists at all. */
  repKeys?: string[]
  /** WHICH MANAGER'S WORLD (owner directive 2026-12-14) — the employee ids of the managers picked in
   *  the shared bar's Manager control. The pick is RESOLVED into `stores` and `reps` by
   *  `lib/manager-filter.applyManagerPick`, so every consumer that already honours those two
   *  honours this with no change of its own; this field only remembers what was picked, so the
   *  control can render its chips and so `managerPickIsEmpty` can tell "this manager covers nothing
   *  you may see" (report must be EMPTY) from "no manager was picked" (no narrowing at all).
   *
   *  ONE DECLARATION, TWO PRs: §CORE-85 needs this field to exist so `describeStandardFilters` can
   *  NAME the narrowing in an exported file (a narrowing an export cannot name is that section's
   *  whole defect), and §CORE-86 needs it to carry the pick. Both landed the same night and each
   *  declared it; the two comments are folded here rather than left as a duplicate property. */
  managers?: string[]
  /** HOW THE ROWS ARE ORDERED (owner ask 2026-10-31, §CORE-28). One state for the whole page, so the
   *  bar's "Sort by" dropdown and a click on a sortable column header can never disagree about the
   *  order — they read and write this. `null`/absent = the order the report itself produced. */
  sort?: SortState
  /** SHOW THE INACTIVE ONES (owner directive 2026-11-14, §CORE-45). Absent / false — the default —
   *  means a store or person that has been made inactive is NOT shown. Ticking the bar's
   *  "Show inactive" checkbox sets it true. It is a WIDENING, never a narrowing: see
   *  `isStandardInactiveShown` for why it is kept out of `isStandardFilterActive`. */
  showInactive?: boolean
}

/** ONE ACTIVE FILTER, AS AN EXPORTED FILE PRINTS IT: the control's own label and the values picked.
 *  `values` is never empty — a control with nothing picked is not in the list at all. */
export type ExportScopeItem = { label: string; values: string[] }

/** What a caller knows that the value itself does not: the human labels behind the manager ids, and
 *  whether a manager pick resolved to nothing the caller may see. Both optional — a caller that
 *  passes neither still gets an honest description, with ids in place of names. */
export type DescribeFilterOpts = {
  managerLabels?: Record<string, string>
  /** `lib/manager-filter.managerPickIsEmpty(value)` — a manager WAS picked and their coverage
   *  resolves to nothing visible. An empty coverage set is falsy, so without this the footer would
   *  print no filter at all over a file with no rows in it. */
  managerPickIsEmpty?: boolean
}

/** A SORTABLE FIELD, DECLARED BY THE PAGE. The bar is handed these; it has no list of its own and no
 *  default — a default list of column names is one report's (and in the worst case one tenant's)
 *  vocabulary answering for everybody, which is the class the owner directive of 2026-10-30 bans.
 *  `kind` only decides how the two directions are WORDED; the comparison itself is `table-sort`'s,
 *  which infers money/date/text from the cell. */
export type SortFieldKind = 'text' | 'number' | 'date'

/** A row, as a declaration sees it: a bag of named cells. DELIBERATELY NOT GENERIC over the page's
 *  own row interface — the declarations travel through the shared bar (which renders labels and never
 *  reads a cell), and a generic would make every adopter cast at that boundary. A getter therefore
 *  reads a named cell and returns it; it does no arithmetic, because comparing is `table-sort`'s job. */
export type SortRow = Record<string, unknown>

export type SortFieldDecl = {
  field: string
  label: string
  kind?: SortFieldKind
  get: (row: SortRow) => unknown
}

const DIR_WORDS: Record<SortFieldKind, [string, string]> = {
  text: ['A\u2013Z', 'Z\u2013A'],
  number: ['low \u2192 high', 'high \u2192 low'],
  date: ['oldest first', 'newest first'],
}

/** Reads one cell THROUGH the page's declaration. A field nobody declared has no cell — it returns
 *  undefined rather than reaching into the row, so a sort can never read a column the page did not
 *  offer (the same posture as the option lists: what you can filter by is what you were given). */
export function sortFieldCell<T>(fields: SortFieldDecl[], row: T, field: string): unknown {
  const f = (fields || []).find(x => x.field === field)
  return f ? f.get(row as SortRow) : undefined
}

/** The dropdown's options: every declared field, in both directions, worded for what it holds.
 *  EMPTY when the page declared nothing — nothing declared means nothing offered, and the bar then
 *  renders no sort control at all rather than falling back to somebody else's columns. */
export function sortSelectOptions(fields: SortFieldDecl[]): { value: string; label: string }[] {
  const out: { value: string; label: string }[] = []
  for (const f of fields || []) {
    const [up, down] = DIR_WORDS[f.kind || 'text']
    out.push({ value: `${f.field}:asc`, label: `${f.label} (${up})` })
    out.push({ value: `${f.field}:desc`, label: `${f.label} (${down})` })
  }
  return out
}

/** The `<select>` value for a sort state; '' means "the report's own order". */
export function sortSelectValue(sort: SortState | undefined): string {
  return sort && sort.field ? `${sort.field}:${sort.dir}` : ''
}

/** '' / 'field' / 'field:asc' / 'field:desc' -> a sort state. An unrecognised direction reads as
 *  ascending rather than throwing: the control is a view, and a bad value must not blank a report. */
export function parseSortSelect(v: string | undefined): SortState {
  const s = norm(v)
  if (!s) return null
  const [field, dir] = s.split(':')
  if (!field) return null
  return { field, dir: dir === 'desc' ? 'desc' : 'asc' }
}

/** True when the rows are being REORDERED. Deliberately NOT part of `isStandardFilterActive`: a sort
 *  hides nothing, and a page that counts it as a filter would tell the user rows were left out. */
export function isStandardSortActive(sel: StandardFilterValue): boolean {
  return !!(sel?.sort && sel.sort.field)
}

/** A header click, applied to the shared value: asc -> desc -> off on the same column, ascending on a
 *  new one. The transition is `table-sort.nextSort` — the headers' own rule, not a second copy. */
export function toggleStandardSort(sel: StandardFilterValue, field: string): StandardFilterValue {
  return { ...sel, sort: nextSort(sel?.sort ?? null, field) }
}

/** THE ORDERED VIEW. Rows already filtered, ordered by `sel.sort` through the page's declaration.
 *  Returns the SAME array reference when there is nothing to do (no sort, nothing declared, or a
 *  field this page does not declare), so a report's own order is the default and cheap. */
export function sortStandard<T>(rows: T[], sel: StandardFilterValue, fields: SortFieldDecl[]): T[] {
  const sort = sel?.sort ?? null
  if (!sort || !sort.field) return rows
  if (!(fields || []).some(f => f.field === sort.field)) return rows
  return sortRows(rows, sort, (row: T, field: string) => sortFieldCell(fields, row, field))
}

export type FieldAccessors<T> = {
  store?: (r: T) => string | null | undefined
  market?: (r: T) => string | null | undefined
  rep?: (r: T) => string | null | undefined
  /** Returns a row date as anything Date-parseable / a YYYY-MM-DD-ish string, for the period filter. */
  date?: (r: T) => string | null | undefined
  /** THE ROW'S ACTIVE FLAG, as the row carries it (`r.is_active`, `r.store?.is_active`, …). Declaring
   *  it is what switches the directive on for a report: inactive rows then drop out unless
   *  "Show inactive" is ticked. A page that declares NOTHING hides nothing — a report whose rows do
   *  not carry the flag must not have rows removed behind its back, and must not be offered a
   *  checkbox that silently does nothing. The value is judged by `rosterIsActive`, never by
   *  truthiness. */
  active?: (r: T) => unknown
}

const norm = (v: any): string => (v == null ? '' : String(v)).trim()

/** Case-insensitive comparison key (OWNER DIRECTIVE 2026-07-18 "do a case insensitive match"). Trim +
 *  lowercase. Used ONLY for equality/dedup — DISPLAY labels always keep their original (first-seen) casing.
 *  Consequence: case-variant duplicates of one store/rep collapse to a single option, and picking it now
 *  matches every casing of that value (previously the other variant's rows were silently excluded). For
 *  data whose casing is already consistent this is a no-op (fold(x) vs fold(y) === x vs y). */
const foldKey = (v: any): string => norm(v).toLowerCase()

/** A row date normalized to YYYY-MM-DD (best-effort; '' when unparseable). */
export function ymd(v: any): string {
  const s = norm(v)
  if (!s) return ''
  const m = s.match(/(\d{4})[-/](\d{1,2})[-/](\d{1,2})/)
  if (m) return `${m[1]}-${m[2].padStart(2, '0')}-${m[3].padStart(2, '0')}`
  const d = new Date(s)
  return isNaN(d.getTime()) ? '' : d.toISOString().slice(0, 10)
}

/** The value a MONTH DROPDOWN should show for the current selection, given the month options it is
 *  rendering. One home because the bar previously decided this inline with two contradictory rules: it
 *  selected `period` only when it was seven characters long (ISO 'YYYY-MM'), while also appending an
 *  option for a `period` the list does not carry — so a surface whose months are spelled 'August 2026'
 *  (a carrier statement's own spelling, which this platform stores as a period) rendered its dropdown
 *  with NOTHING selected even though the month was chosen and the report below it was that month's.
 *
 *  The rule: show whatever is selected. '' means "no month chosen" and is the only empty case. ISO
 *  periods are unaffected — `monthSelectValue('2026-08', [...])` is '2026-08' either way — so this is
 *  a no-op for every adopter whose months are ISO and a fix for every adopter whose months are not. */
export function monthSelectValue(period: string | undefined): string {
  return norm(period)
}

/** True when a chosen month is NOT one of the dropdown's options and the dropdown must therefore carry
 *  an option of its own for it — otherwise the browser has nothing to select and the control renders
 *  blank over a report that is showing that month. */
export function monthNeedsOwnOption(period: string | undefined, periods?: string[]): boolean {
  const p = norm(period)
  return !!p && !(periods || []).includes(p)
}

export function emptyStandardFilter(period = ''): StandardFilterValue {
  return { period, periodTo: '', dayFrom: '', dayTo: '', stores: [], markets: [], reps: [],
           managers: [], sort: null, showInactive: false }
}

/** True when any of the four core filters is narrowing the result. Period alone counts only in range mode
 *  (in month mode `period` usually drives the server query, not a client narrowing) — callers pass
 *  `countPeriod` to include it. */
export function isStandardFilterActive(sel: StandardFilterValue, countPeriod = false): boolean {
  return (
    sel.stores.length > 0 || sel.markets.length > 0 || sel.reps.length > 0 ||
    (sel.managers || []).length > 0 ||
    // A DAY WINDOW IS A NARROWING WHATEVER THE PERIOD MODE IS, which is why it is not behind
    // `countPeriod`: in 'month-range' mode the month drives the server query (not a narrowing) and
    // the days narrow inside it, so the two cannot share one answer.
    !!sel.dayFrom || !!sel.dayTo ||
    (countPeriod && (!!sel.period || !!sel.periodTo))
  )
}

// ── WHICH FILTERS PRODUCED THIS FILE — ONE HOME (index §CORE-85) ──────────────────────────────────
// THE DEFECT, 2026-12-14: the owner exported Executive MTD for December 2026 twice, a minute apart,
// and read the two files as one report contradicting itself — 16 stores / 466 activations against
// 1 store / 4. Both were right. One was filtered to markets NYC + NJ + LI, the other to one store AND
// one rep, and NOTHING in either file said so: an export records who and when, never what it was
// narrowed by. A figure whose basis is unstated cannot be checked, which is the same class as the GP
// figure (§58.8) and the gap chip that said "vs declared" on the declared basis (§48.11).
//
// THE FIX IS NOT PER-REPORT. This derives the printable scope from the SAME `StandardFilterValue` the
// shared bar reads and writes, so a filter the bar can SET cannot be a filter the footer OMITS — and
// every one of the surfaces carrying the bar gets it by passing one prop. The server builds the
// printed sentence from this list (`app/core/export_scope.py`), audits it on the export row, and
// stamps it into the watermark, so the file's own account of itself is SERVER-derived like the rest
// of the watermark rather than something the browser asserts.
//
// PURE and TOTAL: it never throws on a partial or absent value, because an export must not be lost
// over its own footer, and an older caller holding a hand-built value is a narrowing of nothing.
export function describeStandardFilters(sel: StandardFilterValue,
                                        opts: DescribeFilterOpts = {}): ExportScopeItem[] {
  const out: ExportScopeItem[] = []
  const s = sel || ({} as StandardFilterValue)
  const picked = (v: string[] | undefined): string[] =>
    (Array.isArray(v) ? v : []).map(x => String(x ?? '').trim()).filter(Boolean)

  // A DATE RANGE IS NAMED; A MONTH IS NOT. The month is already in the report's own title (and in
  // the file name), so printing it again adds nothing — but an explicit from→to window appears in no
  // title and is exactly the kind of narrowing that makes two runs disagree.
  const from = String(s.period || '').trim()
  const to = String(s.periodTo || '').trim()
  if (to) out.push({ label: 'Dates', values: [from ? `${from} to ${to}` : `through ${to}`] })

  // THE SAME RULE FOR A DAY WINDOW INSIDE A MONTH ('month-range', §COMMCALC-127). The month itself
  // is still not printed — it is in the title — but the days inside it are the narrowing that makes
  // two runs of one report disagree, and the one §CORE-85 exists to name. Either end alone counts.
  const dFrom = String(s.dayFrom || '').trim()
  const dTo = String(s.dayTo || '').trim()
  if (dFrom || dTo) {
    out.push({ label: 'Dates',
               values: [dFrom && dTo ? `${dFrom} to ${dTo}` : (dFrom ? `from ${dFrom}` : `through ${dTo}`)] })
  }

  // Market before store before person: widest narrowing first, so the footer reads top-down like the
  // bar itself does.
  const m = picked(s.markets); if (m.length) out.push({ label: 'Markets', values: m })
  const st = picked(s.stores); if (st.length) out.push({ label: 'Stores', values: st })
  const r = picked(s.reps); if (r.length) out.push({ label: 'People', values: r })

  // A MANAGER PICK IS NAMED EVEN THOUGH ITS DETAIL RIDES stores/reps. `manager-filter` resolves the
  // pick INTO those arrays, so they carry which stores and people — but a pick resolving to nothing
  // visible leaves both empty, and an empty set is falsy. Left undescribed that reads as "no filter"
  // over an empty file, which is the plausible-looking zero this whole section exists to refuse.
  const mg = picked(s.managers)
  if (mg.length) {
    const names = mg.map(id => (opts.managerLabels || {})[id] || id)
    out.push({ label: 'Manager',
               values: opts.managerPickIsEmpty ? names.map(n => `${n} (no visible coverage)`) : names })
  }

  // SHOWING THE INACTIVE ONES WIDENS rather than narrows, which is why `isStandardFilterActive`
  // leaves it out — but it still changes which rows the file holds, and two files that differ only
  // by it must be tellable apart. Labelled "Showing" rather than listed among the narrowings.
  if (isStandardInactiveShown(s)) {
    out.push({ label: 'Showing', values: ['inactive stores and people included'] })
  }

  // A SORT IS DELIBERATELY ABSENT: it reorders the rows and removes none of them, so it cannot make
  // two exports disagree about a total.
  return out
}

/** True when INACTIVE ROWS ARE BEING SHOWN. Deliberately NOT part of `isStandardFilterActive`: the
 *  default (hiding them) is the platform's own posture rather than something the user chose, and
 *  showing them hides nothing — so neither state means "a filter is narrowing this report". The bar
 *  reads this separately, because Clear must still be able to put the default back. */
export function isStandardInactiveShown(sel: StandardFilterValue): boolean {
  return !!sel?.showInactive
}

/** HOW MANY ROWS THE DEFAULT IS HIDING — what a report needs in order to say so out loud instead of
 *  quietly shrinking. 0 when the page declares no active accessor (nothing is being hidden) and 0
 *  while "Show inactive" is on. Counted over the rows the page LOADED, before the other filters, so
 *  the sentence means "this report is leaving out N inactive ones", not "N of the rows you can see". */
export function standardInactiveHidden<T>(rows: T[], sel: StandardFilterValue,
                                          acc: FieldAccessors<T>): number {
  if (!acc.active || sel?.showInactive) return 0
  return (rows || []).reduce(
    (n, r) => (rosterIsActive({ is_active: acc.active!(r) }) ? n : n + 1), 0)
}

function periodOk(rowDate: string, sel: StandardFilterValue): boolean {
  const from = norm(sel.period)
  const to = norm(sel.periodTo)
  if (!from && !to) return true
  const d = ymd(rowDate)
  if (!d) return false                                   // a period filter is set but the row has no date → excluded
  if (from && to) return d >= ymd(from) && d <= ymd(to)  // inclusive range
  if (from && from.length === 7) return d.slice(0, 7) === from   // month match
  if (from && from.length >= 10) return d >= ymd(from)   // from a start date onward
  if (to) return d <= ymd(to)
  return true
}

export function matchesStandardFilter<T>(row: T, sel: StandardFilterValue, acc: FieldAccessors<T>): boolean {
  // A MANAGER WHOSE COVERAGE THIS CALLER MAY NOT SEE EMPTIES THE REPORT (owner directive
  // 2026-12-14). The pick is otherwise carried entirely by `stores`/`reps` below — see
  // `lib/manager-filter` for why it is resolved into those two rather than matched here — but an
  // empty reach is FALSY, and a filter of "no stores at all" would otherwise narrow nothing and
  // serve the whole company under a manager's name. One home answers which of the two it is.
  if (managerPickIsEmpty(sel)) return false
  // Case-insensitive membership (foldKey): a selection stored with any casing matches a row of any casing,
  // so a case-variant of a selected store/rep is INCLUDED (was silently excluded), and a pre-fix selection
  // held in component state (original casing) still round-trips after option dedupe.
  // THE STORE THE READER TICKED IS ONE STORE, HOWEVER THIS REPORT'S FEED SPELLS IT (owner
  // directive 2026-12-14). `storeKeys` is the pick RESOLVED into every spelling of those stores by
  // `lib/store-market.storePickKeys` — the one home for "which spellings are one store" in the
  // browser — and it is compared with `squashStore`, the same accent/case/punctuation fold the
  // market resolver uses, so `B - 2612` is `B-2612`. Present and empty means the resolution
  // answered NOTHING, never "no filter was asked for": the `sel.stores.length` guard still decides
  // whether a store filter exists at all, so such a pick empties the report instead of widening it.
  if (sel.stores.length && acc.store) {
    const keys = sel.storeKeys ? sel.storeKeys : sel.stores
    const useSquash = !!sel.storeKeys
    const k = useSquash ? squashStore(acc.store(row)) : foldKey(acc.store(row))
    if (!keys.some(s => (useSquash ? squashStore(s) : foldKey(s)) === k)) return false
  }
  if (sel.markets.length && acc.market) { const k = foldKey(acc.market(row)); if (!sel.markets.some(m => foldKey(m) === k)) return false }
  if (sel.reps.length && acc.rep) {
    const keys = sel.repKeys ? sel.repKeys : sel.reps
    const k = foldKey(acc.rep(row))
    if (!keys.some(r => foldKey(r) === k)) return false
  }
  if (acc.date && (sel.period || sel.periodTo) && !periodOk(acc.date(row) as string, sel)) return false
  // THE DIRECTIVE, applied once for every adopting report: an inactive store or person is out unless
  // the user asked to see them. Last, so it reads as the final word on a row that otherwise matched.
  if (acc.active && !sel.showInactive && !rosterIsActive({ is_active: acc.active(row) })) return false
  return true
}

export function filterRows<T>(rows: T[], sel: StandardFilterValue, acc: FieldAccessors<T>): T[] {
  return rows.filter(r => matchesStandardFilter(r, sel, acc))
}

/** Distinct, sorted option lists derived from the ALREADY-org-scoped loaded rows — a pick-don't-type
 *  source for pages with no dedicated roster endpoint (the options are exactly the values present, so a
 *  filter can never reference data outside the tenant). Reps carry an email sublabel when available. */
export function optionsFromRows<T>(
  rows: T[], acc: FieldAccessors<T> & { repEmail?: (r: T) => string | null | undefined },
): { stores: string[]; markets: string[]; reps: { id: string; label: string; sublabel?: string }[] } {
  // foldKey → first-seen ORIGINAL-casing display value. Dedup is case-insensitive (one "Store A"/"store a"
  // option, not two) but the label shown is whatever casing appeared first in the rows.
  const stores = new Map<string, string>(), markets = new Map<string, string>()
  const reps = new Map<string, { label: string; email: string }>()  // foldKey → first-seen name + email
  for (const r of rows) {
    if (acc.store) { const v = norm(acc.store(r)); if (v) { const k = foldKey(v); if (!stores.has(k)) stores.set(k, v) } }
    if (acc.market) { const v = norm(acc.market(r)); if (v) { const k = foldKey(v); if (!markets.has(k)) markets.set(k, v) } }
    if (acc.rep) { const v = norm(acc.rep(r)); if (v) { const k = foldKey(v); if (!reps.has(k)) reps.set(k, { label: v, email: norm(acc.repEmail?.(r)) }) } }
  }
  return {
    stores: [...stores.values()].sort(),
    markets: [...markets.values()].sort(),
    reps: [...reps.values()].sort((a, b) => a.label.localeCompare(b.label))
      .map(({ label, email }) => (email ? { id: label, label, sublabel: email } : { id: label, label })),
  }
}
