// ONE HOME — "what has this person typed on this row that is NOT saved yet, and which requests save
// ALL of it" (owner report 2026-09-29, index §19.35). Owner: "i just saved hourly salary in vzone but
// it did not save when i came back".
//
// THE DEFECT THIS REPLACES. HR → Employees & Pay gave every row THREE independent 💾 buttons — one
// for pay (in the LAST column, past Email and Phone, scrolled off the right edge of a 13-column
// table), one beside the Lunch control and one beside Face recognition. Each saved ONLY its own
// slice. The owner typed hourly rates, set Lunch to On, pressed the 💾 they could see (Lunch), got a
// ✅, and left. The live access log shows exactly four `PUT …/lunch-config` (200) and NO
// `PATCH /storeops/employees/{id}` at all: the rates never left the browser, and the page gave no
// sign that anything was still pending. Roles & Access had the same shape (row "Save" vs the edit
// panel's "💾 Save details", where Pay $/hr lives).
//
// THE CLASS: a row whose edits persist through more than one save action, so a success shown for one
// action reads as "the row is saved" while the other slices' edits sit only in page state and are
// discarded on the next load. THE RULE this module enforces: a row has ONE save; it plans a request
// for EVERY slice whose fields differ from the last-saved snapshot, runs them all, and reports per
// slice what was saved and what was not. What is still unsaved is countable (for the leave guard in
// `useUnsavedGuard.ts`). `backend/harness_row_save_lock.py` fails the build if an employee-record
// editor writes around this module.
//
// A 2xx IS NOT PROOF (owner report 2026-10-02, index §19.37). A save is counted as saved only when
// the server's own reply shows every field it was sent, holding the value it was sent: each slice
// declares `echo` (request key → the key of the reply that carries the STORED value), `runRowSave`
// checks it with `notPersisted`, and a field the server names as not written (`NOT_SAVED_KEYS`, e.g.
// `update_employee`'s `pay_fields_ignored`) or did not echo back fails the slice by name. Before this,
// any 2xx was "Saved …" — so a 200 whose gate had dropped `pay_rate` read as a saved rate.
// `backend/harness_row_save_lock.py` §8 fails the build if a slice stops declaring its echo, if the
// engine stops checking it, or if the backend gains a not-written key this list does not read.
//
// Pure module: no imports, erasable TypeScript only (the node proof `frontend/prove_row_save.mjs`
// loads it as is).

export type RowMethod = 'PATCH' | 'PUT' | 'POST'

/** One request that persists one slice of a row. */
export interface RowWrite {
  slice: string
  label: string
  path: string
  method: RowMethod
  body: Record<string, unknown>
  /** request key → reply key carrying the stored value (copied from the slice; see `notPersisted`). */
  echo: Readonly<Record<string, string>>
}

/** A slice of a row = the fields ONE endpoint persists, and how to build that endpoint's request. */
export interface RowSlice<R = any, C = any> {
  key: string
  /** Human word used in the result message: "Saved pay, lunch for …". */
  label: string
  /** The row keys this slice persists. Dirty = any of them differs from the snapshot. */
  fields: readonly string[]
  /** The request that saves this slice. Return null when the slice does not apply to this row. */
  build: (row: R, ctx: C) => { path: string; method: RowMethod; body: Record<string, unknown> } | null
  /** PROOF OF PERSISTENCE: for every key `build` can put in the request body, the key of the SERVER'S
   *  REPLY that carries the value actually stored. A request key with no entry here can never be
   *  confirmed, so it fails the save (index §19.37). */
  echo: Readonly<Record<string, string>>
  /** Server-owned values to fold back after a successful save (e.g. a consent timestamp). */
  reseat?: (response: any, row: R) => Partial<R> | null | undefined
}

/** The ONE comparison of an edited value against its saved value (null / undefined / '' are equal —
 *  the same rule the StoreOps setup grids have always used, now dereferenced from here). */
export function fieldChanged(row: any, snap: any, f: string): boolean {
  return String((row || {})[f] ?? '') !== String((snap || {})[f] ?? '')
}

/** Is any of `fields` edited? No snapshot = nothing to compare against = not dirty. */
export function fieldsDirty(row: any, snap: any, fields: readonly string[]): boolean {
  if (!snap) return false
  return fields.some(f => fieldChanged(row, snap, f))
}

export function sliceDirty<R>(row: R, snap: R | null | undefined, slice: RowSlice<R>): boolean {
  return fieldsDirty(row, snap, slice.fields)
}

/** The slices of this row with unsaved edits, in spec order. */
export function dirtySlices<R>(row: R, snap: R | null | undefined, slices: readonly RowSlice<R>[]): RowSlice<R>[] {
  return slices.filter(s => sliceDirty(row, snap, s))
}

export function rowDirty<R>(row: R, snap: R | null | undefined, slices: readonly RowSlice<R>[]): boolean {
  return dirtySlices(row, snap, slices).length > 0
}

/** THE plan: one request per dirty slice — never a subset. A slice whose build returns null is
 *  skipped (it does not apply to this row) and so is NOT reported as saved. */
export function planRowSave<R, C>(row: R, snap: R | null | undefined, slices: readonly RowSlice<R, C>[], ctx: C): RowWrite[] {
  const out: RowWrite[] = []
  for (const s of dirtySlices(row, snap, slices)) {
    const b = s.build(row, ctx)
    if (b) out.push({ slice: s.key, label: s.label, path: b.path, method: b.method, body: b.body, echo: s.echo })
  }
  return out
}

/** How many rows carry unsaved edits (drives the "N unsaved" banner and the leave guard). */
export function pendingRowCount<R>(rows: readonly R[], snapOf: (r: R) => R | null | undefined, slices: readonly RowSlice<R>[]): number {
  let n = 0
  for (const r of rows) if (rowDirty(r, snapOf(r), slices)) n++
  return n
}

/** Re-seat a grid from a fresh server read WITHOUT dropping what the person has typed: every row with
 *  unsaved edits keeps its edited fields on top of the fresh values (and so stays visibly unsaved);
 *  every other row takes the fresh values. The fresh rows become the new snapshots. */
export function rebaseRows<R>(prev: readonly R[], snapOf: (r: R) => R | null | undefined, fresh: readonly R[],
                              idOf: (r: R) => string, slices: readonly RowSlice<R>[]): R[] {
  const pending = new Map<string, R>()
  for (const r of prev) if (rowDirty(r, snapOf(r), slices)) pending.set(idOf(r), r)
  return fresh.map(f => {
    const p = pending.get(idOf(f))
    if (!p) return f
    const edits: any = {}
    for (const s of dirtySlices(p, snapOf(p), slices)) for (const k of s.fields) edits[k] = (p as any)[k]
    return { ...(f as any), ...edits } as R
  })
}

export interface NotKept { field: string; why: string }

export interface RowSaveResult {
  saved: { slice: string; label: string; response: any }[]
  failed: { slice: string; label: string; error: string; notKept?: NotKept[] }[]
}

/** Reply keys through which a server says "I accepted this call but did NOT write these fields" (a
 *  200, deliberately: the rest of the body was written). Each must be read here, or the UI reports a
 *  dropped field as saved. The lock (§8) derives the backend's keys from `storeops/router.py` and fails
 *  if one is missing from this list. */
export const NOT_SAVED_KEYS = ['pay_fields_ignored', 'kpi_assessed_ignored'] as const

/** Why a NOT_SAVED_KEYS field was not written, PER KEY — a screen says the reason that applies, not
 *  the first reason this file ever had. `pay_fields_ignored` is a RIGHTS answer (your role may not
 *  write pay); `kpi_assessed_ignored` is a SCHEMA one (the column does not exist on this database
 *  yet, index §COMMCALC-100), and telling an admin their role is restricted when the truth is an
 *  unapplied migration sends them to the wrong screen. */
export const NOT_SAVED_WHY_BY_KEY: Record<string, string> = {
  pay_fields_ignored: 'the server refused to write it (pay is restricted for your role)',
  kpi_assessed_ignored: 'this setting is not switched on for your company yet (an administrator has one setup step left)',
}

/** The pay reason, kept as its own export because every screen built on it says "pay". It is also
 *  the FALLBACK for a key no reason is declared for — a field is never reported as saved because
 *  nobody wrote it a sentence. */
export const NOT_SAVED_WHY = NOT_SAVED_WHY_BY_KEY.pay_fields_ignored

/** The reason each dropped field was not written, keyed by field. It does NOT read NOT_SAVED_KEYS
 *  itself: `notSavedFields` stays the ONE reader of that registry (§19.44 G6) and fills this as it
 *  walks, so there can never be two interpretations of the same reply. */
export function notSavedReasons(response: unknown): Record<string, string> {
  const out: Record<string, string> = {}
  notSavedFields(response, out)
  return out
}

/** THE reader of NOT_SAVED_KEYS: every field a reply names as accepted-but-not-written (deduped, in
 *  order). `notPersisted` and every create / upload screen read the reply through this, so a field the
 *  server drops with a 200 can never read as saved anywhere (§19.37 rows, §19.44 creates). */
export function notSavedFields(response: unknown, reasonsOut?: Record<string, string>): string[] {
  const reply = response && typeof response === 'object' ? (response as Record<string, unknown>) : null
  const out: string[] = []
  for (const k of NOT_SAVED_KEYS) {
    const v = reply ? reply[k] : null
    if (!Array.isArray(v)) continue
    for (const f of v) {
      const name = String(f)
      if (!out.includes(name)) out.push(name)
      // The reason rides along with the field, filled by this ONE walk — see `notSavedReasons`.
      if (reasonsOut && !(name in reasonsOut)) reasonsOut[name] = NOT_SAVED_WHY_BY_KEY[k] || NOT_SAVED_WHY
    }
  }
  return out
}

/** One line for a create / upload reply that left fields unwritten ('' when it wrote everything):
 *  " · NOT saved: pay rate — your role can't set pay. An admin can turn on 'Employee pay rates & gross
 *  pay' for your role in Roles & Access." */
export function notSavedNote(response: unknown): string {
  const fields = notSavedFields(response)
  if (!fields.length) return ''
  const why = notSavedReasons(response)
  // ONE SENTENCE PER REASON, so a reply that dropped a pay field AND a field whose column is missing
  // does not explain both as a permissions problem.
  const byReason = new Map<string, string[]>()
  for (const f of fields) {
    const r = why[f] || NOT_SAVED_WHY
    byReason.set(r, [...(byReason.get(r) || []), f.replace(/_/g, ' ')])
  }
  const parts: string[] = []
  for (const [reason, names] of byReason) {
    parts.push(reason === NOT_SAVED_WHY
      ? `${names.join(', ')} — your role can't set pay. An admin can turn on 'Employee pay rates & gross pay' for your role in Roles & Access.`
      : `${names.join(', ')} — ${reason}.`)
  }
  return ` · NOT saved: ${parts.join(' · ')}`
}

const _shown = (v: unknown) => (v === null || v === undefined || v === '' ? 'nothing' : String(v))
const _norm = (v: unknown) => (v === null || v === undefined ? '' : typeof v === 'boolean' ? (v ? 'true' : 'false') : String(v).trim())

/** Does the stored value equal the sent one? null / undefined / '' are equal (the `fieldChanged` rule);
 *  numbers compare as numbers (17 sent, 17.0 stored). */
export function sameStoredValue(sent: unknown, stored: unknown): boolean {
  const a = _norm(sent), b = _norm(stored)
  if (a === b) return true
  if (a === '' || b === '') return false
  const x = Number(a), y = Number(b)
  return Number.isFinite(x) && Number.isFinite(y) && Math.abs(x - y) < 1e-9
}

/** THE CHECK: which fields of this request did the server NOT persist as sent? Empty = proved saved.
 *  A field is not persisted when the reply (1) names it in a NOT_SAVED_KEYS list, (2) does not carry
 *  its echo key at all, (3) carries a different stored value, or (4) the slice gave no echo key for it. */
export function notPersisted(w: RowWrite, response: unknown): NotKept[] {
  const out: NotKept[] = []
  const reply = response && typeof response === 'object' ? (response as Record<string, unknown>) : null
  const dropped = new Set<string>(notSavedFields(response))
  const echo = w.echo || {}
  for (const field of Object.keys(w.body || {})) {
    const key = Object.prototype.hasOwnProperty.call(echo, field) ? echo[field] : null
    if (dropped.has(field) || (key && dropped.has(key))) {
      const why = notSavedReasons(response)
      out.push({ field, why: why[field] || (key ? why[key] : '') || NOT_SAVED_WHY })
    } else if (!key) {
      out.push({ field, why: 'nothing in the reply can confirm it was saved' })
    } else if (!reply || !Object.prototype.hasOwnProperty.call(reply, key)) {
      out.push({ field, why: 'the server did not confirm it' })
    } else if (!sameStoredValue(w.body[field], reply[key])) {
      out.push({ field, why: `the server stored ${_shown(reply[key])}, not ${_shown(w.body[field])}` })
    }
  }
  return out
}

/** Run every planned write. Each slice is its own endpoint, so one failing never stops the others
 *  (a tenant missing an optional migration must not lose a pay save to a lunch-config 500). A slice is
 *  SAVED only when the reply proves every field persisted (`notPersisted` is empty) — a 2xx alone is
 *  not proof (§19.37). */
export async function runRowSave(writes: readonly RowWrite[], send: (w: RowWrite) => Promise<any>): Promise<RowSaveResult> {
  const res: RowSaveResult = { saved: [], failed: [] }
  for (const w of writes) {
    let response: unknown
    try {
      response = await send(w)
    } catch (e: any) {
      res.failed.push({ slice: w.slice, label: w.label, error: String(e?.message || e) })
      continue
    }
    const notKept = notPersisted(w, response)
    if (notKept.length) {
      res.failed.push({ slice: w.slice, label: w.label, notKept,
                        error: notKept.map(n => `${n.field}: ${n.why}`).join('; ') })
    } else {
      res.saved.push({ slice: w.slice, label: w.label, response })
    }
  }
  return res
}

/** The new snapshot after a save: each SAVED slice's fields now equal what was sent (plus anything
 *  the server reseats); a FAILED slice keeps its old snapshot, so it stays visibly unsaved.
 *  `back` is ONLY the server-reseated values — merge that into the live row, never the whole `row`,
 *  so a keystroke made while the save was in flight is not overwritten. */
export function commitSaved<R>(row: R, snap: R, slices: readonly RowSlice<R>[], result: RowSaveResult): { row: R; snap: R; back: Partial<R> } {
  let nextRow: any = { ...(row as any) }
  let nextSnap: any = { ...(snap as any) }
  let allBack: any = {}
  for (const s of result.saved) {
    const spec = slices.find(x => x.key === s.slice)
    if (!spec) continue
    for (const f of spec.fields) nextSnap[f] = (row as any)[f]
    const back = spec.reseat ? spec.reseat(s.response, row) : null
    if (back) { nextRow = { ...nextRow, ...back }; nextSnap = { ...nextSnap, ...back }; allBack = { ...allBack, ...back } }
  }
  return { row: nextRow as R, snap: nextSnap as R, back: allBack as Partial<R> }
}

/** One sentence that never claims more than was saved. */
export function rowSaveMessage(name: string, result: RowSaveResult): string {
  const ok = result.saved.map(s => s.label)
  const bad = result.failed.map(f => `${f.label} NOT saved (${f.error})`)
  if (!ok.length && !bad.length) return `Nothing to save for ${name}`
  if (!bad.length) return `Saved ${ok.join(', ')} for ${name}`
  if (!ok.length) return `${name}: ${bad.join('; ')}`
  return `Saved ${ok.join(', ')} for ${name} — ${bad.join('; ')}`
}
