'use client'
// DEVICE HISTORY LOOKUP (commission-16) — reusable, self-contained widget.
// Enter an IMEI or phone number → device + sale (POS sales), activation + tenure (residual/MI),
// a sell-NEW vs offer-UPGRADE prompt (ALWAYS shown — the salesperson-facing core), and an admin-only
// per-period money table (COMMISSION + REBATE shown as SEPARATE categories). DISPLAY only, org-scoped.
//
// Self-fetching, and rendered by the commcalc page beside it — its ONLY caller. It is deliberately
// NOT mounted on the employee dashboard any more (owner 2026-11-27): the route it reads is not granted
// to a confined employee, so there it was a search box that answers 403. Index §CORE-33.4. The
// money section is gated by the 'device_commission' DATA_GRANT — the backend is the source of truth
// (returns `commission_visible` + either `money` or `money_locked`); `hasDataGrant` is the frontend
// mirror used to keep the pre-response UI honest.
import { Fragment, useState } from 'react'
import { api, fmt } from '@/lib/client'
import { useAuth } from '@/lib/auth-context'
import { hasDataGrant } from '@/lib/rbac'
import { usePosTerm } from '@/lib/report-labels'
import ReportExportBar from '@/components/ReportExportBar'
import { buildDeviceHistoryExport, type FlagExportRow } from './deviceHistoryExport'

const cell: React.CSSProperties = { padding: '6px 10px', borderTop: '1px solid var(--border)', fontSize: 13 }
const cellR: React.CSSProperties = { ...cell, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }

function AgingBadge({ bucket }: { bucket: any }) {
  const c = bucket?.key === 'missed'
    ? { bg: 'var(--c-bg-fde8e8)', fg: 'var(--c-fg-c81e1e)', bd: 'var(--c-bg-f8b4b4)' }
    : bucket?.key === 'warn'
      ? { bg: 'var(--c-bg-fff4e5)', fg: 'var(--c-fg-b45309)', bd: 'var(--c-bg-fed7aa)' }
      : { bg: 'var(--c-bg-e6f7ec)', fg: 'var(--c-fg-16794a)', bd: 'var(--c-bg-b7e4c7)' }
  return (
    <span style={{ background: c.bg, color: c.fg, border: `1px solid ${c.bd}`, borderRadius: 6, padding: '2px 8px', fontSize: 12, fontWeight: 700 }}>
      {bucket?.label} · {bucket?.range}
    </span>
  )
}

// ── THE FINDINGS AGAINST THIS NUMBER / THIS DEVICE (owner ask 2026-12-15) ─────────────────────────
// *"All of these need to get updated in thr phone number and imei device history when pulling up thr
// device history"*. One block serves both halves of the ask because the backend probes `commcalc.flags`
// on its device key AND its number key — the phone lookup and the IMEI lookup are not two searches.
//
// ★ THE WORDS ARE THE REGISTRY'S AND THIS FILE HOLDS NO LABELLING RULE. `type_label` is stamped by
// `flag_registry.decorate` on the server (§COMMCALC-131); nothing here prettifies a `flag_type`, and
// `harness_flag_label_one_home.py` fails the build if that comes back.
//
// ★ WHAT IS ABSENT IS NAMED. An empty block carries the server's own sentence saying whether nothing
// was found or nothing was permitted — a blank section reads as "this line is clean", which is the one
// thing it must never say by accident. Amounts follow the same `device_commission` grant as the money
// table; when it is absent the FINDING still shows and the figure does not.
type FlagsBlock = {
  count?: number; commission_discrepancy_count?: number; other_count?: number
  amounts_visible?: boolean; commission_discrepancy_amount?: number | null
  scoped?: boolean; note?: string; rows?: FlagExportRow[]
}
function FlagsSection({ flags }: { flags?: FlagsBlock }) {
  const f: FlagsBlock = flags || {}
  const rows: FlagExportRow[] = f.rows || []
  const sev = (s: string) => (
    s === 'CRITICAL' ? { bg: 'var(--c-bg-fde8e8)', fg: 'var(--c-fg-c81e1e)' }
      : s === 'HIGH' ? { bg: 'var(--c-bg-fff4e5)', fg: 'var(--c-fg-b45309)' }
        : { bg: 'var(--surface2)', fg: 'var(--text2)' })
  return (
    <div>
      <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', marginBottom: 4 }}>
        Commission discrepancy &amp; other findings
        {(f.commission_discrepancy_count || 0) > 0 && (
          <span style={{ fontWeight: 500, color: 'var(--text3)' }}>
            {' '}· {f.commission_discrepancy_count} commission discrepancy
            {f.amounts_visible && f.commission_discrepancy_amount != null
              ? ` · ${fmt(f.commission_discrepancy_amount)}` : ''}
            {(f.other_count || 0) > 0 ? ` · ${f.other_count} other` : ''}
          </span>
        )}
      </div>
      {rows.length === 0 ? (
        <div style={{ fontSize: 13, color: 'var(--text3)' }}>ⓘ {f.note}</div>
      ) : (
        <>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 560 }}>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.id || i}>
                    <td style={{ ...cell, width: 96 }}>
                      <span style={{ ...sev(r.severity || ''), borderRadius: 6, padding: '2px 7px', fontSize: 11, fontWeight: 700 }}>
                        {r.severity || '—'}
                      </span>
                    </td>
                    <td style={cell}>
                      {/* the registry's own words — never composed here */}
                      <div style={{ fontWeight: 600 }}>{r.type_label}</div>
                      {r.description && <div style={{ fontSize: 11, color: 'var(--text3)' }}>{r.description}</div>}
                      <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                        {[r.period, r.store, r.rep].filter(Boolean).join(' · ')}
                        {r.status && r.status !== 'open' ? ` · ${r.status}` : ''}
                        {r.appeal_status ? ` · appeal: ${r.appeal_status}` : ''}
                      </div>
                    </td>
                    <td style={cellR}>{r.amount != null ? fmt(r.amount) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>
            ⓘ {f.note}{' '}
            <a href="/commcalc/commission-discrepancy" style={{ color: 'var(--accent)' }}>Appeals are worked on Commission Discrepancy.</a>
          </div>
        </>
      )}
    </div>
  )
}

// MA-fed (Total / VidaPay) money section. raw_ma_commission carries per-IMEI-per-period money: M1–M6
// spiffs, rebate, equipment margins, plan MRC (informational) + line status. Amounts arrive already
// paid-to-dealer normalized from the backend (negative=payout → shown positive). Multiple rows per
// period are aggregated for the totals; each contributing row is kept expandable. Degrades to an explicit
// "no MA data" note (never a false $0) when nothing has been ingested for the device.
function MaMoneySection({ money }: { money: any }) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const periods: any[] = money?.periods || []
  if (!periods.length) {
    return (
      <div style={{ background: 'var(--surface2)', border: '1px dashed var(--border)', borderRadius: 8, padding: '12px 14px', fontSize: 13, color: 'var(--text3)' }}>
        ⓘ {money?.note || 'No master-agent commission data ingested for this device yet.'}
      </div>
    )
  }
  const hcell: React.CSSProperties = { padding: '6px 8px', borderBottom: '1px solid var(--border)', fontSize: 11, color: 'var(--text3)', textAlign: 'right', fontWeight: 600 }
  const dcell: React.CSSProperties = { padding: '6px 8px', borderTop: '1px solid var(--border)', fontSize: 12.5, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }
  return (
    <div>
      <div style={{ fontSize: 11, color: 'var(--text3)', margin: '2px 0 6px' }}>
        Master-agent commission ({money?.carrier_label || 'processor data'}) · raw_ma_commission · shown paid-to-dealer
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 560 }}>
          <thead>
            <tr>
              <th style={{ ...hcell, textAlign: 'left' }}>Period</th>
              <th style={hcell}>M1–M6 spiffs</th>
              <th style={hcell}>Rebate</th>
              <th style={hcell}>Equip. margin</th>
              <th style={hcell}>Plan MRC*</th>
              <th style={{ ...hcell, textAlign: 'left' }}>Line status</th>
            </tr>
          </thead>
          <tbody>
            {periods.map((pp: any, i: number) => {
              const many = (pp.detail?.length || 0) > 1
              const isOpen = !!open[pp.period]
              return (
                <Fragment key={i}>
                  <tr>
                    <td style={{ ...dcell, textAlign: 'left', fontWeight: 600 }}>
                      {many && (
                        <button onClick={() => setOpen(o => ({ ...o, [pp.period]: !isOpen }))}
                          style={{ marginRight: 6, border: 'none', background: 'none', cursor: 'pointer', color: 'var(--accent)', fontSize: 12 }}>
                          {isOpen ? '▾' : '▸'}
                        </button>
                      )}
                      {pp.period}
                      {many && <span style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 11 }}> · {pp.detail.length} lines</span>}
                    </td>
                    <td style={dcell}>{fmt(pp.spiff_total)}</td>
                    <td style={dcell}>{fmt(pp.rebate)}</td>
                    <td style={dcell}>{fmt(pp.margin_total)}</td>
                    <td style={{ ...dcell, color: 'var(--text3)' }}>{fmt(pp.mrc_net_discount)}</td>
                    <td style={{ ...dcell, textAlign: 'left', color: 'var(--text3)' }}>{pp.line_status || '—'}</td>
                  </tr>
                  {many && isOpen && pp.detail.map((d: any, j: number) => (
                    <tr key={`${i}-${j}`} style={{ background: 'var(--surface2)' }}>
                      <td style={{ ...dcell, textAlign: 'left', paddingLeft: 26, color: 'var(--text3)', fontSize: 11.5 }}>
                        line {j + 1}{d.activation_type2 ? ` · ${d.activation_type2}` : ''}
                      </td>
                      <td style={{ ...dcell, fontSize: 11.5, color: 'var(--text3)' }}>{fmt(d.spiff_total)}</td>
                      <td style={{ ...dcell, fontSize: 11.5, color: 'var(--text3)' }}>{fmt(d.rebate)}</td>
                      <td style={{ ...dcell, fontSize: 11.5, color: 'var(--text3)' }}>{fmt(d.margin_total)}</td>
                      <td style={{ ...dcell, fontSize: 11.5, color: 'var(--text3)' }}>{fmt(d.mrc_net_discount)}</td>
                      <td style={{ ...dcell, textAlign: 'left', fontSize: 11.5, color: 'var(--text3)' }}>{d.line_status || '—'}</td>
                    </tr>
                  ))}
                </Fragment>
              )
            })}
            <tr>
              <td style={{ ...dcell, textAlign: 'left', fontWeight: 700, borderTop: '2px solid var(--border)' }}>Subtotals</td>
              <td style={{ ...dcell, fontWeight: 700, borderTop: '2px solid var(--border)' }}>{fmt(money.spiff?.subtotal || 0)}</td>
              <td style={{ ...dcell, fontWeight: 700, borderTop: '2px solid var(--border)' }}>{fmt(money.rebate?.subtotal || 0)}</td>
              <td style={{ ...dcell, fontWeight: 700, borderTop: '2px solid var(--border)' }}>{fmt(money.margin?.subtotal || 0)}</td>
              <td style={{ ...dcell, fontWeight: 700, borderTop: '2px solid var(--border)', color: 'var(--text3)' }}>{fmt(money.mrc?.subtotal || 0)}</td>
              <td style={{ ...dcell, borderTop: '2px solid var(--border)' }}></td>
            </tr>
          </tbody>
        </table>
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 4 }}>
        <tbody>
          <tr>
            <td style={{ ...cell, borderTop: '2px solid var(--border)', fontWeight: 800 }}>Grand total (paid to dealer)</td>
            <td style={{ ...cellR, borderTop: '2px solid var(--border)', fontWeight: 800, color: 'var(--accent)' }}>{fmt(money.grand_total || 0)}</td>
          </tr>
        </tbody>
      </table>
      <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6 }}>
        * Plan MRC is the subscriber&rsquo;s monthly plan price (shown positive, informational) — not a dealer payout, so it is not in the grand total.
        Grand total = M1–M6 spiffs + rebate + equipment margin. Payout columns follow the carrier&rsquo;s negative-is-payout convention, shown paid-to-dealer.
      </div>
    </div>
  )
}

function MoneySection({ title, section }: { title: string; section: any }) {
  const rows: any[] = section?.rows || []
  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', margin: '4px 0' }}>
        {title} <span style={{ color: 'var(--text3)', fontWeight: 500 }}>· {section?.source}</span>
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <tbody>
          {rows.length === 0 && (
            <tr><td style={{ ...cell, color: 'var(--text3)' }} colSpan={3}>No {title.toLowerCase()} recorded.</td></tr>
          )}
          {rows.map((r, i) => (
            <tr key={i}>
              <td style={cell}>{r.period || '—'}</td>
              <td style={{ ...cell, color: 'var(--text3)', fontSize: 12 }}>{r.label}</td>
              <td style={cellR}>{fmt(r.amount)}</td>
            </tr>
          ))}
          <tr>
            <td style={{ ...cell, fontWeight: 700 }} colSpan={2}>{title} subtotal</td>
            <td style={{ ...cellR, fontWeight: 700 }}>{fmt(section?.subtotal || 0)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  )
}

export default function DeviceHistoryLookup() {
  const { pos } = usePosTerm()   // the tenant's POS name in copy (lib/report-labels.ts)
  const { permissions } = useAuth()
  const grantedClientHint = hasDataGrant(permissions, 'device_commission')
  const [q, setQ] = useState('')
  const [res, setRes] = useState<any>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')

  const run = async () => {
    const term = q.trim()
    if (!term) return
    setLoading(true); setErr(''); setRes(null)
    try {
      const r = await api(`/api/v1/commcalc/device-history?q=${encodeURIComponent(term)}`)
      setRes(r)
    } catch (e: any) {
      setErr(e?.message || 'Lookup failed')
    } finally { setLoading(false) }
  }

  const p = res?.prompt
  const promptStyle: React.CSSProperties = p?.kind === 'upgrade'
    ? { background: 'var(--c-bg-e6f7ec)', color: 'var(--c-fg-16794a)', border: '1px solid var(--c-bg-b7e4c7)' }
    : { background: 'var(--c-bg-fff4e5)', color: 'var(--c-fg-b45309)', border: '1px solid var(--c-bg-fed7aa)' }

  return (
    <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
      <div style={{ padding: '11px 16px', borderBottom: '1px solid var(--border)', fontWeight: 700, fontSize: 14, display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <span>🔎 Device History Lookup</span>
        {res?.found && (() => {
          // What-you-see-is-what-exports: the sheets come from `res` — and the gated COMMISSION/REBATE
          // sheets are only built when `res.commission_visible && res.money` (backend-gated), so a
          // caller without the grant exports ONLY the ungated device/tenure sheet (proof: scratchpad).
          const ex = buildDeviceHistoryExport(res)
          return <ReportExportBar style={{ marginLeft: 'auto' }} title={ex.title} filename={ex.filename} sheets={ex.sheets} />
        })()}
      </div>
      <div style={{ padding: 16 }}>
        <div style={{ display: 'flex', gap: 8 }}>
          <input
            value={q}
            onChange={e => setQ(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') run() }}
            placeholder="Enter IMEI or phone number"
            style={{ flex: 1, padding: '8px 10px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 14, background: 'var(--surface)' }}
          />
          <button className="btn btn-primary" onClick={run} disabled={loading || !q.trim()}>
            {loading ? '…' : 'Look up'}
          </button>
        </div>
        {res?.detected && res.detected !== 'unknown' && (
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 5 }}>
            Detected as {res.detected === 'imei' ? 'an IMEI / serial' : 'a phone number'} — searching both keys.
          </div>
        )}

        {err && <div style={{ marginTop: 12, color: 'var(--red, var(--c-fg-dc2626))', fontSize: 13 }}>⚠ {err}</div>}

        {res && !res.found && !err && (
          <div style={{ marginTop: 14 }}>
            <div style={{ ...promptStyle, padding: '12px 14px', borderRadius: 10, fontWeight: 700, fontSize: 15 }}>
              {p?.icon} {p?.text}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
              No sales, residual, or payment records found for “{res.query}”. Double-check the IMEI/number.
            </div>
          </div>
        )}

        {res && res.found && (
          <div style={{ marginTop: 14, display: 'grid', gap: 14 }}>
            {/* PROMPT — the salesperson-facing core, always visible regardless of $ gating */}
            <div style={{ ...promptStyle, padding: '12px 14px', borderRadius: 10, fontWeight: 700, fontSize: 15 }}>
              {p?.icon} {p?.text}
            </div>

            {/* DEVICE + SALE */}
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', marginBottom: 4 }}>Device &amp; sale</div>
              {res.device ? (
                <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                  <tbody>
                    <tr><td style={cell}>Phone model</td><td style={{ ...cell, textAlign: 'right', fontWeight: 600 }}>{res.device.phone_model || '—'}</td></tr>
                    <tr><td style={cell}>Date sold</td><td style={{ ...cell, textAlign: 'right' }}>{res.device.sold_date || '—'}</td></tr>
                    <tr><td style={cell}>Sale price</td><td style={cellR}>{fmt(res.device.sale_price || 0)}</td></tr>
                    {res.device.store && <tr><td style={cell}>Store</td><td style={{ ...cell, textAlign: 'right' }}>{res.device.store}</td></tr>}
                    {res.device.salesperson && <tr><td style={cell}>Sold by</td><td style={{ ...cell, textAlign: 'right' }}>{res.device.salesperson}</td></tr>}
                    {res.device.contract_type && <tr><td style={cell}>Contract</td><td style={{ ...cell, textAlign: 'right' }}>{res.device.contract_type}</td></tr>}
                    <tr><td style={cell}>MDN / IMEI</td><td style={{ ...cell, textAlign: 'right', fontFamily: 'monospace', fontSize: 12 }}>{[res.device.mdn, res.device.imei].filter(Boolean).join(' · ') || '—'}</td></tr>
                  </tbody>
                </table>
              ) : (
                <div style={{ fontSize: 13, color: 'var(--text3)' }}>Not sold by us — no {pos} sale on file for this line.</div>
              )}
              {res.device?.sale_source === 'daily_sales_feed' && (
                <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>Sale from the daily feed (current month — not yet promoted to the monthly basis).</div>
              )}
            </div>

            {/* FINDINGS — the commission-discrepancy flags against this number / device. */}
            <FlagsSection flags={res.flags} />

            {/* AGING & PURCHASE — inventory aging trail + OUR cost. Ungated: reps may see the price
                (owner directive 2026-07-17). Honest empty states — never a fake zero. */}
            {(res.purchase_price || res.aging) && (
              <div>
                <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', marginBottom: 4 }}>Aging &amp; purchase</div>
                {/* our purchase price (with provenance) */}
                <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                  <tbody>
                    <tr>
                      <td style={cell}>Our purchase price</td>
                      <td style={{ ...cellR, fontWeight: 700 }}>
                        {res.purchase_price?.found
                          ? fmt(res.purchase_price.amount)
                          : <span style={{ color: 'var(--text3)', fontWeight: 400 }}>— no POS cost record yet</span>}
                      </td>
                    </tr>
                    {res.purchase_price?.found && (
                      <tr><td style={{ ...cell, color: 'var(--text3)', fontSize: 11 }} colSpan={2}>Source: {res.purchase_price.label} · {res.purchase_price.source}</td></tr>
                    )}
                    {!res.purchase_price?.found && res.purchase_price?.provenance && (
                      <tr><td style={{ ...cell, color: 'var(--text3)', fontSize: 11 }} colSpan={2}>{res.purchase_price.provenance}</td></tr>
                    )}
                  </tbody>
                </table>
                {/* aging trail */}
                {res.aging?.found ? (
                  <>
                    <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 6 }}>
                      <tbody>
                        <tr><td style={cell}>Acquired</td><td style={{ ...cell, textAlign: 'right' }}>{res.aging.acquired_date || '—'}</td></tr>
                        {res.aging.store && <tr><td style={cell}>Inventory store</td><td style={{ ...cell, textAlign: 'right' }}>{res.aging.store}</td></tr>}
                        <tr>
                          <td style={cell}>{res.aging.is_sold ? 'Days on inventory (at sale)' : 'Current age (unsold)'}</td>
                          <td style={cellR}>{res.aging.days_on_inventory != null ? `${res.aging.days_on_inventory} days` : '—'}</td>
                        </tr>
                        {res.aging.bucket && (
                          <tr><td style={cell}>Aging bucket</td><td style={{ ...cell, textAlign: 'right' }}><AgingBadge bucket={res.aging.bucket} /></td></tr>
                        )}
                        {res.aging.sold_date && <tr><td style={cell}>Sold</td><td style={{ ...cell, textAlign: 'right' }}>{res.aging.sold_date}</td></tr>}
                        {res.aging.billing?.payg_date && <tr><td style={cell}>PayGo date</td><td style={{ ...cell, textAlign: 'right' }}>{res.aging.billing.payg_date}</td></tr>}
                        {res.aging.billing?.billing_friday && <tr><td style={cell}>Billing Friday</td><td style={{ ...cell, textAlign: 'right' }}>{res.aging.billing.billing_friday}</td></tr>}
                        {res.aging.billing?.due_date && <tr><td style={cell}>Due date</td><td style={{ ...cell, textAlign: 'right' }}>{res.aging.billing.due_date}</td></tr>}
                      </tbody>
                    </table>
                    {res.aging.age_basis && (
                      <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>Age basis: {res.aging.age_basis}. As of {res.aging.asof}.</div>
                    )}
                    {res.aging.note && (
                      <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>ⓘ {res.aging.note}</div>
                    )}
                  </>
                ) : (
                  <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>{res.aging?.note || 'No inventory (asset-ledger) record on file for this device.'}</div>
                )}
              </div>
            )}

            {/* ACTIVATION + TENURE (residual months) */}
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', marginBottom: 4 }}>Activation &amp; tenure</div>
              {res.tenure?.months_active > 0 ? (
                <>
                  <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap' }}>
                    <div><div style={{ fontSize: 11, color: 'var(--text3)' }}>Activated (in our system)</div><div style={{ fontSize: 18, fontWeight: 700 }}>{res.tenure.activation_period}</div></div>
                    <div><div style={{ fontSize: 11, color: 'var(--text3)' }}>Months active</div><div style={{ fontSize: 18, fontWeight: 700 }}>{res.tenure.months_active} mo <span style={{ fontSize: 11, fontWeight: 500, color: 'var(--text3)' }}>({res.tenure.basis})</span></div></div>
                    <div><div style={{ fontSize: 11, color: 'var(--text3)' }}>Last seen</div><div style={{ fontSize: 18, fontWeight: 700 }}>{res.tenure.last_seen_period}</div></div>
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6 }}>{res.tenure.note}</div>
                  {/* WHAT THE CARRIER LAST SAID, verbatim. `subscriber_status` was read by the
                      backend and shown nowhere; a finding saying the carrier stopped paying, beside a
                      tenure block that never said the line was dead, read as a contradiction. The word
                      is the carrier's and is interpreted NOWHERE — judging it needs the tenant's own
                      declared status vocabulary, which this lookup has not been given. */}
                  {res.line_status && (
                    <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 2 }}>
                      Carrier last reported this line as <b>{res.line_status.status}</b> in {res.line_status.period} (the carrier&apos;s own word, shown as reported).
                    </div>
                  )}
                </>
              ) : (
                <div style={{ fontSize: 13, color: 'var(--text3)' }}>{res.tenure?.note || 'No residual history on file.'}</div>
              )}
            </div>

            {/* MONEY TABLE — admin-only (gated). Commission vs Rebate = SEPARATE categories. */}
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', marginBottom: 4 }}>Money received on this line</div>
              {res.commission_visible && res.money ? (
                res.money.kind === 'ma' ? (
                  <MaMoneySection money={res.money} />
                ) : (
                <>
                  <MoneySection title="Commission" section={res.money.commission} />
                  <MoneySection title="Rebate" section={res.money.rebate} />
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <tbody>
                      <tr>
                        <td style={{ ...cell, borderTop: '2px solid var(--border)', fontWeight: 800 }}>Grand total</td>
                        <td style={{ ...cellR, borderTop: '2px solid var(--border)', fontWeight: 800, color: 'var(--accent)' }}>{fmt(res.money.grand_total || 0)}</td>
                      </tr>
                    </tbody>
                  </table>
                  {res.money.excluded?.payment_detail_other && (
                    <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6 }}>
                      ⓘ {res.money.excluded.payment_detail_other.note}
                    </div>
                  )}
                </>
                )
              ) : (
                <div style={{ background: 'var(--surface2)', border: '1px dashed var(--border)', borderRadius: 8, padding: '12px 14px', fontSize: 13, color: 'var(--text3)' }}>
                  🔒 {res.money_locked?.note || 'Commission details are restricted.'}
                  {!grantedClientHint && <div style={{ fontSize: 11, marginTop: 4 }}>Ask an admin for the “Device commission” data grant to see per-period commission &amp; rebate.</div>}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
