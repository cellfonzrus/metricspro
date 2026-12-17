/**
 * THE FLOW CHART FOR A THING YOU JUST ADDED — the geometry and the wording, and nothing else.
 *
 * Owner 2026-12-17: *"where ever we have any new item to be introduced the next logical step should
 * be wired into it and a flow chart shown to tell the user what steps are required to complete the
 * set up of that feature or kpi or import or employee or store etc"*.
 *
 * WHAT IS AND IS NOT DECIDED HERE. The steps, their order, their wording, whether each is done and
 * which one to resume at all come from `backend/app/modules/core/item_setup_flow` (index §CORE-99) —
 * the one home. This module turns that answer into boxes and arrows. Deriving the order or the
 * status in the browser as well would be two answers to one question, and the drift would land on a
 * chart that tells somebody their store is finished when it has no market.
 *
 * SERPENTINE, NOT ONE LONG LINE. A kind can declare seven steps (the guided employee flow does) and
 * a single row of seven boxes is unreadable on a laptop and impossible on a phone. So the chain
 * wraps, and a wrapped arrow is drawn as a visible hook rather than a jump — a chart whose chain
 * appears to stop is a chart that stops being read.
 *
 * NO COLOUR LITERALS. Every tone is a CSS custom property the theme declares for BOTH themes, for
 * the same reason the runbook charts do it: a flow chart that is illegible on the dark theme is not
 * a flow chart. (`css-token-undefined-paints-nothing`: a property defined nowhere kills the whole
 * declaration, so every token named here is declared by the component that renders this.)
 *
 * PURE and storage-free so `frontend/prove_item_setup_flow.mjs` executes the real rules.
 */

/** The five statuses, exactly as `core/guided_workflow` owns them. Not re-spelled, not extended. */
export type StepStatus = 'not_started' | 'in_progress' | 'needs_input' | 'skipped' | 'done'

/** One step, as `GET /core/item-setup` answers it. */
export type SetupStep = {
  key: string
  title: string
  why: string
  required: boolean
  screen: string
  status: StepStatus
  label: string
  needs_input: string[]
  blocked_by: string[]
  fix_key?: string
  probed?: boolean
}

/** The whole answer for one item. */
export type SetupPlan = {
  kind: string
  title: string
  subject: string
  item_id: string
  item_label: string
  workflow: string
  board: string
  steps: SetupStep[]
  total: number
  done: number
  required_total: number
  required_done: number
  complete: boolean
  resume: string | null
}

const clean = (v: unknown): string => (typeof v === 'string' ? v.trim() : '')

/** A settled step, either way. `skipped` is settled and is NOT done — a tenant that runs no time
 *  clock must not read as a tenant whose time clock is set up. */
export function isSettled(s: StepStatus): boolean {
  return s === 'done' || s === 'skipped'
}

/** The theme token a status paints with. One place, so the chart and the list cannot disagree —
 *  and the tokens are the HOUSE palette's (index §CORE-15), never a private set of this panel's own.
 *  A second palette is the copied-fact defect in the place it is hardest to see: it would look right
 *  in light and go pale on black the first time the house palette moved without it. Every token here
 *  is declared for BOTH themes by `globals.css`, so nothing is defined only for one of them. */
export function tone(s: StepStatus): string {
  switch (s) {
    case 'done': return 'var(--c-fg-16a34a)'
    case 'skipped': return 'var(--c-fg-6b7280)'
    case 'needs_input': return 'var(--c-fg-d97706)'
    case 'in_progress': return 'var(--c-fg-2563eb)'
    default: return 'var(--c-fg-9ca3af)'
  }
}

/** The one line a person reads above the chart. Says what is left, never congratulates work it
 *  cannot see: "complete" here means every REQUIRED step is settled, and it says so in those words. */
export function summary(plan: SetupPlan | null): string {
  if (!plan) return ''
  const n = plan.required_total
  const d = plan.required_done
  if (plan.complete) {
    return n === 0
      ? `Nothing else is required for ${plan.subject}.`
      : `All ${n} required step${n === 1 ? '' : 's'} for ${plan.subject} are done.`
  }
  const left = n - d
  const next = plan.steps.find(s => s.key === plan.resume)
  const tail = next ? ` Next: ${next.title}.` : ''
  return `${left} of ${n} required step${n === 1 ? '' : 's'} still to do for ${plan.subject}.${tail}`
}

/** Is there anything worth showing? A plan with no steps paints NOTHING rather than an empty chart —
 *  an empty chart reads as "fully set up", which is the plausible-looking answer that hides. */
export function worthShowing(plan: SetupPlan | null | undefined): boolean {
  return !!plan && Array.isArray(plan.steps) && plan.steps.length > 0
}

export type ChartNode = {
  key: string; title: string; status: StepStatus; required: boolean
  href: string; row: number; col: number; x: number; y: number; w: number; h: number
}
export type ChartArrow = { from: string; to: string; d: string; wrapped: boolean }
export type Chart = { width: number; height: number; perRow: number; nodes: ChartNode[]; arrows: ChartArrow[] }

export type ChartOpts = { perRow?: number; boxW?: number; boxH?: number; gapX?: number; gapY?: number }

/** THE LAYOUT. Boxes left to right, wrapping after `perRow`, with an arrow between consecutive steps.
 *
 *  `href` on a node is the step's OWN screen with nothing rebuilt: the chart is a way INTO the work,
 *  so a box whose screen is blank is drawn and is not a link, rather than being hidden — a hidden
 *  step is a step nobody knows is required.
 */
export function chart(steps: SetupStep[] | null | undefined, opts: ChartOpts = {}): Chart {
  const perRow = Math.max(1, Math.floor(opts.perRow ?? 4))
  const w = opts.boxW ?? 184
  const h = opts.boxH ?? 68
  const gapX = opts.gapX ?? 44
  const gapY = opts.gapY ?? 46
  const list = (steps || []).filter(s => clean(s?.key))

  const nodes: ChartNode[] = list.map((s, i) => {
    const row = Math.floor(i / perRow)
    const col = i % perRow
    return {
      key: s.key, title: s.title, status: s.status, required: !!s.required,
      href: clean(s.screen), row, col,
      x: col * (w + gapX), y: row * (h + gapY), w, h,
    }
  })

  const arrows: ChartArrow[] = []
  for (let i = 1; i < nodes.length; i++) {
    const a = nodes[i - 1]
    const b = nodes[i]
    if (a.row === b.row) {
      const y = a.y + a.h / 2
      arrows.push({ from: a.key, to: b.key, wrapped: false, d: `M ${a.x + a.w} ${y} L ${b.x} ${y}` })
    } else {
      // The hook: out of the right edge, down the gutter, back along to the next row's first box.
      const y1 = a.y + a.h / 2
      const y2 = b.y + b.h / 2
      const outX = a.x + a.w + gapX / 2
      arrows.push({
        from: a.key, to: b.key, wrapped: true,
        d: `M ${a.x + a.w} ${y1} L ${outX} ${y1} L ${outX} ${a.y + a.h + gapY / 2} ` +
           `L ${b.x - gapX / 2} ${a.y + a.h + gapY / 2} L ${b.x - gapX / 2} ${y2} L ${b.x} ${y2}`,
      })
    }
  }

  const rows = nodes.length ? nodes[nodes.length - 1].row + 1 : 0
  const cols = Math.min(perRow, nodes.length)
  return {
    perRow,
    width: cols > 0 ? cols * w + (cols - 1) * gapX : 0,
    height: rows > 0 ? rows * h + (rows - 1) * gapY : 0,
    nodes,
    arrows,
  }
}

/** The sentence a screen reader hears instead of the drawing. Written from the SAME nodes the chart
 *  draws, so a step that is drawn is always announced. */
export function chartLabel(plan: SetupPlan | null, c: Chart): string {
  if (!plan || !c.nodes.length) return ''
  const parts = c.nodes.map((n, i) => {
    const step = plan.steps.find(s => s.key === n.key)
    return `Step ${i + 1}: ${n.title} — ${step ? step.label : ''}`
  })
  return `Setup flow for ${plan.item_label}. ${parts.join('. ')}.`
}

/** Where the add-point sends somebody who wants the whole guided flow, or '' when this kind has no
 *  flow of its own. LOOKED UP from the server's answer, never rebuilt. */
export function boardHref(plan: SetupPlan | null | undefined): string {
  return clean(plan?.board)
}
