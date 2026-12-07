// ── WHAT A LIVE-VIEW FRAME POLL'S ANSWER MEANS, AND WHAT A REFUSED INPUT MEANS (§COMMCALC-106) ────
//
// THE MEASUREMENT. Owner, 2026-12-07: *"when i click on sign in i have search for the right spot to
// hit the mouse for oth signin and also the captcah , how can it be made more insensitve and easy to
// log in"*. It is not a hit-target problem and his aim was never off. `core.access_log` for his org,
// 21:00–22:10 UTC: **132 of 134 `POST …/live-login/input` calls answered 400**, every one of them
// before the 22:02:59 `live-login/start`; the only two 200s are the clicks right after it. The 400 is
// the backend's own sentence, *"No live session running — click 🔴 Live login to start one."* — his
// session had closed on the 15-minute post-auth idle.
//
// WHY IT LOOKED LIKE AIM. Two separate swallows, and together they make a dead session
// indistinguishable from a live one:
//
//   1. `sendInput`'s `catch { /* the frame poll shows the outcome */ }`. The frame poll does NOT show
//      it. Nothing did.
//   2. The frame poll's own early return. The backend answers `{phase:'idle', shot:null}` when there
//      is no session, and the page read that as *"the session has not started yet — keep the local
//      'starting' state"*. **One value, two facts**: not started YET, and ENDED. Read as the first,
//      the last screenshot stays on screen, clickable, forever.
//
// So he clicked, nothing moved, and the only available explanation was his own aim.
//
// THE CLASS: an absence reported without its reason (§CORE-17.3i) — the same shape as §COMMCALC-105's
// "could not set Date" and `run_report`'s "nothing declared = no press needed".
//
// WHY A SHARED MODULE. Both facts had two copies — `commcalc/email-imports/page.tsx` and
// `supply/LiveVendorWindow.tsx` — reading the same two endpoints with the same two swallows. A fix in
// one is the patchwork CLAUDE.md's 2026-09-20 directive forbids. These two functions are PURE, so
// `prove_live_view_session.mjs` imports them as they ship and both callers are locked to them.

/** The shape of the `/live-login/frame` answer these functions read. */
export type LiveFrameAnswer = {
  seq?: number
  phase?: string | null
  shot?: string | null
  changed?: boolean
} | null | undefined

export type LiveViewState = 'starting' | 'live' | 'ended'

export type LiveViewVerdict = {
  /** `starting` — no session yet and we have never seen one. `ended` — we HAD a screen and the
   *  session is gone. `live` — the session is answering. */
  state: LiveViewState
  /** May the page still send clicks and keystrokes? False once the session has ended. */
  drivable: boolean
  /** Should the frame poll keep asking? False once the session has ended. */
  keepPolling: boolean
  /** What to tell the operator, or null when there is nothing new to say. */
  notice: string | null
}

export const LIVE_ENDED_NOTICE =
  'This live session has closed, so the screen below is the last picture of it and clicks no longer ' +
  'reach the portal. Start a new live session to carry on.'

export const LIVE_STARTING_NOTICE = null

/**
 * What the frame poll's answer MEANS, given whether this view has ever shown a frame. PURE.
 *
 * `seenFrame` is the fact that separates the two readings of `{phase:'idle', shot:null}`, and the
 * page already holds it — no new state and no new request. A view that has shown a screen and is now
 * told there is no session is looking at a session that ENDED.
 */
export function liveViewVerdict(r: LiveFrameAnswer, seenFrame: boolean): LiveViewVerdict {
  const noSession = !r || ((r.phase || '') === 'idle' && !r.shot)
  if (!noSession) {
    return { state: 'live', drivable: true, keepPolling: true, notice: null }
  }
  if (seenFrame) {
    return { state: 'ended', drivable: false, keepPolling: false, notice: LIVE_ENDED_NOTICE }
  }
  return { state: 'starting', drivable: true, keepPolling: true, notice: LIVE_STARTING_NOTICE }
}

/**
 * What to tell the operator when the live browser REFUSED an input. PURE.
 *
 * The backend's own sentence when it has one — it already says "No live session running — click 🔴
 * Live login to start one." — never a sentence of ours invented over the top of it. An error with
 * nothing to say still answers with something, because the one thing this must never do is answer
 * nothing: that is the silence that made 132 refused clicks look like bad aim.
 */
export function inputRefusalNotice(e: unknown): string {
  const anyE = e as { message?: unknown; detail?: unknown } | null
  const raw = String((anyE && (anyE.detail ?? anyE.message)) ?? e ?? '').trim()
  const first = raw.split('\n').map((l) => l.trim()).find((l) => l.length > 0)
  if (!first) return 'The live browser did not accept that, and did not say why.'
  return first.slice(0, 200)
}
