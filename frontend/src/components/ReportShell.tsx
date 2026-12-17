'use client'
// ReportShell — the universal report/dashboard frame. Give it the SAME `columns` (ExportColumn[])
// and `rows` a page already builds for export, and it adds, for free and identically everywhere:
//   • a filter bar — quick By-rep / By-store / By-date (from→to) / By-month dropdowns (auto-detected
//     from the columns), PLUS "＋ Add filter" so the user can filter on ANY column (contains / = / ≥ / ≤);
//   • "Group by ▸ <column>" — pick any column to group rows under, with money subtotals + a grand total;
//   • Export to Excel / PDF / Print (lib/export) and 📤 Send to a rep via email / WhatsApp (lib/send-report),
//     both operating on the CURRENTLY FILTERED rows.
// Filtering/grouping is client-side over the rows the page already loaded — no backend change to adopt.
import { Fragment, useCallback, useMemo, useState, useEffect } from 'react'
import DateField from '@/components/DateField'
import { ExportButtons, type ExportColumn, type ExportPayload, type ExportScopeItem } from '@/lib/export'
import { describeStandardFilters, type StandardFilterValue } from '@/lib/standard-filters'
import { SendReportButton } from '@/lib/send-report'
import { useColumnResize, ResizeHandle } from '@/lib/col-resize'
import { computeTotalRow, computeTotalScope, moneyText, isUnmeasured } from '@/lib/report-totals'
import { SortableTh, useTableSort } from '@/components/SortableTh'
import { apiCached, LOOKUP } from '@/lib/cache'
// WHICH MANAGER'S WORLD (owner directive 2026-12-14, §CORE-86) — the same control the shared
// <StandardFilterBar> renders, over the SAME fold. `lib/manager-filter` is the one home: this frame
// has columns where the bar has declared accessors, and a second copy of "which stores is this
// manager over" would answer the same pick differently on the two halves of the platform.
import { managerReach, managerFilterApplies, rowUnderManager, managerOptionsFrom, type ManagerOption, type ManagerOptionsPayload } from '@/lib/manager-filter'

type Col = ExportColumn
type Filter = { field: string; op: string; value: string }

const REP_RE = /\b(rep|salesperson|sales person|employee|advocate|associate|agent|sold ?by|closer|user ?login|username)\b/i
const STORE_RE = /\b(store|location|address|door|branch|site|market|dealer)\b/i
// WHICH OF THOSE WORDS IS A MARKET, AND WHICH IS A STORE. `STORE_RE` deliberately lumps them for
// the quick store dropdown — picking "Market" there still narrows usefully — but the MANAGER filter
// cannot: a manager's coverage is a set of store spellings and a set of market names, and judging a
// market cell against store spellings empties the report. Live, `/commcalc/sales-comparison` lists
// Market BEFORE Store, so `cols.find(role === 'store')` returns its market column; without this
// split, picking a manager there would have returned nothing and the reader would believe the zero.
const MARKET_ONLY_RE = /\b(market|region|territory|area)\b/i
const isMarketHeader = (c: Col) => !c.role && MARKET_ONLY_RE.test(c.header || '')
const DATE_RE = /\b(date|day)\b/i
const MONTH_RE = /\b(month|period)\b/i

const key = (c: Col) => c.field || c.header
const isMoney = (c: Col) => !!c.money || c.type === 'money'
function colType(c: Col): 'text' | 'money' | 'number' | 'date' {
  if (c.type) return c.type
  if (c.money) return 'money'
  return 'text'
}
function detectRole(c: Col): 'rep' | 'store' | 'date' | 'month' | null {
  if (c.role) return c.role
  const t = colType(c)
  if (t === 'date') return 'date'
  const h = c.header || ''
  if (MONTH_RE.test(h)) return 'month'
  if (DATE_RE.test(h)) return 'date'
  if (REP_RE.test(h)) return 'rep'
  if (STORE_RE.test(h)) return 'store'
  return null
}
// The notice bar's three tones. Same semantic palette as NarrativeBanner so a warning on a report
// and a warning on a banner do not read as two different severities.
const NOTICE = {
  info: { accent: 'var(--text3)', tint: 'var(--surface2)' },
  warn: { accent: 'var(--amber, #f59e0b)', tint: 'color-mix(in srgb, var(--amber, #f59e0b) 8%, var(--surface))' },
  good: { accent: 'var(--green)', tint: 'color-mix(in srgb, var(--green) 8%, var(--surface))' },
} as const
const str = (v: any) => (v == null ? '' : String(v))
const num = (v: any) => { const n = Number(String(v).replace(/[^0-9.-]/g, '')); return isNaN(n) ? null : n }
// WHAT A MONEY CELL SHOWS is `report-totals.moneyText` and nothing else (owner report 2026-11-09).
// This read `Number(n) || 0`, so a column whose value was the WORD "not measured" printed $0.00 —
// see that home for the class. On screen an ABSENT value keeps its long-standing $0.00, which is
// moneyText's default, so the 665 money columns that never say a word are unchanged.
const money = (n: any) => moneyText(n)

// ── WHAT A BODY CELL SHOWS — ONE HOME, dereferenced by both row paths ─────────────────────────────
// `ExportColumn.render` is the declared way a column draws its own cell (lib/export.tsx: "custom
// cell rendering"), and it is how an interactive cell — a button, a picker, a box you type in —
// reaches the screen at all. This component used to ignore it and print `get` regardless, with
// nothing failing: the column was accepted, the callback was never called, and the page simply
// showed a number where its author had put a control. Three shipped columns were dead that way
// (the takeover list's Open button, its compare-with-our-store picker, and the two seller-declared
// cells of index §COMMCALC-03.26) before the owner reported the last of them on 2026-10-15.
//
// `render` is DISPLAY ONLY and deliberately not consulted anywhere else HERE: sorting, filtering,
// grouping, subtotals, the total row and every export read `get`, so a file carries the figure the
// control was bound to rather than a control nobody can open. This table's total row is computed by
// `report-totals` into text and has no row object to hand a renderer, which is why it stays on
// `get`; DataGrid synthesizes a total ROW and so can render one, and that difference is its own.
// What `harness_column_render_lock.py` holds is the part that must not drift: every table component
// that takes an `ExportColumn` honours `render` in its BODY cells.
// A row is whatever a column's own accessor takes — derived from the column type rather than
// restated, so the two cannot drift and this adds no fresh `any` to the lint register.
type Row = Parameters<Col['get']>[0]
const bodyCell = (c: Col, r: Row) => (c.render ? c.render(r) : (isMoney(c) ? money(c.get(r)) : str(c.get(r))))
// A date column's value normalized to YYYY-MM-DD (best-effort; leaves non-dates as-is).
function ymd(v: any): string {
  const s = str(v)
  const m = s.match(/(\d{4})[-/](\d{1,2})[-/](\d{1,2})/)
  if (m) return `${m[1]}-${m[2].padStart(2, '0')}-${m[3].padStart(2, '0')}`
  const d = new Date(s)
  if (!isNaN(d.getTime())) return d.toISOString().slice(0, 10)
  return s
}

export function ReportShell({ title, subtitle, notice, noticeTone, filename, columns, rows, compact, right, children, onRowClick, rowStyle, totals, stickyHeader, pinFirst = true, defaultGroupBy, collapsibleGroups, defaultCollapsed, groupPersistKey, filters }: {
  title: string
  subtitle?: string
  // ── THE NOTICE BAR, AND WHAT EACH COLUMN MEANS (owner ask 2026-10-14) ───────────────────────
  // Owner: *"also give me notification bar ont eh top of each report"* and, of a sub-report he
  // was reading, *"expain on teh report what each filter signifies"* / *"explain each coloumn"*.
  //
  // BOTH LIVE HERE, not on the page that asked. A notice typed into one report's card is a notice
  // the next report does not get, and a column explanation typed beside a table is one that drifts
  // from the column the moment either is edited — the §19.18 shape in page copy. So: `notice` is
  // ONE bar above every ReportShell on the platform, and the explanation of a column rides the
  // COLUMN (`ExportColumn.tip`), rendered both as the header's tooltip and, because a tooltip is
  // invisible on a touch screen and to anyone not hunting for it, as a legend the reader can open.
  // A report that sets neither renders byte-identically to before.
  notice?: React.ReactNode
  noticeTone?: 'info' | 'warn' | 'good'
  filename?: string
  columns: Col[]
  rows: any[]
  compact?: boolean
  right?: React.ReactNode                   // extra toolbar content (page-specific controls)
  children?: React.ReactNode                // optional custom body ABOVE the table (charts, tiles…)
  onRowClick?: (row: any) => void           // makes each data row clickable (e.g. drill into a transaction)
  rowStyle?: (row: any) => React.CSSProperties | undefined   // opt-in per-row highlight (e.g. an
                                            // over-limit/anomaly tint) — undefined/omitted => no
                                            // style, byte-identical to every existing consumer.
                                            // Screen-only (never affects export, which stays
                                            // pure data — RULE FOUR's "what you see" is the DATA,
                                            // and any highlight-worthy fact belongs in a column too).
  totals?: boolean                          // opt-in: a pinned TOTAL row (sum of money+numeric cols over
                                            // ALL filtered rows) — shown on screen AND in every export.
                                            // Off by default so other reports are unchanged.
  stickyHeader?: boolean                    // opt-in: pin the column-header ribbon at the top while the
                                            // body scrolls. Off by default → other consumers unchanged.
                                            // z-index 3 keeps it above the scrolling body AND above the
                                            // sticky totals footer (z-index 2); both use --surface2 so
                                            // they stay opaque in light & dark.
  pinFirst?: boolean                        // keep the FIRST column visible (sticky-left) while a wide
                                            // table scrolls sideways — the "high-density grid" pin.
                                            // DEFAULT ON (owner 2026-08-29 "batch onto the wide reports"):
                                            // it only has a visible effect when the table actually scrolls
                                            // sideways, so narrow reports are unaffected; pass pinFirst={false}
                                            // to opt a report out. Pure CSS position:sticky on the first
                                            // cell of the header, each body row, each group header and the
                                            // totals footer; opaque backgrounds + a soft right-edge shadow
                                            // keep it legible over the scrolling columns, and the corner
                                            // cell (first col + sticky header) sits above both.
  defaultGroupBy?: string                   // opt-in: initial Group-by column (its key/header). The user
                                            // can still change it. Off by default → other consumers ungrouped.
  collapsibleGroups?: boolean               // opt-in: each group header becomes a ▸/▾ toggle; a collapsed
                                            // group hides its data rows but keeps a subtotal row for EVERY
                                            // numeric/money column. Off by default → group rendering unchanged.
  defaultCollapsed?: boolean                // opt-in (with collapsibleGroups): start every group COLLAPSED.
  groupPersistKey?: string                  // opt-in: persist the user's Group-by choice to localStorage.
  // ── THE PAGE'S OWN STANDARD FILTERS, SO THE EXPORT CAN NAME THEM (index §CORE-85) ───────────
  // A page can narrow its rows SERVER-side through <StandardFilterBar> and again CLIENT-side here.
  // This bar always names its own controls; pass the bar's value and the exported file names both,
  // because a footer stating one of the two narrowings leaves the reader exactly as unable to tell
  // two runs of the report apart — which is the defect (two Executive MTD exports a minute apart,
  // 466 activations against 4, both correct, neither saying why).
  filters?: StandardFilterValue
}) {
  const allCols = useMemo(() => columns.filter(Boolean), [columns])
  // Column show/hide — a per-report user preference, persisted to localStorage keyed by the report's
  // filename/title. Hidden columns drop out of BOTH the table and the export (what you see is what you
  // export). Everything downstream reads `cols`, so hiding is transparent to sort / filter / group /
  // export; the "Columns" menu lists `allCols` so a hidden one can come back. Never leaves zero columns.
  const colsKey = `mp.cols.${String(filename || title || 'report').replace(/\s+/g, '_')}`
  const [hidden, setHidden] = useState<Set<string>>(() => {
    if (typeof window === 'undefined') return new Set()
    try { const v = window.localStorage.getItem(colsKey); return v ? new Set<string>(JSON.parse(v)) : new Set() } catch { return new Set() }
  })
  useEffect(() => { try { window.localStorage.setItem(colsKey, JSON.stringify([...hidden])) } catch { /* private mode */ } }, [colsKey, hidden])
  const [colMenu, setColMenu] = useState(false)
  const cols = useMemo(() => { const v = allCols.filter(c => !hidden.has(key(c))); return v.length ? v : allCols }, [allCols, hidden])
  const toggleCol = (k: string) => setHidden(s => {
    const n = new Set(s)
    if (n.has(k)) n.delete(k)
    else if (allCols.length - n.size > 1) n.add(k)   // never hide the LAST visible column
    return n
  })
  const byKey = useMemo(() => Object.fromEntries(cols.map(c => [key(c), c])), [cols])
  const cw = useColumnResize()   // auto-fit + user-resizable columns

  // Auto-detected quick-filter columns (first of each role).
  const repCol = useMemo(() => cols.find(c => detectRole(c) === 'rep'), [cols])
  const storeCol = useMemo(() => cols.find(c => detectRole(c) === 'store'), [cols])
  // For the MANAGER filter only: the first column that is really a STORE, and separately the first
  // that is really a MARKET. The quick dropdown above keeps its existing (looser) column.
  const mgrStoreCol = useMemo(
    () => cols.find(c => detectRole(c) === 'store' && !isMarketHeader(c)), [cols])
  const mgrMarketCol = useMemo(
    () => cols.find(c => detectRole(c) === 'store' && isMarketHeader(c)), [cols])
  const dateCol = useMemo(() => cols.find(c => detectRole(c) === 'date'), [cols])
  const distinct = (c?: Col) => c ? Array.from(new Set(rows.map(r => str(c.get(r)).trim()).filter(Boolean))).sort() : []
  const repVals = useMemo(() => distinct(repCol), [repCol, rows])
  const storeVals = useMemo(() => distinct(storeCol), [storeCol, rows])

  const [rep, setRep] = useState('')
  const [store, setStore] = useState('')
  // THE MANAGER FILTER. Offered only where this report can answer the question — it needs a person
  // column or a store column (`managerFilterApplies`); a control that cannot change what is on
  // screen must not be offered, the same posture the bar takes on sort and "show inactive". The
  // option list is the SERVER's, already bounded to the stores this caller may read, and the fetch
  // goes through the shared lookup cache, so N reports on one screen make one request.
  const [manager, setManager] = useState('')
  const [mgrOpts, setMgrOpts] = useState<ManagerOption[]>([])
  const canManager = managerFilterApplies(!!mgrStoreCol, !!repCol, !!mgrMarketCol)
  useEffect(() => {
    if (!canManager) return
    let alive = true
    apiCached('/api/v1/core/filter-options', LOOKUP).then((d: ManagerOptionsPayload | null) => {
      if (alive && d) setMgrOpts(managerOptionsFrom(d))
    }).catch(() => {})
    return () => { alive = false }
  }, [canManager])
  const mgrReach = useMemo(() => managerReach(mgrOpts, manager ? [manager] : []), [mgrOpts, manager])
  const [dFrom, setDFrom] = useState('')
  const [dTo, setDTo] = useState('')
  const [month, setMonth] = useState('')            // YYYY-MM
  const [custom, setCustom] = useState<Filter[]>([])
  // Group-by: seeded from defaultGroupBy (opt-in), optionally restored from / persisted to localStorage.
  // ReportShell only renders once the page has data (client-side), so the lazy localStorage read is safe.
  const [groupBy, setGroupBy] = useState<string>(() => {
    if (groupPersistKey && typeof window !== 'undefined') {
      const v = window.localStorage.getItem(groupPersistKey)
      if (v !== null) return v
    }
    return defaultGroupBy || ''
  })
  useEffect(() => {
    if (groupPersistKey && typeof window !== 'undefined') window.localStorage.setItem(groupPersistKey, groupBy)
  }, [groupBy, groupPersistKey])
  // Collapsible groups (opt-in). A group's collapsed state = defaultCollapsed XOR "user toggled it", so
  // groups start collapsed (defaultCollapsed) yet each is independently expandable; new groups from a
  // filter change inherit the default. Never collapses when collapsibleGroups is off (byte-identical).
  const [toggledGroups, setToggledGroups] = useState<Set<string>>(() => new Set())
  const isCollapsed = (g: string) => (collapsibleGroups ? (!!defaultCollapsed !== toggledGroups.has(g)) : false)
  const toggleGroup = (g: string) => setToggledGroups(s => { const n = new Set(s); if (n.has(g)) n.delete(g); else n.add(g); return n })

  const monthsAvail = useMemo(() => dateCol
    ? Array.from(new Set(rows.map(r => ymd(dateCol.get(r)).slice(0, 7)).filter(s => /^\d{4}-\d{2}$/.test(s)))).sort()
    : [], [dateCol, rows])

  const filtered = useMemo(() => {
    return rows.filter(r => {
      if (rep && repCol && str(repCol.get(r)).trim() !== rep) return false
      if (store && storeCol && str(storeCol.get(r)).trim() !== store) return false
      // UNDER THIS MANAGER? Judged by the one home over this row's own person/store cells. A
      // manager whose coverage resolves to nothing the caller may see empties the report rather
      // than filling it — `rowUnderManager` answers false for every row when the reach is empty,
      // which is the only honest reading of "may see nothing".
      if (manager && !rowUnderManager(mgrReach, {
        store: mgrStoreCol ? mgrStoreCol.get(r) : undefined,
        rep: repCol ? repCol.get(r) : undefined,
        market: mgrMarketCol ? mgrMarketCol.get(r) : undefined,
      })) return false
      if (dateCol && (dFrom || dTo || month)) {
        const d = ymd(dateCol.get(r))
        if (month && d.slice(0, 7) !== month) return false
        if (dFrom && d < dFrom) return false
        if (dTo && d > dTo) return false
      }
      for (const f of custom) {
        const c = byKey[f.field]; if (!c || !f.value) continue
        const raw = c.get(r)
        if (f.op === 'contains') { if (!str(raw).toLowerCase().includes(f.value.toLowerCase())) return false }
        else if (f.op === '=') { if (str(raw).toLowerCase() !== f.value.toLowerCase()) return false }
        else if (f.op === '≠') { if (str(raw).toLowerCase() === f.value.toLowerCase()) return false }
        else if (f.op === '≥') { const a = num(raw), b = num(f.value); if (a == null || b == null || a < b) return false }
        else if (f.op === '≤') { const a = num(raw), b = num(f.value); if (a == null || b == null || a > b) return false }
      }
      return true
    })
  }, [rows, rep, store, manager, mgrReach, dFrom, dTo, month, custom, repCol, storeCol,
      mgrStoreCol, mgrMarketCol, dateCol, byKey])

  // CLICK-A-HEADER SORT (owner 2026-08-10) — applied to the FILTERED rows, so every downstream consumer
  // (the table, the groups, the exports, Send) sees the same order the user is looking at: what you see
  // is what you export (§3c). Sorting is a permutation, so no total/subtotal changes. No sort selected =
  // `sortRows` hands back the original array, i.e. the report's own default order is preserved exactly.
  const getCell = useCallback((r: any, field: string) => byKey[field]?.get(r), [byKey])
  const { sort, toggle, sorted: view } = useTableSort(filtered, getCell)

  const activeCount = (rep ? 1 : 0) + (store ? 1 : 0) + (manager ? 1 : 0) + (dFrom || dTo ? 1 : 0) + (month ? 1 : 0) + custom.filter(f => f.value).length
  const clearAll = () => { setRep(''); setStore(''); setManager(''); setDFrom(''); setDTo(''); setMonth(''); setCustom([]) }

  // Grouped view for the table + export (grand total row for money columns).
  const groupCol = groupBy ? byKey[groupBy] : undefined
  const groups = useMemo(() => {
    if (!groupCol) return null
    const m = new Map<string, any[]>()
    for (const r of view) { const g = str(groupCol.get(r)).trim() || '—'; (m.get(g) || m.set(g, []).get(g)!).push(r) }
    return Array.from(m.entries()).sort((a, b) => a[0].localeCompare(b[0]))
  }, [groupCol, view])

  const moneyCols = cols.filter(isMoney)
  // A SUBTOTAL OVER AN UNMEASURED CELL IS NOT A SUBTOTAL. Same coercion, same defect as the cell
  // above: a group whose money column says "not measured" summed to 0 and printed as a figure.
  // null where any contributing cell refused to be measured, so the renderer prints no number —
  // the grand TOTAL row reaches the same verdict through `resolveAgg`.
  const subtotal = (rs: any[], c: Col): number | null =>
    rs.some(r => isUnmeasured(c.get(r)))
      ? null
      : rs.reduce((s, r) => s + (Number(String(c.get(r)).replace(/[^0-9.-]/g, '')) || 0), 0)

  // A REFUSED subtotal is rendered in WORDS, never handed to the money formatter — `moneyText(null)`
  // is $0.00 by design (an absent cell keeps the screen's long-standing zero), and that is exactly
  // the figure a refusal must not become. One home for the three places that draw a subtotal.
  const subtotalText = (rs: Row[], c: Col): string => {
    const v = subtotal(rs, c)
    return v == null ? 'not measured' : money(v)
  }

  // Opt-in pinned TOTAL row. On-screen shows the GRAND total over every filtered row (across all
  // groups); each EXPORT sheet ends with a TOTAL row summing that sheet (= the same grand total when
  // ungrouped, = each group's subtotal per sheet when grouped) so what you see is what you export.
  //
  // The row also names its own POPULATION (owner ask 2026-10-29): when a filter is cutting rows, each
  // aggregated cell carries the same total over every row the page LOADED underneath the visible one,
  // so "88.20 h" can never be mistaken for the whole set. `computeTotalScope` is the one home for that
  // pair; `narrowed` is false when nothing is being cut, and then only one figure is drawn.
  const totalScope = useMemo(
    () => (totals && filtered.length ? computeTotalScope(cols, filtered, rows) : null),
    [totals, cols, filtered, rows],
  )
  const totalCells = totalScope?.cells ?? null
  // Append a synthetic TOTAL row to one export sheet. A sentinel row carries the precomputed cells;
  // each column's getter is wrapped to read them for that row and delegate to the original otherwise —
  // so export.tsx formats/serializes the total exactly like any other cell (no change to export.tsx).
  const TOTAL_ROW = '__rsTotal'
  const sheetWithTotal = (rs: any[]): { columns: Col[]; rows: any[] } => {
    if (!rs.length) return { columns: cols, rows: rs }   // never export a lone total-of-nothing row
    const cells = computeTotalRow(cols, rs)
    const wrapped = cols.map((c, i) => ({ ...c, get: (row: any) => (row && row[TOTAL_ROW]) ? row[TOTAL_ROW][i].raw : c.get(row) }))
    return { columns: wrapped, rows: [...rs, { [TOTAL_ROW]: cells }] }
  }

  // ── WHICH FILTERS PRODUCED THIS FILE (index §CORE-85) ───────────────────────────────────────────
  // THE DEFECT: the owner exported one report twice a minute apart and read the two files as the
  // report contradicting itself; both were right and neither said what it had been narrowed by.
  // An export records who and when, and until now nothing else.
  //
  // THIS BAR'S FILTERS ARE ITS OWN, not a StandardFilterValue — rep / store / date / month and any
  // number of "＋ Add filter" clauses over any column — so it describes them itself, into the SAME
  // `ExportScopeItem[]` shape `standard-filters.describeStandardFilters` produces. One printed
  // sentence (built server-side), two surfaces that know their own controls; a shared describe
  // function would have to know both shapes, which is how a describe function ends up knowing
  // neither. The `filters` PROP carries a page's standard-bar value on top, because a page can
  // narrow server-side through the bar AND client-side here, and a footer naming one of the two
  // leaves the reader exactly as unable to tell two runs apart.
  //
  // GROUPING is deliberately absent: it splits the rows across sheets and removes none of them.
  //
  // TWO AUDIENCES, ONE DERIVATION. `ownScope` is what THIS frame narrowed and is what the screen
  // says, because most adopting pages render a <StandardFilterBar> beside this one over the same
  // value: a frame that also named the bar's picks would print one narrowing twice on one screen
  // (§CORE-91). `shellScope` adds the bar's items and is what the FILE carries, because a file has
  // no bar beside it to read. Neither list is re-derived — both are the same `ExportScopeItem[]`
  // from `describeStandardFilters` plus this frame's own controls.
  const ownScope = useMemo((): ExportScopeItem[] => {
    const out: ExportScopeItem[] = []
    if (month) out.push({ label: 'Month', values: [month] })
    if (dFrom || dTo) {
      out.push({ label: 'Dates', values: [dFrom && dTo ? `${dFrom} to ${dTo}` : (dFrom ? `from ${dFrom}` : `through ${dTo}`)] })
    }
    if (store) out.push({ label: storeCol?.header || 'Store', values: [store] })
    if (rep) out.push({ label: repCol?.header || 'Person', values: [rep] })
    // A typed clause names the COLUMN it filters, its operator and its value — all three, because
    // "Amount 100" is three different filters depending on which operator the user picked.
    for (const f of custom) {
      if (!f.value) continue
      const c = byKey[f.field]
      out.push({ label: c?.header || f.field, values: [`${f.op} ${f.value}`] })
    }
    return out
  }, [month, dFrom, dTo, store, rep, custom, byKey, storeCol, repCol])
  const shellScope = useMemo(
    (): ExportScopeItem[] => [...(filters ? describeStandardFilters(filters) : []), ...ownScope],
    [filters, ownScope])

  const buildPayload = (): ExportPayload => {
    const mkSheet = (rs: any[]) => totals ? sheetWithTotal(rs) : { columns: cols, rows: rs }
    return {
      title, subtitle, filename: filename || title.replace(/[^\w]+/g, '_').toLowerCase(),
      sheets: groups
        ? groups.map(([g, rs]) => ({ name: g.slice(0, 28), ...mkSheet(rs) }))
        : [{ name: 'Report', ...mkSheet(view) }],
      // ALWAYS an array, never undefined: this bar owns every control that narrows it, so it can
      // always answer the question — and an EMPTY array is the real answer "nothing is narrowing
      // this", which is a different fact from a surface that does not report its filters at all.
      scope: shellScope,
    }
  }

  const sel: React.CSSProperties = { padding: '5px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 12, background: 'var(--surface)' }
  const cell: React.CSSProperties = { padding: '6px 9px', borderTop: '1px solid var(--border)', fontSize: 13 }
  const th: React.CSSProperties = { textAlign: 'left', padding: '6px 9px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', position: 'sticky', top: 0, background: 'var(--surface2)' }
  // Header-cell positioning. Default (OFF) = position:relative EXACTLY as before, so the ResizeHandle
  // anchors to it and every non-opting consumer is byte-identical. When stickyHeader is ON the cell is
  // sticky+z3 (sticky is still a positioned containing block, so the absolute ResizeHandle keeps
  // anchoring), with a box-shadow bottom rule because border-collapse borders scroll away from a
  // sticky cell. --surface2 stays opaque so scrolling rows never bleed through.
  const thPos: React.CSSProperties = stickyHeader
    ? { position: 'sticky', top: 0, zIndex: 3, boxShadow: 'inset 0 -1px 0 var(--border)' }
    : { position: 'relative' }

  // Opt-in first-column pin. Sticky at left:0 for each cell of the first column, with z-order layered so
  // the header corner (top+left) sits above the sticky header ribbon and the pinned body cells. Body
  // cells get their background from the `.rs-pin-body` class (not inline) so the row-hover rule can still
  // override it; header/group/total cells carry an opaque bg inline. `left` guides subsequent columns'
  // start, but only ONE column is pinned so left:0 is all that's needed.
  const pinBase: React.CSSProperties = { position: 'sticky', left: 0, boxShadow: '2px 0 5px -2px rgba(15,23,42,0.10)' }
  const pinFor = (kind: 'head' | 'body' | 'group' | 'total'): React.CSSProperties | undefined => {
    if (!pinFirst) return undefined
    if (kind === 'head') return { ...pinBase, zIndex: 4 }                                   // corner (also sticky-top via th)
    if (kind === 'body') return { ...pinBase, zIndex: 2 }                                   // bg via .rs-pin-body
    if (kind === 'group') return { ...pinBase, zIndex: 2, background: 'var(--surface2)' }
    return { ...pinBase, zIndex: 3, background: 'var(--surface2)' }                          // total (also sticky-bottom)
  }
  const pinBodyCls = (i: number) => (pinFirst && i === 0 ? 'rs-pin-body' : undefined)

  const legend = cols.filter(c => !!c.tip)

  return (
    <div>
      <style>{`.rs-clickable:hover td{background:var(--surface2)}
        td.rs-pin-body{background:var(--surface)}
        .rs-clickable:hover td.rs-pin-body{background:var(--surface2)}`}</style>

      {/* The notice bar — above everything, including the toolbar, so it is read before the numbers. */}
      {notice && (
        <div role="status" style={{
          border: '1px solid var(--border)', borderLeft: `3px solid ${NOTICE[noticeTone || 'info'].accent}`,
          background: NOTICE[noticeTone || 'info'].tint, borderRadius: 'var(--radius, 12px)',
          padding: '9px 13px', marginBottom: 10, fontSize: 12.5, lineHeight: 1.55,
          color: 'var(--text2)',
        }}>{notice}</div>
      )}

      {/* What each column means — from the columns themselves, so it cannot drift from them. */}
      {legend.length > 0 && (
        <details style={{ marginBottom: 10 }}>
          <summary style={{ fontSize: 12, color: 'var(--text2)', cursor: 'pointer' }}>
            What each column means ({legend.length})
          </summary>
          <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '3px 12px',
                        fontSize: 12, marginTop: 6, paddingLeft: 4 }}>
            {legend.map(c => (
              <Fragment key={key(c)}>
                <span style={{ fontWeight: 600, whiteSpace: 'nowrap' }}>{c.header}</span>
                <span style={{ color: 'var(--text2)' }}>{c.tip}</span>
              </Fragment>
            ))}
          </div>
        </details>
      )}

      {/* Toolbar */}
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 10 }}>
        {repCol && (
          <label style={{ fontSize: 12, color: 'var(--text2)' }}>👤{' '}
            <select style={sel} value={rep} onChange={e => setRep(e.target.value)}
              aria-label={`Filter by ${repCol.header}`}>
              <option value="">All {repCol.header.toLowerCase()}</option>
              {repVals.map(v => <option key={v} value={v}>{v}</option>)}
            </select></label>
        )}
        {storeCol && (
          <label style={{ fontSize: 12, color: 'var(--text2)' }}>🏬{' '}
            <select style={sel} value={store} onChange={e => setStore(e.target.value)}
              aria-label={`Filter by ${storeCol.header}`}>
              <option value="">All {storeCol.header.toLowerCase()}</option>
              {storeVals.map(v => <option key={v} value={v}>{v}</option>)}
            </select></label>
        )}
        {/* MANAGER — one control for DM / market manager / regional manager. Each option states
            its own coverage, so picking a name is not a guess about what it will cut. Absent when
            the tenant has named no manager: nothing declared means nothing identified. */}
        {canManager && mgrOpts.length > 0 && (
          <label style={{ fontSize: 12, color: 'var(--text2)' }}>🧭{' '}
            <select style={sel} value={manager} onChange={e => setManager(e.target.value)}
              aria-label="Filter by manager">
              <option value="">All managers</option>
              {mgrOpts.map(m => (
                <option key={m.id} value={m.id}>
                  {m.label}{m.store_count ? ` · ${m.store_count} store${m.store_count === 1 ? '' : 's'}` : ''}
                </option>
              ))}
            </select></label>
        )}
        {dateCol && monthsAvail.length > 0 && (
          <label style={{ fontSize: 12, color: 'var(--text2)' }}>🗓️{' '}
            <select style={sel} value={month} onChange={e => setMonth(e.target.value)}>
              <option value="">All months</option>
              {monthsAvail.map(m => <option key={m} value={m}>{m}</option>)}
            </select></label>
        )}
        {dateCol && (
          <span style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', gap: 4, alignItems: 'center' }}>
            📅<DateField style={sel} value={dFrom} onChange={e => setDFrom(e.target.value)} title="from" />
            →<DateField style={sel} value={dTo} onChange={e => setDTo(e.target.value)} title="to" />
          </span>
        )}
        {/* Group by */}
        <label style={{ fontSize: 12, color: 'var(--text2)' }}>Group by{' '}
          <select style={sel} value={groupBy} onChange={e => setGroupBy(e.target.value)}>
            <option value="">— none —</option>
            {cols.map(c => <option key={key(c)} value={key(c)}>{c.header}</option>)}
          </select></label>
        {/* Columns show/hide — a per-report preference. Lists EVERY column so a hidden one can return; the
            last visible column can't be hidden. Hidden columns leave both the table and the export. */}
        <div style={{ position: 'relative' }}>
          <button className="btn btn-secondary" style={{ fontSize: 12, padding: '5px 9px' }} onClick={() => setColMenu(o => !o)}
            title="Show or hide columns">▦ Columns{hidden.size ? ` · ${allCols.length - hidden.size}/${allCols.length}` : ''}</button>
          {colMenu && (
            <>
              <div onClick={() => setColMenu(false)} style={{ position: 'fixed', inset: 0, zIndex: 20 }} />
              <div style={{ position: 'absolute', top: '100%', left: 0, marginTop: 4, zIndex: 21, background: 'var(--surface)',
                border: '1px solid var(--border)', borderRadius: 8, boxShadow: 'var(--shadow-md)', padding: 8, maxHeight: 340, overflow: 'auto', minWidth: 210 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '2px 6px 6px' }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Columns</span>
                  {hidden.size > 0 && <button onClick={() => setHidden(new Set())}
                    style={{ fontSize: 11, color: 'var(--accent)', background: 'none', border: 'none', cursor: 'pointer' }}>Show all</button>}
                </div>
                {allCols.map(c => {
                  const k = key(c); const vis = !hidden.has(k); const isLast = vis && (allCols.length - hidden.size <= 1)
                  return (
                    <label key={k} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 6px', borderRadius: 6,
                      fontSize: 12.5, cursor: isLast ? 'default' : 'pointer' }}>
                      <input type="checkbox" checked={vis} disabled={isLast} onChange={() => toggleCol(k)} />
                      <span style={{ color: vis ? 'var(--text)' : 'var(--text3)' }}>{c.header}</span>
                    </label>
                  )
                })}
              </div>
            </>
          )}
        </div>
        {/* Add custom filter */}
        <button className="btn btn-secondary" style={{ fontSize: 12, padding: '5px 9px' }}
          onClick={() => setCustom(f => [...f, { field: key(cols[0]), op: 'contains', value: '' }])}>＋ Filter</button>
        {activeCount > 0 && <button className="btn btn-secondary" style={{ fontSize: 12, padding: '5px 9px', color: 'var(--c-fg-dc2626)' }} onClick={clearAll}>Clear ({activeCount})</button>}
        <div style={{ flex: 1 }} />
        {right}
        <ExportButtons payload={buildPayload} compact />
        {/* Universal Send: the filtered/grouped file is rendered in-browser and delivered via
            /notify/send-file, so it works on every report without server-side registration. */}
        <SendReportButton exportPayload={buildPayload} title={title} compact />
      </div>

      {/* Custom filter rows */}
      {custom.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 10 }}>
          {custom.map((f, i) => (
            <div key={i} style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
              <select style={sel} value={f.field} onChange={e => setCustom(cs => cs.map((x, j) => j === i ? { ...x, field: e.target.value } : x))}>
                {cols.map(c => <option key={key(c)} value={key(c)}>{c.header}</option>)}
              </select>
              <select style={sel} value={f.op} onChange={e => setCustom(cs => cs.map((x, j) => j === i ? { ...x, op: e.target.value } : x))}>
                {['contains', '=', '≠', '≥', '≤'].map(o => <option key={o} value={o}>{o}</option>)}
              </select>
              <input style={{ ...sel, minWidth: 140 }} placeholder="value" value={f.value}
                onChange={e => setCustom(cs => cs.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} />
              <button className="btn btn-secondary" style={{ fontSize: 12, padding: '4px 8px', color: 'var(--c-fg-dc2626)' }} onClick={() => setCustom(cs => cs.filter((_, j) => j !== i))}>✕</button>
            </div>
          ))}
        </div>
      )}

      {/* WHAT NARROWED THIS, IN WORDS, ABOVE THE ROW COUNT (owner ask 2026-12-15, §CORE-91). The
          count below already says HOW MANY rows were dropped; this says WHICH FILTERS dropped them,
          which is the half a reader needs in order to tell a real figure from a narrowed one. Only
          this frame's own controls: the shared bar names its own beside it. */}
      {ownScope.length > 0 && (
        <div role="status" aria-live="polite" aria-label="Filters narrowing this report"
             style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap',
                      marginBottom: 6, fontSize: 12, color: 'var(--text2)' }}>
          <span>Showing</span>
          {ownScope.map(item => (
            <span key={item.label} style={{ background: 'var(--surface2)', borderRadius: 8,
                                            padding: '3px 9px' }}>
              {item.label}: <b style={{ color: 'var(--text)' }}>{item.values.join(', ')}</b>
            </span>
          ))}
        </div>
      )}

      <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 6 }}>
        {filtered.length.toLocaleString()} row{filtered.length === 1 ? '' : 's'}{filtered.length !== rows.length ? ` of ${rows.length.toLocaleString()}` : ''}{groupCol ? ` · grouped by ${groupCol.header}` : ''}
      </div>

      {children}

      {/* Table */}
      {cw.dirty && <div style={{ fontSize: 11, color: 'var(--text3)', margin: '0 0 4px' }}><button className="btn" style={{ padding: '2px 8px', fontSize: 11 }} onClick={cw.resetAll}>↺ Reset column widths</button> <span>drag a column edge to resize · double-click to auto-fit</span></div>}
      {/* No height of its own. "How tall may this box be" is measured per table by TableScrollGuard
          (src/lib/table-scroll.ts, index §CORE-100); the `70vh` that used to be written here was a
          guess that put the scroll bar under the fold on every report with filters and tiles above
          the table — the 2026-12-17 report. */}
      <div className="table-wrapper">
        {/* width:auto (not 100%) so `tableLayout:auto` sizes each column to its CONTENT and does NOT stretch
            the columns to fill leftover width — "not wider than needed" (owner 2026-08-29). A wide table
            still overflows into the horizontal scroll; a narrow one simply sits at its content width. */}
        <table style={{ width: 'auto', borderCollapse: 'collapse', tableLayout: 'auto' }}>
          <colgroup>{cols.map(c => <col key={key(c)} style={{ width: cw.width(key(c)) }} />)}</colgroup>
          <thead><tr>{cols.map((c, i) => (
            <SortableTh key={key(c)} field={key(c)} sort={sort} onSort={toggle}
              // The SAME `tip` the legend prints — one fact, two places to meet it, never two texts.
              title={c.tip ? `${c.tip} · click to sort` : undefined}
              style={{ ...th, textAlign: isMoney(c) || c.align === 'right' ? 'right' : 'left', whiteSpace: 'nowrap', ...thPos, ...(i === 0 ? pinFor('head') : {}) }}
              after={<ResizeHandle onDown={e => cw.start(key(c), e)} onReset={() => cw.reset(key(c))} />}>
              {c.header}{c.tip ? <span aria-hidden style={{ opacity: 0.45, marginLeft: 3, fontWeight: 400 }}>ⓘ</span> : null}
            </SortableTh>
          ))}</tr></thead>
          <tbody>
            {!groups && view.map((r, i) => (
              <tr key={i} onClick={onRowClick ? () => onRowClick(r) : undefined}
                style={{ ...(onRowClick ? { cursor: 'pointer' } : undefined), ...(rowStyle ? rowStyle(r) : undefined) }}
                className={onRowClick ? 'rs-clickable' : undefined}>
                {cols.map((c, i) => <td key={key(c)} className={pinBodyCls(i)} style={{ ...cell, textAlign: isMoney(c) || c.align === 'right' ? 'right' : 'left', ...(i === 0 ? pinFor('body') : {}) }}>{bodyCell(c, r)}</td>)}</tr>
            ))}
            {groups && groups.map(([g, rs]) => {
              const collapsed = isCollapsed(g)
              return (
              <Fragment key={g}>
                {collapsibleGroups ? (
                  // Collapsible group header — a ▸/▾ toggle in the first column, plus a subtotal for EVERY
                  // numeric/money column so a collapsed group still shows its totals (owner: grouped +
                  // collapsed default for the Sales Report). Clicking the header row expands/collapses it.
                  <tr onClick={() => toggleGroup(g)} style={{ background: 'var(--surface2)', cursor: 'pointer' }}>
                    {cols.map((c, i) => {
                      const numeric = isMoney(c) || c.align === 'right'
                      return (
                        <td key={key(c)} style={{ ...cell, fontWeight: 700, textAlign: numeric ? 'right' : 'left', whiteSpace: 'nowrap', ...(i === 0 ? pinFor('group') : {}) }}>
                          {i === 0 ? `${collapsed ? '▸' : '▾'} ${g} · ${rs.length}` : (numeric ? (isMoney(c) ? subtotalText(rs, c) : String(subtotal(rs, c) ?? 'not measured')) : '')}
                        </td>
                      )
                    })}
                  </tr>
                ) : (
                  <tr style={{ background: 'var(--surface2)' }}>
                    <td style={{ ...cell, fontWeight: 700, ...pinFor('group') }} colSpan={cols.length - moneyCols.length || 1}>{g} · {rs.length}</td>
                    {cols.filter(isMoney).map(c => <td key={'gs' + key(c)} style={{ ...cell, textAlign: 'right', fontWeight: 700 }}>{subtotalText(rs, c)}</td>)}
                  </tr>
                )}
                {(!collapsibleGroups || !collapsed) && rs.map((r, i) => (
                  <tr key={g + i} onClick={onRowClick ? () => onRowClick(r) : undefined}
                    style={{ ...(onRowClick ? { cursor: 'pointer' } : undefined), ...(rowStyle ? rowStyle(r) : undefined) }}
                    className={onRowClick ? 'rs-clickable' : undefined}>
                    {cols.map((c, i) => <td key={key(c)} className={pinBodyCls(i)} style={{ ...cell, textAlign: isMoney(c) || c.align === 'right' ? 'right' : 'left', ...(i === 0 ? pinFor('body') : {}) }}>{bodyCell(c, r)}</td>)}</tr>
                ))}
              </Fragment>
            )})}
            {filtered.length === 0 && <tr><td style={{ ...cell, textAlign: 'center', color: 'var(--text3)', padding: 24 }} colSpan={cols.length}>No rows match the filters.</td></tr>}
          </tbody>
          {totalCells && totalScope && (
            <tfoot><tr>
              {cols.map((c, i) => <td key={key(c)} style={{ ...cell, fontWeight: 700, textAlign: (isMoney(c) || c.align === 'right') ? 'right' : 'left', borderTop: '2px solid var(--text3)', position: 'sticky', bottom: 0, zIndex: 2, background: 'var(--surface2)', ...(i === 0 ? pinFor('total') : {}) }}>
                {totalCells[i].text}
                {/* The unfiltered figure, only where a filter is actually cutting rows and only on a
                    cell that aggregates — a blank label column has nothing to compare. */}
                {totalScope.narrowed && totalCells[i].agg !== 'none' && totalCells[i].allText !== '' && (
                  <div style={{ fontWeight: 400, fontSize: 11, color: 'var(--text2)' }}
                       title={`Same total over all ${totalScope.loaded} loaded row(s), before the filters on this screen. The report's own date/period query still applies.`}>
                    {totalCells[i].allText} unfiltered
                  </div>
                )}
                {totalScope.narrowed && i === 0 && (
                  <div style={{ fontWeight: 400, fontSize: 11, color: 'var(--text2)' }}>
                    {totalScope.shown} of {totalScope.loaded} rows
                  </div>
                )}
              </td>)}
            </tr></tfoot>
          )}
          {!totals && moneyCols.length > 0 && filtered.length > 0 && (
            <tfoot><tr style={{ borderTop: '2px solid var(--border)' }}>
              {cols.map((c, i) => <td key={key(c)} style={{ ...cell, fontWeight: 700, textAlign: isMoney(c) ? 'right' : 'left', ...(i === 0 ? pinFor('total') : {}) }}>{isMoney(c) ? subtotalText(filtered, c) : (i === 0 ? 'Total' : '')}</td>)}
            </tr></tfoot>
          )}
        </table>
      </div>
    </div>
  )
}

export default ReportShell
