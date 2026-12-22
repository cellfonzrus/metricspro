'use client'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'
import DateField from '@/components/DateField'

// EXPECTED COMMISSION — what each carrier should pay US, per product and payment component
// (owner ask 2026-12-15, index §COMMCALC-130).
//
// THE ONE THING THIS SCREEN MUST NOT DO IS OFFER A PRODUCT NOBODY SAID THE CARRIER HAS. Which
// products a carrier sells is the org's OWN declaration and there is no house default behind it
// (owner directive 2026-10-30): a carrier with nothing declared is shown an empty picker and told so
// in words, never another tenant's product mix and never the platform pick-list pretending to be a
// declaration. Zero is a plausible-looking answer, which is exactly why that class hides.
//
// EVERY TENANT, NOT ONE. The rate card this supersedes lived behind a carrier gate that hid it from
// any tenant without the one carrier whose vocabulary it happened to hold. This page is gated by
// module only, so all four live tenants reach it and each sees ITS OWN carriers, products and rates.
//
// RULE FOUR (exports) + RULE FIVE (filters) — the table renders through ReportShell, so the standard
// filter bar, grouping, Excel / PDF / print and the 📤 Send bar come for free and respect the ACTIVE
// filters.
//
// DUPLICATE CHECK: this is not a second rate card. It reads `GET /commcalc/carrier-expected-comp`,
// which resolves through `commcalc/carrier_expected_comp.py` — the same one home the discrepancy
// engine dereferences — so this screen cannot disagree with the engine about what a carrier owes.
// The legacy unkeyed card is still served, labelled as such, until an org declares something.
//
// RULE TWO: no carrier, tenant, product or component name is written here. Every one of them is
// DATA, rendered from the payload.

type Row = {
  id: string; carrier_id: string | null; carrier: string
  product_key: string | null; product: string
  component_key: string; plan_category: string | null
  rate_type: string; value: number | null; duration_months: number | null
  rung: number | null; commission_kind: string | null; commission_kind_label: string
  spf_notice_days: number | null; spf_ends_on: string | null
  effective_date: string; notes: string | null; store: string; store_label: string
}
type Carrier = { id: string; name: string; code: string | null }
type CatalogItem = { product_key: string; label: string; sort_order: number; source: string }
type Offer = { carrier_id: string; products: { product_key: string; label: string }[]; declared: number; notice: string }
type Payload = {
  org_id: string; as_of: string; store: string; store_label: string
  carriers: Carrier[]; catalog: CatalogItem[]
  availability: { carrier_id: string; product_key: string; is_available: boolean }[]
  products_by_carrier: Offer[]; rows: Row[]
  carriers_without_products: string[]; notice: string
  commission_kinds: { key: string; label: string; withdrawable: boolean }[]
  commission_kind_unstated_label: string; commission_kind_unstated_note: string
}

const EMPTY: Payload = {
  org_id: '', as_of: '', store: '', store_label: '', carriers: [], catalog: [],
  availability: [], products_by_carrier: [], rows: [], carriers_without_products: [], notice: '',
  commission_kinds: [], commission_kind_unstated_label: '', commission_kind_unstated_note: '',
}

export default function CarrierExpectedCompPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [reload, setReload] = useState(0)
  const [carrierId, setCarrierId] = useState('')
  const [saving, setSaving] = useState(false)
  const [draft, setDraft] = useState({
    product_key: '', component_key: '', plan_category: '', rate_type: 'flat',
    value: '', duration_months: '', effective_date: '', notes: '',
    rung: '', commission_kind: '', spf_notice_days: '', spf_ends_on: '',
  })

  useEffect(() => {
    let live = true
    api('/api/v1/commcalc/carrier-expected-comp')
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [reload])

  const refresh = useCallback(() => { setLoading(true); setErr(''); setReload(n => n + 1) }, [])

  // The products THIS carrier is declared to have. Nothing declared → nothing offered, with the
  // server's own words for why, so the screen and the resolver can never say it differently.
  const offer = useMemo<Offer | null>(
    () => data.products_by_carrier.find(p => p.carrier_id === carrierId) || null,
    [data.products_by_carrier, carrierId])

  async function declareProduct(productKey: string, isAvailable: boolean) {
    if (!carrierId) return
    setSaving(true); setErr('')
    try {
      await api('/api/v1/commcalc/carrier-expected-comp/availability', {
        method: 'PUT',
        body: JSON.stringify({ carrier_id: carrierId, product_key: productKey, is_available: isAvailable }),
      })
      refresh()
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : String(e)) } finally { setSaving(false) }
  }

  async function saveRate() {
    setSaving(true); setErr('')
    try {
      await api('/api/v1/commcalc/carrier-expected-comp', {
        method: 'POST',
        body: JSON.stringify({
          carrier_id: carrierId || null,
          product_key: draft.product_key || null,
          component_key: draft.component_key,
          plan_category: draft.plan_category || null,
          rate_type: draft.rate_type,
          value: draft.value === '' ? null : Number(draft.value),
          duration_months: draft.duration_months === '' ? null : Number(draft.duration_months),
          // A RUNG AND A PROMISE ARE DECLARED, NEVER DERIVED. Blank stays null: "any rung in this
          // row's window" and "nobody has said whether this is owed" are both real answers, and
          // the server reads an absent value as exactly that (index §COMMCALC-141).
          rung: draft.rung === '' ? null : Number(draft.rung),
          commission_kind: draft.commission_kind || null,
          spf_notice_days: draft.spf_notice_days === '' ? null : Number(draft.spf_notice_days),
          spf_ends_on: draft.spf_ends_on || null,
          effective_date: draft.effective_date,
          notes: draft.notes || null,
        }),
      })
      setDraft(d => ({ ...d, component_key: '', value: '', notes: '', rung: '' }))
      refresh()
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : String(e)) } finally { setSaving(false) }
  }

  async function removeRate(id: string) {
    setSaving(true); setErr('')
    try {
      await api(`/api/v1/commcalc/carrier-expected-comp/${encodeURIComponent(id)}`, { method: 'DELETE' })
      refresh()
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : String(e)) } finally { setSaving(false) }
  }

  const rows = data.rows || []
  const declaredKeys = new Set((data.availability || [])
    .filter(a => a.carrier_id === carrierId && a.is_available).map(a => a.product_key))

  return (
    <div style={{ padding: 20, maxWidth: 1400, margin: '0 auto' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 14 }}>
        <h1 style={{ fontSize: 20, fontWeight: 800, margin: 0 }}>Expected commission by carrier</h1>
        <select aria-label="Carrier" value={carrierId} onChange={e => setCarrierId(e.target.value)}
                style={{ padding: '7px 10px', borderRadius: 8, border: '1px solid var(--border)',
                         fontSize: 13, background: 'var(--surface)' }}>
          <option value="">Pick a carrier…</option>
          {data.carriers.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <button className="btn" onClick={refresh} disabled={loading || saving}>
          {loading ? 'Loading…' : 'Refresh'}
        </button>
      </div>

      {err && <div className="card" style={{ padding: 12, marginBottom: 12, color: 'var(--red)' }}>{err}</div>}

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : (
        <>
          {/* WHICH PRODUCTS THIS CARRIER HAS — the declaration the rate editor offers from. */}
          {carrierId && (
            <div className="card" style={{ padding: 14, marginBottom: 14 }}>
              <div style={{ fontWeight: 700, marginBottom: 8 }}>Products this carrier has</div>
              {offer && offer.declared === 0 && (
                <div style={{ marginBottom: 10, color: 'var(--amber)' }}>{offer.notice}</div>
              )}
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {data.catalog.map(c => {
                  const on = declaredKeys.has(c.product_key)
                  return (
                    <button key={c.product_key} className="btn" disabled={saving}
                            onClick={() => declareProduct(c.product_key, !on)}
                            style={{ borderColor: on ? 'var(--green)' : 'var(--border)',
                                     fontWeight: on ? 700 : 400 }}>
                      {on ? '✓ ' : ''}{c.label}{c.source === 'org' ? ' ·' : ''}
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {/* DECLARE A RATE. A product can only be picked once the carrier is declared to have it. */}
          {carrierId && (
            <div className="card" style={{ padding: 14, marginBottom: 14 }}>
              <div style={{ fontWeight: 700, marginBottom: 8 }}>Declare what this carrier should pay</div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <select aria-label="Product" value={draft.product_key}
                        onChange={e => setDraft(d => ({ ...d, product_key: e.target.value }))}>
                  <option value="">Any product</option>
                  {(offer?.products || []).map(p =>
                    <option key={p.product_key} value={p.product_key}>{p.label}</option>)}
                </select>
                <input aria-label="Payment component" placeholder="Payment component"
                       value={draft.component_key}
                       onChange={e => setDraft(d => ({ ...d, component_key: e.target.value }))} />
                <input aria-label="Plan category" placeholder="Plan category (optional)"
                       value={draft.plan_category}
                       onChange={e => setDraft(d => ({ ...d, plan_category: e.target.value }))} />
                <select aria-label="Rate type" value={draft.rate_type}
                        onChange={e => setDraft(d => ({ ...d, rate_type: e.target.value }))}>
                  <option value="flat">Flat amount</option>
                  <option value="pct_mrc">Percent of recurring charge</option>
                </select>
                <input aria-label="Value" placeholder="Value" value={draft.value}
                       onChange={e => setDraft(d => ({ ...d, value: e.target.value }))} />
                <input aria-label="Months" placeholder="Months (optional)" value={draft.duration_months}
                       onChange={e => setDraft(d => ({ ...d, duration_months: e.target.value }))} />
                <input aria-label="Rung" placeholder="Rung (blank = any)" type="number" min={1}
                       value={draft.rung}
                       onChange={e => setDraft(d => ({ ...d, rung: e.target.value }))} />
                <select aria-label="Commission kind" value={draft.commission_kind}
                        onChange={e => setDraft(d => ({ ...d, commission_kind: e.target.value }))}>
                  <option value="">{data.commission_kind_unstated_label || 'Kind not stated'}</option>
                  {data.commission_kinds.map(k =>
                    <option key={k.key} value={k.key}>{k.label}</option>)}
                </select>
                {/* Only a kind the SERVER says is withdrawable may carry notice days or an end
                    date, and the server refuses the pair on any other kind. The test is its answer,
                    never this page's own idea of which word means withdrawable. */}
                {data.commission_kinds.some(k => k.key === draft.commission_kind && k.withdrawable) && (
                  <>
                    <input aria-label="Withdrawal notice days" placeholder="Withdrawal notice (days)"
                           type="number" min={0} value={draft.spf_notice_days}
                           onChange={e => setDraft(d => ({ ...d, spf_notice_days: e.target.value }))} />
                    <DateField aria-label="Incentive ends on" value={draft.spf_ends_on}
                               onChange={e => setDraft(d => ({ ...d, spf_ends_on: e.target.value }))} />
                  </>
                )}
                <DateField aria-label="Effective date" value={draft.effective_date}
                           onChange={e => setDraft(d => ({ ...d, effective_date: e.target.value }))} />
                <button className="btn" disabled={saving || !draft.component_key || !draft.effective_date
                                                  || draft.value === ''}
                        onClick={saveRate}>Declare</button>
              </div>
              <div style={{ marginTop: 8, fontSize: 12, color: 'var(--text3)' }}>
                A product is what was sold; a payment component is what the carrier pays for it, in the
                words its own statement uses. Both are part of the key, and a rate with no effective
                date cannot exist — a month nobody re-declared is not a month with no rates. A rung
                is which monthly leg this rate prices, and a rate left blank on the rung prices every
                leg in its window. The kind says whether the carrier owes the money or may withdraw
                it; left unstated, every surface reports it as unstated rather than counting it as
                owed.
              </div>
              {rows.some(r => r.commission_kind === null) && data.commission_kind_unstated_note && (
                <div style={{ marginTop: 8, fontSize: 12, color: 'var(--text3)' }}>
                  {data.commission_kind_unstated_note}
                </div>
              )}
            </div>
          )}

          {/* WITHDRAWING A DECLARATION IS NOT A TABLE CELL. It sits here, beside the editor that
              made it, rather than as a button inside the report — a report's rows are what gets
              exported and sent, and an action cannot be exported. Only a row of the KEYED home can
              be withdrawn here; the legacy card has its own editor and is not silently mutated from
              a screen that supersedes it. */}
          {carrierId && rows.some(r => r.store === 'declared' && r.carrier_id === carrierId) && (
            <div className="card" style={{ padding: 14, marginBottom: 14 }}>
              <div style={{ fontWeight: 700, marginBottom: 8 }}>Withdraw a declared rate</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {rows.filter(r => r.store === 'declared' && r.carrier_id === carrierId).map(r => (
                  <div key={r.id} style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                    <span style={{ fontSize: 13 }}>
                      {r.product} · {r.component_key} · {r.rate_type} {r.value} · from {r.effective_date}
                    </span>
                    <button className="btn" disabled={saving} onClick={() => removeRate(r.id)}>Withdraw</button>
                  </div>
                ))}
              </div>
            </div>
          )}

          <ReportShell
            title="Expected commission by carrier"
            subtitle={`${rows.length} declared rate${rows.length === 1 ? '' : 's'} · ${data.store_label || ''}`}
            notice={data.notice}
            noticeTone={data.notice ? 'warn' : 'info'}
            filename="expected-commission-by-carrier"
            columns={[
              { header: 'Carrier', field: 'carrier', get: (r: Row) => r.carrier },
              { header: 'Product', field: 'product', get: (r: Row) => r.product },
              { header: 'Payment component', field: 'component_key', get: (r: Row) => r.component_key },
              { header: 'Plan category', field: 'plan_category', get: (r: Row) => r.plan_category || 'Any' },
              { header: 'Rate type', field: 'rate_type', get: (r: Row) => r.rate_type },
              { header: 'Value', field: 'value', type: 'number', get: (r: Row) => r.value },
              { header: 'Months', field: 'duration_months', type: 'number',
                get: (r: Row) => (r.duration_months === null ? '—' : r.duration_months) },
              { header: 'Rung', field: 'rung', type: 'number',
                get: (r: Row) => (r.rung === null ? 'Any' : r.rung) },
              { header: 'Kind', field: 'commission_kind_label',
                get: (r: Row) => r.commission_kind_label },
              { header: 'Withdrawal notice (days)', field: 'spf_notice_days', type: 'number',
                get: (r: Row) => (r.spf_notice_days === null ? '—' : r.spf_notice_days) },
              { header: 'Incentive ends', field: 'spf_ends_on', role: 'date',
                get: (r: Row) => r.spf_ends_on || '' },
              { header: 'Effective', field: 'effective_date', role: 'date', get: (r: Row) => r.effective_date },
              { header: 'Declared in', field: 'store_label', get: (r: Row) => r.store_label },
              { header: 'Notes', field: 'notes', get: (r: Row) => r.notes || '' },
            ]}
            rows={rows}
          />
        </>
      )}
    </div>
  )
}
