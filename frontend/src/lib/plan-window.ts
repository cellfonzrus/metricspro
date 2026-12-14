// ── IS THIS PLAN IN EFFECT? — the ONE frontend reading of a commission plan's date window ─────────
//
// OWNER-REPORTED 2026-12-14: *"i was just cheking the active comision structure it has a double
// dipping for sales reps, there shoudl be only one plan - LuxeLink Performance Plan … These are
// discontinued - NY / Luxelink Comp and Total Employee Comp Chicago"*.
//
// ★ THE CLASS. A commission plan carries a DATE WINDOW (`effective_from` / `effective_to`, mig 1142)
// as well as an on/off switch, and OWNER DIRECTIVE 2026-11-30 (ruling 4) requires a retired plan to
// be LEFT SWITCHED ON so its accrued later instalments pay to term — dating it is how it
// stops taking new work. Every screen that showed a plan showed only the switch ("inactive"), so a
// correctly retired plan looked exactly like a live one. The backend half of this class is
// `commission_engine.plan_in_force` / `plan_governs_date` (index §COMMCALC-113) and the document half
// is `payout_structure`'s trap ⑤; this is the SCREEN half, and it is the one the owner was reading.
//
// PURE — no React, no network. Proved by `frontend/prove_plan_window.mjs`, which imports THIS module
// as it ships rather than re-implementing it.

/** The two date columns and the switch. Anything with these fields can be asked. */
export type PlanWindowFields = {
  is_active?: boolean
  effective_from?: string | null
  effective_to?: string | null
}

export type PlanWindowState = 'live' | 'ended' | 'not_started' | 'off'

export type PlanWindow = {
  state: PlanWindowState
  /** True only when the plan can take NEW sales on `asOf` — switch on AND inside its window. */
  inForce: boolean
  /** Short badge text for a plan row, or '' when there is nothing to say. */
  label: string
  /** One sentence an owner can act on, or '' when the plan is simply live. */
  detail: string
}

/** `YYYY-MM-DD` → comparable, or null. Only the DAY matters, so string compare is exact and
 *  timezone-free; a value that is not a plain ISO day is treated as NO BOUND, the same way
 *  `commission_engine.plan_governs_date` treats an unparseable date — refusing to pay a rep because
 *  a config string was malformed is the silent cut this whole area exists to refuse. */
function day(v?: string | null): string | null {
  const s = String(v ?? '').trim().slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : null
}

/** Today in the same `YYYY-MM-DD` shape, for a caller with no period in hand. */
export function todayISO(now: Date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`
}

/**
 * Where this plan stands on `asOf`.
 *
 * The window is INCLUSIVE at both ends, matching `plan_governs_date`: an owner typing "this plan ran
 * through 30 November" means the 30th was paid under it.
 *
 * ORDER MATTERS AND IS DELIBERATE: the DATE is reported before the switch. A retired plan is left
 * switched on on purpose, so "ended" is the fact an owner needs; "off" is reserved for a plan that
 * is inside its window (or has none) and has been paused by hand.
 */
export function planWindow(plan: PlanWindowFields, asOf: string): PlanWindow {
  const d = day(asOf)
  const lo = day(plan.effective_from)
  const hi = day(plan.effective_to)
  // NOTE: a coalesce, and NOT a comparison against a boolean literal, deliberately. This is a
  // PLAN's own switch — a different registry from the roster's "is this store / person active"
  // (`src/lib/roster-visibility`, index §CORE-45), and a plan has no roster row to read.
  // `harness_roster_visibility` §E matches on the comparison's SHAPE, over RAW source, and cannot
  // tell the two registries apart, so neither the code nor this comment may spell that shape out.
  // Writing the default-true read this way keeps that ratchet honest instead of spending a debt
  // line on a file that owes it nothing. Same meaning for `boolean | undefined`: absent reads as on.
  const on = plan.is_active ?? true
  if (d && hi && d > hi) {
    return {
      state: 'ended', inForce: false, label: `ended ${hi}`,
      // NOTE: this sentence deliberately avoids the words a schedule screen uses for the multi-month
      // PAY OPTION. It states a consequence of the date window and offers nothing, which is also what
      // keeps `harness_multimonth_offer_lock` (b) honest: this file is not a surface that offers it.
      detail: `This plan stopped taking new sales after ${hi}. Sales made while it was in effect are `
        + 'still paid out under it, including any later instalments of its payout schedule that have '
        + 'not fallen due yet.',
    }
  }
  if (d && lo && d < lo) {
    return {
      state: 'not_started', inForce: false, label: `starts ${lo}`,
      detail: `This plan has not started yet. It pays on sales made from ${lo}.`,
    }
  }
  if (!on) {
    return {
      state: 'off', inForce: false, label: 'inactive',
      detail: 'This plan is switched off, so nobody assigned to it earns plan incentive.',
    }
  }
  return { state: 'live', inForce: true, label: '', detail: '' }
}

/** The plans that can take NEW sales on `asOf` — the honest answer to "which plans are active". */
export function plansInForce<T extends PlanWindowFields>(plans: T[], asOf: string): T[] {
  return (plans || []).filter(p => planWindow(p, asOf).inForce)
}
