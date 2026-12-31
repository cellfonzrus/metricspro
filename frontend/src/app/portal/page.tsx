'use client'
import { useState, useEffect, useRef, useCallback } from 'react'
import { mintProofToken } from '@/lib/reauth'
import { api, ORG_ID, localToday, supabase } from '@/lib/client'
import { apiUrl } from '@/lib/apiBase'
import { createPunchQueue, runPunchWithRetry, optimisticMessage, syncingMessage, type PunchItem } from '@/lib/punchQueue'
import { useAuth } from '@/lib/auth-context'
import { AUTH_EMAIL_PLACEHOLDER } from '@/lib/auth-copy'
import EmployeeWidgets from '@/components/EmployeeWidgets'
import ClosingSubmitForm from '@/components/ClosingSubmitForm'
import TeamSnapshot from '@/components/TeamSnapshot'
import PortalReports from '@/components/PortalReports'
import PortalHelpdesk from '@/components/PortalHelpdesk'
import PortalOnboarding from '@/components/PortalOnboarding'
import MyChargebacks from '@/components/MyChargebacks'
import ScreenLink from '@/components/ScreenLink'
import { punchLocation } from '@/lib/punchLocation'
import type { RepTierStanding } from '@/lib/tierDisplay'
import { type KpiDefinitionSets } from '@/lib/kpi-columns'

// Employee kiosk (Part B / B4 + B2): mobile-first, standalone (no platform chrome). Now GUARDED by a
// real login — an employee signs in with their email + password, so a punch is locked to the
// authenticated person (no more "pick any name"). Face-recognition + GPS are kept as audit (defense in
// depth). After signing in they see ALL their own widgets, then log out for the next person (shared
// store device). Served over HTTPS (Vercel) so the camera API is available.
const MODELS = 'https://cdn.jsdelivr.net/gh/justadudewhohacks/face-api.js@master/weights'
const FACEAPI_SRC = 'https://cdn.jsdelivr.net/npm/face-api.js@0.22.2/dist/face-api.min.js'
const MATCH_THRESHOLD_DEFAULT = 0.60   // face-api's own default; looser than the old 0.55 to stop false rejects. Tenant-overridable via GET /timeclock/config.
const PORTAL_TZ = 'America/New_York'   // business tz — keep punch times consistent with reports

const shell: React.CSSProperties = { maxWidth: 900, margin: '0 auto', padding: 16, fontFamily: 'system-ui, -apple-system, sans-serif' }
const box: React.CSSProperties = { maxWidth: 460, margin: '0 auto' }
const bigBtn: React.CSSProperties = { width: '100%', padding: '18px', fontSize: 20, fontWeight: 700, borderRadius: 12, border: 'none', cursor: 'pointer' }
const inp: React.CSSProperties = { width: '100%', marginTop: 5, padding: '11px 12px', borderRadius: 9, border: '1px solid var(--c-bg-cbd5e1)', fontSize: 15, boxSizing: 'border-box' }

export default function PortalPage() {
  const { loading: authLoading, session, user, token, signOut, refresh } = useAuth()
  const empId = user?.employee_id || ''
  const empName = user?.full_name || ''

  // login form
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loginBusy, setLoginBusy] = useState(false)
  const [loginErr, setLoginErr] = useState('')

  // clock state
  const [stores, setStores] = useState<string[]>([])     // stores this employee may clock in at today (no override)
  // Which of those stores a tap would be HELD at — the SERVER's own answer (§STOREOPS-23). Never
  // re-derived here: a warning this screen computes could promise a punch the route will hold.
  const [needsApproval, setNeedsApproval] = useState<string[]>([])
  const [allStores, setAllStores] = useState<{ code: string; label: string }[]>([])  // every store (for the picker)
  const [selStore, setSelStore] = useState('')           // the store they're clocking in at
  const [ovr, setOvr] = useState<{ store_code: string; selfie: string; g: any; client_request_id?: string } | null>(null)  // pending override
  // Block-and-hold (mig 915): an unscheduled tap is HELD, not clocked in. This carries the waiting
  // state (message + store + tap time) so the kiosk shows "waiting for your manager" instead of the
  // scary error, and — reconciled from /timeclock/status — survives a refresh until the manager's
  // schedule activates the punch (then status.clockedIn flips and this clears).
  const [pendingSched, setPendingSched] = useState<{ store_code: string; message: string; requested_at?: string } | null>(null)
  const [prio, setPrio] = useState<any | null>(null)          // pending priority-sell ack (module 095)
  const [prioChecked, setPrioChecked] = useState(false)
  const [mgr, setMgr] = useState({ email: '', pw: '', busy: false, err: '' })
  const [status, setStatus] = useState<any>(null)        // {clockedIn, entry}
  const [registered, setRegistered] = useState<boolean | null>(null)
  const [modelsReady, setModelsReady] = useState(false)
  const [faceError, setFaceError] = useState(false)
  // Is face recognition switched on for THIS employee? (owner directive 2026-08-09 — tenant master
  // switch × their own assignment/consent, answered by GET /timeclock/config.) null = not asked yet,
  // which holds the CLOCK IN button for a moment rather than guessing the wrong path for a punch.
  const [faceEnabled, setFaceEnabled] = useState<boolean | null>(null)
  const [mode, setMode] = useState<'idle' | 'camera'>('idle')
  const [phase, setPhase] = useState('')                 // user-facing camera prompt
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [now, setNow] = useState<string>('')
  const [missedClosing, setMissedClosing] = useState<{ message: string; items: any[] } | null>(null)   // ⚠ non-blocking notice from clock-in/out
  const [slowAuth, setSlowAuth] = useState(false)   // sign-in/profile load stuck >10s (busy server)
  const [connErr, setConnErr] = useState('')        // backend unreachable from the kiosk (status fetch failed)
  const [apiDown, setApiDown] = useState<boolean | null>(null)  // probe: server unreachable vs profile missing

  // their dashboard widgets
  const [dash, setDash] = useState<any>(null)
  const [dashErr, setDashErr] = useState('')
  const [coach, setCoach] = useState<any>(null)
  const [repTargets, setRepTargets] = useState<any>(null)
  // this rep's own row from /rep-tier-targets (§COMMCALC-116)
  const [tierStanding, setTierStanding] = useState<RepTierStanding | null>(null)
  // ...and the tenant's declared KPI set from the SAME read (§COMMCALC-136), so the rep's KPI bars
  // are the KPIs this company measures rather than seven written into the widget.
  const [kpiMetrics, setKpiMetrics] = useState<KpiDefinitionSets>(null)

  // tabs + manager span (the "My Team" tab only shows if this employee manages an org unit)
  const [tab, setTab] = useState<'dashboard' | 'closing' | 'team' | 'reports' | 'helpdesk' | 'onboarding'>('dashboard')
  const [span, setSpan] = useState<any>(null)
  const [hdOpen, setHdOpen] = useState(0)   // employee's open helpdesk tickets (tab badge)
  const [onbLeft, setOnbLeft] = useState<number | null>(null)   // remaining onboarding items (tab badge)

  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const gpsRef = useRef<{ lat?: number; lng?: number; acc?: number }>({})
  const initedRef = useRef(false)
  const faceInitedRef = useRef(false)                    // face-api bundle injected once, only if enabled
  const thresholdRef = useRef(MATCH_THRESHOLD_DEFAULT)   // tenant-configurable face-match distance cutoff

  // every timeclock call carries the Supabase token — the backend derives employee_id from it.
  const authed = useCallback((path: string, opts: RequestInit = {}) =>
    api(path, { ...opts, headers: { ...(opts.headers || {}), Authorization: `Bearer ${token}` } }), [token])

  // live clock
  useEffect(() => { const t = setInterval(() => setNow(new Date().toLocaleTimeString()), 1000); return () => clearInterval(t) }, [])

  // one-time init once signed in: PRIME the location permission so the first punch doesn't wait on a
  // dialog (don't prompt before login). The reading is deliberately THROWN AWAY — a punch takes its
  // own, fresh, at the tap (src/lib/punchLocation.ts). Re-sending this one was the defect: a rep who
  // signed in at the store and clocked out hours later from anywhere re-sent the morning's
  // coordinates, so the evidence said "at the store" wherever they actually were.
  // The face-api bundle loads in its OWN effect below, and only when face recognition is switched on.
  useEffect(() => {
    if (!session || !empId || initedRef.current) return
    initedRef.current = true
    if (navigator.geolocation) navigator.geolocation.getCurrentPosition(
      () => {}, () => {}, { enableHighAccuracy: true, timeout: 8000 })
  }, [session, empId])

  // Face models load ONLY when the master switch + this employee's assignment say so (migration 420).
  // While it's off the face-api script and its weights are never fetched, no descriptor is ever
  // computed from the camera, and clock-in takes the photo-only path — which is the same
  // non-biometric fallback that already existed for a models-load failure, now the normal route.
  // Re-enabling needs nothing here: the next page load sees enabled=true and loads the bundle.
  useEffect(() => {
    if (!session || !empId || faceEnabled !== true || faceInitedRef.current) return
    faceInitedRef.current = true
    const start = () => loadModels()
    if ((window as any).faceapi) { start(); return }
    const s = document.createElement('script')
    s.src = FACEAPI_SRC; s.async = true
    s.onload = start; s.onerror = () => setFaceError(true)
    document.body.appendChild(s)
  }, [session, empId, faceEnabled])

  async function loadModels() {
    const faceapi = (window as any).faceapi
    if (!faceapi) { setFaceError(true); return }
    try {
      await faceapi.nets.tinyFaceDetector.loadFromUri(MODELS)
      await faceapi.nets.faceLandmark68TinyNet.loadFromUri(MODELS)
      await faceapi.nets.faceRecognitionNet.loadFromUri(MODELS)
      setModelsReady(true)
    } catch { setFaceError(true) }
  }

  const refreshStatus = useCallback(() => {
    if (!empId || !token) { setStatus(null); setRegistered(null); return }
    authed('/api/v1/storeops/timeclock/status', { signal: tsig(30000) })
      .then((s: any) => { setStatus(s); setConnErr('') })
      .catch(() => {
        setStatus(null)
        setConnErr("Can't reach the server right now — it may be busy. Your clock status may be out of date; this screen retries by itself.")
      })
    authed('/api/v1/storeops/timeclock/face', { signal: tsig(30000) }).then((r: any) => setRegistered(!!r?.registered)).catch(() => setRegistered(null))
    authed('/api/v1/storeops/timeclock/config', { signal: tsig(30000) })
      .then((r: any) => {
        const t = Number(r?.face_match_threshold); if (t) thresholdRef.current = t
        // A missing key (older backend) reads as OFF — the same fail-closed rule the backend applies
        // when migration 420 hasn't run. A failed fetch does too: a punch must still be possible when
        // the server is busy, and the photo-only path is the one that always works.
        setFaceEnabled(r?.face_recognition_enabled === true)
      })
      .catch(() => setFaceEnabled(false))
  }, [empId, token, authed])
  useEffect(() => { refreshStatus() }, [refreshStatus])

  // Reconcile the block-and-hold waiting state (mig 915) with /timeclock/status on every poll:
  //  * clockedIn -> the manager scheduled them and the held punch activated: clear the waiting banner
  //    and announce it (once), so the kiosk flips from "waiting" to "on the clock" with no re-tap.
  //  * a pending request the server still holds -> (re)surface the waiting banner, so a hard refresh
  //    mid-wait resumes it instead of showing a blank screen.
  useEffect(() => {
    if (!status) return
    if (status.clockedIn) {
      if (pendingSched) {
        setPendingSched(null)
        const t = status?.entry?.clock_in ? new Date(status.entry.clock_in).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', timeZone: PORTAL_TZ }) : ''
        setMsg(`✅ Your manager added you to the schedule — you're clocked in${t ? ` from ${t}` : ''}.`)
      }
      return
    }
    const reqs = status.pending_schedule_requests
    if (Array.isArray(reqs) && reqs.length > 0) {
      const p = reqs[0]
      setPendingSched(prev => prev || { store_code: p.store_code || '', message: '', requested_at: p.requested_at })
    } else if (pendingSched) {
      // the server no longer holds it (denied/expired) and they're not clocked in — stop waiting.
      setPendingSched(null)
    }
  }, [status])   // eslint-disable-line react-hooks/exhaustive-deps

  // Self-heal while the backend is unreachable — keep re-checking instead of sitting on a dead screen.
  useEffect(() => {
    if (!connErr) return
    const t = setInterval(() => refreshStatus(), 15000)
    return () => clearInterval(t)
  }, [connErr, refreshStatus])

  // ── Durable punch queue (Part B) ────────────────────────────────────────────────────────────────
  // A tap is saved to localStorage BEFORE the network call and shown as optimistic ("syncing…"), then
  // sent with a STABLE client_request_id and retried with exponential backoff until the server
  // confirms — the backend dedupes on that id, so a retry is one row, not a double punch. The status
  // poll reconciles (clears an item the server already applied) as the safety net for a lost response.
  const punchQueueRef = useRef<ReturnType<typeof createPunchQueue> | null>(null)
  function pq() {
    if (!punchQueueRef.current) {
      const storage = typeof window !== 'undefined' ? window.localStorage
        : { getItem: () => null, setItem: () => {}, removeItem: () => {} }
      punchQueueRef.current = createPunchQueue({
        storage,
        uuid: () => { try { return crypto.randomUUID() } catch { return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}` } },
        now: () => Date.now(),
      })
    }
    return punchQueueRef.current
  }
  const drivingRef = useRef<Set<string>>(new Set())

  // Apply a confirmed clock-in response — the SAME branch logic clock-in always had (override / ack /
  // DM-permission / success). The held-punch flows (override, priority-ack) carry the SAME id forward.
  function applyClockInResponse(res: any, item: PunchItem) {
    const selfie = (item.body.selfie as string) || ''
    const g = { lat: item.body.gps_lat as number | undefined, lng: item.body.gps_lng as number | undefined, acc: item.body.gps_accuracy_m as number | undefined }
    const store = (item.body.store_code as string) || selStore
    if (res?.status === 'pending_schedule_approval') {
      // BLOCKED-AND-HELD (mig 915): no punch was opened. Show the professional pending message and the
      // waiting state; the status poll flips this to "Clocked in" once the manager schedules them.
      setPendingSched({ store_code: res.store_code || store, message: res.message || '', requested_at: res.requested_at })
      setMsg('⏳ ' + (res.message || "You're not scheduled here yet — your manager has been notified. You'll be clocked in automatically once they add you to the schedule."))
    } else if (res?.needs_override) {
      setOvr({ store_code: res.store_code || store, selfie, g, client_request_id: item.client_request_id })
      setMsg(res.message || `You're not scheduled at ${res.store_code || store} today — manager approval needed.`)
    } else if (res?.needs_priority_ack) {
      setPrio({ store_code: res.store_code || store, priority: res.priority || [], selfie, g, matchPct: item.body.face_match_pct, client_request_id: item.client_request_id })
      setPrioChecked(false)
      setMsg(res.message || 'Acknowledge the priority phones to clock in.')
    } else if (res?.needs_dm_permission) {
      setMsg(res.message || '⏳ Clocked in — this second session is pending your DM’s permission and won’t count until they approve it.')
      setMissedClosing(res?.missed_closing_notice || null)
    } else {
      setMsg(`✅ Clocked in at ${res?.data?.time || ''}${res?.data?.store_code ? ` · ${res.data.store_code}` : ''}.`)
      setMissedClosing(res?.missed_closing_notice || null)
    }
  }

  function applyClockOutResponse(res: any) {
    if (res?.success === false || res?.needs_closing) {
      // blocked (e.g. closing gate) — the server answered definitively; the punch is still OPEN by design
      setMsg('⛔ ' + (res?.message || 'Clock-out blocked — you are still clocked in.'))
    } else if (res?.extra_pending || res?.permission_status === 'pending') {
      setMsg('⏳ ' + (res?.message || `Clocked out at ${res?.data?.time || ''} — extra time is pending your DM’s permission.`))
      setMissedClosing(res?.missed_closing_notice || null)
    } else {
      setMsg(`✅ Clocked out at ${res?.data?.time || ''} — ${res?.data?.hours ?? '?'} hrs.`)
      setMissedClosing(res?.missed_closing_notice || null)
    }
  }

  // Send one queued punch with its stable id, retrying on timeout/network until confirmed or a
  // definitive non-retryable error. Guarded so the tap-driver and the resume-poll never double-send.
  async function drivePunch(item: PunchItem) {
    if (drivingRef.current.has(item.client_request_id)) return
    drivingRef.current.add(item.client_request_id)
    try {
      const outcome = await runPunchWithRetry(item, {
        send: (body) => authed(item.path, { method: 'POST', signal: tsig(45000), body: JSON.stringify(body) }),
        sleep: async (ms) => { await wait(ms) },
        onSyncing: () => setMsg(syncingMessage(item.kind)),
      })
      if (outcome.status === 'confirmed') {
        pq().remove(item.client_request_id)
        if (item.kind === 'clock-out') applyClockOutResponse(outcome.res)
        else applyClockInResponse(outcome.res, item)
      } else if (outcome.status === 'failed') {
        // definitive, non-retryable — surface it and drop the item (a retry can't change the answer)
        pq().remove(item.client_request_id)
        setMsg(punchErr(outcome.error, item.kind))
      } else {
        // exhausted the active retries but the punch is STILL queued — the status poll resumes it, and
        // the message stays "saved, syncing…" (never the old "may NOT have gone through").
        setMsg(syncingMessage(item.kind))
      }
    } finally {
      drivingRef.current.delete(item.client_request_id)
      setBusy(false)
      refreshStatus()
    }
  }

  function resumePunchQueue() {
    for (const item of pq().list()) {
      if (!drivingRef.current.has(item.client_request_id)) void drivePunch(item)
    }
  }

  // Resume + reconcile: on mount (so a hard refresh mid-sync picks the punch back up) and every 15s
  // while anything is still pending, re-check status (clears items the server already applied) and
  // re-drive the rest.
  useEffect(() => {
    if (!empId || !token) return
    let alive = true
    const tick = () => {
      if (!alive || pq().list().length === 0) return
      authed('/api/v1/storeops/timeclock/status', { signal: tsig(30000) })
        .then((s: any) => { if (!alive) return; setStatus(s); pq().reconcile(s); resumePunchQueue() })
        .catch(() => { if (alive) resumePunchQueue() })
    }
    tick()
    const t = setInterval(tick, 15000)
    return () => { alive = false; clearInterval(t) }
  }, [empId, token, authed])

  // Explain a slow sign-in (auth/profile still loading after 10s) instead of a bare spinner.
  useEffect(() => {
    if (!authLoading) { setSlowAuth(false); return }
    const t = setTimeout(() => setSlowAuth(true), 10000)
    return () => clearTimeout(t)
  }, [authLoading])

  // Signed in but no profile (the /core/me fetch failed, or the login has no app_user row): probe the
  // API once to tell "server busy/down" apart from "account not set up", and keep retrying the profile.
  useEffect(() => {
    if (authLoading || !session || user) { setApiDown(null); return }
    let alive = true
    // Probe the backend's /health through the one home (lib/apiBase.ts). It is same-origin now, so a
    // down backend answers with the proxy's 5xx rather than a network error — hence `r.ok`, not "any
    // response". (It used to fetch the backend's `/`, which same-origin would be THIS page.)
    fetch(apiUrl('/health'), { signal: tsig(6000) })
      .then(r => { if (alive) setApiDown(!r.ok) })
      .catch(() => { if (alive) setApiDown(true) })
    const t = setInterval(() => refresh().catch(() => {}), 12000)
    return () => { alive = false; clearInterval(t) }
  }, [authLoading, session, user, refresh])

  // which stores can this employee clock in at today (home + scheduled + floater)?
  useEffect(() => {
    if (!empId || !token) { setStores([]); setNeedsApproval([]); return }
    authed('/api/v1/storeops/timeclock/allowed-stores', { signal: tsig(30000) }).then((r: any) => {
      const list: string[] = r?.stores || []
      setStores(list)
      // A missing key (older backend) reads as "nothing needs approval" — the warning is a courtesy
      // and the server still holds what it holds, so a stale client under-warns and never lies.
      setNeedsApproval(Array.isArray(r?.needs_approval) ? r.needs_approval : [])
      setSelStore(prev => prev || (r?.home_store ? String(r.home_store).toUpperCase() : '') || list[0] || '')
    }).catch(() => { setStores([]); setNeedsApproval([]) })
  }, [empId, token, authed])

  // full store list for the "which store are you at?" picker (so a floater/visiting rep can choose)
  useEffect(() => {
    if (!empId) { setAllStores([]); return }
    api('/api/v1/storeops/timeclock/stores').then((r: any) => setAllStores(
      (r || []).filter((s: any) => s.store_code).map((s: any) => ({
        code: String(s.store_code).toUpperCase(),
        label: `${s.store_code}${s.address ? ' — ' + String(s.address).slice(0, 24) : ''}`,
      })))).catch(() => setAllStores([]))
  }, [empId])

  // manager override: verify the manager's password on a THROWAWAY client (so it doesn't replace the
  // employee's kiosk session), then authorize the override with the manager's token.
  async function submitOverride() {
    if (!ovr) return
    setMgr(m => ({ ...m, busy: true, err: '' }))
    try {
      // §CORE-93: was a third inlined copy of the throwaway-client dance. It now dereferences the
      // ONE home — `mintProofToken` sets persistSession/autoRefreshToken/storageKey and signs the
      // throwaway client out itself, so the employee's kiosk session is untouched by construction
      // rather than by three files remembering the same four flags.
      const mtoken = (await mintProofToken({
        email: mgr.email.trim(), password: mgr.pw, storageKey: 'mp-mgr-override',
      })).token
      const res: any = await api('/api/v1/storeops/timeclock/override', {
        method: 'POST', headers: { Authorization: `Bearer ${mtoken}` },
        body: JSON.stringify({ employee_id: empId, store_code: ovr.store_code, selfie: ovr.selfie,
          device: 'kiosk-override', gps_lat: ovr.g?.lat, gps_lng: ovr.g?.lng, gps_accuracy_m: ovr.g?.acc }) })
      setMsg(`✅ Clocked in at ${res?.data?.time || ''} (approved by ${res?.override_by || 'manager'}).`)
      setOvr(null); setMgr({ email: '', pw: '', busy: false, err: '' }); refreshStatus()
    } catch (e: any) {
      setMgr(m => ({ ...m, busy: false, err: e?.message || 'Override failed' }))
    }
  }

  // load their widgets (scoped to the signed-in employee)
  useEffect(() => {
    if (!empId) { setDash(null); setDashErr(''); return }
    setCoach(null); setRepTargets(null); setTierStanding(null); setDashErr('')
    api(`/api/v1/core/employee-dashboard?org_id=${ORG_ID}&employee_id=${encodeURIComponent(empId)}`)
      .then((d: any) => {
        setDash(d)
        const nm = d?.employee?.name, per = d?.period, store = d?.employee?.store
        if (nm && per) api(`/api/v1/commcalc/coaching/${encodeURIComponent(per)}?rep=${encodeURIComponent(nm)}`)
          .then((c: any) => setCoach((c?.reps || [])[0] || null)).catch(() => {})
        if (nm && per && store) api(`/api/v1/commcalc/targets/${encodeURIComponent(per)}/calendar?scope=rep&store_code=${encodeURIComponent(store)}&rep=${encodeURIComponent(nm)}&today=${localToday()}`)
          .then(setRepTargets).catch(() => {})
        // ★ WHICH BANDS THIS REP IS ON (owner 2026-12-09, §COMMCALC-116) ★ The endpoint
        // self-scopes: a confined employee is answered with THEIR OWN row whatever `rep` asks for,
        // so the name below only narrows a manager's read. A failure leaves the badge as a dash with
        // the server's own sentence — never the 100% the owner was shown.
        if (nm && per) api(`/api/v1/commcalc/rep-tier-targets/${encodeURIComponent(per)}?org_id=${ORG_ID}&rep=${encodeURIComponent(nm)}`)
          .then((t: { reps?: RepTierStanding[]; kpi_metrics?: KpiDefinitionSets }) => {
            setTierStanding((t?.reps || [])[0] || null)
            setKpiMetrics(t?.kpi_metrics || null)
          })
          .catch(() => { setTierStanding(null); setKpiMetrics(null) })
      }).catch((e: any) => { setDash(null); setDashErr(e?.message || 'Could not load your dashboard.') })
  }, [empId])

  // is this employee a manager? (drives the "My Team" tab)
  useEffect(() => {
    if (!empId || !token) { setSpan(null); return }
    authed('/api/v1/storeops/org/my-span').then(setSpan).catch(() => setSpan(null))
  }, [empId, token, authed])

  // open-ticket count for the Helpdesk tab badge (so it shows before they open the tab)
  useEffect(() => {
    if (!user?.email) { setHdOpen(0); return }
    api(`/api/v1/helpdesk/tickets?org_id=${ORG_ID}&agent=false&requester=${encodeURIComponent(user.email)}`)
      .then((d: any) => setHdOpen(Array.isArray(d) ? d.filter((t: any) => t.status?.stage !== 'done').length : 0))
      .catch(() => setHdOpen(0))
  }, [user?.email])

  // onboarding tab: only for a hire HR has actually invited (has a profile) with items still left.
  useEffect(() => {
    if (!empId || !token) { setOnbLeft(null); return }
    api('/api/v1/hr/onboarding/me')
      .then((r: any) => {
        if (!r?.ready || !r?.has_profile) { setOnbLeft(null); return }
        const left = Math.max(0, (r.progress?.total || 0) - (r.progress?.done || 0)) + (r.intake_submitted ? 0 : (r.intake_fields?.length ? 1 : 0))
        setOnbLeft(left)
      })
      .catch(() => setOnbLeft(null))
  }, [empId, token])

  // ── camera helpers ──────────────────────────────────────────────────────────────────────────
  async function openCamera() {
    setMode('camera'); setMsg('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' } })
      if (videoRef.current) { videoRef.current.srcObject = stream; await videoRef.current.play() }
    } catch { setMsg('⚠️ Camera unavailable. Allow camera access (and use HTTPS).'); setMode('idle') }
  }
  function closeCamera() {
    const v = videoRef.current
    if (v?.srcObject) (v.srcObject as MediaStream).getTracks().forEach(t => t.stop())
    setMode('idle'); setPhase('')
  }
  async function captureDescriptor(): Promise<number[] | null> {
    const faceapi = (window as any).faceapi
    if (!faceapi || !videoRef.current) return null
    const det = await faceapi.detectSingleFace(videoRef.current,
      new faceapi.TinyFaceDetectorOptions({ inputSize: 224, scoreThreshold: 0.4 }))
      .withFaceLandmarks(true).withFaceDescriptor()
    return det?.descriptor ? Array.from(det.descriptor as Float32Array) : null
  }
  function captureSelfie(): string {
    // The camera <video>/<canvas> may be gone when we reach here — e.g. the camera was denied or
    // unavailable, so openCamera() showed its message and reset mode to 'idle' (unmounting the element),
    // but the DEFERRED finalizeClockIn timer still fired. Capturing must NEVER throw and block the punch:
    // that was the "cannot read properties of null (reading videoWidth)" clock-in crash. No frame → no
    // selfie ('' ), and the punch still goes through photo-less (the backend accepts an empty selfie).
    const v = videoRef.current, c = canvasRef.current
    if (!v || !c) return ''
    c.width = v.videoWidth || 320; c.height = v.videoHeight || 240
    const ctx = c.getContext('2d')
    if (!ctx) return ''
    ctx.setTransform(-1, 0, 0, 1, c.width, 0)   // mirror to match the preview
    ctx.drawImage(v, 0, 0, c.width, c.height)
    return c.toDataURL('image/jpeg', 0.7)
  }

  // ── clock-in (enroll first time, else verify) ────────────────────────────────────────────────
  async function startClockIn() {
    // Belt and braces: if face recognition is off (or the models failed) by the time this is tapped,
    // punch via the photo-only path instead of opening an enroll/verify flow the backend will refuse.
    if (faceEnabled !== true || faceError) { await clockInNoFace(); return }
    await openCamera()
    setTimeout(() => { if (registered) doVerify(); else doEnroll() }, 800)
  }

  async function doEnroll() {
    setBusy(true)
    try {
      const caps: number[][] = []
      for (let i = 0; i < 3; i++) {
        setPhase(`Registering your face — hold still (${i + 1}/3)…`)
        let d: number[] | null = null
        for (let tries = 0; tries < 12 && !d; tries++) { d = await captureDescriptor(); if (!d) await wait(250) }
        if (!d) { setMsg('No face detected — make sure your face is well-lit and centered.'); setBusy(false); return }
        caps.push(d); await wait(400)
      }
      const avg = caps[0].map((_, j) => (caps[0][j] + caps[1][j] + caps[2][j]) / 3)
      await authed('/api/v1/storeops/timeclock/face', { method: 'POST', signal: tsig(30000), body: JSON.stringify({ descriptor: avg }) })
      setRegistered(true); setPhase('Registered! Clocking you in…')
      await finalizeClockIn(100)
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)); setBusy(false) }
  }

  async function doVerify() {
    setBusy(true)
    try {
      setPhase('Verifying your face…')
      const faceapi = (window as any).faceapi
      const saved = await authed(`/api/v1/storeops/timeclock/face?action=descriptor`, { signal: tsig(30000) })
      const ref = new Float32Array(saved?.descriptor || [])
      const thr = thresholdRef.current
      let best = 1, live: number[] | null = null
      for (let tries = 0; tries < 16; tries++) {
        live = await captureDescriptor()
        if (live) { const dist = faceapi.euclideanDistance(new Float32Array(live), ref); if (dist < best) best = dist; if (dist < thr) break }
        await wait(250)
      }
      const pct = Math.round((1 - Math.min(best, 1)) * 100)
      if (best < thr) { setPhase(`Matched (${pct}%) — clocking you in…`); await finalizeClockIn(pct) }
      else {
        setMsg(`Face didn't match (best ${pct}%). Try again in better light, or re-register — a manager can also approve you.`); setBusy(false)
        // Log the false-reject so admins can see recurring issues + the fix (Failure Logs module). Best-effort.
        authed('/api/v1/core/failures', { method: 'POST', body: JSON.stringify({
          category: 'face_mismatch', source: 'kiosk/clock-in', store_code: selStore || undefined,
          employee_name: (user as any)?.full_name || (user as any)?.name || email || undefined,
          message: `Face didn't match at clock-in (best ${pct}%).`,
          detail: { best_pct: pct, best_distance: Number(best.toFixed(3)), threshold: thr },
        }) }).catch(() => {})
      }
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)); setBusy(false) }
  }

  // selfie-only fallback when face models can't load
  async function clockInNoFace() {
    await openCamera(); setBusy(true)
    setTimeout(async () => { setPhase('Capturing…'); await finalizeClockIn(undefined) }, 900)
  }

  async function finalizeClockIn(matchPct?: number) {
    // Capture the selfie/GPS NOW (while the camera is live) and stash them in the queued punch so a
    // retry re-sends the exact same evidence. The punch is saved + shown as syncing BEFORE the network
    // call, so a timeout or a mid-flight refresh can never lose it. drivePunch sends it with a stable
    // client_request_id and retries until the server confirms; the camera closes right away.
    const selfie = captureSelfie()
    // A FRESH fix for THIS punch, time-boxed, and stashed in the queued body so a retry re-sends the
    // same evidence rather than a later position. Never blocks: no fix means the punch goes out
    // without coordinates and the server records it as unverified.
    const g = await punchLocation()
    gpsRef.current = { lat: g.gps_lat, lng: g.gps_lng, acc: g.gps_accuracy_m }
    const body: Record<string, unknown> = {
      selfie, device: 'kiosk', face_match_pct: matchPct, store_code: selStore || undefined, ...g,
    }
    const item = pq().enqueue('clock-in', '/api/v1/storeops/timeclock/clock-in', body)
    setMsg(optimisticMessage('clock-in'))
    closeCamera()
    await drivePunch(item)
  }

  async function confirmPriorityAck() {
    if (!prio || !prioChecked) return
    setBusy(true)
    const body: Record<string, unknown> = {
      selfie: prio.selfie, device: 'kiosk', face_match_pct: prio.matchPct, store_code: prio.store_code || undefined,
      gps_lat: prio.g?.lat, gps_lng: prio.g?.lng, gps_accuracy_m: prio.g?.acc,
      priority_ack: true, priority_ack_count: (prio.priority || []).length,
    }
    // Same logical punch → REUSE the id from the held clock-in so the ack is idempotent with it.
    const item = pq().enqueue('clock-in', '/api/v1/storeops/timeclock/clock-in', body, prio.client_request_id)
    setPrio(null)
    setMsg(optimisticMessage('clock-in'))
    await drivePunch(item)
  }

  async function clockOut() {
    setBusy(true)
    // WHERE THE SHIFT ENDED (owner 2026-11-01). Taken fresh at the tap and stashed in the queued
    // punch, so an offline replay carries the location the rep was at when they tapped, not where
    // they happen to be when the network comes back.
    const g = await punchLocation()
    // Save + go optimistic BEFORE the network call; drivePunch retries with a stable id until confirmed.
    const item = pq().enqueue('clock-out', '/api/v1/storeops/timeclock/clock-out', { ...g })
    setMsg(optimisticMessage('clock-out'))
    await drivePunch(item)
  }

  async function doLogin(e: React.FormEvent) {
    e.preventDefault()
    setLoginErr(''); setLoginBusy(true)
    const { error } = await supabase.auth.signInWithPassword({ email: email.trim(), password })
    setLoginBusy(false)
    if (error) { setLoginErr(error.message || 'Sign-in failed'); return }
    setPassword('')   // don't leave it in state on a shared device
  }

  async function logout() {
    closeCamera()
    setStatus(null); setRegistered(null); setDash(null); setCoach(null); setRepTargets(null); setTierStanding(null)
    setMsg(''); setEmail(''); setPassword(''); initedRef.current = false
    await signOut()
  }

  const clockedIn = status?.clockedIn
  const faceOn = faceEnabled === true                       // face recognition on for THIS employee
  const faceCfgLoading = faceEnabled === null               // haven't heard back from /timeclock/config yet
  const waitingOnModels = faceOn && !modelsReady && !faceError

  // ── render branches ───────────────────────────────────────────────────────────────────────────
  if (authLoading) {
    return (
      <div style={{ ...shell, textAlign: 'center', paddingTop: 80 }}>
        <div className="spinner" style={{ margin: '0 auto' }} />
        {slowAuth && (
          <div style={{ marginTop: 18, fontSize: 14, color: 'var(--c-fg-64748b)' }}>
            Still connecting to the server — it may be busy right now.<br />
            This screen loads by itself as soon as it responds.
            <div style={{ marginTop: 12 }}>
              <button className="btn btn-secondary" onClick={() => window.location.reload()}>Reload</button>
            </div>
          </div>
        )}
      </div>
    )
  }

  // not signed in → login
  if (!session) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
        background: 'linear-gradient(135deg, var(--c-bg-1e3a5f) 0%, var(--c-bg-0f172a) 100%)', padding: 20 }}>
        <div style={{ width: '100%', maxWidth: 380, background: 'var(--c-bg-ffffff)', borderRadius: 14, padding: '34px 30px', boxShadow: '0 20px 60px rgba(0,0,0,0.3)' }}>
          <div style={{ textAlign: 'center', marginBottom: 20 }}>
            <div style={{ fontSize: 22, fontWeight: 800, color: 'var(--c-fg-1e3a5f)' }}>MetricsPro</div>
            <div style={{ fontSize: 13, color: 'var(--c-fg-64748b)', marginTop: 2 }}>Sign in to clock in</div>
            <div style={{ fontSize: 30, fontWeight: 700, fontVariantNumeric: 'tabular-nums', marginTop: 10, color: 'var(--c-fg-1e3a5f)' }}>{now}</div>
          </div>
          <form onSubmit={doLogin}>
            <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-475569)' }}>Email</label>
            <input type="email" value={email} onChange={e => setEmail(e.target.value)} required autoFocus style={inp} placeholder={AUTH_EMAIL_PLACEHOLDER} />
            <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-475569)', marginTop: 14, display: 'block' }}>Password</label>
            <input type="password" value={password} onChange={e => setPassword(e.target.value)} required style={inp} placeholder="••••••••" />
            {loginErr && <div style={{ color: 'var(--c-fg-dc2626)', fontSize: 13, marginTop: 12 }}>{loginErr}</div>}
            <button type="submit" disabled={loginBusy} style={{ ...bigBtn, marginTop: 18, padding: '13px 0', fontSize: 16, background: 'var(--c-bg-1e3a5f)', color: 'var(--c-fg-ffffff)', opacity: loginBusy ? 0.7 : 1 }}>
              {loginBusy ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
          <div style={{ fontSize: 12, color: 'var(--c-fg-94a3b8)', textAlign: 'center', marginTop: 16 }}>Trouble signing in? Contact your administrator.</div>
        </div>
      </div>
    )
  }

  // signed in but the profile never loaded — server busy/unreachable, or the login isn't provisioned.
  // Without this branch a failed /core/me fell through to the "not linked" card (wrong message) or a
  // near-blank screen; both were reported as "blank screen, no error" during busy nightly windows.
  if (!user) {
    return (
      <div style={shell}>
        <div style={{ ...box }} className="card">
          {apiDown !== false ? (
            <>
              <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 6 }}>Can&apos;t reach the MetricsPro server</div>
              <div style={{ fontSize: 14, color: 'var(--text2)', marginBottom: 16 }}>
                You&apos;re signed in as <b>{session?.user?.email || ''}</b>, but the server isn&apos;t responding —
                it&apos;s probably busy or restarting. This screen retries automatically; you can punch as soon
                as it reconnects.
              </div>
            </>
          ) : (
            <>
              <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 6 }}>Couldn&apos;t load your account</div>
              <div style={{ fontSize: 14, color: 'var(--text2)', marginBottom: 16 }}>
                You&apos;re signed in as <b>{session?.user?.email || ''}</b>, but your account profile didn&apos;t load.
                Retrying automatically — if this doesn&apos;t clear in a minute, ask an admin to check your login
                in <ScreenLink to="roles_access" />.
              </div>
            </>
          )}
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-primary" onClick={() => refresh().catch(() => {})}>Retry now</button>
            <button className="btn btn-secondary" onClick={logout}>Log out</button>
          </div>
        </div>
      </div>
    )
  }

  // signed in but the login isn't linked to an employee
  if (!empId) {
    return (
      <div style={shell}>
        <div style={{ ...box }} className="card">
          <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 6 }}>Login not linked to an employee</div>
          <div style={{ fontSize: 14, color: 'var(--text2)', marginBottom: 16 }}>
            You&apos;re signed in as <b>{user?.email}</b>, but your account isn&apos;t linked to an employee record yet. Ask an admin to set your Employee ID in <ScreenLink to="roles_access" />.
          </div>
          <button className="btn btn-secondary" onClick={logout}>Log out</button>
        </div>
      </div>
    )
  }

  // signed in + linked → kiosk
  return (
    <div style={shell}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 16, flexWrap: 'wrap' }}>
        <div>
          <div style={{ fontSize: 20, fontWeight: 800, color: 'var(--c-fg-1e3a5f)' }}>MetricsPro</div>
          <div style={{ fontSize: 13, color: 'var(--text2)' }}>Hi, {empName || dash?.employee?.name || user?.email}{dash?.employee?.store ? ` · ${dash.employee.store}` : ''}</div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontSize: 26, fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>{now}</div>
          <button className="btn btn-secondary" style={{ fontSize: 13, marginTop: 4 }} onClick={logout}>Log out</button>
        </div>
      </div>

      {connErr && (
        <div style={{ ...box, marginBottom: 12, padding: '10px 14px', borderRadius: 10, background: 'var(--c-bg-fef3c7)',
          border: '1px solid var(--c-bg-f59e0b)', color: 'var(--c-fg-92400e)', fontSize: 13 }}>
          ⚠️ {connErr}
        </div>
      )}

      <div className="card" style={{ ...box, marginBottom: 18 }}>
        {mode === 'camera' && (
          <div style={{ marginBottom: 14, textAlign: 'center' }}>
            <video ref={videoRef} playsInline muted style={{ width: '100%', borderRadius: 12, transform: 'scaleX(-1)', background: 'var(--c-bg-000000)', maxHeight: 320 }} />
            <div style={{ fontSize: 14, marginTop: 8, minHeight: 20 }}>{phase}</div>
            <button onClick={closeCamera} style={{ ...bigBtn, padding: 10, fontSize: 14, background: 'var(--c-bg-eeeeee)', marginTop: 6 }}>Cancel</button>
          </div>
        )}
        <canvas ref={canvasRef} style={{ display: 'none' }} />

        {mode === 'idle' && (
          clockedIn ? (
            <>
              <div style={{ textAlign: 'center', marginBottom: 10, fontSize: 14, color: 'var(--c-fg-16794a)' }}>
                ● On the clock since {status?.entry?.clock_in ? new Date(status.entry.clock_in).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', timeZone: PORTAL_TZ }) : ''}{status?.entry?.store_code ? ` · ${status.entry.store_code}` : ''}
              </div>
              <button disabled={busy} onClick={clockOut} style={{ ...bigBtn, background: 'var(--c-bg-dc2626)', color: 'var(--c-fg-ffffff)' }}>{busy ? '…' : 'CLOCK OUT'}</button>
            </>
          ) : (
            <>
              {allStores.length > 0 && (
                <div style={{ marginBottom: 12 }}>
                  <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-fg-475569)', marginBottom: 5 }}>Which store are you at?</div>
                  <select value={selStore} onChange={e => setSelStore(e.target.value)} style={{ ...inp, marginTop: 0 }}>
                    {!selStore && <option value="">Select store…</option>}
                    {allStores.map(s => <option key={s.code} value={s.code}>{s.label}{stores.includes(s.code) && !needsApproval.includes(s.code) ? '  \u2713' : ''}</option>)}
                  </select>
                  {selStore && (!stores.includes(selStore) || needsApproval.includes(selStore)) && (
                    <div style={{ fontSize: 12, color: 'var(--c-fg-b45309)', marginTop: 5 }}>⚠️ You&apos;re not on the schedule here — your manager will be asked to add you, and you&apos;ll be clocked in from the time you tap.</div>
                  )}
                </div>
              )}
              <button disabled={busy || faceCfgLoading || waitingOnModels} onClick={faceOn && !faceError ? startClockIn : clockInNoFace}
                style={{ ...bigBtn, background: 'var(--c-bg-f5a623)', color: 'var(--c-fg-1e3a5f)', opacity: (faceCfgLoading || waitingOnModels) ? 0.5 : 1 }}>
                {busy ? '…' : 'CLOCK IN'}
              </button>
              <div style={{ fontSize: 12, color: 'var(--c-fg-666666)', textAlign: 'center', marginTop: 8 }}>
                {faceCfgLoading ? 'Checking clock-in settings…'
                  : !faceOn ? 'Clock-in takes a photo for the record — face recognition is off.'
                    : faceError ? 'Face models unavailable — clock-in will capture a selfie only.'
                      : !modelsReady ? 'Loading face recognition…'
                        : registered === false ? 'First time — you’ll register your face (3 quick photos).'
                          : 'Look at the camera to verify.'}
              </div>
            </>
          )
        )}

        {msg && <div style={{ marginTop: 16, padding: 12, borderRadius: 10, background: msg.startsWith('✅') ? 'var(--c-bg-e7f6ec)' : msg.startsWith('⏳') ? 'var(--c-bg-fff7e6)' : 'var(--c-bg-fdeaea)', fontSize: 14, textAlign: 'center' }}>{msg}</div>}

        {/* ⏳ Block-and-hold waiting state (mig 915): the rep tapped in somewhere they're not scheduled.
            No time is accruing — their manager was notified to add them to the schedule, and the status
            poll flips this to "Clocked in" automatically once they do. Never the scary error. */}
        {pendingSched && !status?.clockedIn && (
          <div style={{ marginTop: 12, padding: 14, borderRadius: 10, background: 'var(--c-bg-fff7e6)', border: '1px solid var(--c-bg-f5a623)' }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--c-fg-92400e)' }}>
              ⏳ Waiting for your manager{pendingSched.store_code ? ` · ${pendingSched.store_code}` : ''}
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--c-fg-78350f)', marginTop: 6 }}>
              {pendingSched.message || "You're not scheduled at this location right now. Your manager has been notified to add you to the schedule — once they approve, you'll be clocked in automatically from the time you tapped in."}
            </div>
            {pendingSched.requested_at && (
              <div style={{ fontSize: 11, color: 'var(--c-fg-92400e)', marginTop: 6 }}>You tapped in at {pendingSched.requested_at}. This screen updates by itself — no need to tap again.</div>
            )}
          </div>
        )}

        {/* ⏳ persistent banner: this employee's own time-clock requests awaiting the DM's permission
            (second session after an auto-clock-out, or extra time worked past the scheduled end + grace).
            Shows on BOTH the kiosk here AND the DM's approval board; counts toward hours only once approved. */}
        {Array.isArray(status?.pending_permissions) && status.pending_permissions.length > 0 && (
          <div style={{ marginTop: 12, padding: 12, borderRadius: 10, background: 'var(--c-bg-fff7e6)', border: '1px solid var(--c-bg-f5a623)' }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--c-fg-92400e)' }}>
              ⏳ Pending your DM’s permission ({status.pending_permissions.length})
            </div>
            <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 12, color: 'var(--c-fg-78350f)' }}>
              {status.pending_permissions.slice(0, 5).map((p: any) => (
                <li key={p.id}>
                  {p.kind === 'reclock_in'
                    ? 'Second session after auto clock-out'
                    : `Extra time past your shift${p.extra_minutes ? ` (~${p.extra_minutes} min)` : ''}`}
                  {p.work_date ? ` — ${p.work_date}` : ''}
                </li>
              ))}
            </ul>
            <div style={{ fontSize: 11, color: 'var(--c-fg-92400e)', marginTop: 6 }}>This time counts toward your hours only after your DM approves it.</div>
          </div>
        )}

        {/* ⚠ non-blocking notice: open pending missed-closing items for this employee (never blocks
            the punch that just succeeded — informational only, so they know to go complete it). */}
        {missedClosing && (
          <div style={{ marginTop: 12, padding: 12, borderRadius: 10, background: 'var(--c-bg-fff7e6)', border: '1px solid var(--c-bg-f5a623)' }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--c-fg-92400e)' }}>{missedClosing.message}</div>
            {(missedClosing.items || []).length > 0 && (
              <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 12, color: 'var(--c-fg-78350f)' }}>
                {missedClosing.items.slice(0, 5).map((it: any, i: number) => (
                  <li key={it.id || i}>{it.store_code || 'store'} — {it.incident_date || ''}</li>
                ))}
              </ul>
            )}
            <div style={{ fontSize: 11, color: 'var(--c-fg-92400e)', marginTop: 6 }}>Complete the store closing for these dates to clear this.</div>
          </div>
        )}
        <div style={{ marginTop: 16, fontSize: 12, color: 'var(--c-fg-999999)', textAlign: 'center' }}>
          {gpsRef.current.lat ? 'GPS ✓' : 'GPS off'} · {!faceOn ? 'photo only' : modelsReady ? 'face ✓' : faceError ? 'face ✗' : 'face …'}
        </div>
      </div>

      {/* priority-sell acknowledgment — store has phones in the final % of their pay window (module 095) */}
      {prio && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 60, padding: 16 }}>
          <div style={{ background: 'var(--c-bg-ffffff)', borderRadius: 14, padding: 22, width: '100%', maxWidth: 420, maxHeight: '85vh', overflow: 'auto' }}>
            <div style={{ fontSize: 17, fontWeight: 800, color: 'var(--c-fg-1e3a5f)' }}>📱 Sell these phones today</div>
            <div style={{ fontSize: 13, color: 'var(--c-fg-475569)', margin: '6px 0 12px' }}>
              These devices at <b>{prio.store_code}</b> are near their payment due date. Prioritize selling them today.
            </div>
            <div style={{ border: '1px solid var(--c-bg-e2e8f0)', borderRadius: 10, overflow: 'hidden', marginBottom: 14 }}>
              {(prio.priority || []).map((p: any, i: number) => (
                <div key={i} style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 12px', borderBottom: i < prio.priority.length - 1 ? '1px solid var(--c-bg-f1f5f9)' : 'none', fontSize: 13 }}>
                  <span><b>{p.device_model || '—'}</b> <span style={{ fontFamily: 'monospace', fontSize: 11, color: 'var(--c-fg-64748b)' }}>{p.imei}</span></span>
                  <span style={{ color: 'var(--c-fg-d97706)', fontWeight: 600 }}>due {p.window_end || p.due_date || '—'}</span>
                </div>
              ))}
            </div>
            <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', fontSize: 13, color: 'var(--c-fg-334155)', cursor: 'pointer' }}>
              <input type="checkbox" checked={prioChecked} onChange={e => setPrioChecked(e.target.checked)} style={{ marginTop: 3 }} />
              <span>I will prioritize selling these phones today.</span>
            </label>
            <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
              <button disabled={!prioChecked || busy} onClick={confirmPriorityAck} style={{ ...bigBtn, padding: '12px 0', fontSize: 15, background: prioChecked ? 'var(--c-bg-059669)' : 'var(--c-bg-94a3b8)', color: 'var(--c-fg-ffffff)', opacity: busy ? 0.7 : 1 }}>{busy ? 'Clocking in…' : 'Acknowledge & clock in'}</button>
              <button onClick={() => { setPrio(null); setMsg('') }} style={{ ...bigBtn, padding: '12px 0', fontSize: 15, background: 'var(--c-bg-eeeeee)', color: 'var(--c-fg-333333)', flex: '0 0 90px' }}>Cancel</button>
            </div>
          </div>
        </div>
      )}

      {/* manager override — the employee is at a store they're not scheduled for */}
      {ovr && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 60, padding: 16 }}>
          <div style={{ background: 'var(--c-bg-ffffff)', borderRadius: 14, padding: 22, width: '100%', maxWidth: 380 }}>
            <div style={{ fontSize: 17, fontWeight: 800, color: 'var(--c-fg-1e3a5f)' }}>Manager approval</div>
            <div style={{ fontSize: 13, color: 'var(--c-fg-475569)', margin: '6px 0 14px' }}>
              {empName || 'This employee'} isn&apos;t scheduled at <b>{ovr.store_code}</b> today. A manager can approve — this also adds today&apos;s shift there.
            </div>
            <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-475569)' }}>Manager email</label>
            <input type="email" value={mgr.email} onChange={e => setMgr(m => ({ ...m, email: e.target.value }))} style={inp} placeholder={AUTH_EMAIL_PLACEHOLDER} autoFocus />
            <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-475569)', marginTop: 12, display: 'block' }}>Manager password</label>
            <input type="password" value={mgr.pw} onChange={e => setMgr(m => ({ ...m, pw: e.target.value }))} style={inp} placeholder="••••••••" />
            {mgr.err && <div style={{ color: 'var(--c-fg-dc2626)', fontSize: 13, marginTop: 10 }}>{mgr.err}</div>}
            <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
              <button disabled={mgr.busy} onClick={submitOverride} style={{ ...bigBtn, padding: '12px 0', fontSize: 15, background: 'var(--c-bg-059669)', color: 'var(--c-fg-ffffff)', opacity: mgr.busy ? 0.7 : 1 }}>{mgr.busy ? 'Approving…' : 'Approve & clock in'}</button>
              <button onClick={() => { setOvr(null); setMgr({ email: '', pw: '', busy: false, err: '' }); setMsg('') }} style={{ ...bigBtn, padding: '12px 0', fontSize: 15, background: 'var(--c-bg-eeeeee)', color: 'var(--c-fg-333333)', flex: '0 0 90px' }}>Cancel</button>
            </div>
          </div>
        </div>
      )}

      {/* tabs */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 14, flexWrap: 'wrap' }}>
        {onbLeft !== null && <TabBtn k="onboarding" label="📝 My Onboarding" tab={tab} setTab={setTab} badge={onbLeft} />}
        <TabBtn k="dashboard" label="📊 My Dashboard" tab={tab} setTab={setTab} />
        <TabBtn k="closing" label="🧾 Daily Closing" tab={tab} setTab={setTab} />
        {span?.is_manager && <TabBtn k="team" label="🫂 My Team" tab={tab} setTab={setTab} />}
        <TabBtn k="reports" label="📊 Reports" tab={tab} setTab={setTab} />
        <TabBtn k="helpdesk" label="🎫 Helpdesk" tab={tab} setTab={setTab} badge={hdOpen} />
      </div>

      {tab === 'dashboard' && (dash
        ? <>
            <EmployeeWidgets data={dash} coach={coach} repTargets={repTargets} tierStanding={tierStanding} kpiMetrics={kpiMetrics} />
            <MyChargebacks token={token} />
          </>
        : dashErr
          ? <div className="card" style={{ padding: 18, color: 'var(--text2)', fontSize: 14 }}>{dashErr}</div>
          : <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><div className="spinner" /></div>)}

      {tab === 'closing' && <ClosingSubmitForm defaultEmployeeName={empName || dash?.employee?.name} />}

      {tab === 'team' && <TeamSnapshot period={dash?.period || ''} token={token || undefined} />}

      {tab === 'reports' && <PortalReports />}

      {tab === 'helpdesk' && <PortalHelpdesk email={user?.email || ''} name={empName || dash?.employee?.name || ''} empId={empId} onOpenCount={setHdOpen} />}

      {tab === 'onboarding' && <PortalOnboarding onCount={setOnbLeft} />}
    </div>
  )
}

function TabBtn({ k, label, tab, setTab, badge }:
  { k: 'dashboard' | 'closing' | 'team' | 'reports' | 'helpdesk' | 'onboarding'; label: string; tab: string; setTab: (t: any) => void; badge?: number }) {
  const active = tab === k
  return (
    <button onClick={() => setTab(k)} style={{
      padding: '9px 14px', borderRadius: 9, border: '1px solid var(--border)', cursor: 'pointer',
      fontSize: 14, fontWeight: 600, background: active ? 'var(--c-bg-1e3a5f)' : 'var(--surface)',
      color: active ? 'var(--c-fg-ffffff)' : 'var(--text2)' }}>
      {label}
      {badge ? <span style={{ marginLeft: 6, background: 'var(--c-bg-dc2626)', color: 'var(--c-fg-ffffff)', borderRadius: 10,
        padding: '0 7px', fontSize: 12, fontWeight: 700 }}>{badge}</span> : null}
    </button>
  )
}

function wait(ms: number) { return new Promise(r => setTimeout(r, ms)) }

// Abort a kiosk API call instead of letting it hang forever — a saturated backend otherwise leaves
// the screen frozen/blank with no message (the nightly "blank screen" reports).
function tsig(ms: number): AbortSignal | undefined {
  try { return (AbortSignal as any).timeout?.(ms) } catch { return undefined }
}

// Punch-failure message — reached ONLY for a genuinely non-retryable error (a definitive server
// rejection), because a timeout/network drop is now handled by the durable queue: it's saved locally,
// shown as "syncing…", and retried with a stable client_request_id until the server confirms. So the
// old scary "may NOT have gone through" is gone — if we're here, the server gave a real answer.
function punchErr(e: any, what: string): string {
  const m = String(e?.message || e || '')
  return '❌ ' + (m || `${what} failed`)
}
