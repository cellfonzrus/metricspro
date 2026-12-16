'use client'
import { useState } from 'react'
import { api, fmt } from '@/lib/client'
import { useAuth } from '@/lib/auth-context'
import { hasDataGrant } from '@/lib/rbac'
import DrillDownPanel, { type DrillPanel } from '@/components/DrillDownPanel'

// ★ A SALARY FIGURE NAMES THE PEOPLE IN IT — THE ONE AFFORDANCE ★ (index §STOREOPS-21)
//
// OWNER DIRECTIVE 2026-12-16, verbatim: *"the salaries should have a brakdown if it is clicked on it
// to get the full details what is making up those salaries on all p&l , gross profit , finance
// dashboard , the drill down should take to the loest level, only admin can drill down, the others
// do not even have the option to click so they feel they are missing out - it shoulud not give them
// a message that they are not allowed - gate them out as defualt but add option in roles to change"*.
//
// ★ AN UNGRANTED READER SEES A PLAIN NUMBER ★ — not a greyed button, not a padlock, not a tooltip
// saying they may not. `hasDataGrant(permissions, 'salary_drilldown')` decides whether the element
// is a <button> at all; when it is not, this component renders its children and NOTHING else, so
// there is no hover, no cursor change and nothing in the DOM to notice. That is the directive's
// actual requirement: a refusal they can see is the thing he asked us not to build.
//
// THE BROWSER IS NOT TRUSTED FOR IT (security item 3). This mirror decides the AFFORDANCE;
// `GET /account/labour-breakdown` asks `report_gates.require_salary_drilldown` for itself and 403s a
// hand-made request. The mirror is deliberately the lenient side: an optimistic affordance is
// answered by the server, while an optimistic refusal would hide a drill from somebody entitled to it.
//
// ONE COMPONENT FOR THE THREE SURFACES. The P&L, the Gross Profit report and the finance dashboard
// render one figure three ways, so they mount this and nothing of their own — three affordances
// would be three answers to "may I click" the first time one of them was edited. It renders the
// HOUSE drill panel (`DrillDownPanel`, §CORE-17's one renderer) over the server's own panel.
//
// Proof: `frontend/src/lib/__tests__/salary-drill-affordance.test.ts`.

// THE PAYLOAD, TYPED (the frontend's explicit-`any` ratchet — a new `any` fails the build, and a
// payload read through `any` is a read nothing checks). This is what
// `GET /account/labour-breakdown` publishes; every field the component renders is named here.
export type SalaryUnpricedPerson = { employee_id: string; name: string | null; hours: number }
export type SalaryBreakdown = {
  figure?: { hours: number; amount: number }
  people?: number
  producer?: string
  measured?: boolean
  store_codes?: string[]
  drilldown?: DrillPanel
  unpriced?: { hours: number; note?: string; people?: SalaryUnpricedPerson[] }
}

export type SalaryDrillLinkProps = {
  /** 'YYYY-MM'. */
  period: string
  /** Whatever THIS surface renders the figure under — a store code or a canonical address. The
   *  server resolves both to the same physical store, so no caller translates keys. */
  store?: string
  /** ★ THE STORES THE FIGURE ON SCREEN IS A FIGURE OF ★ (§STOREOPS-21.7, owner report 2026-12-16:
   *  *"only the break up is required for the store it was clicked for"*). A statement narrowed to a
   *  market, or read under a company scope, is ONE figure over SEVERAL stores — `store` alone could
   *  not say so, so these surfaces said nothing and the server answered for the whole estate. The
   *  SERVER decides this set (`drill_stores` on the line it published); a page never works it out
   *  from its own filter widgets, or three surfaces would hold three answers. */
  stores?: string[]
  /** What the figure is called on this screen, for the panel's header. */
  label?: string
  children: React.ReactNode
}

/** PURE, exported for the proof: may this reader be offered the drill at all? */
export function salaryDrillOffered(permissions: unknown): boolean {
  return hasDataGrant((permissions || {}) as never, 'salary_drilldown')
}

export default function SalaryDrillLink({ period, store, stores, label, children }: SalaryDrillLinkProps) {
  const { permissions } = useAuth()
  const offered = salaryDrillOffered(permissions)
  // What this figure is about, as the panel's header says it. One store names itself; several are
  // counted, because a header listing twenty addresses tells the reader nothing.
  const subjectLabel = store
    || ((stores || []).length === 1 ? (stores || [])[0]
        : (stores || []).length > 1 ? `${(stores || []).length} stores` : '')
  const [open, setOpen] = useState(false)
  const [data, setData] = useState<SalaryBreakdown | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  // NOT GRANTED: the figure, and nothing else. No wrapper element, no title attribute, no class —
  // nothing that renders differently from plain text.
  if (!offered) return <>{children}</>

  async function load() {
    setBusy(true); setErr('')
    try {
      const q = new URLSearchParams({ period })
      if (store) q.set('store', store)
      // REPEATED PARAMS, never a joined string: a canonical address carries commas and spaces, so
      // any separator we chose would eventually split one store into two.
      for (const s of (stores || [])) if (s) q.append('stores', s)
      setData(await api(`/api/v1/account/labour-breakdown?${q.toString()}`) as SalaryBreakdown)
      setOpen(true)
    } catch (e: unknown) {
      // The server's own words, never a reassuring paraphrase.
      setErr(String((e as { message?: string } | null)?.message || e))
      setOpen(true)
    } finally { setBusy(false) }
  }

  return (
    <>
      <button onClick={load} disabled={busy} data-salary-drill={subjectLabel || 'all'}
        title="See the people who make up this figure"
        style={{ border: 'none', background: 'none', padding: 0, font: 'inherit', color: 'inherit',
                 cursor: 'pointer', textDecoration: 'underline dotted', textUnderlineOffset: 3 }}>
        {children}
      </button>
      {open && (
        <div onClick={() => setOpen(false)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000,
                   display: 'flex', alignItems: 'flex-start', justifyContent: 'center',
                   padding: '48px 16px', overflow: 'auto' }}>
          <div onClick={e => e.stopPropagation()}
            style={{ background: 'var(--surface)', borderRadius: 12, maxWidth: 1040,
                     width: '100%', padding: 20 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                          marginBottom: 10 }}>
              <div style={{ fontWeight: 700, fontSize: 15 }}>
                {label || 'Salary'}{subjectLabel ? ` · ${subjectLabel}` : ''} · {period}
              </div>
              <button onClick={() => setOpen(false)}
                style={{ border: '1px solid var(--border)', background: 'none', borderRadius: 8,
                         padding: '4px 10px', cursor: 'pointer' }}>Close</button>
            </div>
            {err && <div style={{ color: 'var(--c-fg-dc2626)', fontSize: 13 }}>{err}</div>}
            {/* ★ WHAT THE FIGURE DOES NOT CONTAIN ★ — hours worked by somebody the roster holds no
                pay rate for were costed at nothing, so the figure is UNDERSTATED. Said before the
                rows, because a reader who adds the rows up and gets the total would otherwise
                conclude the figure is complete. */}
            {(data?.unpriced?.hours ?? 0) > 0 && (
              <div style={{ margin: '0 0 12px', padding: '8px 12px', borderRadius: 8, fontSize: 12.5,
                            lineHeight: 1.5, background: 'var(--c-bg-fef3c7)',
                            color: 'var(--c-fg-92400e)' }}>
                <strong>{data?.unpriced?.hours} hours in this figure cost it nothing.</strong>{' '}
                {data?.unpriced?.note}{' '}
                {(data?.unpriced?.people || []).length > 0 && (
                  <>No pay rate on file for: {(data?.unpriced?.people || [])
                    .map(p => `${p.name || p.employee_id} (${p.hours} h)`).join(', ')}.</>
                )}
              </div>
            )}
            {data?.measured === false && !err && (
              <div style={{ fontSize: 12.5, color: 'var(--text3)', marginBottom: 10 }}>
                Nothing was measured for this store in {period} — this is not a figure of $0.00.
              </div>
            )}
            {data?.drilldown && <DrillDownPanel panel={data.drilldown} />}
            {(data?.store_codes?.length ?? 0) > 1 && (
              <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 8 }}>
                This store is spelled {(data?.store_codes || []).join(' · ')} across our feeds; all of them are
                counted here.
              </div>
            )}
            {data?.figure && (
              <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 6 }}>
                {data.people} {data.people === 1 ? 'person' : 'people'} · {data.figure.hours} hours ·{' '}
                {fmt(data.figure.amount)} · from {data.producer}
              </div>
            )}
          </div>
        </div>
      )}
    </>
  )
}
