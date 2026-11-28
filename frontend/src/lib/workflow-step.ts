/**
 * STANDING ON A STEP — what a screen a workflow sent you to may say about where it sits.
 *
 * Owner 2026-11-28: *"when you leave one step to go the next it does not let you go anywhere and yth
 * euser has to search what next, the whole idea of the work flow is lost,, the system should give 2
 * options either go back or go to teh next step … and this should be a part of all work flows"*.
 *
 * THE DECISION IS NOT HERE, AND THAT IS THE POINT. Which step is before and after this one comes
 * from `backend/app/modules/core/workflow_index` (index §CORE-54), the one place that knows what the
 * workflows are. This module reads the two parameters out of the URL and decides whether there is
 * anything to paint. Deriving the order in the browser as well would be two answers to "what comes
 * next", and the drift would land on a button that sends somebody confidently to the wrong screen.
 *
 * WHY THE LINK CARRIES THE STEP instead of the screen being looked up by path: `/storeops/setup/
 * employees` is two steps of employee setup AND one step of the payroll run, and `/storeops/schedule`
 * is three steps of one flow. A path cannot say which.
 *
 * PURE and storage-free so `frontend/prove_workflow_step.mjs` executes the real rules.
 */

/** The two parameters a step link carries. Must match `workflow_index.PARAM_*`, which the endpoint
 *  also returns on every read so a rename cannot leave the browser looking for the old names. */
export const PARAM_WORKFLOW = 'wf'
export const PARAM_STEP = 'wfstep'

/** One end of the bar, exactly as the server derived it. `isBoard` means "there is no step this
 *  way, so this goes to the workflow itself" — a flow has to begin and end somewhere. */
export type StepLink = { is_board: boolean; step: string | null; title: string; href: string; why: string }

/** Where one step sits, as `GET /core/workflows` answers it. */
export type StepPlace = {
  workflow: string
  workflow_title: string
  subject: string
  step: string
  step_title: string
  why: string
  position: number
  total: number
  href: string
  board: string
  board_title: string
  back: StepLink
  next: StepLink
}

const clean = (v: unknown): string => (typeof v === 'string' ? v.trim() : '')

/** The workflow and step named in a query string, or empty strings. Accepts a raw `?a=b` search, a
 *  bare `a=b`, or anything URLSearchParams can read — a caller should not have to normalise first. */
export function stepParams(search: string | null | undefined): { workflow: string; step: string } {
  let raw = clean(search)
  if (raw.startsWith('?')) raw = raw.slice(1)
  let sp: URLSearchParams
  try { sp = new URLSearchParams(raw) } catch { return { workflow: '', step: '' } }
  return { workflow: clean(sp.get(PARAM_WORKFLOW)), step: clean(sp.get(PARAM_STEP)) }
}

/** Is this URL claiming to be a workflow step at all? Both parameters or neither: one alone cannot
 *  be located, and asking the server about half a pair is a read that can only answer null. */
export function claimsAStep(search: string | null | undefined): boolean {
  const { workflow, step } = stepParams(search)
  return !!workflow && !!step
}

/** What the bar paints, or null for "say nothing".
 *
 *  Nothing is invented: with no place located — an unknown workflow, a step renamed since the link
 *  was bookmarked, or a read that failed — this returns null and the screen is simply itself. A
 *  navigation aid that guesses is worse than one that is absent.
 */
export type StepBar = {
  /** "Step 3 of 7 · Running payroll", the one line that says where you are. */
  where: string
  /** What this step is for, in the flow's own words. '' when the flow gave none. */
  why: string
  back: StepLink
  next: StepLink
  /** Out of the workflow entirely. Always offered: `back` may be the previous STEP, and somebody
   *  three steps in should not need the browser's history to reach the board. */
  board: { href: string; title: string }
  /** True on the last step, where "next" is the workflow rather than another step — the label
   *  changes, because "Next step" pointing at a summary is a small lie. */
  atEnd: boolean
  atStart: boolean
}

export function stepBar(place: StepPlace | null | undefined): StepBar | null {
  if (!place || !place.workflow || !place.step) return null
  const total = Number(place.total) || 0
  const pos = Number(place.position) || 0
  if (!total || !pos) return null
  return {
    where: `Step ${pos} of ${total} · ${clean(place.workflow_title)}`,
    why: clean(place.why),
    back: place.back,
    next: place.next,
    board: { href: clean(place.board), title: clean(place.board_title) },
    atEnd: !!place.next?.is_board,
    atStart: !!place.back?.is_board,
  }
}

/** The words on each control. Separate from the shape so the prover can pin them: "Next step" on
 *  the last step would promise a step that does not exist. */
export function backLabel(bar: StepBar | null | undefined): string {
  if (!bar) return ''
  return bar.atStart ? `← Back to ${bar.board.title}` : `← ${bar.back.title}`
}

export function nextLabel(bar: StepBar | null | undefined): string {
  if (!bar) return ''
  return bar.atEnd ? `Finish in ${bar.board.title} →` : `Next: ${bar.next.title} →`
}

/** THE LINK FOR ONE STEP, taken from the step list the board already has.
 *
 *  Deliberately a LOOKUP and not a second builder. The server writes each step's link once
 *  (`workflow_index.step_rows`), and both link sites on a board — the step list and the "Go →" on
 *  each subject's row — read that same string by step key. Building the query string again in the
 *  browser would be a second answer to "what is this step's address", and the `?wf=` it appends is
 *  exactly the part that must not drift.
 *
 *  Falls back to the bare screen, so a board whose server has not been updated yet still links
 *  somewhere — it just links the way it did before, with no bar on arrival (§POS-01's habit: degrade,
 *  never break).
 */
export function hrefForStep(
  steps: ReadonlyArray<{ key: string; href?: string | null; screen?: string | null }> | null | undefined,
  key: string,
  fallback?: string | null,
): string {
  const want = clean(key)
  for (const s of steps || []) {
    if (clean(s.key) !== want) continue
    return clean(s.href) || clean(s.screen) || clean(fallback)
  }
  return clean(fallback)
}
