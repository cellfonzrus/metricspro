// THE ONE HOME for "this list is showing only its top few" on the app's dashboards.
//
// Owner report 2026-12-16: *"it shows rep all but i cannot scroll or pull up all reps"*. Executive
// MTD's rep list was `rows.slice(0, 8)` — no sentence saying so and no way to open it — directly under
// a filter bar reading "Rep · All". The screen claimed every rep and rendered eight, and there was
// nothing to scroll because the rest were never drawn. The store list did the same, and the commission
// dashboard cut its own list at twelve.
//
// THE CLASS, not the instance: a surface may show a slice of a list, but it may not do so SILENTLY —
// a reader cannot tell a short list from a cut one, and "the top 8" is the wrong answer to "how did
// everyone do". So the cut is declared here, with the WHOLE list's count beside it and a way to open
// it, and every dashboard that cuts a list reads this instead of slicing for itself.
//
// Why a cap exists at all: these screens draw their rows inside one `ScrollView`, and a tenant can
// have hundreds of reps. The default keeps the first paint cheap; the reader decides from there.
//
// PURE. No React, no React Native, no fetch.

export type CappedRows<T> = {
  /** The rows to draw — the TOP of the order given, never re-sorted here. */
  shown: T[]
  /** How many rows there are IN ALL. Never the length of `shown`. */
  total: number
  /** How many are not being drawn right now. */
  hidden: number
  /** Whether anything is being withheld, which is what the sentence hangs off. */
  capped: boolean
  /** The cut this list was given, carried so the way back can name it instead of assuming 8. */
  cap: number
}

/**
 * The top `cap` rows, or all of them when `expanded`, plus what the screen must say about the cut.
 *
 * An absent list is an empty one: these screens render before their query resolves, and a throw
 * there would blank the whole dashboard.
 */
export function capRows<T>(rows: readonly T[] | null | undefined, cap: number,
                           expanded: boolean): CappedRows<T> {
  const all = rows ? rows.slice() : []
  const lim = Math.max(0, cap)
  const shown = expanded ? all : all.slice(0, lim)
  return {
    shown,
    total: all.length,
    hidden: all.length - shown.length,
    capped: shown.length < all.length,
    cap: lim,
  }
}

/**
 * The words on the control that opens or closes the list, or null when there is nothing to offer.
 *
 * `noun` is what the list is OF ('reps', 'stores'), so the control says what it will show rather than
 * "more" — a reader who cannot see the rest cannot guess what the rest are. A list that fits inside
 * its own cap gets no control at all, because there is nothing to open and nothing to close.
 */
export function moreLabel<T>(c: CappedRows<T>, noun: string): string | null {
  if (c.capped) return `Show all ${c.total} ${noun}`
  if (c.total > c.cap) return `Show top ${c.cap} ${noun}`
  return null
}
