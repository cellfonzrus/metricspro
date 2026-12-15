// HOW A SUMMARY ROW FINDS ITS OWN GOAL (index §COMMCALC-126).
//
// The store / employee summary (Executive MTD) reads its counts from one endpoint and its goals from
// another, so something has to decide which goal belongs to which row. ★ That decision is NOT a join
// this file invents ★: the server has already bound every spelling of a store (§58.10) and every
// declared spelling of a person (§COMMCALC-90.8) to the same cell, because a page guessing that two
// strings are one row is the §COMMCALC-76.11 defect, where 84 rows named 40 people. This file looks a
// row up by its own label and checks the shape of what came back — nothing else.
//
// A NULL IS A NULL. No saved goal, nobody the schedule could measure, a target read that failed, a
// payload for a month the reader has already left — each yields `null`, which the report renders as
// an em-dash. A 0 would read as "on target" for somebody nobody has set a target for, which is the
// plausible-looking wrong answer the 2026-10-30 owner directive is about.
//
// PURE. No fetch, no state, no React. Proof: frontend/prove_summary_targets.mjs.

/** One scope's progress against one category's goal, as the server states it. */
export type TargetCell = { goal: number | null; achieved: number | null; need: number | null }

/** A person's row carries their measurement basis and its reason beside the category cells, so a
 *  blank cell can say WHY it is blank rather than just being empty. */
export type TargetRow = Record<string, TargetCell | string | string[] | number | null>

export type TargetBook = Record<string, TargetRow>

export type TargetsPayload = {
  categories?: string[]
  units?: Record<string, string>
  by_store?: TargetBook
  by_employee?: TargetBook
  totals?: Record<string, TargetCell>
  degraded?: boolean
  degraded_reason?: string | null
  basis?: string
  period?: string
}

/** The box declaration the counts were gated on, as `/exec-mtd/{period}` reports it. */
export type BoxVocabulary = {
  basis?: string
  values?: string[]
  field?: string
  op?: string
  refused?: string
  message?: string | null
}

export const DECLARED = 'declared'

function isCell(v: unknown): v is TargetCell {
  return !!v && typeof v === 'object' && 'need' in (v as Record<string, unknown>)
}

/**
 * This row's cell for one category, or null when there is none to state.
 *
 * `which` is the LABEL KEY of the table being built ('store' or anything else for people) and NOT the
 * tab on screen: the export renders BOTH sheets in one pass, so reading the visible tab here would
 * give the employee sheet the stores' goals under employee names.
 *
 * `period` guards against a payload for a month the reader has already left — compared rather than
 * cleared, because clearing it would mean writing state from inside the effect that fetched it.
 */
export function targetCell(tgt: TargetsPayload | null | undefined, which: string, label: unknown,
                           cat: string, period?: string): TargetCell | null {
  if (!tgt) return null
  if (period !== undefined && String(tgt.period || '') !== String(period || '')) return null
  const key = String(label ?? '').trim().toUpperCase()
  if (!key || !cat) return null
  if (key === 'TOTAL') {
    const t = (tgt.totals || {})[cat]
    return isCell(t) ? t : null
  }
  const book = which === 'store' ? (tgt.by_store || {}) : (tgt.by_employee || {})
  const cell = (book[key] || {})[cat]
  return isCell(cell) ? cell : null
}

/**
 * May a box count be stated for this company at all?
 *
 * Nothing declared means nothing identified, never a fall back to another company's words — so the
 * column is an em-dash and the banner names where the declaration is made. A company whose feed the
 * platform has not been taught may well have sold phones, and 0 says it did not.
 */
export function boxesAreDeclared(v: BoxVocabulary | null | undefined): boolean {
  if (!v || !v.basis) return true          // an older server that reports nothing: unchanged behaviour
  return v.basis === DECLARED
}

/**
 * Did a declaration that EXISTS identify nothing at all on this month's rows?
 *
 * ★ THE DEFECT A DECLARATION'S PRESENCE HIDES ★ (§COMMCALC-115, measured live 2026-12-09): a company
 * whose box values were a verbatim copy of another company's POS labels HAD a declaration, so every
 * surface reported it as `declared` and trusted it — while it matched zero of 57,153 rows and 3,805
 * real phone lines read as "no phone sold". Presence of a mapping is not evidence it works.
 *
 * So a declared company whose box count is zero over a month that HAS sales is told to check the
 * mapping, rather than being shown a confident zero. A month with no sales at all is not a mapping
 * problem and says nothing.
 */
export function boxDeclarationFitsNothing(v: BoxVocabulary | null | undefined, totalBoxes: unknown,
                                          rowsSeen: unknown): boolean {
  if (!boxesAreDeclared(v)) return false        // nothing declared is its own, louder, message
  const rows = Number(rowsSeen ?? 0)
  const boxes = Number(totalBoxes ?? 0)
  return rows > 0 && boxes === 0
}

/** The box figure to print for a row — the count, or null when nothing was declared to count. */
export function boxValue(v: BoxVocabulary | null | undefined, boxes: unknown): number | null {
  if (!boxesAreDeclared(v)) return null
  return (boxes === null || boxes === undefined) ? null : Number(boxes)
}
