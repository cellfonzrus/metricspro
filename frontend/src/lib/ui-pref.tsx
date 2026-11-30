'use client'
// ── THE PERSON'S OWN UI PREFERENCE, IN ONE PLACE ON THE CLIENT (index §CORE-56) ──────────────────
//
// Owner 2026-11-29: *"a checkbox against each module on the left will either display that tile or
// hide that tile"*. The checkbox lives in the SIDEBAR and the tile lives on the LANDING PAGE — two
// components, in two different parts of the tree, reading the same fact. Two `useState`s and two
// fetches would be two answers to one question, and they would disagree the instant one of them
// saved: that is the duplicate defect CLAUDE.md forbids, and this feature's natural shape invites it.
//
// So there is ONE state, here, in a context mounted by `(platform)/layout.tsx` ABOVE both of them.
// The sidebar writes it, the landing reads it, and neither owns it.
//
// WHY NOT `apiCached`. The cache is keyed on the path, and this value is written by the very session
// that reads it — a cached read would serve a person their own stale choice for the cache's lifetime.
// The read happens once per session, which is cheaper than a cache entry anyway.
//
// DEGRADING, HONESTLY (both halves matter):
//   · a failed READ  → the declared default. Every module tile shown, the menu pinned open — which
//     is byte-for-byte today's behaviour. A landing page is never blank because a preference could
//     not be read, and that includes the whole window before migration 1139 is applied.
//   · a failed WRITE → the choice still applies for this visit (the local state is already updated),
//     and `saveError` carries the server's own sentence so the surface can SAY the choice is not
//     being kept. It is never swallowed into a silent success — `setup-notice-hides-db-errors` is
//     the memory note about what rewriting a real error costs.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '@/lib/client'
import { useAuth } from '@/lib/auth-context'
import { LANDING_PREF_KEY, LANDING_PREF_DEFAULT, normalizeLandingPref, type LandingPref } from '@/lib/landing-tiles'

export type LandingPrefState = {
  /** The person's preference — the declared default until (and unless) a read says otherwise. */
  pref: LandingPref
  /** Has the read finished? Used only to avoid a flash; the value is usable from the first render. */
  loaded: boolean
  /** Is there a stored row? False before the first save, and before migration 1139 is applied. */
  stored: boolean
  /** The server's own sentence when the last save failed, else null. */
  saveError: string | null
  /** Apply a change: local state first (so the UI never lags a click), then the save. */
  save: (next: LandingPref) => void
}

const FALLBACK: LandingPrefState = {
  pref: LANDING_PREF_DEFAULT, loaded: false, stored: false, saveError: null, save: () => {},
}

const Ctx = createContext<LandingPrefState>(FALLBACK)

/** The person's landing/sidebar preference. Safe outside the provider: answers the declared default
 *  and ignores writes, so a page rendered without it behaves exactly as the app does today. */
export function useLandingPref(): LandingPrefState {
  return useContext(Ctx)
}

export function LandingPrefProvider({ children }: { children: React.ReactNode }) {
  const { session } = useAuth()
  // WHAT THE SERVER SAID, and WHAT THIS PERSON HAS SINCE CLICKED, as two values rather than one that
  // is written twice. `pref` is derived from them, so NOTHING is set in an effect synchronously —
  // the read's state is only ever written from the request's own callback. The shape matters: a
  // `setLoaded(true)` on the no-session path is a synchronous set-state in an effect, which React's
  // own lint rule flags and which makes the first paint render twice for no reason.
  const [remote, setRemote] = useState<{ pref: LandingPref; stored: boolean } | null>(null)
  const [local, setLocal] = useState<LandingPref | null>(null)
  const [savedOk, setSavedOk] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  // Only the LAST save's outcome may set `saveError`: a click while a save is in flight must not be
  // reported on by the older request.
  const seq = useRef(0)

  useEffect(() => {
    if (!session) return               // nobody signed in → the declared default, and no request
    let on = true
    api(`/api/v1/core/ui-pref?key=${encodeURIComponent(LANDING_PREF_KEY)}`)
      .then((r: { value?: unknown; stored?: boolean }) => {
        if (on) setRemote({ pref: normalizeLandingPref(r?.value), stored: !!r?.stored })
      })
      // A FAILED READ IS THE DEFAULT, not an error state: every module tile shown and the bar
      // pinned open is today's behaviour, and it is also the whole window before migration 1139.
      .catch(() => { if (on) setRemote({ pref: LANDING_PREF_DEFAULT, stored: false }) })
    return () => { on = false }
  }, [session])

  const pref = local ?? remote?.pref ?? LANDING_PREF_DEFAULT

  const save = useCallback((next: LandingPref) => {
    const value = normalizeLandingPref(next)
    setLocal(value)                // the click takes effect now, saved or not
    setSaveError(null)
    if (!session) return
    const mine = ++seq.current
    api('/api/v1/core/ui-pref', { method: 'PUT', body: JSON.stringify({ key: LANDING_PREF_KEY, value }) })
      .then(() => { if (mine === seq.current) setSavedOk(true) })
      .catch((e: unknown) => {
        if (mine !== seq.current) return
        const msg = e instanceof Error ? e.message : ''
        setSaveError(msg || 'Your choice could not be saved just now.')
      })
  }, [session])

  const value = useMemo<LandingPrefState>(() => ({
    pref,
    loaded: !session || remote !== null,
    stored: savedOk || !!remote?.stored,
    saveError,
    save,
  }), [pref, session, remote, savedOk, saveError, save])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
