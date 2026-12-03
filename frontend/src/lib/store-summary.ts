// ── WHICH GOAL A STORE-SUMMARY ROW IS REPORTED AGAINST, AND WHAT EACH CELL HOLDS ─────────────────
//
// Owner, 2026-12-03, minutes after the goal-measure change went live: *"i addded the tablets to teh
// target but it does not appear int eh store target and neifther it gives the emplloye target"*.
//
// MEASURED FIRST, LIVE, BEFORE ANY CODE CHANGED — and the server was already right. Vzone's axis
// carries `tablets`; `/commcalc/targets/{period}/summary` returns its monthly 70, today 8.2 and need
// 70 for Ave U; `/calendar` carries it per day; and `rep_targets` already splits it by each person's
// scheduled hours (Mailk 31, Shweta 21, Shakhnozakhon 18 — footing to 70 exactly). Not one figure
// was missing. TWO TABLES simply had no way to print them:
//
//   · "Store Summary — Activations & Trending" read `s.categories?.activations` and
//     `s.categories?.accessories` BY NAME and carried a FIXED list of column headers. So no
//     declared goal has ever been able to appear on it — not a tablet, not NY Logistics' drop-offs
//     or printing, not one of the fifteen declared categories, in any tenant. The panel's own title
//     said "Activations", which is how it survived §CORE-44's sweep of nine hard-coded category
//     lists: it does not LOOK like a category list.
//   · "Reps at this store" filtered the axis to `source === 'sales_feed'` and then to keys present
//     on the per-rep MTD payload — which carries only the four built-ins. So a declared goal had no
//     per-rep column even once a measure was named, and the rep target the server had computed went
//     nowhere.
//
// THE CLASS, named rather than the instance: a surface that asks "what is targetable" must
// DEREFERENCE the axis, and a surface that prints a figure must ask the PAYLOAD whether it has one.
// Neither may hold a category name. This module is that one answer for both tables, pure so it is
// provable without a browser, and `harness_store_summary_goal.py` fails the build if either table
// grows a category literal again.
//
// WHY A PICKER AND NOT A COLUMN PER GOAL. The store summary is one row per store and already eleven
// columns wide; a column per declared goal would be thirty for NY Logistics and unreadable. The
// goal is CHOSEN — pick-don't-type, from the tenant's own axis — and the same five figures
// (monthly, achieved, need, today, pace) are then reported against it. The per-store tiles below
// already show every goal at once, so nothing is lost.
//
// A FIGURE THE PAYLOAD DOES NOT CARRY IS `null`, NEVER `0`. A plausible-looking zero reads as "the
// store sold none of these", which is the worst possible answer and the exact failure the
// 2026-10-30 directive was written about. `known: false` is how a cell says it has nothing.

/** One axis entry, as `lib/target-axis` serves it. `source` travels so a cell can explain WHY it
 *  has no achieved figure, never to decide whether the goal is shown. */
export type SummaryAxisCat = {
  key: string
  label: string
  unit: 'count' | 'dollars' | string
  source?: string
}

/** One category's figures as `/targets/{period}/summary` reports them per store. */
export type GoalMetrics = {
  unit?: string
  monthly?: number | null
  achieved_mtd?: number | null
  need?: number | null
  today_target?: number | null
  pace?: number | null
}

/** One store row from `/targets/{period}/summary`. Only the part this module reads is typed. */
export type StoreSummaryRow = {
  store_code?: string
  categories?: Record<string, GoalMetrics> | null
}

/** A rep's MTD performance row, as the summary's `reps[]` carries it: a flat bag of per-category
 *  achieved figures, which today answers the four built-ins alone. */
export type RepMtdRow = Record<string, unknown> & { rep?: string }

/** A rep's own share of the scope's goal, from §COMMCALC-93's `rep_targets.reps[]`. A share that
 *  could not be measured carries NULL targets — a named person with no goal, never a goal of 0. */
export type RepGoalRow = {
  rep?: string
  share?: number | null
  scheduled_hours?: number | null
  basis?: string
  targets?: Record<string, number | null> | null
}

/** What one cell of a goal row holds. `known` false means the payload carried no figures for this
 *  goal at this store — the cell prints a dash, not a zero. */
export type StoreGoalCells = {
  unit: string
  monthly: number | null
  achieved: number | null
  need: number | null
  today: number | null
  pace: number | null
  known: boolean
}

/** What one rep cell holds: the achieved figure where the payload answers it, and that person's own
 *  goal where the server computed one. Either may be absent; both absent is a blank cell. */
export type RepGoalCell = {
  achieved: number | null
  goal: number | null
  achievedKnown: boolean
}

const num = (v: unknown): number | null =>
  (v === null || v === undefined || v === '' || Number.isNaN(Number(v))) ? null : Number(v)

/** The goals a store-summary row may be reported against: the axis, whole and in its own order.
 *  Deliberately the identity of the axis rather than a filter — a tenant's declared goal is as
 *  targetable as a built-in, which is the entire point of mig 1144, and a goal a rep types in is
 *  still a goal whose target and pace this table can report. */
export function summaryGoalOptions(cats: readonly SummaryAxisCat[] | null | undefined): SummaryAxisCat[] {
  return [...(cats || [])]
}

/** Which goal the table reports against before anybody picks: the axis's FIRST entry. The engine's
 *  order puts the built-ins first, so every existing tenant opens on exactly the column it opened
 *  on before — and a tenant whose axis is its own declarations opens on one of those rather than on
 *  a word this file does not contain. */
export function defaultSummaryGoal(cats: readonly SummaryAxisCat[] | null | undefined): string {
  return String((cats || [])[0]?.key || '')
}

/** The chosen goal's five figures for one store, read off the row the server sent. */
export function storeGoalCells(row: StoreSummaryRow | null | undefined,
                               key: string): StoreGoalCells {
  const m = ((row || {}).categories || {})[key];
  const unit = String((m || {}).unit || 'count')
  if (!m) {
    return { unit, monthly: null, achieved: null, need: null, today: null, pace: null, known: false }
  }
  return {
    unit,
    monthly: num(m.monthly),
    achieved: num(m.achieved_mtd),
    need: num(m.need),
    today: num(m.today_target),
    pace: num(m.pace),
    known: true,
  }
}

/** One rep's cell for one goal. The achieved figure is whatever the per-rep payload carries under
 *  that key — ASKED, so the four built-ins keep their numbers and a goal the payload does not
 *  answer prints the rep's target instead of vanishing. */
export function repGoalCell(key: string, mtd: RepMtdRow | null | undefined,
                            goals: RepGoalRow | null | undefined): RepGoalCell {
  const raw = (mtd || {})[key]
  const achievedKnown = raw !== undefined && raw !== null
  return {
    achieved: achievedKnown ? num(raw) : null,
    goal: num(((goals || {}).targets || {})[key]),
    achievedKnown,
  }
}

/** The rep goal rows of one store's block, keyed by the name the payload uses, so a table can line
 *  a person's MTD row up with their own goal without a second search per cell. */
export function repGoalsByName(block: { reps?: RepGoalRow[] | null } | null | undefined)
  : Record<string, RepGoalRow> {
  const out: Record<string, RepGoalRow> = {}
  for (const r of ((block || {}).reps || [])) {
    const n = String((r || {}).rep || '')
    if (n && !(n in out)) out[n] = r
  }
  return out
}
