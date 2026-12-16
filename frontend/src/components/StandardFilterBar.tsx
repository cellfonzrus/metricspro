'use client'
// StandardFilterBar — the shared, universal report filter bar (RULE FIVE, §3d). One component renders the
// core set — period (month OR date-range) · store(s) · market · rep/employee(s) — all PICK-DON'T-TYPE
// (§3b, multi-select via EntityPicker) over ORG-SCOPED option sources, and drives the page + its exports.
//
// Option sources (any subset): pass `storeOptions`/`marketOptions`/`repOptions` from data the page already
// loaded (org-scoped by construction — use `optionsFromRows`), OR give `optionsUrl` (e.g.
// '/api/v1/core/filter-options') to fetch the org roster (stores from storeops.stores + store_mapping,
// reps from the employee roster). Options passed explicitly always win over the fetch.
//
// CASCADE (owner refinement 2026-08-04, fleet-wide + retroactive): pass `cascadeStores` — the store roster
// with each store's market — and the market/store pair renders as the shared <MarketStorePicker> instead
// (market first → that market's stores, checkboxes in both dropdowns). Same `value.markets`/`value.stores`
// output either way, so adopting it is a one-prop change and nothing downstream notices.
//
// Filter state is OWNED by the page (a StandardFilterValue) so the page can both render filtered rows and
// hand the SAME filtered rows to its exporter (what-you-see-is-what-exports). Show only the controls that
// make sense for a surface via `show`; appending module-specific filters via `right` is allowed — the core
// set is never substituted (§3d).
import { useEffect, useMemo, useState } from 'react'
import DateField from '@/components/DateField'
import EntityPicker, { type EntityOption } from '@/components/EntityPicker'
import MarketStorePicker from '@/components/MarketStorePicker'
import { apiCached, LOOKUP } from '@/lib/cache'
import type { SortFieldDecl, StandardFilterValue } from '@/lib/standard-filters'
import type { StoreOpt } from '@/lib/market-store-cascade'
import {
  describeStandardFilters, isStandardFilterActive, isStandardInactiveShown, isStandardSortActive,
  monthSelectValue, monthNeedsOwnOption, parseSortSelect, sortSelectOptions, sortSelectValue,
} from '@/lib/standard-filters'
import { INACTIVE_LABEL, withIncludeInactive } from '@/lib/roster-visibility'
// WHICH MANAGER'S WORLD (owner directive 2026-12-14) — ONE control for DM / market manager /
// regional manager, because those are one question asked at three rungs of one tree. The fold is
// not re-derived here: `lib/manager-filter` is the one home shared with <ReportShell>, so the two
// bars cannot answer the same pick differently.
import { applyManagerPick, managerPickIsEmpty, managerSelectOptions, managerOptionsFrom, type ManagerOption, type ManagerOptionsPayload } from '@/lib/manager-filter'
// WHICH SPELLINGS ARE ONE STORE (owner directive 2026-12-14) — the reader ticks the one canonical
// label this endpoint composes per physical store, and the report's rows carry whichever spelling
// their own feed wrote. `lib/store-market` is the browser's one home for that fold (§CORE-43); the
// pick is resolved through it HERE, once, so no adopting page needs a matcher of its own.
import { storePickKeys, type StoreOptionRow } from '@/lib/store-market'

type OptIn = EntityOption[] | string[] | undefined
const toOpts = (o: OptIn): EntityOption[] =>
  !o ? [] : (o as any[]).map(x => (typeof x === 'string' ? { id: x, label: x } : x as EntityOption))

const sel: React.CSSProperties = { padding: '6px 9px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }
const lbl: React.CSSProperties = { fontSize: 12, color: 'var(--text2)', display: 'inline-flex', alignItems: 'center', gap: 5 }

export type StandardFilterBarProps = {
  value: StandardFilterValue
  onChange: (v: StandardFilterValue) => void
  /** Which core controls to render. Omit market/rep on surfaces where they have no meaning (document the
   *  deviation) — the doctrine allows applying the core set WHERE MEANINGFUL, never substituting it. */
  show?: { period?: boolean; stores?: boolean; markets?: boolean; reps?: boolean; managers?: boolean }
  /** 'month' — one month; 'range' — two free days; 'month-range' — a month AND an optional day
   *  window inside it (owner ask 2026-12-15), for a report FILED by month whose reader wants a few
   *  of its days: the month stays in `period` because it selects which stored report is compared,
   *  and the days land in `dayFrom`/`dayTo`; 'none' — no period control. */
  periodMode?: 'month' | 'range' | 'month-range' | 'none'
  /** Month options for month mode (org-scoped, e.g. the periods the data actually has). */
  periods?: string[]
  storeOptions?: OptIn
  marketOptions?: OptIn
  repOptions?: EntityOption[]
  /** CASCADE MODE (OWNER DIRECTIVE 2026-08-04, fleet-wide + retroactive): pass the store roster WITH each
   *  store's market ({id,label,market}) and the bar renders the shared <MarketStorePicker> in place of its
   *  own two pickers — pick a market first, the store dropdown narrows to that market's stores, and both
   *  are checkbox multi-selects. Emits into the SAME `value.markets` / `value.stores` arrays, so every
   *  consumer (filterRows, the exporters, a server call) is unchanged. Omitted = the previous
   *  EntityPicker rendering, byte-identical — this is additive, no adopter has to migrate at once.
   *  `storeOptions`/`marketOptions` are ignored while cascading (the roster IS both option sources). */
  cascadeStores?: StoreOpt[]
  /** Fetch stores/markets/reps from an org-scoped endpoint returning {stores,markets,reps}. Options props win. */
  optionsUrl?: string
  /** SORT BY (owner ask 2026-10-31, §CORE-28) — the sortable fields THIS report declares, each with
   *  the label the user reads and the cell to compare. Omitted or empty renders no sort control at
   *  all: the bar has no column list of its own, because a default list would be one report's (or
   *  one tenant's) vocabulary answering for every other one. The chosen sort lands in
   *  `value.sort`, and the page orders its rows with `sortStandard(rows, value, fields)` — the same
   *  state a sortable column header toggles, so the dropdown and the headers always agree. */
  sortFields?: SortFieldDecl[]
  /** SHOW INACTIVE (owner directive 2026-11-14, §CORE-45) — how many rows the page is CURRENTLY
   *  hiding because their store or person was made inactive, from
   *  `standardInactiveHidden(rows, value, acc)`. Passing a number (0 included) is how a page DECLARES
   *  it can answer "is this one active": the bar then renders the "Show inactive" checkbox, and names
   *  the count when it is hiding anything. Omitted / null renders no checkbox at all — the same
   *  posture as `sortFields`, because a control that cannot change what is on screen must not be
   *  offered. The page hides the rows itself, through `filterRows`; the bar only holds the switch. */
  inactiveHidden?: number | null
  /** THE MANAGERS THIS CALLER MAY FILTER BY (owner directive 2026-12-14, §CORE-86). Normally left
   *  out: when `optionsUrl` is given the bar fetches them with the rest of the roster, already
   *  bounded by the server. Pass them explicitly only on a surface that already holds them.
   *  NOTHING DECLARED MEANS NOTHING IDENTIFIED — a tenant with no manager assignments gets no
   *  control and a note on hover naming the setup step, never a silent empty dropdown. */
  managerOptions?: ManagerOption[]
  /** Appended module-specific controls (allowed; never replaces the core set). */
  right?: React.ReactNode
  storeLabel?: string
  marketLabel?: string
  repLabel?: string
  managerLabel?: string
}

export default function StandardFilterBar({
  value, onChange, show, periodMode = 'month', periods, storeOptions, marketOptions, repOptions,
  optionsUrl, right, storeLabel = 'Stores…', marketLabel = 'Markets…', repLabel = 'People…',
  managerLabel = 'Managers…', cascadeStores, sortFields, inactiveHidden, managerOptions,
}: StandardFilterBarProps) {
  const s = { period: true, stores: true, markets: true, reps: true, managers: true, ...(show || {}) }
  const [fetched, setFetched] = useState<{ stores?: EntityOption[]; markets?: EntityOption[]; reps?: EntityOption[]; managers?: ManagerOption[] }>({})
  // The store options AS SERVED — every spelling of each store, not just the label the picker shows.
  // Kept beside the options rather than inside them: an `EntityOption` is what a control renders, and
  // a filter key is not something to render.
  const [storeRoster, setStoreRoster] = useState<StoreOptionRow[]>([])

  // THE OPTIONS FOLLOW THE TICK (owner directive 2026-11-14, §CORE-45). `GET /core/filter-options`
  // is active-only by default now, so without this a user who ticked "Show inactive" would see the
  // closed store's rows and still have no way to NAME that store in the picker. One parameter, one
  // spelling, from the shared home.
  const rosterUrl = optionsUrl ? withIncludeInactive(optionsUrl, !!value.showInactive) : ''
  useEffect(() => {
    if (!rosterUrl) return
    let alive = true
    apiCached(rosterUrl, LOOKUP).then((d: any) => {
      if (!alive || !d) return
      const stores: EntityOption[] = (d.stores || []).map((x: any) =>
        typeof x === 'string' ? { id: x, label: x } : { id: x.store ?? x.id ?? x.address, label: x.store ?? x.label ?? x.address, sublabel: x.market || undefined })
      const markets: EntityOption[] = (d.markets || []).map((x: any) => (typeof x === 'string' ? { id: x, label: x } : x))
      const reps: EntityOption[] = (d.reps || []).map((x: any) =>
        typeof x === 'string' ? { id: x, label: x } : { id: x.id ?? x.name, label: x.label ?? x.name, sublabel: x.sublabel ?? x.email ?? undefined })
      // The managers come from the SAME org-scoped roster call, already bounded by the server to
      // the stores this caller may read, so the browser never holds a key it may not use.
      const managers: ManagerOption[] = managerOptionsFrom(d)
      setStoreRoster((d.stores || []).filter((x: unknown) => x && typeof x === 'object') as StoreOptionRow[])
      setFetched({ stores, markets, reps, managers })
    }).catch(() => {})
    return () => { alive = false }
  }, [rosterUrl])

  // EVERY REPORT GETS THE MANAGER CONTROL BY DEFAULT (owner directive 2026-12-14 + the project's
  // own report rule: the standard filters are present unless a surface cannot answer them). Most
  // adopters hand the bar a store roster they fetched themselves rather than an `optionsUrl`, so
  // the manager options are fetched HERE when they were not supplied — otherwise the control would
  // appear on the handful of pages that happen to use one prop and silently miss the rest, which is
  // the "left it to chance" the directive forbids. One shared, lookup-cached request per screen.
  const needManagers = !managerOptions && !optionsUrl
  useEffect(() => {
    if (!needManagers) return
    let alive = true
    apiCached('/api/v1/core/filter-options', LOOKUP).then((d: ManagerOptionsPayload | null) => {
      if (alive && d) setFetched(f => ({ ...f, managers: managerOptionsFrom(d) }))
    }).catch(() => {})
    return () => { alive = false }
  }, [needManagers])

  const storeOpts = useMemo(() => (storeOptions ? toOpts(storeOptions) : fetched.stores || []), [storeOptions, fetched.stores])
  const marketOpts = useMemo(() => (marketOptions ? toOpts(marketOptions) : fetched.markets || []), [marketOptions, fetched.markets])
  const repOpts = useMemo(() => (repOptions ?? fetched.reps ?? []), [repOptions, fetched.reps])
  const mgrOpts = useMemo(() => (managerOptions ?? fetched.managers ?? []), [managerOptions, fetched.managers])
  const mgrSelect = useMemo(() => managerSelectOptions(mgrOpts), [mgrOpts])

  const set = (patch: Partial<StandardFilterValue>) => onChange({ ...value, ...patch })
  // A page that supplies its own options may carry `also_known_as` on them; one that supplies plain
  // strings carries none, and then the resolution is the pick itself — the behaviour every adopter
  // had before this, never a fall back to another source's words.
  const storeVocab = useMemo<StoreOptionRow[]>(
    () => (storeOptions ? (toOpts(storeOptions) as unknown as StoreOptionRow[]) : storeRoster),
    [storeOptions, storeRoster])
  // THE ONLY PLACE A STORE PICK IS WRITTEN. `stores` stays what was ticked (the control renders it
  // and an export's scope footer prints it); `storeKeys` carries the same stores' other spellings,
  // so a report keyed on carrier codes matches a pick made by address.
  const setStores = (ids: string[]) => set({ stores: ids, storeKeys: storePickKeys(ids, storeVocab) })
  // A SORT IS NOT A NARROWING, but it IS something the Clear button must be able to undo — otherwise
  // the only way back to the report's own order is a reload. So Clear appears for either, and resets
  // both; `isStandardFilterActive` itself stays untouched, so no page starts claiming rows are hidden.
  const sortOpts = useMemo(() => sortSelectOptions(sortFields || []), [sortFields])
  // A page that passed a count can answer the question; one that passed nothing cannot.
  const canShowInactive = typeof inactiveHidden === 'number'
  const hiding = canShowInactive && !value.showInactive ? (inactiveHidden as number) : 0
  // Clear must undo "Show inactive" too — otherwise a reload is the only way back to the default.
  const active = isStandardFilterActive(value, periodMode === 'range') || isStandardSortActive(value)
    || isStandardInactiveShown(value)
  // An EMPTY roster is not cascade mode — otherwise a page whose roster is still loading would render no
  // store/market control at all and silently fall back to nothing, instead of the plain pickers.
  const cascade = !!(cascadeStores && cascadeStores.length)

  // ── A NARROWED REPORT SAYS SO ON THE SCREEN (owner ask 2026-12-15, index §CORE-91) ──────────────
  // §CORE-85 made an exported FILE state what produced it. The screen kept the older blindness: it
  // states a DATE narrowing in words (each adopting page's own range banner) while market, store,
  // person and manager sit as counts inside dropdowns — so a reader can look at four activations,
  // not notice that a store AND a person are both ticked, and take the figure for the month's. That
  // is the same reading that made two correct exports look like one report contradicting itself,
  // one surface earlier.
  //
  // THE ITEMS ARE NOT RE-DERIVED HERE. `describeStandardFilters` is the one home the export footer
  // is built from, so the screen and the file name the same narrowing by construction and cannot
  // drift: a dimension added to the value shape reaches both, or neither. Only the RENDERING differs
  // — markup here, a bounded sentence server-side (`app/core/export_scope`), because a file may not
  // assert about itself what the browser alone has said.
  const scopeItems = useMemo(
    () => describeStandardFilters(value, {
      managerLabels: Object.fromEntries(mgrOpts.map(m => [m.id, m.label])),
      managerPickIsEmpty: managerPickIsEmpty(value),
    }),
    [value, mgrOpts])

  return (
    <>
    <div style={{ display: 'flex', gap: 10, alignItems: 'center',
                  marginBottom: scopeItems.length ? 8 : 14, flexWrap: 'wrap' }}>
      {s.period && (periodMode === 'month' || periodMode === 'month-range') && (
        <label style={lbl}>Month
          {periods && periods.length > 0
            ? <select style={sel} value={monthSelectValue(value.period)} onChange={e => set({ period: e.target.value })}>
                {periods.map(m => <option key={m} value={m}>{m}</option>)}
                {monthNeedsOwnOption(value.period, periods) && <option value={value.period}>{value.period}</option>}
              </select>
            : <input type="month" style={sel} value={value.period || ''} onChange={e => set({ period: e.target.value })} />}
        </label>
      )}
      {/* THE DAY WINDOW INSIDE THE MONTH. Rendered by the shared bar rather than bolted onto one
          page, so the fields look and behave like every other date control (the same <DateField>
          whose calendar opens on a click) and so `isStandardFilterActive` and Clear know about
          them — a page-local pair of inputs is invisible to both. */}
      {s.period && periodMode === 'month-range' && (
        <>
          <label style={lbl}>From <DateField style={sel} value={value.dayFrom || ''} onChange={e => set({ dayFrom: e.target.value })} aria-label="From date" /></label>
          <label style={lbl}>To <DateField style={sel} value={value.dayTo || ''} onChange={e => set({ dayTo: e.target.value })} aria-label="To date" /></label>
        </>
      )}
      {s.period && periodMode === 'range' && (
        <>
          {/* THE CALENDAR OPENS ON A CLICK (owner ask 2026-10-29: *"the calendor should open up instead
              of enetring it manuallu"*). <DateField> is the one home for that; a bare `type="date"`
              opens its calendar only from the glyph at the field's right edge, so a click anywhere
              else put a caret in mm/dd/yyyy and the date got typed digit by digit. Fixing it HERE
              fixes it for every range-filtered report at once — Hours Approval among them — rather
              than for the one screen that happened to surface it. */}
          <label style={lbl}>From <DateField style={sel} value={value.period || ''} onChange={e => set({ period: e.target.value })} aria-label="From date" /></label>
          <label style={lbl}>To <DateField style={sel} value={value.periodTo || ''} onChange={e => set({ periodTo: e.target.value })} aria-label="To date" /></label>
        </>
      )}
      {/* MANAGER — first of the WHO controls, because it narrows the two beside it. Picking a
          manager ticks that manager's stores and people in those pickers (one home:
          `applyManagerPick`), so the reader can SEE what the filter did instead of inferring it,
          and every consumer that already honours stores/reps honours this with no change.
          Rendered only where the tenant has named a manager — nothing declared means nothing
          identified, never a dropdown with no options in it. */}
      {s.managers && mgrSelect.length > 0 && (
        <EntityPicker multi options={mgrSelect} value={value.managers || []}
          onChange={ids => onChange(applyManagerPick(value, mgrOpts, ids))}
          placeholder={managerLabel} width={190} ariaLabel="Filter by manager" />
      )}
      {/* Cascade mode wins when a roster-with-market is supplied — market first, then that market's
          stores, both as checkbox dropdowns. `show.markets === false` hides the market control but keeps
          the (then un-narrowed) store list, matching the non-cascade behaviour of the same flag. */}
      {cascade ? (
        (s.stores || s.markets) && (
          <MarketStorePicker
            stores={cascadeStores as StoreOpt[]}
            showMarket={!!s.markets}
            selectedMarkets={value.markets} onMarketsChange={ids => set({ markets: ids })}
            selectedStores={value.stores} onStoresChange={setStores}
            marketPlaceholder={marketLabel} storePlaceholder={storeLabel}
          />
        )
      ) : (
        <>
          {s.markets && marketOpts.length > 0 && (
            <EntityPicker multi options={marketOpts} value={value.markets} onChange={ids => set({ markets: ids })} placeholder={marketLabel} width={160} ariaLabel="Filter by market" />
          )}
          {s.stores && storeOpts.length > 0 && (
            <EntityPicker multi options={storeOpts} value={value.stores} onChange={setStores} placeholder={storeLabel} width={180} ariaLabel="Filter by store" />
          )}
        </>
      )}
      {s.reps && repOpts.length > 0 && (
        <EntityPicker multi options={repOpts} value={value.reps} onChange={ids => set({ reps: ids })} placeholder={repLabel} width={190} ariaLabel="Filter by person" />
      )}
      {/* SORT BY — only when the page declared what is sortable (see `sortFields`). "Report order" is a
          real option, not a placeholder: it is how a user undoes a sort without reloading. */}
      {sortOpts.length > 0 && (
        <label style={lbl}>Sort by
          <select style={sel} aria-label="Sort rows by" value={sortSelectValue(value.sort)}
            onChange={e => set({ sort: parseSortSelect(e.target.value) })}>
            <option value="">Report order</option>
            {sortOpts.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
      )}
      {/* SHOW INACTIVE — only where the page can answer it (see `inactiveHidden`). The count is
          stated beside the box because the DEFAULT hides rows: a report that silently shrinks is a
          report that lies about its own total, and a historical money report keeps the rows and
          names the count rather than dropping a store that has since closed. */}
      {canShowInactive && (
        <label style={lbl}>
          <input type="checkbox" aria-label={INACTIVE_LABEL} checked={!!value.showInactive}
            onChange={e => set({ showInactive: e.target.checked })} />
          {INACTIVE_LABEL}
          {hiding > 0 && (
            <span style={{ color: 'var(--text2)' }}>({hiding} inactive hidden)</span>
          )}
        </label>
      )}
      {/* A module's own controls sit WITH the core set (owner 2026-10-31: *"it should be next to the
          filters"*), and Clear is last on every bar — a button that appears and disappears in the
          middle of a row shifts everything to its right each time a filter is picked. */}
      {right}
      {active && (
        <button className="btn btn-secondary" style={{ fontSize: 12 }}
          onClick={() => onChange({ period: periodMode === 'range' ? '' : value.period, periodTo: '',
            // The month SURVIVES a Clear in 'month-range' mode (it is which report, not a
            // narrowing); the days inside it do not.
            dayFrom: '', dayTo: '', stores: [], storeKeys: [], markets: [], reps: [], repKeys: [], managers: [], sort: null, showInactive: false })}>
          Clear filters
        </button>
      )}
    </div>
    {/* Rendered ONLY when something is narrowing the report. An unnarrowed screen shows its empty
        pickers right above this, so a permanent "Filters: none" line would be noise that teaches
        readers to skip the one place that matters. The three states §CORE-85 keeps apart live in the
        FILE, where a reader has no pickers to look at; here the absence of the line and the absence
        of a tick say the same thing in the same glance. `role="status"` + `aria-live` so the
        narrowing is announced rather than seen only by a reader who looks up. */}
    {scopeItems.length > 0 && (
      <div role="status" aria-live="polite" aria-label="Filters narrowing this report"
           style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap',
                    marginBottom: 14, fontSize: 12, color: 'var(--text2)' }}>
        <span>Showing</span>
        {scopeItems.map((item) => (
          <span key={item.label} style={{ background: 'var(--surface2)', borderRadius: 8,
                                          padding: '3px 9px' }}>
            {item.label}: <b style={{ color: 'var(--text)' }}>{item.values.join(', ')}</b>
          </span>
        ))}
      </div>
    )}
    </>
  )
}
