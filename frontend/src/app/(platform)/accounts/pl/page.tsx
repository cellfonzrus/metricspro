'use client'
import { useState, useEffect, useMemo, Suspense } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { api, fmt, ORG_ID } from '@/lib/client'
import { apiCached, LOOKUP } from '@/lib/cache'
import { usePeriod } from '@/lib/period-context'
import ReportExportBar from '@/components/ReportExportBar'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import type { EntityOption } from '@/components/EntityPicker'
import type { ExportSheet } from '@/lib/export'
import { StalenessBanner } from '../_components/StalenessBanner'
import ScreenLink from '@/components/ScreenLink'
import SalaryDrillLink from '@/components/SalaryDrillLink'
import { statementInfoSheet, statementSubtitle, type StatementMeta } from '../_components/statementExport'
import PLRangeExport from '../_components/PLRangeExport'
import PLPerStorePrint from '../_components/PLPerStorePrint'
import { PL_COLUMNS, PL_SECTION_TITLE as SECTION_TITLE, plQuery, plStatementRows } from '../_components/plStatement'
import { scopeDisplay, statementScopeDisplay } from '../_components/scopeFinancials'
import { buildStoreMarket } from '@/lib/store-market'
import type { StoreOpt } from '@/lib/market-store-cascade'

function PLInner() {
  const { period, periods } = usePeriod()
  const sp = useSearchParams()
  const [scope, setScope] = useState(sp.get('scope') || 'consolidated')
  const [scopes, setScopes] = useState<any[]>([])
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [reloadKey, setReloadKey] = useState(0)
  // RULE FIVE (§3d) standard store/market filter. Period comes from the section-wide period switcher
  // (usePeriod) and rep is n/a at statement grain, so only stores + markets are shown (deviations
  // documented in the handoff). When a store/market filter is active the READ endpoint re-attributes
  // the statement to the selected store(s) (sums the per-store snapshots); with NO filter the page is
  // byte-identical to before (the stored snapshot for the chosen company scope).
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())
  const [fopts, setFopts] = useState<{ stores?: any[]; markets?: string[] }>({})
  const filtKey = `${filt.stores.join('|')}|${filt.markets.join('|')}`

  useEffect(() => {
    apiCached(`/api/v1/core/filter-options?org_id=${ORG_ID}`, LOOKUP).then((d: any) => setFopts(d || {})).catch(() => setFopts({}))
  }, [])

  useEffect(() => {
    api(`/api/v1/account/overview/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then((o: any) => setScopes(o.scopes || [])).catch(() => setScopes([]))
  }, [period, reloadKey])

  useEffect(() => {
    setLoading(true)
    // THE single-month read's query (plStatement.plQuery) — the same builder "Print each store" uses.
    api(plQuery(period, scope, filt.stores, filt.markets, ORG_ID))
      .then(setData).catch(console.error).finally(() => setLoading(false))
  }, [period, scope, reloadKey, filtKey])   // eslint-disable-line react-hooks/exhaustive-deps

  // ONE STORE PICKER ON EVERY REPORT (owner report 2026-12-12, §58.10: *"the store filter in p&l
  // should be same as in the gross profit"*). The options are the org's own ROSTER
  // (`/core/filter-options`) — the same list the Gross Profit report and the Account module now
  // offer — not this month's statement scopes.
  //
  // THE DEFECT THAT CHANGE REMOVES: the options WERE the period's per-store scopes, so a store the
  // books place no money at this month could not be named in the filter at all, and the three
  // reports offered three different store lists for one tenant. The backend has always bound ANY
  // spelling the org's vocabulary knows (`statement_filter.resolve_store_matcher`) — measured
  // 2026-12-12, the roster's "1 S 60th St, Philadelphia" binds the statement's "1 S 60th street" —
  // so the roster was always the right list; this page just was not asking for it. A pick that
  // binds no statement now comes back as `bound_nothing`, which says so instead of printing $0.00.
  const storeMarket = useMemo(
    () => buildStoreMarket((fopts.stores || []).map((s: any) => ({ address: s.store, market: s.market }))),
    [fopts])
  const cascadeStores: StoreOpt[] = useMemo(() =>
    (fopts.stores || []).map((o: any) => ({ id: String(o.store ?? o.id ?? o.address ?? ''),
                                            label: String(o.store ?? o.label ?? o.address ?? ''),
                                            market: o.market || undefined }))
      .filter((o: StoreOpt) => o.id),
    [fopts])
  const storeOpts: EntityOption[] = useMemo(() =>
    cascadeStores.map(o => ({ id: o.id, label: o.label, sublabel: o.market || undefined })),
    [cascadeStores])
  const marketOpts: string[] = useMemo(() => fopts.markets || [], [fopts])

  const st = data?.statement
  // THE scope's display name — one read of the backend's one home (scopeFinancials, index §13b.1).
  // Never `scope_label || scope`: that showed `company:<uuid>` whenever the stored label was
  // missing or stale (owner report 2026-10-03).
  const scopeName = statementScopeDisplay(data, scopes, scope)
  const sec = (t: string) => (st?.sections || []).find((s: any) => s.type === t)

  // RULE FOUR (§3c) export. DISPLAY/EXPORT ONLY — figures come straight from the computed snapshot.
  function plMeta(): StatementMeta {
    return {
      reportName: 'Profit & Loss', scopeLabel: scopeName, period, basis: 'Cash basis',
      computed: !!data?.computed, computedAt: data?.computed_at,
      newestIngestAt: data?.newest_ingest_at, stale: !!data?.stale,
    }
  }
  function plSheets(): ExportSheet[] {
    const sheets: ExportSheet[] = [
      statementInfoSheet(plMeta()),                                   // self-describing cover (Excel too)
      { name: 'P&L', rows: plStatementRows(st), columns: PL_COLUMNS },  // the shared P&L layout (plStatement)
    ]
    // Multi-sheet: a company-wide company/store breakdown for the SAME period — every computed scope
    // the dropdown offers — so one export answers "which store drove it". Numbers are the stored
    // per-scope snapshots (overview), untouched. When a store/market filter is active the breakdown is
    // narrowed to the SAME selected stores (what-you-see-is-what-exports, §3c).
    const breakdown = data?.filtered
      ? scopes.filter((s: any) => (data.filtered_stores || []).includes(String(s.scope_key || '').slice('store:'.length)))
      : scopes
    if (breakdown.length > 0) {
      sheets.push({ name: 'By Scope', rows: breakdown, columns: [
        { header: 'Scope', get: (r: any) => scopeDisplay(r) },
        { header: 'Revenue', get: (r: any) => r.revenue, money: true },
        { header: 'Gross Profit', get: (r: any) => r.gross_profit, money: true },
        { header: 'Net Income', get: (r: any) => r.net_income, money: true },
      ] })
    }
    return sheets
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16, gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>📈 Profit &amp; Loss</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>{period} · cash basis · {scopeName}</p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <select className="select" value={scope} onChange={e => setScope(e.target.value)}>
            {scopes.map((s: any) => <option key={s.scope_key} value={s.scope_key}>{scopeDisplay(s).substring(0, 50)}</option>)}
            {!scopes.find((s: any) => s.scope_key === scope) && <option value={scope}>{scopeName}</option>}
          </select>
          {st && <ReportExportBar
            title={`Profit & Loss — ${scopeName}`}
            subtitle={statementSubtitle(plMeta())}
            filename={`pl-${(data?.filtered ? 'filtered' : scope).replace(/[^a-z0-9]+/gi, '-')}-${period.replace(/\s+/g, '-')}`}
            sheets={plSheets()} />}
          {/* MONTH RANGE export (owner 2026-09-26, index §4c): the same scope + store / market filter,
              one column per month + a Total, every month the single-month P&L read above. */}
          <PLRangeExport period={period} periods={periods} scope={scope} scopeLabel={scopeName}
            stores={filt.stores} markets={filt.markets} />
          {/* PRINT EACH STORE (owner 2026-10-01, index §4d): one printed page per store — the stores picked
              in the Store filter, else every store the filter / company covers — each page that store alone. */}
          <PLPerStorePrint period={period} scope={scope}
            companyLabel={scopeName}
            stores={filt.stores} markets={filt.markets} allStores={storeOpts.map(o => o.id)} storeMarket={storeMarket} />
        </div>
      </div>

      {/* RULE FIVE (§3d) standard filter bar — stores + markets. Period = section switcher; rep n/a. */}
      <StandardFilterBar value={filt} onChange={setFilt} show={{ period: false, reps: false }}
        periodMode="none" cascadeStores={cascadeStores} marketOptions={marketOpts} />
      {data?.filtered && !data?.bound_nothing && (
        <div style={{ fontSize: 12, color: 'var(--text2)', margin: '-6px 0 12px' }}>
          Filtered to <strong>{data.matched_stores}</strong> store(s){data.filtered_markets?.length ? <> · markets: {data.filtered_markets.join(', ')}</> : null}.
          Company-wide lines (MI/ATU residual, carrier comp without a store) read $0 — see the Consolidated view.
        </div>
      )}
      {/* A FILTER THAT BOUND NO STORE SHOWS NO FIGURES (§58.10). The server used to answer this
          state with the all-$0 skeleton, which reads as "this store earned nothing" when the truth
          is that there is no statement here to read. It says which it is now, and this renders
          that sentence in place of a statement. */}
      {data?.bound_nothing && (
        <div className="card" style={{ padding: 16, marginBottom: 14, border: '1px solid var(--c-bg-fde047)', background: 'var(--c-bg-fffbeb)', fontSize: 13, color: 'var(--c-fg-92400e)' }}>
          {data.filter_note || 'No stored statement matches this filter.'}
        </div>
      )}

      <StalenessBanner period={period} computed={data?.computed} computedAt={data?.computed_at}
        newestIngestAt={data?.newest_ingest_at} stale={data?.stale} onRecomputed={() => setReloadKey(k => k + 1)} />

      {/* HOW COMPLETE ARE THESE FIGURES (owner report 2026-12-26, §ACCOUNT-10). STALENESS answers
          "has something landed since we computed"; this answers the different question "had every
          feed behind these lines reached the period at all" — December 2026 was freshly computed
          and still missing 17 days of device cost. The sentence is the statement's own, quoted
          from the stored verdict, and the SAME one the Account hub and the Gross Profit report
          show, so the three screens cannot differ on how finished the month is either. */}
      {data?.completeness && data.completeness.state !== 'complete' && (
        <div style={{ marginBottom: 14, padding: '10px 12px', borderRadius: 8, fontSize: 12,
          lineHeight: 1.5, background: 'var(--c-bg-fffbeb)', color: 'var(--c-fg-92400e)',
          border: '1px solid var(--c-bg-fde047)' }}>
          <strong>
            {(data.completeness.short || []).length > 0
              ? `⚠ ${(data.completeness.short || []).length} line(s) of this statement have not landed through the period`
              : '⚠ The completeness of these figures is not established'}.
          </strong>{data.completeness.note ? ` ${data.completeness.note}` : ''}
        </div>
      )}

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : !data?.computed ? (
        <div className="card" style={{ textAlign: 'center', padding: 50, color: 'var(--text3)' }}>
          Not computed for this period/scope. Go to the <Link href="/accounts">Account dashboard</Link> and click <strong>Compute statements</strong>.
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr)', gap: 16 }}>
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <tbody>
                {['revenue', 'cogs'].map(t => <Section key={t} s={sec(t)} open={open} setOpen={setOpen} period={period} />)}
                <TotalRow label="Gross Profit" v={st.gross_profit} strong />
                {['opex'].map(t => <Section key={t} s={sec(t)} open={open} setOpen={setOpen} period={period} />)}
                <TotalRow label="Net Operating Income" v={st.net_operating_income} strong />
                {['other'].map(t => <Section key={t} s={sec(t)} open={open} setOpen={setOpen} period={period} />)}
                <TotalRow label="Net Income" v={st.net_income} strong accent />
              </tbody>
            </table>
          </div>

          {data.narrative && (
            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6, color: 'var(--text2)' }}>
                Narrative {data.model && data.model !== 'deterministic' ? `· ${data.model}` : ''}
              </div>
              <div style={{ fontSize: 14, lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>{data.narrative}</div>
            </div>
          )}
          {st.notes?.length > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text3)' }}>
              {st.notes.map((n: string, i: number) => <div key={i}>· {n}</div>)}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// `period` is threaded down for the people-drill (§STOREOPS-21): a labour line's figure, and each
// store row under it, opens the people it is made of. WHICH lines drill is the SERVER's answer
// (`people_drill`, stamped from `coa.PEOPLE_DRILL_LINES`) — this page holds no idea of its own about
// which figure is a salary.
function Section({ s, open, setOpen, period }: { s: any; open: Record<string, boolean>; setOpen: any; period: string }) {
  if (!s) return null
  return (
    <>
      <tr style={{ background: 'var(--surface2, var(--c-bg-f8fafc))' }}>
        <td colSpan={2} style={{ padding: '8px 16px', fontWeight: 700, fontSize: 12, textTransform: 'uppercase', color: 'var(--text2)' }}>{SECTION_TITLE[s.type] || s.type}</td>
      </tr>
      {s.lines.map((l: any) => {
        const hasDetail = l.detail && Object.keys(l.detail).length > 0
        const k = s.type + ':' + l.key
        return (
          <>
            <tr key={k} style={{ borderTop: '1px solid var(--border)' }}>
              <td style={{ padding: '7px 16px', fontSize: 13 }}>
                {hasDetail && (
                  <button onClick={() => setOpen((o: any) => ({ ...o, [k]: !o[k] }))}
                    style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 11, marginRight: 6, padding: 0 }}>
                    {open[k] ? '▾' : '▸'}
                  </button>
                )}
                {l.label}
                {l.kind === 'manual' && <span style={{ marginLeft: 6, fontSize: 10, color: 'var(--c-fg-92400e)', background: 'var(--c-bg-fef3c7)', padding: '1px 5px', borderRadius: 999 }}>manual</span>}
                {l.kind === 'auto*' && <span style={{ marginLeft: 6, fontSize: 10, color: 'var(--c-fg-3730a3)', background: 'var(--c-bg-e0e7ff)', padding: '1px 5px', borderRadius: 999 }}>auto*</span>}
                {/* Owner ruling K3(b): a DECLARED zero must say so. A $0 with a reason is a different
                    statement from a $0 that was measured, and the reader cannot tell them apart from
                    the number. Only rendered when the backend actually attached a note. */}
                {l.note && (
                  <div style={{ marginTop: 3, fontSize: 11.5, lineHeight: 1.45, color: 'var(--text3)', maxWidth: 620 }}>
                    <span style={{ marginRight: 5, fontSize: 10, color: 'var(--c-fg-92400e)', background: 'var(--c-bg-fef3c7)', padding: '1px 5px', borderRadius: 999, whiteSpace: 'nowrap' }}>not measured</span>
                    {l.note}
                  </div>
                )}
                {/* WHICH SOURCE booked a commission line (mig 1013) — the feed tables or the Commission
                    Ledger — with the OTHER source's figure and the difference in the backend's own words,
                    and the way back to the ledger. Only rendered when the backend attached it. */}
                {l.commission_source && (
                  <div style={{ marginTop: 3, fontSize: 11.5, lineHeight: 1.45, color: 'var(--text3)', maxWidth: 620 }} data-commission-source={l.commission_source.source}>
                    <span style={{ marginRight: 5, fontSize: 10, color: l.commission_source.source === 'ledger' ? 'var(--c-fg-3730a3)' : 'var(--c-fg-065f46)', background: l.commission_source.source === 'ledger' ? 'var(--c-bg-e0e7ff)' : 'var(--c-bg-d1fae5)', padding: '1px 5px', borderRadius: 999, whiteSpace: 'nowrap' }}>
                      {l.commission_source.source === 'ledger' ? 'from the Commission Ledger' : 'from the feed tables'}
                    </span>
                    {l.commission_source.words}{' '}
                    <ScreenLink to="commission_ledger">Open the Commission Ledger</ScreenLink>
                    {(l.commission_source.unbooked || []).length > 0 && (
                      <div style={{ marginTop: 2, color: 'var(--c-fg-b45309)' }}>
                        Not on the P&L: {l.commission_source.unbooked.map((u: any) => `${u.what} ${fmt(u.amount)} — ${u.reason}`).join('; ')}
                      </div>
                    )}
                  </div>
                )}
              </td>
              <td style={{ padding: '7px 16px', textAlign: 'right', fontSize: 13, color: l.amount ? 'var(--text)' : 'var(--text3)' }}>
                {l.amount
                  ? (l.people_drill
                      ? <SalaryDrillLink period={period} stores={l.drill_stores} label={l.label}>{fmt(l.amount)}</SalaryDrillLink>
                      : fmt(l.amount))
                  : '—'}
              </td>
            </tr>
            {hasDetail && open[k] && Object.entries(l.detail).map(([dl, dv]: any) => (
              <tr key={k + ':' + dl} style={{ background: 'var(--c-bg-fafbfc)' }}>
                <td style={{ padding: '4px 16px 4px 40px', fontSize: 12, color: 'var(--text2)' }}>↳ {dl}</td>
                <td style={{ padding: '4px 16px', textAlign: 'right', fontSize: 12, color: 'var(--text2)' }}>
                  {l.people_drill
                    ? <SalaryDrillLink period={period} store={String(dl)} label={`${l.label} · ${dl}`}>{fmt(dv)}</SalaryDrillLink>
                    : fmt(dv)}
                </td>
              </tr>
            ))}
          </>
        )
      })}
      <tr style={{ borderTop: '1px solid var(--border)' }}>
        <td style={{ padding: '7px 16px', fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Subtotal — {SECTION_TITLE[s.type] || s.type}</td>
        <td style={{ padding: '7px 16px', textAlign: 'right', fontSize: 13, fontWeight: 600 }}>{fmt(s.subtotal)}</td>
      </tr>
    </>
  )
}

function TotalRow({ label, v, strong, accent }: { label: string; v: number; strong?: boolean; accent?: boolean }) {
  return (
    <tr style={{ borderTop: '2px solid var(--border)', background: accent ? 'var(--surface2, var(--c-bg-f1f5f9))' : 'transparent' }}>
      <td style={{ padding: '10px 16px', fontWeight: strong ? 700 : 500, fontSize: 14 }}>{label}</td>
      <td style={{ padding: '10px 16px', textAlign: 'right', fontWeight: 700, fontSize: 14, color: accent ? (v >= 0 ? 'var(--c-fg-16a34a)' : 'var(--c-fg-dc2626)') : 'var(--text)' }}>{fmt(v || 0)}</td>
    </tr>
  )
}

export default function PLPage() {
  return <Suspense fallback={<div style={{ padding: 60, textAlign: 'center' }}><div className="spinner" /></div>}><PLInner /></Suspense>
}
