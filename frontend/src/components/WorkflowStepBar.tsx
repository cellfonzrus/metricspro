'use client'
// BACK AND NEXT, rendered once for the whole application.
//
// Owner 2026-11-28: "when you leave one step to go the next it does not let you go anywhere and yth
// euser has to search what next, the whole idea of the work flow is lost,, the system should give 2
// options either go back or go to teh next step … and this should be a part of all work flows".
//
// Mounted in (platform)/layout.tsx beside FlowReturnBar, for the same reason that one is: EVERY
// screen a workflow sends somebody to gets the way onward, no page opts in, and a workflow that
// ships next month is covered the day it is added to the index. Eleven step screens would otherwise
// be eleven edits that drift — "do one anot address the others", in the owner's words.
//
// WHAT COMES FROM WHERE. The order of the steps is the backend's (`core/workflow_index`, §CORE-54,
// reading each flow's own declaration); the words on the controls and the decision to render are
// `lib/workflow-step.ts` (PURE, proven in frontend/prove_workflow_step.mjs). This file reads the
// URL, does one read, and paints.
//
// WHY useSearchParams AND NOT window.location, which TourRunner deliberately uses: three steps of
// the scheduling flow share ONE path, so going from "Lay out the shifts" to "The careful checks"
// changes only the query string. An effect keyed on the pathname would not notice, and the bar would
// keep offering the previous step's Next. TourRunner's reason for avoiding the hook — not forcing
// every page under this layout into a Suspense boundary at build time — is honoured by wrapping
// THIS component in its own boundary at the mount site, which is what the framework's own
// documentation recommends.
//
// FAIL-SILENT, like every navigation aid here: no parameters, an unknown step, or a failed read all
// render nothing. A screen with no bar is the screen as it is today; a bar with a wrong Next is
// worse than none.
import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { api } from '@/lib/client'
import { backLabel, claimsAStep, nextLabel, stepBar, type StepBar, type StepPlace } from '@/lib/workflow-step'

export default function WorkflowStepBar() {
  const searchParams = useSearchParams()
  const search = searchParams.toString()
  // The located step is held WITH the search string it answers, and "no bar" is DERIVED rather than
  // stored — the same shape `lib/fix-it.tsx` uses, and for the same two reasons: a screen that stops
  // naming a step must not keep showing the last one's Next, and clearing state from inside an
  // effect is both a flicker and a lint rule's finding.
  const [held, setHeld] = useState<{ search: string; place: StepPlace | null } | null>(null)

  useEffect(() => {
    if (!claimsAStep(search)) return
    let live = true
    // The server is asked to LOCATE the pair rather than being handed the whole catalog to sift:
    // one answer, derived in the one place that knows the order.
    api(`/api/v1/core/workflows?${search}`)
      .then(d => { if (live) setHeld({ search, place: (d?.located ?? null) as StepPlace | null }) })
      .catch(() => { if (live) setHeld({ search, place: null }) })
    return () => { live = false }
  }, [search])

  const bar: StepBar | null =
    claimsAStep(search) && held?.search === search ? stepBar(held.place) : null

  if (!bar) return null

  const control: React.CSSProperties = {
    fontWeight: 700, color: 'var(--c-fg-1e40af)', border: '1px solid var(--c-bg-93c5fd)',
    borderRadius: 8, padding: '5px 12px', textDecoration: 'none', whiteSpace: 'nowrap',
  }

  return (
    <div style={{ background: 'var(--c-bg-eff6ff)', borderBottom: '1px solid var(--c-bg-bfdbfe)',
      padding: '9px 24px', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap',
      fontSize: 13, color: 'var(--c-fg-1e40af)' }}>
      <span aria-hidden>🧭</span>
      <strong>{bar.where}</strong>
      {bar.why && <span style={{ opacity: 0.85 }}>{bar.why}</span>}
      <span style={{ flex: 1 }} />
      {/* Out of the workflow entirely. Offered even when Back is the previous step, so the board is
          always one tap away rather than N taps back through the steps. */}
      {!bar.atStart && (
        <Link href={bar.board.href} style={{ color: 'inherit', textDecoration: 'underline',
          whiteSpace: 'nowrap', opacity: 0.9 }}>
          All steps
        </Link>
      )}
      <Link href={bar.back.href} style={control}>{backLabel(bar)}</Link>
      <Link href={bar.next.href} style={{ ...control, background: 'var(--c-bg-dbeafe)' }}>
        {nextLabel(bar)}
      </Link>
    </div>
  )
}
