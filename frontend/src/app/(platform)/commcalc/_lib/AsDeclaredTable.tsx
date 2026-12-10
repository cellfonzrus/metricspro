'use client'
// YOUR EARNINGS, LINE BY LINE, EXACTLY AS THE PLAN DECLARES THEM (owner 2026-12-09, §COMMCALC-117).
//
// Owner, verbatim: *"Rep Incentive Report does not clearly give how much comm a sales rep has
// enerned based on the pdf we geenrated, make it simple exactly as we declared the commission it
// should be displayed the same way"*.
//
// ★ THIS COMPONENT COMPOSES NOTHING. ★ Every string — the item, what qualified it, the rate, how
// often — is the DECLARATION'S own wording, produced by `payout_structure.build_doc` and joined to
// the engine's figures server-side by `earnings_as_declared.lay_out`. The row ORDER is the plan's
// own. Nothing here sorts, prices, scales or re-labels: a browser that re-derived any of that would
// be a second copy of the plan document, free to drift from the page the rep was handed.
//
// ★ ORDER. The plan's own order is the DEFAULT, and it is what the rep is handed. The header cells
// are still clickable, because OWNER DIRECTIVE 2026-08-10 ("sort function by clicking on the header
// for all reports") is platform-wide and this is a report table. The sort goes through the ONE
// comparison home `useTableSort`, whose `initial` is null — "the order the report already produced"
// — and whose third click returns to it, so a rep can look at their biggest line and get the
// declaration back without a reload. No comparator, no direction state and no ordering rule lives
// in this file; only the DECLARED item rows move, and the multiplier, fee and total rows are drawn
// after the sort so arithmetic can never be shuffled into the middle of the table.
//
// Shared by the Rep Incentive Report drill-down and the commission-explain page so both read the
// one served answer, and the PDF statement prints the same layout from the same block.
import type { CSSProperties } from 'react'
import SortableTh, { useTableSort } from '@/components/SortableTh'

export type AsDeclaredItem = {
  rule_id: string | null
  what: string | null
  condition: string | null
  rate: string | null
  frequency: string | null
  why?: string | null
  tiered?: boolean
  pays: boolean
  units: number
  amount: number
  earned: boolean
  measured: boolean
}
export type AsDeclaredUndeclared = {
  rule_id: string | null; what: string | null; units: number; amount: number; why?: string | null
}
export type AsDeclared = {
  plan_name?: string | null
  items: AsDeclaredItem[]
  undeclared: AsDeclaredUndeclared[]
  totals: {
    base: number; tiered: number; tiered_scaled: number
    tier_multiplier: number | null; setup_fee: number
    declared: number; engine_total: number | null
  }
  ties: boolean | null
  discrepancy: number | null
}

const usd = (n: number) =>
  `$${(Number(n) || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

const th: CSSProperties = {
  textAlign: 'left', padding: '5px 8px', fontSize: 10, fontWeight: 600,
  color: 'var(--text2)', whiteSpace: 'nowrap', borderBottom: '1px solid var(--border)',
}
const td: CSSProperties = { padding: '5px 8px', verticalAlign: 'top' }

// The cell a header sorts on, read off the SERVED row. It computes nothing: `amount` and `units` are
// the engine's own figures and the rest are the declaration's own strings, so a sort can reorder the
// rows but can never change what any of them says.
function cellOf(i: AsDeclaredItem, field: string) {
  if (field === 'what') return i.what
  if (field === 'condition') return i.condition
  if (field === 'rate') return i.pays ? i.rate : null
  if (field === 'frequency') return i.frequency
  if (field === 'units') return i.units || null
  if (field === 'amount') return i.amount
  return null
}

export default function AsDeclaredTable({ ad, title = 'Your plan, line by line' }:
  { ad?: AsDeclared | null; title?: string }) {
  // `cellOf` is module scope, so it is already the stable reader the hook asks for — wrapping it in
  // a useCallback would be a second, per-render identity for a function that never changes.
  const { sorted, sort, toggle } = useTableSort(ad?.items || [], cellOf)
  if (!ad || !(ad.items || []).length) return null
  const t = ad.totals || ({} as AsDeclared['totals'])
  const mult = t.tier_multiplier
  const showMult = mult !== null && mult !== undefined && Number(mult) !== 1

  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ fontSize: 12.5, color: 'var(--text2)', marginBottom: 6 }}>
        <b style={{ color: 'var(--text)' }}>{title}</b>
        {ad.plan_name ? <> &middot; {ad.plan_name}</> : null}
        {' '}&middot; every item the plan declares, in the plan&rsquo;s own order
        {sort ? <> &middot; <i>sorted by {sort.field}; click that header twice more for the plan&rsquo;s order</i></> : null}
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5, minWidth: 520 }}>
          <thead><tr>
            <SortableTh field="what" sort={sort} onSort={toggle} style={th}>Item</SortableTh>
            <SortableTh field="condition" sort={sort} onSort={toggle} style={th}>What qualified it</SortableTh>
            <SortableTh field="rate" sort={sort} onSort={toggle} style={{ ...th, textAlign: 'right' }}>Rate</SortableTh>
            <SortableTh field="frequency" sort={sort} onSort={toggle} style={th}>How often</SortableTh>
            <SortableTh field="units" sort={sort} onSort={toggle} style={{ ...th, textAlign: 'right' }}>Yours</SortableTh>
            <SortableTh field="amount" sort={sort} onSort={toggle} style={{ ...th, textAlign: 'right' }}>Amount</SortableTh>
          </tr></thead>
          <tbody>
            {sorted.map((i, n) => (
              <tr key={i.rule_id || n} style={{ borderTop: '1px solid var(--border)',
                                                opacity: i.earned ? 1 : 0.62 }}>
                <td style={{ ...td, fontWeight: i.earned ? 600 : 400 }}>{i.what || '—'}</td>
                <td style={{ ...td, color: 'var(--text2)' }}>{i.condition || '—'}</td>
                <td style={{ ...td, textAlign: 'right' }}>
                  {/* A declared item that does not pay says WHY, in the declaration's words — it is
                      printed on the handout, so leaving it off here would make the two disagree. */}
                  {i.pays ? (i.rate || '—') : <i style={{ color: 'var(--text3)' }}>{i.why || 'does not pay'}</i>}
                </td>
                <td style={{ ...td, color: 'var(--text2)' }}>{i.frequency || '—'}</td>
                <td style={{ ...td, textAlign: 'right' }}>
                  {/* NONE SOLD is an answer. A blank here is how "I sold none of that" became
                      indistinguishable from "that is not in my plan". */}
                  {i.units ? i.units : <span style={{ color: 'var(--text3)' }}>none</span>}
                </td>
                <td style={{ ...td, textAlign: 'right', fontWeight: i.earned ? 600 : 400 }}>{usd(i.amount)}</td>
              </tr>
            ))}

            {/* ★ MONEY WITH NO DECLARATION — reported, never folded into an item above. ★ */}
            {(ad.undeclared || []).map((u, n) => (
              <tr key={`u${u.rule_id || n}`} style={{ borderTop: '1px solid var(--border)',
                                                      background: 'rgba(245,158,11,0.10)' }}>
                <td style={{ ...td, fontWeight: 600 }}>{u.what || '(unnamed)'}</td>
                <td style={{ ...td, color: 'var(--text2)' }} colSpan={3}>{u.why || 'Not described by this plan.'}</td>
                <td style={{ ...td, textAlign: 'right' }}>{u.units || '—'}</td>
                <td style={{ ...td, textAlign: 'right', fontWeight: 600 }}>{usd(u.amount)}</td>
              </tr>
            ))}

            {/* THE MULTIPLIER AS ITS OWN LINE: "subtotal x tier = ", never a product with no factors. */}
            {showMult && (
              <tr style={{ borderTop: '1px solid var(--border)' }}>
                <td style={td}>Tier multiplier</td>
                <td style={{ ...td, color: 'var(--text2)' }} colSpan={3}>
                  applies to {usd(t.tiered)} of the above
                </td>
                <td style={{ ...td, textAlign: 'right' }}>&times;&nbsp;{mult}</td>
                <td style={{ ...td, textAlign: 'right' }}>{usd(t.tiered_scaled)}</td>
              </tr>
            )}
            {!!t.setup_fee && (
              <tr style={{ borderTop: '1px solid var(--border)' }}>
                <td style={td}>Set-up / activation fee</td>
                <td style={{ ...td, color: 'var(--text2)' }} colSpan={4}>your share of the fees collected</td>
                <td style={{ ...td, textAlign: 'right' }}>{usd(t.setup_fee)}</td>
              </tr>
            )}
            <tr style={{ borderTop: '2px solid var(--border)', fontWeight: 700 }}>
              <td style={td} colSpan={5}>Plan incentive for this period</td>
              <td style={{ ...td, textAlign: 'right', color: 'var(--accent)' }}>{usd(t.declared)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* IT RECONCILES OUT LOUD. A statement that cannot be checked is worse than one that admits a
          gap, so a difference against the engine's own total is stated rather than rounded away. */}
      {ad.ties === false && (
        <div style={{ fontSize: 12, color: 'var(--c-fg-b45309)', marginTop: 6 }}>
          ⚠ These items add to {usd(t.declared)}, but the pay engine&rsquo;s total for this rep is{' '}
          {usd(t.engine_total ?? 0)} &mdash; a difference of {usd(ad.discrepancy ?? 0)}. Something is
          paying outside the plan&rsquo;s declared items; the rows above are what the plan says.
        </div>
      )}
    </div>
  )
}
