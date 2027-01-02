'use client'
import { useState, useEffect, useCallback, useRef } from 'react'
import { api, apiUpload } from '@/lib/client'
import { liveViewVerdict, inputRefusalNotice } from '@/lib/live-view'
import { apiCached, LOOKUP } from '@/lib/cache'
import { WhereAreMyRowsButton } from '../_lib/UploadTracePanel'
import { SweepStatusCell, summarizeSweepRun } from '../_lib/sweepOutcome'
import EntityPicker from '@/components/EntityPicker'
import { WorkflowNext } from '@/components/WorkflowNext'
import SetupNextSteps from '@/components/SetupNextSteps'
import { useReportKinds, suggestRuleFrom } from '@/lib/report-kinds'
import ShowsIn from '@/components/ShowsIn'
import { useReportLabels } from '@/lib/report-labels'
import { posSquash } from '@/lib/carrier-scope'
import { useConnectors } from '@/lib/connectors'
import { SetupNotice } from '@/lib/setupNotice'
import { sourceLabel } from '@/lib/sourceLabels'
import DateField from '@/components/DateField'
import PortalReportEditor from '@/components/commcalc/PortalReportEditor'

// Generic email (IMAP) inbox sweep — sibling of the FTP sweep. Configure a mailbox (host/creds) and
// attachment-filename → upload-type patterns; the backend polls the inbox on a schedule and routes
// each matching attachment to the right parser. For any POS or vendor that EMAILS report files.
//
// WHAT THIS PAGE OFFERS IS COMPUTED, NEVER LISTED (design §7, 2026-09-20). The upload types a rule may
// route to, the rules a new mailbox starts with, the rule suggested for an attachment name, and the
// "Apply the <POS> standard" preset all come from GET /commcalc/report-kinds (lib/report-kinds.ts →
// the one visibility function): the DECLARED POS standard's filename rules (pos_profile, mig 200,
// house row inherited), restricted to the kinds this tenant may upload. No filename pattern, upload-
// type list or POS vendor name lives in this file any more — the owner's Verizon tenant (declared POS
// RQ) was offered another POS's patterns and preset from exactly such a list.
const sel: React.CSSProperties = { padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }
const cell: React.CSSProperties = { padding: '6px 8px', borderTop: '1px solid var(--border)', fontSize: 13 }
const lbl: React.CSSProperties = { fontSize: 12, fontWeight: 600, display: 'block', marginBottom: 2 }

// Processor portals: WHICH portal logins a tenant may add, their labels and hosts, come from the
// CONNECTOR REGISTRY (GET /commcalc/connector-registry → lib/connectors.ts useConnectors, mig 1014) —
// the registry rows that apply to the declared POS / carrier. No processor list, label or URL lives in
// this file (owner 2026-09-21: a tenant that declared RQ was offered another POS's portal connector).
// The POS's own login row is keyed by the DECLARED POS code (GET /report-kinds), as before.

// One-click IMAP presets so a user can add a Gmail/Yahoo/Outlook/etc. mailbox without knowing servers.
const PROVIDERS: Record<string, { label: string; imap_host: string; imap_port: number; use_ssl: boolean; hint?: string }> = {
  custom:  { label: 'Custom / other (enter manually)', imap_host: '', imap_port: 993, use_ssl: true },
  gmail:   { label: 'Gmail / Google Workspace', imap_host: 'imap.gmail.com', imap_port: 993, use_ssl: true, hint: 'Gmail needs an App Password (Google Account → Security → 2-Step Verification → App passwords) — not your normal password. Paste the 16-character code (the displayed spaces are fine, they’re stripped automatically). Username = the full @gmail address.' },
  outlook: { label: 'Outlook / Hotmail / Live / MSN', imap_host: 'outlook.office365.com', imap_port: 993, use_ssl: true, hint: 'Microsoft accounts with 2FA need an App Password (account.microsoft.com → Security → Advanced security options).' },
  yahoo:   { label: 'Yahoo Mail', imap_host: 'imap.mail.yahoo.com', imap_port: 993, use_ssl: true, hint: 'Yahoo requires an App Password (Account Info → Account Security → Generate app password).' },
  aol:     { label: 'AOL Mail', imap_host: 'imap.aol.com', imap_port: 993, use_ssl: true, hint: 'AOL requires an App Password (Account Security → Generate app password).' },
  icloud:  { label: 'iCloud Mail', imap_host: 'imap.mail.me.com', imap_port: 993, use_ssl: true, hint: 'iCloud requires an app-specific password (appleid.apple.com → Sign-In and Security).' },
  zoho:    { label: 'Zoho Mail', imap_host: 'imap.zoho.com', imap_port: 993, use_ssl: true },
  gmx:     { label: 'GMX', imap_host: 'imap.gmx.com', imap_port: 993, use_ssl: true },
}
// Every shape the live page accepts (§COMMCALC-27) — the backend's `_do_input` switch, in one type, so
// the two senders below need no `any` between them.
type LiveInputEvent =
  | { type: 'click' | 'dblclick'; x: number; y: number }
  | { type: 'type'; text: string }
  | { type: 'key'; key: string }
  | { type: 'scroll'; deltaY: number }

// §COMMCALC-27 — how long a keystroke may wait to be batched with the next one. Short enough that a
// pause in typing lands at once, long enough that a password is one round trip rather than a dozen.
const LIVE_TYPE_FLUSH_MS = 70

// §COMMCALC-28 — the frame poll's cadence is a GAP BETWEEN RESPONSES, never a fixed timer rate. A
// `setInterval` fires whether or not the last request came back, so once a poll takes longer than the
// interval (three hops: browser → the page's API route → the API host → the session host) the polls
// overlap and never recover: each one in flight carries a stale `since`, so each is answered with a
// FULL frame of the same paint, and they occupy the browser's per-origin connection budget that the
// operator's own input needs. One response, then the next request.
//
// THE GAP IS A FRAME BUDGET, NOT A TASTE (owner, 2026-11-10: "the browser in browser is not smooth
// it still very laggy"). What one frame costs was MEASURED on a real Chromium screencast of a dense
// report page, gzipped as the API serves it:
//
//     quality 55 @ 1366x900   90 KB on the wire      (what the stream used to send)
//     quality 40 @ 1024x674   40 KB on the wire      (what it sends now)
//
// Delivered frames per second is `1000 / (gap + round trip)`. At a 250ms round trip the old 300ms
// gap gave 1.8/s; at 150ms it gives 2.5/s, and the frames are less than half the bytes, so the
// shorter gap asks no more of the connection than the longer one did. It is safe to shorten because
// the scheduler below times the gap from the moment a response SETTLES, never on a fixed timer, so a
// slow hop still stretches the cadence instead of stacking overlapping polls (§COMMCALC-28).
//
// This is the cheap half of the fix. The expensive half is not paying a round trip per frame at all.
const LIVE_FRAME_GAP_MS = 150    // steady cadence while the operator is idle
const LIVE_FRAME_NUDGE_MS = 90   // right after an input, when the result is about to appear

const providerOf = (host: string) =>
  Object.keys(PROVIDERS).find(k => PROVIDERS[k].imap_host && PROVIDERS[k].imap_host === (host || '')) || 'custom'

/** What `POST /commcalc/data-sources/import` answers (§COMMCALC-83). `cells` is the line quoted
 *  back with the password replaced by its LENGTH — there is no field here that could hold one. */
interface ImportLine { line: number; verdict: 'ready' | 'skipped' | 'unresolved'; reason: string; cells: string[] }
/** The few fields of a stored login this panel reads. (`sources` itself is a long-standing
 *  `any[]`; a new reader of it declares what it actually needs rather than widening further.) */
interface SourceChoice { id: string; processor?: string; store_code?: string; label?: string }
/** What `POST /commcalc/data-sources/declare-reports` answers (§COMMCALC-85). */
interface DeclareLine { login: string; verdict: string; reports?: number; note?: string }
interface DeclareResult {
  ok?: boolean; dry_run?: boolean; filled?: number; overwritten?: number; skipped?: number
  note?: string; logins?: DeclareLine[]
}
interface ImportResult {
  ok?: boolean; dry_run?: boolean
  imported?: number; updated?: number; would_create?: number; would_update?: number
  ready?: number; skipped?: number; unresolved?: number
  note?: string; lines?: ImportLine[]; failed?: { store_code: string; note: string }[]
}

// HOW EACH ARRIVAL STATE IS COLOURED. The states themselves and their words come from the backend
// (`commcalc/report_arrival`, §COMMCALC-107) — this is only the tone, and a state with no tone
// declared renders in the ordinary text colour rather than being dropped.
const STATE_TONE: Record<string, string> = {
  ok: 'var(--green)', partial: 'var(--amber)', superseded: 'var(--text3)', duplicate: 'var(--text3)',
  parse_skip: 'var(--amber)', refused: 'var(--amber)', error: 'var(--red)', unknown: 'var(--amber)',
}

export default function EmailImportsPage() {
  // THE REGISTRY (design §7): the declared POS standard's filename rules restricted to the kinds this
  // tenant may upload, the upload types a rule may route to, and the standard the preset applies.
  const kinds = useReportKinds()
  // THE CONNECTOR REGISTRY (mig 1014): the portal connectors this tenant may add a login for.
  const connectors = useConnectors()
  const { term } = useReportLabels()
  const declaredPos = kinds.declaration?.pos?.[0] || ''
  const posWord = term('pos_system', 'POS')
  // A brand-new mailbox starts with the DECLARED POS standard's rules — an empty rules list silently
  // matches NOTHING ("0/0 ingested" with reports sitting in the inbox). A tenant with no declared POS
  // starts with none, and the page says why, rather than another POS's rules.
  const DEFAULT_RULES = kinds.filenameRules
  const examplePattern = DEFAULT_RULES[0]?.pattern || '*Report*Name*'
  const BLANK = { imap_port: 993, use_ssl: true, mailbox: 'INBOX', since_days: 14, patterns: [] as any[], frequency: 'daily', hour: 7 }
  const [cfg, setCfg] = useState<any>({ account: 'default', ...BLANK })
  const [accounts, setAccounts] = useState<any[]>([])
  const [pwd, setPwd] = useState('')
  // The password that opens a password-protected ATTACHMENT (owner 2026-12-07: the weekly carrier
  // invoice arrives as an encrypted zip). A SECOND credential, kept in its own state for the same
  // reason as the mailbox one: write-only, never seeded from the config the API returned, so a
  // re-save cannot blank a secret this screen was never shown.
  const [zipPwd, setZipPwd] = useState('')
  const [test, setTest] = useState<any>(null)
  const [processed, setProcessed] = useState<any[]>([])
  const [health, setHealth] = useState<any>(null)   // per-day ingest health (mig 200)
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const [upPeriod, setUpPeriod] = useState('')   // period for a manual custom-sheet upload (e.g. "August 2026")
  const [upBusy, setUpBusy] = useState('')        // report_key currently uploading
  const [sources, setSources] = useState<any[]>([])
  const [srcReady, setSrcReady] = useState(true)
  const [srcDraft, setSrcDraft] = useState<any>(null)   // add/edit form for a data-source login
  const [srcMsg, setSrcMsg] = useState('')
  // A login just CREATED here (never one edited), so the ONE setup panel (§CORE-99) can hand the
  // operator the guided 'getting a report emailed in' flow for it — the owner's "give a link to set
  // up the email import path". The steps are the flow's own, read through the registry.
  const [addedSource, setAddedSource] = useState('')
  // Bumped by every mailbox action that can change what its setup still needs, so the standing
  // next-steps panel re-reads rather than showing the state before the button was pressed.
  const [mailboxChecked, setMailboxChecked] = useState(0)
  // PASTE-ONCE LOGIN IMPORT (§COMMCALC-83). A per-store portal credential may not travel through a
  // file, a commit or a chat message, so a tenant with 29 stores pastes its block HERE, once, and
  // the backend seals each password as it stores it. The paste never leaves this component.
  const [impOpen, setImpOpen] = useState(false)
  const [impProcessor, setImpProcessor] = useState('')
  const [impPortal, setImpPortal] = useState('')
  const [impText, setImpText] = useState('')
  const [impBusy, setImpBusy] = useState('')
  const [impResult, setImpResult] = useState<ImportResult | null>(null)
  // ONE DECLARATION, EVERY LOGIN ON A CONNECTOR (§COMMCALC-85). The per-store import gave 27 stores
  // their credentials; without a report declaration each one still has nowhere to put a file, and
  // typing the identical thing 27 times is not a configuration step.
  const [decOpen, setDecOpen] = useState(false)
  const [decFrom, setDecFrom] = useState('')
  const [decOverwrite, setDecOverwrite] = useState(false)
  const [decBusy, setDecBusy] = useState('')
  const [decResult, setDecResult] = useState<DeclareResult | null>(null)
  const [proxyTest, setProxyTest] = useState<any>(null) // { proxy, direct, routed_through_proxy, is_us, summary }
  const [proxyBusy, setProxyBusy] = useState(false)
  // 🔧 What the pull saw — the per-report outcome + the portal's own report vocabulary (mig 242).
  const [pullDiag, setPullDiag] = useState<any>(null)

  async function testProxy() {
    const px = (srcDraft?.proxy_url || '').trim()
    if (!px) { setProxyTest({ summary: 'Enter a proxy URL first (http://user:pass@host:port).' }); return }
    setProxyBusy(true); setProxyTest(null)
    try {
      const r = await api('/api/v1/commcalc/data-source/test-proxy', { method: 'POST', body: JSON.stringify({ proxy_url: px }) })
      setProxyTest(r)
    } catch (e: any) { setProxyTest({ summary: '❌ ' + (e?.message || e) }) }
    finally { setProxyBusy(false) }
  }
  const [carriers, setCarriers] = useState<any[]>([])
  const [distributors, setDistributors] = useState<any[]>([])
  const [twoFa, setTwoFa] = useState<any>(null)     // { source, hint } while a 2FA code is needed
  const [code, setCode] = useState('')
  const [authBusy, setAuthBusy] = useState('')
  const [shotView, setShotView] = useState<any>(null)   // { label, loading, src, at, note } — last login screenshot
  // WHICH REPORTS THIS LOGIN PULLS (index §COMMCALC-48). The declaration is config, not code, so it
  // needs a screen: without one it could only be written in SQL, which is what the owner objected to
  // on 2026-10-29. The editor reads and writes the same two columns the pull itself reads.
  // typed, not `any`: the editor needs exactly three facts off the row, and the lint ratchet may
  // only shrink — a new `any` here would re-pin this page's debt upward by one
  const [reportsFor, setReportsFor] = useState<
    { id: string; label?: string | null; username?: string | null; processor?: string | null } | null>(null)
  const [live, setLive] = useState<any>(null)           // { source } while the 🔴 Live-login modal is open
  const [liveState, setLiveState] = useState<any>(null) // { phase, message, shot, seq } — driven by the ~300ms frame poll
  const [liveCode, setLiveCode] = useState('')
  const [liveBusy, setLiveBusy] = useState(false)
  const [liveFocused, setLiveFocused] = useState(false) // true while the live view has keyboard focus (drives the focus ring)
  const liveSeqRef = useRef(0)                           // last frame seq we've shown — sent as ?since= so we only fetch a NEW JPEG
  const liveViewRef = useRef<HTMLDivElement | null>(null) // the focusable live-view container (keyboard + wheel target)
  const wheelTsRef = useRef(0)                           // throttle stamp so a scroll gesture doesn't flood the input queue
  // §COMMCALC-27 — typing used to be ONE awaited POST per character, so a 12-character password was 12
  // sequential round trips (each crossing the §41 forwarder) before the first letter appeared. Keystrokes
  // are buffered here and flushed as ONE `type` event; the chain keeps every event in the order typed.
  const pendingTextRef = useRef('')                      // characters typed but not yet sent
  const flushTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const sendChainRef = useRef<Promise<void>>(Promise.resolve())
  // §COMMCALC-28 — the frame poll's own state. `frameBusyRef` is THE one reader of "a frame request is
  // already in flight": nothing else may issue one, so at most ONE is ever outstanding. `frameSoonRef`
  // records a nudge that arrived while one was in flight, so it is honoured once that one settles
  // instead of becoming a second parallel request.
  const frameBusyRef = useRef(false)
  const frameSoonRef = useRef(false)
  const frameTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const frameOpenRef = useRef(false)                     // false once the modal closes — stops the loop
  // §COMMCALC-106 — has this view ever shown a frame? It is what tells "the session ENDED" from "the
  // session has not started yet", and the two must not share one reading.
  const liveSeenFrameRef = useRef(false)
  const [liveEnded, setLiveEnded] = useState<string | null>(null)
  const [liveRefused, setLiveRefused] = useState<string | null>(null)
  const [customTypes, setCustomTypes] = useState<any[]>([])   // self-serve custom sheets (mig 099)
  const [newSheet, setNewSheet] = useState('')
  const [viewer, setViewer] = useState<any>(null)             // { report_key, label } while viewing data
  const [viewData, setViewData] = useState<any>(null)
  const [mapper, setMapper] = useState<any>(null)             // { report_key, label } while mapping to a dataset
  const [mapData, setMapData] = useState<any>(null)           // binding + detected columns + suggestions + datasets
  const [mapBusy, setMapBusy] = useState('')

  // Load all of the tenant's mailboxes (multi-mailbox = mig 075); keep or select one in the editor.
  const refresh = useCallback((keepAccount?: string) => {
    // Every reload of a mailbox is a moment its setup answer may have changed — a save, a run, a
    // switch. One bump here rather than one at each call site, so a new action cannot forget it.
    setMailboxChecked(n => n + 1)
    api('/api/v1/commcalc/email-sweep/accounts').then((r: any) => {
      const list: any[] = r.accounts || []
      setAccounts(list)
      setCfg((cur: any) => {
        const want = keepAccount ?? cur?.account
        const found = list.find(a => a.account === want) || list[0]
        return found ? { ...found, patterns: found.patterns || [] } : cur
      })
    }).catch(() => {
      api('/api/v1/commcalc/email-sweep/config').then((c: any) => setCfg({ ...c, patterns: c.patterns || [] })).catch(() => {})
    })
    api('/api/v1/commcalc/email-sweep/processed').then((p: any) => setProcessed(p || [])).catch(() => {})
    api('/api/v1/commcalc/data-sources').then((r: any) => { setSources(r.sources || []); setSrcReady(r.ready !== false) }).catch(() => {})
    apiCached('/api/v1/commcalc/carriers', LOOKUP).then((r: any) => setCarriers(r || [])).catch(() => {})
    api('/api/v1/commcalc/distributors').then((r: any) => setDistributors(Array.isArray(r) ? r : (r?.distributors || []))).catch(() => {})
    api('/api/v1/commcalc/custom-import-types').then((r: any) => setCustomTypes(Array.isArray(r) ? r : [])).catch(() => {})
  }, [])
  useEffect(() => { refresh() }, [refresh])

  // Per-day ingest health for the selected mailbox — reloads when the mailbox or its import history changes.
  useEffect(() => {
    const acct = cfg.account || 'default'
    api(`/api/v1/commcalc/email-sweep/ingest-health?account=${encodeURIComponent(acct)}&days=14`)
      .then((r: any) => setHealth(r)).catch(() => setHealth(null))
  }, [cfg.account, processed])

  const set = (patch: any) => setCfg((c: any) => ({ ...c, ...patch }))
  const setPat = (i: number, patch: any) => setCfg((c: any) => ({ ...c, patterns: c.patterns.map((p: any, j: number) => j === i ? { ...p, ...patch } : p) }))
  const addPat = () => setCfg((c: any) => ({ ...c, patterns: [...(c.patterns || []), { pattern: '', upload_type: kinds.uploadTypes[0] || '', note: '' }] }))
  const delPat = (i: number) => setCfg((c: any) => ({ ...c, patterns: c.patterns.filter((_: any, j: number) => j !== i) }))
  const knownTypeKeys = new Set([...kinds.uploadTypes, ...customTypes.map((c: any) => c.report_key)])

  const body = () => ({ ...cfg, password: pwd || undefined,
                        archive_password: zipPwd || undefined })

  // Live-login low-latency frame poll: hit /live-login/frame?since=<seq> (~300ms). The backend returns a
  // NEW JPEG only when its frame seq advanced past `since` (else a tiny unchanged payload) — so we swap the
  // <img> only on a real frame change while phase/message stay fresh every tick. Coalesces the CDP screencast
  // (or the ~300ms screenshot fallback) the worker pumps into one cheap poll.
  const refreshFrame = useCallback(async () => {
    const id = live?.source?.id
    if (!id) return
    try {
      const r: any = await api(`/api/v1/commcalc/data-sources/${id}/live-login/frame?since=${liveSeqRef.current}`)
      // §COMMCALC-106 — `{phase:'idle', shot:null}` means TWO things: not started YET, and ENDED.
      // The difference is whether this view has ever shown a frame, which it already knows. Read as
      // "not yet", a dead session keeps its last screenshot on screen and eats every click in
      // silence — 132 refused clicks on 2026-12-07, which the owner could only read as bad aim.
      const verdict = liveViewVerdict(r, liveSeenFrameRef.current)
      if (verdict.state === 'ended') {
        liveSeenFrameRef.current = false            // one notice per session, not one per poll
        frameOpenRef.current = false                // the session is gone: stop asking
        setLiveEnded(verdict.notice)
        return
      }
      if (verdict.state === 'starting') return      // keep the local 'starting' state, don't flash idle
      setLiveEnded(null)                            // a live session clears a previous one's notice
      liveSeqRef.current = r.seq ?? liveSeqRef.current
      setLiveState((p: any) => {
        const next: any = { ...(p || {}), phase: r.phase, message: r.message, seq: r.seq,
          // §COMMCALC-31 — the step in flight + frame age, read from the backend's one home on every
          // tick (it rides the unchanged payload too, so it moves even when no new frame arrived).
          activity: r.activity ?? (p || {}).activity }
        if (r.changed && r.shot) next.shot = r.shot   // only replace the frame when a newer one actually arrived
        if (next.shot) liveSeenFrameRef.current = true  // §COMMCALC-106 — the fact that tells 'ended' from 'starting'
        return next
      })
    } catch { /* keep the last frame on a transient poll error */ }
  }, [live?.source?.id])

  // THE one scheduler for the frame poll (§COMMCALC-28). It issues a request only when none is in
  // flight, and the next request is scheduled from the moment the last one SETTLED — so a slow hop
  // slows the cadence instead of stacking requests that compete with the operator's own input. A
  // nudge that arrives mid-flight is remembered and honoured on settle, never sent in parallel.
  const pollFrames = useCallback(async () => {
    if (frameTimerRef.current) { clearTimeout(frameTimerRef.current); frameTimerRef.current = null }
    if (!frameOpenRef.current) return
    if (frameBusyRef.current) { frameSoonRef.current = true; return }
    frameBusyRef.current = true
    try {
      await refreshFrame()
    } finally {
      frameBusyRef.current = false
      if (frameOpenRef.current) {
        const soon = frameSoonRef.current
        frameSoonRef.current = false
        frameTimerRef.current = setTimeout(() => { pollFrames() }, soon ? LIVE_FRAME_NUDGE_MS : LIVE_FRAME_GAP_MS)
      }
    }
  }, [refreshFrame])

  useEffect(() => {
    const id = live?.source?.id
    if (!id) { frameOpenRef.current = false; return }
    liveSeqRef.current = 0
    frameOpenRef.current = true
    frameSoonRef.current = false
    liveSeenFrameRef.current = false
    pollFrames()
    return () => {
      frameOpenRef.current = false
      if (frameTimerRef.current) { clearTimeout(frameTimerRef.current); frameTimerRef.current = null }
    }
  }, [live?.source?.id, pollFrames])

  function pickAccount(acct: string) {
    const a = accounts.find(x => x.account === acct)
    if (a) { setCfg({ ...a, patterns: a.patterns || [] }); setPwd(''); setZipPwd(''); setTest(null); setMsg('') }
  }
  function addMailbox() {
    const key = (prompt('Short key for the new mailbox (letters/numbers, e.g. "total"):', '') || '').trim().toLowerCase().replace(/[^a-z0-9_]/g, '')
    if (!key) return
    if (accounts.some(a => a.account === key)) { setMsg('That mailbox key already exists — pick it from the list.'); return }
    setPwd(''); setZipPwd(''); setTest(null); setMsg('New mailbox — fill in the details and Save.')
    setCfg({ account: key, label: '', ...BLANK, patterns: [...DEFAULT_RULES], enabled: false })
  }
  async function delMailbox() {
    if (!cfg.account || cfg.account === 'default') return
    if (!confirm(`Delete mailbox "${cfg.label || cfg.account}" and its import history?`)) return
    try { await api(`/api/v1/commcalc/email-sweep/account/${encodeURIComponent(cfg.account)}`, { method: 'DELETE' }); setMsg('🗑️ Deleted.'); refresh('default') }
    catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
  }

  async function save(acknowledge = false) {
    setBusy('save')
    try {
      const payload = acknowledge ? { ...body(), acknowledge_cross_org: true } : body()
      const r: any = await api('/api/v1/commcalc/email-sweep/config', { method: 'PUT', body: JSON.stringify(payload) })
      // MISFILE GUARD: the backend refuses to persist an ENABLED save when the same address is already
      // enabled under another tenant (both would ingest the same inbox). Confirm-to-override.
      if (r && r.ok === false && r.warning === 'cross_org_mailbox') {
        const others = (r.conflicts || []).map((c: any) => c.label || c.account || c.org_id).join(', ')
        if (confirm(`⚠️ MISFILE RISK\n\n${r.message}\n\nAlready enabled under: ${others}\n\nSave anyway? Both tenants will then ingest this inbox.`)) { setBusy(''); return save(true) }
        setMsg('⚠️ Not saved — this mailbox is enabled under another tenant (cross-tenant misfile risk).'); return
      }
      setPwd(''); setZipPwd(''); setMsg(r?.warning === 'cross_org_mailbox' ? '✅ Saved · ⚠️ note: this address is also configured under another tenant.' : '✅ Saved.'); refresh(r.account || cfg.account)
    }
    catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setBusy('') }
  }

  // One-click: bring this mailbox's filename rules + schedule to the DECLARED POS's standard (mig 200,
  // the house row inherited). Strictly additive on the backend — adds any missing standard rule, fills
  // blank defaults, seeds the report registry; never clobbers creds or an existing rule. The tenant
  // still enters host + password. Which POS: the registry's `standard`, never a name in this file.
  async function applyStandard() {
    const pk = kinds.standard?.pos_key
    if (!pk || kinds.standard?.source === 'none') { setMsg(`❌ No filename standard is defined for your ${posWord} yet.`); return }
    setBusy('apply')
    try {
      const r: any = await api(`/api/v1/commcalc/pos-profiles/${encodeURIComponent(pk)}/apply?account=${encodeURIComponent(cfg.account || 'default')}`, { method: 'POST', body: '{}' })
      setMsg(r?.ok
        ? `✅ Applied the ${posWord} standard — ${r.rules_added} rule(s) added (${r.rules_total} total)${r.reports_seeded ? `, ${r.reports_seeded} report(s) registered` : ''}.${r.needs_credentials ? ' Now enter the IMAP host + password below and enable it.' : ''}`
        : `❌ ${r?.error || 'could not apply the standard profile'}`)
      refresh(cfg.account)
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setBusy('') }
  }
  async function testConn() {
    setBusy('test'); setTest(null)
    try {
      const r: any = await api('/api/v1/commcalc/email-sweep/test', { method: 'POST', body: JSON.stringify(body()) }); setTest(r)
      if (!(cfg.patterns || []).some((p: any) => (p.pattern || '').trim())) setMsg(`⚠️ Connected (${r.count} message(s)) — but NO filename rules are configured below, so nothing will ever import. Add a rule like ${examplePattern}, then Save.`)
      else if (r.count > 0 && r.matched_attachments === 0) setMsg(`⚠️ Connected — ${r.count} message(s) found but 0 attachments match your rules. Check the attachment names listed below and adjust the rule patterns.`)
      else setMsg(`✅ Connected — ${r.count} recent message(s), ${r.matched_attachments} matching attachment(s).`)
    }
    catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setBusy('') }
  }
  async function runNow() {
    setBusy('run')
    try {
      const r: any = await api(`/api/v1/commcalc/email-sweep/run-now?account=${encodeURIComponent(cfg.account || 'default')}`, { method: 'POST', body: '{}' })
      // The sweep now runs in the BACKGROUND (a full mailbox sweep can outlast a request timeout — the old
      // inline await surfaced as a spurious "Failed to fetch"). Show it started and poll the processed list
      // as reports import; the user can leave the page.
      if (r?.started) {
        setMsg('⏳ ' + (r.message || 'Sweep started — running in the background; the list below updates as reports import.'))
        ;[2500, 5000, 9000, 15000, 25000].forEach((ms) => setTimeout(() => refresh(cfg.account), ms))
        return
      }
      const guardSkips = (r.files || []).filter((f: any) => f.status === 'skipped' && String(f.skipped || '').startsWith('price_guard'))
      // A PARTIAL price-guard ingest comes back status='ok' (rows saved) with skipped='price_guard_partial'.
      const partials = (r.files || []).filter((f: any) => f.skipped === 'price_guard_partial')
      // Everything else worth saying — 0-row refusals with their reason, files read but carrying no
      // ingestable rows (`empty`), types with no importer (`ignored`), errors, download failures,
      // retries, and a failure to record the sweep's OWN history row. Shared with the FTP page so the
      // two sweeps report identically.
      const extra = summarizeSweepRun(r)
      const partNote = partials.length ? ` · ⚠️ ${partials.length} partial (ingested fresh day(s), kept existing data for degraded day(s))` : ''
      setMsg(!r.ok ? `❌ ${r.error}`
        : r.ingested > 0 ? `✅ Ingested ${r.ingested} attachment(s).${extra ? ' · ' + extra : ''}${partNote}`
        : guardSkips.length ? `⚠️ 0 ingested — ${guardSkips.length} file(s) refused by the price guard: a degraded/price-less export arrived and the fuller data already stored for that day was kept. Re-send the full "Sales Transaction Details" (with Ext Price + GP). · ${extra}`
        : extra ? `⚠️ 0 ingested — ${extra}`
        : !(cfg.patterns || []).some((p: any) => (p.pattern || '').trim())
          ? '⚠️ 0 ingested — this mailbox has NO filename rules, so nothing can match. Add the rules below and Save.'
          : '⚠️ 0 ingested — nothing new: matched files already imported OK (errored/refused ones auto-retry), or none match your rules. Use Test connection to see the attachment names + which rule they hit.')
      refresh(cfg.account)
    }
    catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setBusy('') }
  }

  // Suggest a filename rule from an attachment name — FROM THE REGISTRY'S RULES (the declared POS
  // standard, restricted to the kinds this tenant may upload), else a glob from the distinctive
  // tokens with no upload type: the person picks one; the page never guesses a type it may not offer.
  function suggestRule(name: string): { pattern: string; upload_type: string; matched: boolean } {
    return suggestRuleFrom(name, kinds.filenameRules)
  }
  async function addRuleFor(name: string) {
    const s = suggestRule(name)
    const next = [...(cfg.patterns || []), { pattern: s.pattern, upload_type: s.upload_type, note: 'added from Test connection' }]
    setCfg((c: any) => ({ ...c, patterns: next }))
    setBusy('save')
    try {
      await api('/api/v1/commcalc/email-sweep/config', { method: 'PUT', body: JSON.stringify({ ...body(), patterns: next }) })
      const r: any = await api('/api/v1/commcalc/email-sweep/test', { method: 'POST', body: JSON.stringify({ ...body(), patterns: next }) })
      setTest(r)
      setMsg(s.upload_type
        ? `✅ Rule added: ${s.pattern} → ${s.upload_type}. ${r.matched_attachments || 0} attachment(s) now match — click “Run now” to import.`
        : `✅ Rule added: ${s.pattern} — no standard rule matched this name, so pick what it routes to in the table above, then Save.`)
    } catch (e: any) { setMsg('Could not add rule: ' + (e?.message || e)) }
    finally { setBusy('') }
  }

  // Self-serve custom sheets (mig 099): add a report by name, then route a filename pattern to its key.
  const reloadCustom = () => api('/api/v1/commcalc/custom-import-types').then((r: any) => setCustomTypes(Array.isArray(r) ? r : [])).catch(() => {})
  async function addCustomSheet() {
    const label = newSheet.trim()
    if (!label) return
    try {
      const r: any = await api('/api/v1/commcalc/custom-import-types', { method: 'POST', body: JSON.stringify({ label }) })
      setNewSheet(''); await reloadCustom()
      setMsg(`✅ Added custom sheet "${r.label}" (key: ${r.report_key}). It will auto-import on the next sweep — then click 🔗 Map to report to wire it into a standard report.`)
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
  }
  async function delCustomSheet(rk: string, label: string) {
    if (!confirm(`Remove custom sheet "${label}"? (Imported data is kept unless you also purge it.)`)) return
    const purge = confirm('Also DELETE all captured rows for this sheet?\n\nOK = delete the data too · Cancel = keep the data')
    try {
      await api(`/api/v1/commcalc/custom-import-types/${encodeURIComponent(rk)}?purge=${purge}`, { method: 'DELETE' })
      await reloadCustom()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
  }
  async function openViewer(c: any) {
    setViewer(c); setViewData(null)
    try { const r: any = await api(`/api/v1/commcalc/custom-import/${encodeURIComponent(c.report_key)}`); setViewData(r) }
    catch (e: any) { setViewData({ error: e?.message || String(e) }) }
  }
  // Map a custom sheet to a standard dataset — reads the header (captured or auto-read from the mailbox) and
  // pre-fills a source-column → canonical-field mapping. Saving wires the backend with NO developer/resolver.
  async function openMapper(c: any, ds = '') {
    setMapper(c); if (!ds) setMapData(null); setMapBusy('load')
    try {
      const q = ds ? `?target_dataset=${encodeURIComponent(ds)}` : ''
      const r: any = await api(`/api/v1/commcalc/custom-import-types/${encodeURIComponent(c.report_key)}/binding${q}`)
      // Seed the editable rule map from existing rules, else from the suggestions (highest-confidence first).
      const rules: Record<string, string> = {}
      for (const rr of (r.rules || [])) rules[rr.target_field] = rr.source_header
      for (const s of (r.suggestions || [])) if (s.suggested_source && !rules[s.target_field]) rules[s.target_field] = s.suggested_source
      setMapData({ ...r, _sel: r.selected_dataset || r.target_dataset || '', _rules: rules })
    } catch (e: any) { setMapData({ error: e?.message || String(e) }) }
    finally { setMapBusy('') }
  }
  function mapSetSource(tf: string, src: string) {
    setMapData((d: any) => ({ ...d, _rules: { ...(d?._rules || {}), [tf]: src } }))
  }
  // Ask for the sample report: read a header + sample rows from an uploaded file (NOT ingested) so the mapping
  // pre-fills from real columns/values even before the file is in the mailbox.
  async function uploadSample(file: File | null | undefined) {
    if (!file || !mapper) return
    setMapBusy('sample')
    try {
      const form = new FormData(); form.append('file', file)
      const ds = (mapData?._sel || '').trim(); if (ds) form.append('target_dataset', ds)
      const r: any = await apiUpload(`/api/v1/commcalc/custom-import-types/${encodeURIComponent(mapper.report_key)}/sample`, form)
      const rules: Record<string, string> = {}
      for (const rr of (r.rules || [])) rules[rr.target_field] = rr.source_header
      for (const s of (r.suggestions || [])) if (s.suggested_source && !rules[s.target_field]) rules[s.target_field] = s.suggested_source
      setMapData({ ...r, _sel: r.selected_dataset || r.target_dataset || '', _rules: rules })
      setMsg(`✅ Read sample "${file.name}" — ${(r.columns || []).length} column(s) detected.`)
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setMapBusy('') }
  }
  async function saveMapping() {
    if (!mapper || !mapData) return
    const ds = (mapData._sel || '').trim()
    const rules = Object.entries(mapData._rules || {})
      .filter(([tf, sh]) => tf && sh)
      .map(([target_field, source_header]) => {
        const f = (mapData.fields || []).find((x: any) => x.target_field === target_field)
        return { target_field, source_header, transform: f?.transform || 'text' }
      })
    setMapBusy('save')
    try {
      const r: any = await api(`/api/v1/commcalc/custom-import-types/${encodeURIComponent(mapper.report_key)}/binding`,
        { method: 'PUT', body: JSON.stringify({ target_dataset: ds, rules }) })
      setMsg(ds
        ? `✅ Mapped "${mapper.label}" → ${ds} (${r.rules_saved} column(s)). Captured rows are flowing into the standard report now.`
        : `✅ Unbound "${mapper.label}" — it stays captured only.`)
      setMapper(null); setMapData(null); await reloadCustom()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setMapBusy('') }
  }
  // Manual upload for a custom sheet — for the MTD file (and daily files) when you don't want to wait for
  // the email sweep. POSTs straight to /upload/<report_key>, the SAME capture the sweep uses, so the row
  // lands in raw_custom_import and the report's dataset (Activations / Bill Payments / Sales by Product)
  // lights up. `period` scopes the capture: a re-upload of the same period REPLACES it (a cumulative MTD export
  // is cumulative, so re-uploading the latest MTD file is correct); leave it blank to capture by filename.
  async function uploadCustom(rk: string, label: string, file: File | null | undefined) {
    if (!file) return
    const per = (upPeriod || '').trim()
    setUpBusy(rk)
    try {
      const form = new FormData(); form.append('file', file)
      const path = `/api/v1/commcalc/upload/${encodeURIComponent(rk)}${per ? `?period=${encodeURIComponent(per)}` : ''}`
      const r: any = await apiUpload(path, form)
      setMsg(`✅ Uploaded "${file.name}" to ${label} — ${r?.saved ?? 0} rows captured${per ? ` for ${per}` : ''}.`)
      await reloadCustom()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setUpBusy('') }
  }

  async function saveSource() {
    if (!srcDraft) return
    setSrcMsg('')
    try {
      // A setting whose migration has not been applied yet is reported by the save, not dropped in
      // silence: showing '✅ Saved.' over a declaration that never landed is how a store code reads
      // as one nobody typed in.
      const wasNew = !(srcDraft as { id?: string }).id
      const sv = (await api('/api/v1/commcalc/data-sources', { method: 'PUT', body: JSON.stringify(srcDraft) })) as { note?: string; id?: string } | null
      setSrcDraft(null); setSrcMsg(sv?.note ? '⚠️ ' + sv.note : '✅ Saved.')
      if (wasNew && sv?.id) setAddedSource(String(sv.id))
      const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || [])
    } catch (e: any) { setSrcMsg('❌ ' + (e?.message || e)) }
  }
  // `dry` reads the paste and reports what WOULD happen without writing — 29 credentials are worth
  // seeing matched first. On a real import the pasted text is CLEARED on success, so the block does
  // not sit in a browser tab behind the operator.
  async function importSources(dry: boolean) {
    setImpBusy(dry ? 'check' : 'import'); setImpResult(null)
    try {
      const r = (await api('/api/v1/commcalc/data-sources/import', {
        method: 'POST',
        body: JSON.stringify({ processor: impProcessor, portal_url: impPortal, text: impText,
                               dry_run: dry }),
      })) as ImportResult
      setImpResult(r)
      if (!dry && ((r?.imported ?? 0) > 0 || (r?.updated ?? 0) > 0)) {
        setImpText('')
        try {
          const l = (await api('/api/v1/commcalc/data-sources')) as { sources?: unknown[] } | null
          setSources(l?.sources || [])
        } catch { /* keep list */ }
      }
    } catch (e: unknown) {
      setImpResult({ ok: false, note: e instanceof Error ? e.message : 'The import failed.' })
    }
    setImpBusy('')
  }

  // The declaration COPIED is a login's own, read back through the editor's endpoint — never a
  // shape typed on this screen. That is what keeps "what is applied" identical to "what one login
  // already has", so an operator can check it on that login and trust all 27.
  async function declareAcross(dry: boolean) {
    const src = sources.find((s: SourceChoice) => s.id === decFrom) as SourceChoice | undefined
    if (!src) return
    setDecBusy(dry ? 'check' : 'apply'); setDecResult(null)
    try {
      const one = (await api(`/api/v1/commcalc/data-sources/${decFrom}/reports`)) as
        { reports?: unknown[]; processor?: string }
      const reports = one?.reports || []
      if (!reports.length) {
        setDecResult({ ok: false, note: 'That login declares no reports yet, so there is nothing to copy. Declare them on it first, then apply them here.' })
        setDecBusy(''); return
      }
      const r = (await api('/api/v1/commcalc/data-sources/declare-reports', {
        method: 'POST',
        body: JSON.stringify({ processor: one?.processor || src.processor, reports,
                               overwrite: decOverwrite, dry_run: dry }),
      })) as DeclareResult
      setDecResult(r)
      if (!dry) {
        try {
          const l = (await api('/api/v1/commcalc/data-sources')) as { sources?: unknown[] }
          setSources(l?.sources || [])
        } catch { /* keep list */ }
      }
    } catch (e: unknown) {
      setDecResult({ ok: false, note: e instanceof Error ? e.message : 'The declaration could not be applied.' })
    }
    setDecBusy('')
  }

  async function delSource(s: any) {
    if (!confirm(`Delete login "${s.label || s.username || s.processor}"?`)) return
    try { await api(`/api/v1/commcalc/data-sources/${s.id}`, { method: 'DELETE' }); const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || []) }
    catch (e: any) { setSrcMsg('❌ ' + (e?.message || e)) }
  }
  // A pull that imported NOTHING is never a ✅. Before 2026-07-27 this rendered
  // "✅ pulled 0 rows across 0 report(s)" — a green tick on a connector that had never delivered a
  // single row, which is exactly what the owner reported as "shows logged in but imports nothing".
  function pullMsg(s: any, r: any) {
    const delivered = r?.delivered !== undefined ? !!r.delivered : Number(r?.rows_ingested || 0) > 0
    const text = r?.status || r?.error || (delivered ? 'Pulled.' : 'Nothing imported.')
    return delivered ? `✅ ${text}` : `⚠️ ${text}`
  }
  // ── PORTAL COOLDOWN (mig 244) ─────────────────────────────────────────────────────────────────
  // Owner report 2026-07-27: VidaPay answered "you have too many requests, and have been temporarily
  // blocked". A HUMAN may still try during a cooldown — but never by accident. The backend returns
  // { blocked:true, requires_confirm:true, warning } instead of acting, and the second, deliberate
  // click re-sends the SAME call with ?confirm=true. Retrying into an active block extends it, which
  // is exactly what happened on the 27th.
  // ── CONNECTOR ROUTE GATE (mig 998, owner directive 2026-09-09) ────────────────────────────────
  // A vendor told us not to use their portal's 2FA/browser login, so that ROUTE is closed by config
  // for every org until it is re-opened. Unlike the cooldown above there is deliberately NO
  // confirm-to-override: a cooldown is a timer, an instruction is not. The page never decides this —
  // it only renders `route_policy`, computed server-side per (org, connector).
  function routeOff(s: any): boolean {
    return !!(s?.route_policy && s.route_policy.allowed === false)
  }
  function routeOffTitle(s: any): string {
    const rp = s?.route_policy || {}
    return [rp.reason, rp.remedy_label ? `Use ${rp.remedy_label} instead.` : ''].filter(Boolean).join(' ')
      || 'Automatic portal login is switched off for this connector.'
  }
  function blockTime(v: any): string {
    if (!v) return 'later'
    try { return new Date(v).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) } catch { return String(v) }
  }
  function confirmBlocked(r: any): boolean {
    const warn = r?.warning || 'The portal has rate-limited us. Another attempt may extend the block.'
    return confirm(`⛔ ${warn}\n\n${r?.block_reason || ''}`.trim())
  }
  // The only fields openTwoFa reads: the row's id (for the modal's own labels, via the spread) and
  // the backend's derived answer. Typed narrowly so the decision cannot start reading auth_status.
  type TwoFaRow = { id?: string; login_code?: { offered?: boolean; why?: string } } & Record<string, unknown>
  // §COMMCALC-111 — THE one decision "may a 2FA code box be opened for this row?" Owner,
  // 2026-12-08 03:33: "keeps asking for 2fa and whne i enter the authenticator code it does not tkae
  // or move ahead". Measured: six POST /login/verify, all 400, against a row whose `pending_state`
  // was NULL — so every code was answered "No login in progress" and discarded. His code was never
  // wrong; the box belonged to a login attempt that did not exist.
  //
  // ONE VALUE, TWO FACTS. `auth_status = 'needs_2fa'` means "a human must sign in". It does NOT mean
  // "a code box will work here" — that needs a PENDING attempt on the blind path, and a pull that
  // discovers a dead session creates none. The backend now attaches the derived answer as
  // `login_code` (it is the only one that can see `pending_state`, a stripped secret), and this is
  // the ONLY place the box is opened, so no caller can go back to reading `needs_2fa` for it.
  //
  // `justStarted` is for the one honest exception: we have this instant called /login/start and the
  // server answered needs_2fa, so the attempt exists even though the row in hand predates it.
  function openTwoFa(row: TwoFaRow, hint: unknown, justStarted = false) {
    if (justStarted || row?.login_code?.offered) { setTwoFa({ source: row, hint }); return }
    setTwoFa(null); setCode('')
    const why = row?.login_code?.why
      || 'no sign-in is in progress on this login, so there is no code to submit'
    setSrcMsg(`🔴 This login needs you to sign in on the LIVE login — ${why}. Press 🔴 Live login on `
              + `this row; the portal asks for its second factor inside that window.`)
  }
  async function runSource(s: any, confirmed = false) {
    setSrcMsg('⏳ Pulling…')
    let zero = false
    let need2fa = false
    try {
      const q = confirmed ? '?confirm=true' : ''
      const r: any = await api(`/api/v1/commcalc/data-sources/${s.id}/run${q}`, { method: 'POST', body: '{}' })
      if (r.blocked && r.requires_confirm) {
        setSrcMsg(`⛔ ${r.error}`)
        try { const l: any = await api('/api/v1/commcalc/data-sources'); setSources(l.sources || []) } catch { /* keep */ }
        if (confirmBlocked(r)) return runSource(s, true)
        return
      }
      // §COMMCALC-111 — decided BELOW, against the row as it is AFTER the pull: a pull that found a
      // dead session has started no attempt, so the box would have nothing to submit against.
      if (r.needs_2fa) { setSrcMsg(`🔒 ${r.error}`); need2fa = true }
      else if (!r.ok) setSrcMsg(`⚠️ ${r.error}`)
      else { setSrcMsg(pullMsg(s, r)); zero = !(r?.delivered !== undefined ? r.delivered : Number(r?.rows_ingested || 0) > 0) }
    } catch (e: any) { setSrcMsg('❌ ' + (e?.message || e)) }
    let fresh = s
    try {
      const r: any = await api('/api/v1/commcalc/data-sources')
      setSources(r.sources || [])
      fresh = (r.sources || []).find((x: { id?: string }) => x.id === s.id) || s
    } catch { /* keep list */ }
    if (need2fa) openTwoFa(fresh, null)
    if (zero) openPullDiag(s)   // 0 rows ⇒ put the WHY on screen without making anyone hunt for it
  }
  // Operator escape hatch: lift a cooldown by hand (import-admin only). Deliberately worded as a last
  // resort — clearing a cooldown and retrying into a LIVE block is what escalated the 27th.
  async function clearBlock(s: any) {
    if (!confirm('Only do this if you KNOW the portal has released us.\n\nIf it is still blocking, the '
      + 'next attempt re-arms the cooldown for LONGER. Lift it anyway?')) return
    try {
      const r: any = await api(`/api/v1/commcalc/data-sources/${s.id}/clear-block`, { method: 'POST', body: '{}' })
      setSrcMsg('✅ ' + (r?.message || 'Cooldown lifted.'))
    } catch (e: any) { setSrcMsg('❌ ' + (e?.message || e)) }
    try { const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || []) } catch { /* keep */ }
  }
  // The durable "what the last pull saw" record (mig 242): every report the pull tried, why each one
  // failed, and the report names this portal's own dropdown offers — the vocabulary to fix Report
  // mapping with. Serves the module's own calibration strategy, which until now had no last mile.
  async function openPullDiag(s: any) {
    setPullDiag({ id: s.id, label: s.label || s.username || s.processor, loading: true })
    try {
      const r: any = await api(`/api/v1/commcalc/data-sources/${s.id}/pull-diagnostic`)
      setPullDiag({ id: s.id, label: s.label || s.username || s.processor, loading: false, ...r })
    } catch (e: any) {
      setPullDiag({ id: s.id, label: s.label || s.username || s.processor, loading: false, note: '❌ ' + (e?.message || e) })
    }
  }
  // Interactive portal login: submit the stored 3 creds → land on the 2FA challenge → the operator
  // enters the code from their email/SMS → the authenticated session is saved for scheduled pulls.
  async function startLogin(s: any, confirmed = false) {
    setAuthBusy(s.id); setSrcMsg('🔐 Signing in…'); setCode('')
    try {
      const q = confirmed ? '?confirm=true' : ''
      const r: any = await api(`/api/v1/commcalc/data-sources/${s.id}/login/start${q}`, { method: 'POST', body: '{}' })
      if (r.blocked && r.requires_confirm) {
        setSrcMsg(`⛔ ${r.error}`); setAuthBusy('')
        if (confirmBlocked(r)) return startLogin(s, true)
        return
      }
      if (r.status === 'authenticated') { setSrcMsg('✅ ' + r.message); setTwoFa(null); setAuthBusy('') }
      else if (r.status === 'needs_2fa') { setSrcMsg('📩 ' + r.message); openTwoFa(s, r.two_fa_hint, true); setAuthBusy('') }
      else { setSrcMsg('⏳ ' + (r.message || 'Logging in…')); pollLogin(s.id) }   // 'authenticating' → poll the row
    } catch (e: any) { setSrcMsg('❌ ' + (e?.message || e)); setTwoFa(null); setAuthBusy('') }
    try { const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || []) } catch { /* keep */ }
  }
  // The login runs in the background (Playwright through the proxy is slow); poll the row until it flips.
  async function pollLogin(id: string) {
    for (let i = 0; i < 40; i++) {           // ~2 min (40 × 3s)
      await new Promise(res => setTimeout(res, 3000))
      let row: any
      try { const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || []); row = (r.sources || []).find((x: any) => x.id === id) } catch { continue }
      if (!row) continue
      const st = row.auth_status
      if (st === 'needs_2fa') { setSrcMsg('📩 ' + (row.auth_message || 'Enter your 2FA code.')); openTwoFa(row, row.two_fa_hint); setAuthBusy(''); return }
      if (st === 'authenticated') { setSrcMsg('✅ ' + (row.auth_message || 'Logged in — session saved.')); setTwoFa(null); setAuthBusy(''); return }
      if (st === 'error') { setSrcMsg('❌ ' + (row.auth_message || 'Login failed.')); setTwoFa(null); setAuthBusy(''); return }
    }
    setSrcMsg('⌛ Still logging in — give it a moment and refresh; the proxy may be slow.'); setAuthBusy('')
  }
  async function verify2fa() {
    if (!twoFa || !code.trim()) return
    setAuthBusy('verify'); setSrcMsg('🔐 Verifying code…')
    try {
      const r: any = await api(`/api/v1/commcalc/data-sources/${twoFa.source.id}/login/verify`, { method: 'POST', body: JSON.stringify({ code: code.trim() }) })
      setSrcMsg('✅ ' + r.message); setTwoFa(null); setCode('')
    } catch (e: any) { setSrcMsg('❌ ' + (e?.message || e)) }
    finally { setAuthBusy(''); try { const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || []) } catch { /* keep */ } }
  }
  // "What did the headless browser SEE?" — the backend stores a JPEG of the last page the Playwright
  // login landed on (2FA challenge / bot-wall / portal error). Visual debugging beats text diagnostics.
  async function openShot(s: any) {
    const label = s?.label || s?.username || s?.processor || 'login'
    setShotView({ label, loading: true })
    try {
      const r: any = await api(`/api/v1/commcalc/data-sources/${s.id}/login/screenshot`)
      setShotView({ label, loading: false, src: r?.shot || null, at: r?.at || null, note: r?.note || null, id: s.id })
    } catch (e: any) { setShotView({ label, loading: false, src: null, note: '❌ ' + (e?.message || e), id: s.id }) }
  }
  // 🔴 Live login: ONE persistent browser stays open from login through code entry, so the 2FA code is
  // sent ONCE and the operator's code goes into the SAME live page (fixes the "code sent twice" resend).
  // The operator watches a live screenshot stream and submits / resends / cancels against that session.
  async function startLive(s: any, confirmed = false) {
    liveSeqRef.current = 0
    setLive({ source: s }); setLiveCode(''); setLiveBusy(true)
    setLiveState({ phase: 'starting', message: 'Starting the live session…', shot: null, seq: 0 })
    try {
      const q = confirmed ? '?confirm=true' : ''
      const r: any = await api(`/api/v1/commcalc/data-sources/${s.id}/live-login/start${q}`, { method: 'POST', body: '{}' })
      if (r?.blocked && r?.requires_confirm) {
        // Do NOT start a browser yet: close the modal, warn, and let a SECOND deliberate click through.
        setLive(null); setLiveState(null); setLiveBusy(false); setSrcMsg(`⛔ ${r.error}`)
        try { const l: any = await api('/api/v1/commcalc/data-sources'); setSources(l.sources || []) } catch { /* keep */ }
        if (confirmBlocked(r)) return startLive(s, true)
        return
      }
      if (r?.blocked) setSrcMsg('⛔ ' + (r?.message || 'The portal has blocked us — the automatic pull is suppressed.'))
    }
    catch (e: any) { setLiveState({ phase: 'error', message: '❌ ' + (e?.message || e), shot: null }) }
    finally { setLiveBusy(false) }
  }
  async function submitLive() {
    if (!live?.source?.id || !liveCode.trim()) return
    setLiveBusy(true)
    try { await api(`/api/v1/commcalc/data-sources/${live.source.id}/live-login/submit`, { method: 'POST', body: JSON.stringify({ code: liveCode.trim() }) }); setLiveCode('') }
    catch (e: any) { setLiveState((p: any) => ({ ...(p || {}), message: '❌ ' + (e?.message || e) })) }
    finally { setLiveBusy(false) }
  }
  // AUTHENTICATOR-APP CODE (mig 955). Shown ONLY when this login has a TOTP secret configured — i.e.
  // the owner enrolled this portal account in an authenticator app and gave us the same shared secret.
  // The backend computes the code that app would show and submits it into the SAME live page. An
  // SMS/email code has no such button and never will: those are read off a phone and typed above.
  async function submitTotp() {
    if (!live?.source?.id) return
    setLiveBusy(true)
    try {
      const r: any = await api(`/api/v1/commcalc/data-sources/${live.source.id}/live-login/submit-totp`, { method: 'POST', body: '{}' })
      setLiveState((p: any) => ({ ...(p || {}), message: `🔑 Authenticator code submitted (valid ${r?.valid_for ?? '?'}s).` }))
    }
    catch (e: any) { setLiveState((p: any) => ({ ...(p || {}), message: '❌ ' + (e?.message || e) })) }
    finally { setLiveBusy(false) }
  }
  async function resendLive() {
    if (!live?.source?.id) return
    try { await api(`/api/v1/commcalc/data-sources/${live.source.id}/live-login/resend`, { method: 'POST', body: '{}' }) } catch { /* the state poll shows the outcome */ }
  }
  // ── Human-driven live view: forward raw input to the SAME live page (high-priority /input queue). ──
  // The first input pauses the backend's auto-drive for the rest of pre-auth (the human wins). All coords
  // are NORMALIZED (0..1 of the streamed image) — the backend multiplies by the live viewport (DPR-proof).
  async function sendInput(ev: LiveInputEvent) {
    const id = live?.source?.id
    if (!id) return
    // §COMMCALC-106 — a refused input is REPORTED. This used to swallow it with "the frame poll shows
    // the outcome", and the frame poll did not: 132 of 134 of the owner's clicks were answered 400
    // ("No live session running") and the screen never said so.
    try {
      await api(`/api/v1/commcalc/data-sources/${id}/live-login/input`, { method: 'POST', body: JSON.stringify(ev) })
      setLiveRefused(null)
    } catch (e: unknown) { setLiveRefused(inputRefusalNotice(e)) }
  }
  // THE one ordered path to the live page (§COMMCALC-27). Every event goes through this chain, so a
  // flushed password can never land behind the Enter that submits it, and the keyboard handler never
  // blocks the UI on a round trip.
  function enqueueSend(ev: LiveInputEvent) {
    sendChainRef.current = sendChainRef.current.then(() => sendInput(ev)).catch(() => { /* frames show it */ })
    return sendChainRef.current
  }
  // Send whatever has been typed but not yet forwarded. Called before ANY other event (click, named key,
  // scroll, submit, close) so ordering is preserved, and on a short timer so a pause in typing lands.
  function flushText() {
    if (flushTimerRef.current) { clearTimeout(flushTimerRef.current); flushTimerRef.current = null }
    const text = pendingTextRef.current
    if (!text) return sendChainRef.current
    pendingTextRef.current = ''
    return enqueueSend({ type: 'type', text })
  }
  // Right after an input, ask for the next frame PROMPTLY so the result appears without waiting out the
  // idle gap (§COMMCALC-28). This used to fan out three independent timers per input, each calling the
  // poll directly — so a burst of clicks left a dozen overlapping frame requests in the connection
  // queue ahead of the operator's next keystroke. It now asks the ONE scheduler to come back sooner.
  function nudgeFrames() {
    frameSoonRef.current = true
    if (!frameBusyRef.current) {
      if (frameTimerRef.current) { clearTimeout(frameTimerRef.current); frameTimerRef.current = null }
      frameTimerRef.current = setTimeout(() => { pollFrames() }, LIVE_FRAME_NUDGE_MS)
    }
  }
  function normXY(e: React.MouseEvent<HTMLImageElement>) {
    const r = e.currentTarget.getBoundingClientRect()
    return {
      x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)),
      y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)),
    }
  }
  async function clickLive(e: React.MouseEvent<HTMLImageElement>) {
    if (!live?.source?.id) return
    liveViewRef.current?.focus()          // so subsequent typing/scroll lands in the live view
    const { x, y } = normXY(e)
    flushText()                           // anything typed goes first, in order (§COMMCALC-27)
    await enqueueSend({ type: 'click', x, y }); nudgeFrames()
  }
  async function dblClickLive(e: React.MouseEvent<HTMLImageElement>) {
    if (!live?.source?.id) return
    liveViewRef.current?.focus()
    const { x, y } = normXY(e)
    flushText()
    await enqueueSend({ type: 'dblclick', x, y }); nudgeFrames()
  }
  // Keyboard: while the live view is focused, printable chars → type; named/combo keys → key press
  // (Enter/Backspace/Tab/Arrow*/Escape/Delete etc. map 1:1 to Playwright key names; modifiers form a combo).
  async function keyLive(e: React.KeyboardEvent) {
    if (!live?.source?.id) return
    const k = e.key
    if (['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'Dead', 'Process', 'Unidentified'].includes(k)) return
    e.preventDefault()
    if (k.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      // Buffer and return — do NOT await a round trip per character (§COMMCALC-27). The timer flushes
      // the moment typing pauses, and any other event flushes first, so order is never lost.
      pendingTextRef.current += k
      if (flushTimerRef.current) clearTimeout(flushTimerRef.current)
      flushTimerRef.current = setTimeout(() => { flushText(); nudgeFrames() }, LIVE_TYPE_FLUSH_MS)
      return
    } else {
      flushText()                         // the typed text precedes the key that acts on it
      const mods = [e.ctrlKey && 'Control', e.altKey && 'Alt', e.metaKey && 'Meta'].filter(Boolean) as string[]
      const key = k.length === 1 ? k.toUpperCase() : k
      await enqueueSend({ type: 'key', key: mods.length ? [...mods, key].join('+') : key })
    }
    nudgeFrames()
  }
  // Scroll: forward the wheel delta (throttled) so the human can reach off-screen portal controls.
  function wheelLive(e: React.WheelEvent) {
    if (!live?.source?.id) return
    const now = Date.now()
    if (now - wheelTsRef.current < 110) return
    wheelTsRef.current = now
    flushText()
    enqueueSend({ type: 'scroll', deltaY: e.deltaY }); nudgeFrames()
  }
  async function closeLive(cancel = true) {
    const id = live?.source?.id
    // WHETHER THIS SESSION IS SIGNED IN IS THE SESSION'S OWN ANSWER, published by /live-login/state
    // as `signed_in` (backend one home: LiveLoginSession.signed_in over _SIGNED_IN_PHASES). This used
    // to compare the phase to the single word 'authenticated', but signing in immediately starts the
    // post-login pull, whose phase is 'pulling' — so closing the window during the pull CANCELLED a
    // session the operator had just signed in to (owner, 2026-10-31: his 21:02 UPS session was gone
    // by 21:04 and the report capture then had nothing to read).
    // An ABSENT field (an older backend mid-deploy) must read as "do not cancel": a cancelled live
    // session cannot be recovered, while one left open closes itself after twenty idle minutes.
    const notSignedIn = liveState?.signed_in === false
    if (id && cancel && notSignedIn) {
      try { await api(`/api/v1/commcalc/data-sources/${id}/live-login/cancel`, { method: 'POST', body: '{}' }) } catch { /* best-effort */ }
    }
    setLive(null); setLiveState(null); setLiveCode('')
    try { const r: any = await api('/api/v1/commcalc/data-sources'); setSources(r.sources || []) } catch { /* keep list */ }
  }
  function authBadge(s: any) {
    const st = s.auth_status || 'unconfigured'
    const map: Record<string, { t: string; c: string; b: string }> = {
      authenticated: { t: '✅ Connected', c: 'var(--c-fg-166534)', b: 'var(--c-bg-dcfce7)' },
      authenticating: { t: '⏳ Logging in…', c: 'var(--c-fg-1e40af)', b: 'var(--c-bg-dbeafe)' },
      needs_2fa: { t: '🔒 Needs 2FA', c: 'var(--c-fg-9a3412)', b: 'var(--c-bg-ffedd5)' },
      error: { t: '⚠️ Login error', c: 'var(--c-fg-991b1b)', b: 'var(--c-bg-fee2e2)' },
      unconfigured: { t: '○ Not connected', c: 'var(--text3)', b: 'var(--surface2)' },
    }
    const m = map[st] || map.unconfigured
    const exp = s.session_expires_at ? new Date(s.session_expires_at) : null
    // 🚫 ROUTE SWITCHED OFF (mig 998). A connector whose automatic portal login is closed by config
    // must not render "✅ Connected" over a stale error, and must not render a session chip whose only
    // remedy is the sign-in that was switched off. It replaces both, states WHY, and points at the
    // route that IS supported. Computed server-side (connector_route_policy) so no vendor name and no
    // policy logic lives on this page; absent pre-migration and nothing changes.
    if (routeOff(s)) {
      const rp = s.route_policy
      return (
        <span>
          <span style={{ display: 'inline-block', padding: '1px 7px', borderRadius: 999, fontSize: 11, fontWeight: 700, color: 'var(--c-fg-3f3f46)', background: 'var(--c-bg-e4e4e7)' }}>🚫 Login switched off</span>
          <div style={{ marginTop: 4, padding: '4px 7px', borderRadius: 6, maxWidth: 260, whiteSpace: 'normal', background: 'var(--surface2)', border: '1px solid var(--border)', color: 'var(--text2)' }}>
            <div style={{ fontWeight: 700, fontSize: 11 }}>{s.session_health?.headline || 'Automatic portal login is switched off for this connector.'}</div>
            <div style={{ fontSize: 10, marginTop: 2, fontWeight: 400 }}>{s.session_health?.detail || rp?.reason}</div>
            {rp?.remedy_href && (
              <a href={rp.remedy_href} style={{ fontSize: 10, fontWeight: 700, marginTop: 3, display: 'inline-block' }}>
                Use {rp.remedy_label || 'the supported route'} →
              </a>
            )}
          </div>
        </span>
      )
    }
    // ⛔ THE COOLDOWN CHIP. A blocked login used to render "✅ Connected" over a misleading error
    // ("session expired" / "report not listed"), which is precisely what made a human keep retrying
    // into an active block. `blocked` is computed server-side (_strip_source_pw) so the page never has
    // to reason about clock skew; pre-migration-244 it is simply absent and nothing renders.
    return (
      <span>
        <span style={{ display: 'inline-block', padding: '1px 7px', borderRadius: 999, fontSize: 11, fontWeight: 700, color: m.c, background: m.b }}>{m.t}</span>
        {st === 'authenticated' && exp && !s.blocked && <span style={{ color: 'var(--text3)', fontSize: 11, marginLeft: 6 }}>until {exp.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</span>}
        {/* DURABLE-SESSION HEALTH (mig 955). The 2FA "workaround" is: a human signs in ONCE and the saved
            session drives the daily pull — so a session that quietly died must be visible HERE, before the
            overnight pull returns nothing. Computed server-side (portal_session_health) so the page never
            reasons about clock skew; absent pre-migration and nothing renders. */}
        {s.session_health && ['expiring_soon', 'expired', 'needs_login', 'never_linked'].includes(s.session_health.state) && (
          <div style={{ marginTop: 4, padding: '4px 7px', borderRadius: 6, maxWidth: 260, whiteSpace: 'normal',
            background: s.session_health.needs_human ? 'var(--c-bg-fef3c7)' : 'var(--surface2)',
            border: `1px solid ${s.session_health.needs_human ? 'var(--c-bg-fcd34d)' : 'var(--border)'}`,
            color: s.session_health.needs_human ? 'var(--c-fg-92400e)' : 'var(--text2)' }}>
            <div style={{ fontWeight: 700, fontSize: 11 }}>{s.session_health.needs_human ? '🔑 ' : '⏳ '}{s.session_health.headline}</div>
            <div style={{ fontSize: 10, marginTop: 2, fontWeight: 400 }}>{s.session_health.detail}</div>
          </div>
        )}
        {s.blocked && (
          <div style={{ marginTop: 4, padding: '4px 7px', borderRadius: 6, background: 'var(--c-bg-fee2e2)', border: '1px solid var(--c-bg-fecaca)', color: 'var(--c-fg-991b1b)', maxWidth: 260, whiteSpace: 'normal' }}>
            <div style={{ fontWeight: 700, fontSize: 11 }}>⛔ Portal temporarily blocked us — next automatic attempt {blockTime(s.blocked_until)}</div>
            {s.block_reason && <div style={{ fontSize: 10, marginTop: 2, fontWeight: 400 }}>{s.block_reason}</div>}
            <div style={{ fontSize: 10, marginTop: 2, fontWeight: 400 }}>Don&apos;t retry — another attempt usually extends the block. Nothing is lost; it imports on the next automatic attempt.</div>
            <button className="btn btn-secondary" style={{ fontSize: 10, padding: '1px 6px', marginTop: 4 }} onClick={() => clearBlock(s)}>Lift cooldown (only if the portal released us)</button>
          </div>
        )}
      </span>
    )
  }

  return (
    <div>
      <div style={{ marginBottom: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>📧 Email Auto-Import</h1>
          <WhereAreMyRowsButton />
        </div>
        <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
          Poll a mailbox a vendor (e.g. your {posWord}) emails reports to, and route each attachment to its upload parser.
          Add <strong>more than one mailbox</strong> when reports arrive in different inboxes (e.g. the POS feed at one
          address, the carrier&apos;s reports at another) — each has its own creds, patterns and schedule.
          Swept a file but a page shows nothing? <strong>Where are my rows?</strong> traces every ingest (incl. which org it landed in).
        </p>
      </div>

      <div className="card" style={{ padding: 16, marginBottom: 14 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12, paddingBottom: 12, borderBottom: '1px solid var(--border)' }}>
          <label style={{ ...lbl, marginBottom: 0 }}>Mailbox</label>
          <select style={sel} value={cfg.account || 'default'} onChange={e => pickAccount(e.target.value)}>
            {accounts.length === 0 && <option value={cfg.account || 'default'}>{cfg.label || cfg.account || 'default'}</option>}
            {accounts.map(a => <option key={a.account} value={a.account}>{(a.label || a.account)}{a.username ? ` — ${a.username}` : ''}{a.enabled ? '' : ' (off)'}</option>)}
            {cfg.account && !accounts.some(a => a.account === cfg.account) && <option value={cfg.account}>{(cfg.label || cfg.account)} — new (unsaved)</option>}
          </select>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={addMailbox}>＋ Add mailbox</button>
          {kinds.standard && kinds.standard.source !== 'none' ? (
            <button className="btn btn-secondary" style={{ fontSize: 12 }} disabled={busy === 'apply'} onClick={applyStandard} title={`Set this mailbox's filename rules + schedule to the ${posWord} standard (${kinds.standard.source}). Adds any missing rule and fills blank defaults; never clobbers your host/credentials or an existing rule.`}>{busy === 'apply' ? 'Applying…' : `✨ Apply the ${posWord} standard`}</button>
          ) : kinds.loaded && (
            <span style={{ fontSize: 11, color: 'var(--text3)' }} title={kinds.standard?.note || (kinds.declaration?.reasons || []).join('; ')}>{declaredPos ? `no filename standard defined for ${posWord} yet` : 'declare your POS to get its filename standard'}</span>
          )}
          {cfg.account && cfg.account !== 'default' && <button className="btn btn-secondary" style={{ fontSize: 12, color: 'var(--c-fg-dc2626)' }} onClick={delMailbox}>Delete this mailbox</button>}
          <span style={{ fontSize: 11, color: 'var(--text3)' }}>key: <code>{cfg.account || 'default'}</code></span>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 12 }}>
          <div><label style={lbl}>Label (friendly name)</label><input style={{ ...sel, width: '100%' }} placeholder="Carrier reports" value={cfg.label || ''} onChange={e => set({ label: e.target.value })} /></div>
          <div style={{ gridColumn: '1 / -1' }}>
            <label style={lbl}>Email provider</label>
            <select style={{ ...sel, width: '100%', maxWidth: 340 }} value={providerOf(cfg.imap_host)}
              onChange={e => { const k = e.target.value; const p = PROVIDERS[k]; if (k === 'custom') { set({ imap_host: '' }) } else if (p) { set({ imap_host: p.imap_host, imap_port: p.imap_port, use_ssl: p.use_ssl }) } }}>
              {Object.entries(PROVIDERS).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}
            </select>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 3 }}>Pick a provider to auto-fill the server + port — then just enter the email + password below.</div>
            {PROVIDERS[providerOf(cfg.imap_host)]?.hint && (
              <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', marginTop: 3 }}>💡 {PROVIDERS[providerOf(cfg.imap_host)].hint}</div>
            )}
          </div>
          <div><label style={lbl}>IMAP host</label><input style={{ ...sel, width: '100%' }} placeholder="imap.example.com" value={cfg.imap_host || ''} onChange={e => set({ imap_host: e.target.value })} /></div>
          <div><label style={lbl}>Port</label><input style={{ ...sel, width: '100%' }} value={cfg.imap_port || 993} onChange={e => set({ imap_port: Number(e.target.value) || 993 })} /></div>
          <div><label style={lbl}>Username</label><input id="imap_user" name="imap_user" autoComplete="off" style={{ ...sel, width: '100%' }} placeholder="the inbox email address" value={cfg.username || ''} onChange={e => set({ username: e.target.value })} /></div>
          <div><label style={lbl}>Password {cfg.has_password && <span style={{ color: 'var(--c-fg-16794a)' }}>✓ saved</span>}</label><input id="imap_pass" name="imap_pass" type="password" autoComplete="new-password" style={{ ...sel, width: '100%' }} placeholder={cfg.has_password ? 'saved — leave blank to keep' : 'mailbox password'} value={pwd} onChange={e => setPwd(e.target.value)} />
            {cfg.has_password && !pwd && <div style={{ fontSize: 10.5, color: 'var(--text3)', marginTop: 2 }}>The password stays saved — this field is blank for security, not because it was lost.</div>}</div>
          <div><label style={lbl}>Attachment (zip) password {cfg.has_archive_password && <span style={{ color: 'var(--c-fg-16794a)' }}>✓ saved</span>}</label><input id="zip_pass" name="zip_pass" type="password" autoComplete="new-password" style={{ ...sel, width: '100%' }} placeholder={cfg.has_archive_password ? 'saved — leave blank to keep' : 'only if attachments arrive encrypted'} value={zipPwd} onChange={e => setZipPwd(e.target.value)} />
            <div style={{ fontSize: 10.5, color: 'var(--text3)', marginTop: 2 }}>{cfg.has_archive_password && !zipPwd
              ? 'The attachment password stays saved — this field is blank for security, not because it was lost.'
              : 'Leave blank unless a sender zips the report with a password. Without it the sweep REPORTS the sealed attachment rather than treating it as an empty archive.'}</div></div>
          <div><label style={lbl}>Mailbox</label><input style={{ ...sel, width: '100%' }} placeholder="INBOX" value={cfg.mailbox || ''} onChange={e => set({ mailbox: e.target.value })} /></div>
          <div><label style={lbl}>From filter (optional)</label><input style={{ ...sel, width: '100%' }} placeholder="vendor.com" value={cfg.from_filter || ''} onChange={e => set({ from_filter: e.target.value })} /></div>
          <div><label style={lbl}>Security</label>
            <label style={{ fontSize: 12, display: 'block' }}><input type="checkbox" checked={cfg.use_ssl !== false} onChange={e => set({ use_ssl: e.target.checked })} /> SSL (993)</label>
            <span style={{ fontSize: 11, color: 'var(--text3)' }}>off = STARTTLS (143)</span>
          </div>
          <div><label style={lbl}>Scan last N days</label><input style={{ ...sel, width: '100%' }} value={cfg.since_days ?? 14} onChange={e => set({ since_days: Number(e.target.value) || 14 })} /></div>
          <div><label style={lbl}>Schedule</label>
            <select style={{ ...sel, width: '100%' }} value={cfg.frequency || 'daily'} onChange={e => set({ frequency: e.target.value })}><option value="hourly">hourly</option><option value="daily">daily</option><option value="weekly">weekly</option></select>
          </div>
          <div><label style={lbl}>Hour (0–23)</label><input style={{ ...sel, width: '100%' }} value={cfg.hour ?? 7} onChange={e => set({ hour: Number(e.target.value) || 0 })} /></div>
          <div><label style={lbl}>Auto-run</label><label style={{ fontSize: 12 }}><input type="checkbox" checked={!!cfg.enabled} onChange={e => set({ enabled: e.target.checked })} /> enabled</label></div>
          <div><label style={lbl}>After import</label>
            <select style={{ ...sel, width: '100%' }} value={cfg.cleanup_mode || 'off'} onChange={e => set({ cleanup_mode: e.target.value })}>
              <option value="off">keep every email</option>
              <option value="delete">delete once imported</option>
            </select>
            <div style={{ fontSize: 10.5, color: 'var(--text3)', marginTop: 2 }}>“delete once imported” removes a report email after its data is captured, so the mailbox doesn’t fill up. Only ingested report emails are removed.</div>
          </div>
        </div>
        {cfg.has_password && /auth/i.test(String(cfg.last_status || '')) && (
          <div style={{ marginTop: 10, padding: '8px 12px', borderRadius: 8, background: 'var(--surface2)', border: '1px solid var(--border)', fontSize: 12, color: 'var(--text2)' }}>
            ⚠️ The mail server <b>rejected the last automatic login</b>{cfg.last_run_at ? ` (${new Date(cfg.last_run_at).toLocaleString()})` : ''}.
            Your saved password was <b>not</b> lost — mail hosts sometimes temporarily block frequent logins, and the next
            scheduled run usually recovers on its own. Use <b>Test connection</b> to check right now; only re-enter the
            password if the test also fails with it.
          </div>
        )}

        <div style={{ marginTop: 14, fontWeight: 600, fontSize: 13 }}>Attachment filename → upload type</div>
        {/* What the "Routes to" list is made of — said out loud (design §7). */}
        <div style={{ fontSize: 11, color: 'var(--text3)', margin: '2px 0 4px' }}>
          {!kinds.loaded ? 'Reading which report kinds this company may upload…'
            : kinds.error ? `⚠️ The report-kind registry could not be read (${kinds.error}) — no upload types are offered rather than guessed.`
            : <>Routes offered for {kinds.declaration?.pos?.length ? <>POS <b>{kinds.declaration.pos.join(' / ')}</b></> : 'no declared POS'} · {kinds.declaration?.carriers?.length ? <>carrier <b>{kinds.declaration.carriers.join(' / ')}</b></> : 'no declared carrier'}{!kinds.ready && <> · house defaults (<SetupNotice detail={kinds.payload?.migration} />)</>}{kinds.withheld && <> · {kinds.withheld}</>}</>}
        </div>
        <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 4 }}>
          <thead><tr style={{ background: 'var(--surface2)' }}>{['Filename pattern (glob)', 'Routes to', 'Note', ''].map(h => <th key={h} style={{ textAlign: 'left', padding: '6px 8px', fontSize: 11, color: 'var(--text2)' }}>{h}</th>)}</tr></thead>
          <tbody>
            {(cfg.patterns || []).map((p: any, i: number) => (
              <tr key={i}>
                <td style={cell}><input style={{ ...sel, width: '100%' }} placeholder={examplePattern} value={p.pattern || ''} onChange={e => setPat(i, { pattern: e.target.value })} /></td>
                <td style={cell}><select style={sel} value={p.upload_type} onChange={e => setPat(i, { upload_type: e.target.value })}>
                  {!p.upload_type && <option value="">— pick what it routes to —</option>}
                  <optgroup label="Built-in">{kinds.uploadTypes.map((u: string) => <option key={u} value={u}>{kinds.labelFor(u, u)} ({u})</option>)}</optgroup>
                  {customTypes.length > 0 && (
                    <optgroup label="Custom sheets">{customTypes.map((c: any) => <option key={c.report_key} value={c.report_key}>{c.label + ' (' + c.report_key + ')'}</option>)}</optgroup>
                  )}
                  {p.upload_type && !knownTypeKeys.has(p.upload_type) && <option value={p.upload_type}>{p.upload_type}</option>}
                </select>
                  {/* where a file routed here SHOWS UP — the registry row's consumers (owner 2026-09-20) */}
                  {p.upload_type && <ShowsIn info={kinds.showsIn(p.upload_type)} loaded={kinds.loaded} compact lead="Shows in" style={{ margin: '4px 0 0' }} />}</td>
                <td style={cell}><input style={{ ...sel, width: '100%' }} placeholder="optional" value={p.note || ''} onChange={e => setPat(i, { note: e.target.value })} /></td>
                <td style={cell}><button className="btn btn-secondary" style={{ fontSize: 12, color: 'var(--c-fg-dc2626)' }} onClick={() => delPat(i)}>✕</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <button className="btn btn-secondary" style={{ fontSize: 12, marginTop: 6 }} onClick={addPat}>+ Add pattern</button>

        <div style={{ marginTop: 14, display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <button className="btn btn-primary" disabled={busy === 'save'} onClick={() => save()}>Save</button>
          <button className="btn btn-secondary" disabled={busy === 'test'} onClick={testConn}>{busy === 'test' ? 'Testing…' : 'Test connection'}</button>
          <button className="btn btn-secondary" disabled={busy === 'run'} onClick={runNow}>{busy === 'run' ? 'Running…' : 'Run now'}</button>
          {cfg.last_status && <span style={{ fontSize: 12, color: 'var(--text3)' }}>Last: {cfg.last_status} {cfg.last_run_at ? `· ${new Date(cfg.last_run_at).toLocaleString()}` : ''}</span>}
          {msg && <span style={{ fontSize: 13 }}>{msg}</span>}
        </div>

        {/* WHAT THIS MAILBOX STILL NEEDS (§CORE-99, kind `email_mailbox`).
          *
          * A MAILBOX AND A PORTAL LOGIN ARE TWO DIFFERENT THINGS, and this screen adds both. The
          * panel below the logins further down answers for a LOGIN; until now nothing answered for
          * a mailbox, so saving one ended at "✅ Saved." — the exact dead end §CORE-99 exists to
          * abolish, on the screen that renders its panel. The steps, their wording and their order
          * are the registry's, never this page's.
          *
          * STANDING, not after-add: the question "what is this mailbox still missing" is worth
          * asking every time one is opened, not only in the minute after it is created. It hides
          * itself once nothing is left, so a finished mailbox adds no furniture. `refreshKey` is
          * bumped by every action that could change an answer — saving, testing, running — so the
          * chart is never the state before the button. */}
        {cfg.account ? <SetupNextSteps kind="email_mailbox" itemId={String(cfg.account)}
          refreshKey={mailboxChecked} hideWhenComplete /> : null}
      </div>

      <div className="card" style={{ padding: 16, marginBottom: 14 }}>
        <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 4 }}>🧩 Custom import sheets</div>
        <p style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 10px' }}>
          Add your own report (e.g. a <b>Sales Trend</b> export) with no code. Name it here, then add a filename pattern above
          that routes to its key — every matching attachment is captured as-is and viewable below.
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 10 }}>
          <input style={{ ...sel, minWidth: 240 }} placeholder="New sheet name, e.g. Sales Trend" value={newSheet}
            onChange={e => setNewSheet(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') addCustomSheet() }} />
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={addCustomSheet}>＋ Add sheet</button>
        </div>
        {/* Manual upload — for the MTD file (and daily files) when you don't want to wait for the email sweep.
            Set the period this file is FOR, then Upload on the sheet's row. Re-uploading the same period
            replaces it (a cumulative MTD export is safe to re-upload — the latest MTD wins). */}
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 10 }}>
          <span style={{ fontSize: 12, color: 'var(--text2)' }}>Manual upload period:</span>
          <input style={{ ...sel, minWidth: 160 }} placeholder="e.g. August 2026" value={upPeriod}
            onChange={e => setUpPeriod(e.target.value)} />
          <span style={{ fontSize: 12, color: 'var(--text3)' }}>then click <b>Upload</b> on a sheet below (leave blank to capture by filename).</span>
        </div>
        {customTypes.length > 0 ? (
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr style={{ background: 'var(--surface2)' }}>{['Sheet', 'Key (use in a pattern)', 'Captured rows', 'Manual upload', ''].map(h => <th key={h} style={{ textAlign: 'left', padding: '6px 8px', fontSize: 11, color: 'var(--text2)' }}>{h}</th>)}</tr></thead>
            <tbody>
              {customTypes.map((c: any) => (
                <tr key={c.report_key} style={{ borderTop: '1px solid var(--border)', fontSize: 13 }}>
                  <td style={{ padding: '6px 8px', fontWeight: 600 }}>{c.label}</td>
                  <td style={{ padding: '6px 8px' }}><code>{c.report_key}</code></td>
                  <td style={{ padding: '6px 8px' }}>{c.rows || 0}</td>
                  <td style={{ padding: '6px 8px', whiteSpace: 'nowrap' }}>
                    <label className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px', cursor: 'pointer', opacity: upBusy === c.report_key ? 0.6 : 1 }}>
                      {upBusy === c.report_key ? 'Uploading…' : '⬆ Upload file'}
                      <input type="file" accept=".csv,.txt,.xlsx,.xls" style={{ display: 'none' }} disabled={upBusy === c.report_key}
                        onChange={e => { const inp = e.target as HTMLInputElement; const f = inp.files?.[0]; if (f) uploadCustom(c.report_key, c.label, f); inp.value = '' }} />
                    </label>
                  </td>
                  <td style={{ padding: '6px 8px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => openMapper(c)}>🔗 Map to report</button>{' '}
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => openViewer(c)}>👁 View data</button>{' '}
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px', color: 'var(--c-fg-dc2626)' }} onClick={() => delCustomSheet(c.report_key, c.label)}>✕</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <div style={{ fontSize: 13, color: 'var(--text3)' }}>No custom sheets yet — add one above to auto-import any new report the vendor emails.</div>}
      </div>

      {test && (
        <div className="card" style={{ padding: 14, marginBottom: 14 }}>
          <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>Recent messages ({test.count})</div>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <tbody>
              {(test.messages || []).map((m: any, i: number) => (
                <tr key={i}>
                  <td style={{ ...cell, fontSize: 12 }}><div style={{ fontWeight: 600 }}>{m.subject || '(no subject)'}</div><div style={{ color: 'var(--text3)' }}>{m.from} · {m.date}</div></td>
                  <td style={cell}>
                    {(m.attachments || []).length === 0 ? (
                      <div>
                        <span style={{ color: 'var(--text3)', fontSize: 12 }}>no importable file extracted</span>
                        {(m.parts || []).length > 0 && (
                          <div style={{ marginTop: 4, fontSize: 11, color: 'var(--text3)' }}>
                            <div style={{ fontWeight: 600 }}>message contains:</div>
                            {(m.parts || []).map((p: any, k: number) => (
                              <div key={k}>· {p.filename} — {p.content_type}{p.size ? ` · ${(p.size / 1024).toFixed(0)} KB` : ''}{p.disposition && p.disposition !== '(none)' ? ` · ${p.disposition}` : ''}</div>
                            ))}
                          </div>
                        )}
                      </div>
                    ) :
                      (m.attachments || []).map((a: any, j: number) => (
                        <div key={j} style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <span>{a.name}</span>
                          {a.matches
                            ? <span className="badge" style={{ background: 'var(--c-bg-16794a)', color: 'var(--c-fg-ffffff)', fontSize: 11 }}>→ {a.matches}</span>
                            : <>
                                <span style={{ color: 'var(--text3)' }}>no pattern</span>
                                <button disabled={busy === 'save'} onClick={() => addRuleFor(a.name)} className="btn btn-secondary" style={{ fontSize: 10, padding: '1px 7px' }}>＋ Add rule</button>
                              </>}
                        </div>
                      ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ── Per-day ingest health (mig 200): answers "is my file ingesting?" with 3 distinct honest states ── */}
      {health && (
        <div className="card" style={{ padding: 16, marginBottom: 14 }}>
          <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 4 }}>🩺 Ingest health — last {health.window_days} days</div>
          <p style={{ color: 'var(--text2)', fontSize: 12, margin: '0 0 10px' }}>
            Per-day sales-feed coverage for this mailbox. <b style={{ color: 'var(--c-fg-16794a)' }}>ingested</b> = priced rows landed ·{' '}
            <b style={{ color: 'var(--c-fg-b45309)' }}>zero-priced</b> = rows landed but every Ext Price is $0 (a degraded/price-less export) ·{' '}
            <b style={{ color: 'var(--c-fg-dc2626)' }}>missing</b> = no file delivered/ingested that day (the {posWord} didn’t send it, or the guard refused it).
          </p>
          {health.cross_org_warning && (
            <div style={{ padding: 10, marginBottom: 10, background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fecaca)', borderRadius: 8, fontSize: 12.5 }}>
              ⚠️ <b>Misfile risk:</b> this mailbox address is also configured under another tenant
              {health.cross_org_conflicts?.some((c: any) => c.enabled) ? ' and ENABLED there' : ''} — both tenants would ingest the same emails. Keep it enabled under only ONE tenant.
            </div>
          )}
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 10, fontSize: 12 }}>
            {/* THE STATES AND THEIR WORDS ARE THE BACKEND'S (§COMMCALC-107). This was a hard-coded
                list of five, and the journal writes eight: `superseded`, `duplicate` and anything
                nobody has classified could not appear here whatever the tally said. The order and
                the labels now arrive with the counts, from the one classifier. */}
            {((health.recent_state_order || Object.keys(health.recent_counts || {})) as string[]).map((k: string) => (
              <span key={k} style={{ color: STATE_TONE[k] || 'var(--text2)' }}>
                {health.recent_state_labels?.[k] || k}: <b>{health.recent_counts?.[k] ?? 0}</b>
              </span>
            ))}
          </div>
          <div style={{ display: 'flex', gap: 3, flexWrap: 'wrap' }}>
            {(health.days || []).map((d: any) => {
              const bg = d.state === 'ingested' ? '#dcfce7' : d.state === 'zero_priced' ? '#fef3c7' : '#fee2e2'
              const bd = d.state === 'ingested' ? '#86efac' : d.state === 'zero_priced' ? '#fde68a' : '#fecaca'
              return (
                <div key={d.date} title={`${d.date}: ${d.rows} row(s), ${d.priced} priced, $${d.amount} — ${d.state}`}
                  style={{ background: bg, border: `1px solid ${bd}`, borderRadius: 6, padding: '4px 6px', fontSize: 10.5, minWidth: 58, textAlign: 'center' }}>
                  <div style={{ fontWeight: 600 }}>{String(d.date).slice(5)}</div>
                  <div style={{ color: 'var(--text3)' }}>{d.state === 'missing' ? '—' : `${d.priced}✓`}</div>
                </div>
              )
            })}
          </div>
          {(health.days || []).every((d: any) => d.state === 'missing') && (
            <div style={{ marginTop: 8, fontSize: 12, color: 'var(--c-fg-b45309)' }}>
              No sales ingested for any day in the window. Check: mailbox Enabled, the connection works (use <b>Test connection</b> — a saved password is kept even though the field shows blank), a sales rule (e.g. <code>{examplePattern}</code>), and that the {posWord} is actually delivering the report to this address.
            </div>
          )}
        </div>
      )}

      <div className="card" style={{ padding: 0 }}>
        <div style={{ padding: '10px 14px', fontWeight: 600, fontSize: 13 }}>Recently imported</div>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <tbody>
            {processed.map(p => (
              <tr key={p.id}>
                <td style={cell}>{p.filename}</td>
                <td style={{ ...cell, fontSize: 11, color: 'var(--text3)' }}>{p.account && p.account !== 'default' ? p.account : ''}</td>
                <td style={{ ...cell, fontSize: 12 }}>{p.upload_type}</td>
                {/* Shared with the FTP-Imports page so the two can never disagree. Keeps the existing
                    ok-with-caveat (amber) and skipped (amber, verbatim reason) behaviour and adds the
                    two statuses the else-branch used to render as a bare red ✕: `empty` (read fine,
                    carried no ingestable rows — terminal, so this row is the only record it arrived)
                    and `ignored` (no importer for that report). */}
                <td style={cell}><SweepStatusCell row={p} /></td>
                <td style={{ ...cell, fontSize: 11, color: 'var(--text3)' }}>{p.processed_at ? new Date(p.processed_at).toLocaleString() : ''}</td>
              </tr>
            ))}
            {processed.length === 0 && <tr><td style={{ ...cell, color: 'var(--text3)', textAlign: 'center', padding: 24 }} colSpan={5}>Nothing imported yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {/* ── Payment-processor sources (mig 083): distributor → processor → LOGINS registry ── */}
      <div id="portal-logins" className="card" style={{ padding: 16, marginTop: 16, scrollMarginTop: 80 }}>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 4 }}>
          <div style={{ fontWeight: 700, fontSize: 14 }}>📡 Payment-processor sources</div>
          <div style={{ flex: 1 }} />
          <a href="/commcalc/report-mappings" className="btn btn-secondary" style={{ fontSize: 12 }} title="Which portal report lands in which table + column mapping — configurable, not hard-coded">🗺️ Report mapping</a>
          <a href="/commcalc/ma-upload" className="btn btn-secondary" style={{ fontSize: 12 }} title="Upload processor report files by hand, per carrier — the parallel track to the live portal pull">⬆️ Manual upload</a>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setSrcDraft({ processor: declaredPos, portal_url: '', enabled: false })} title={declaredPos ? `processor = your declared POS (${declaredPos})` : 'declare your POS first — the login row is keyed by its code'} disabled={!declaredPos}>＋ Add {posWord} sales login</button>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setSrcDraft({ processor: connectors.visible.find(r => r.kind === 'portal' && !(declaredPos && posSquash(r.key) === posSquash(declaredPos)))?.key || '', enabled: false })}>＋ Add login</button>
        </div>
        <p style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 10px' }}>
          Every portal login your commission data comes from — a company can have several distributors, two
          processors per distributor, and two logins per processor (all stores for one carrier usually sit under one
          login). Add each login here; everything pulled lands combined in one database, stamped with its source.
          Until a processor&apos;s portal scraper is wired, its reports still import automatically via the mailbox rules
          above or the Data Imports page.
        </p>
        {!srcReady && <div style={{ padding: 10, marginBottom: 10, background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde68a)', borderRadius: 8, fontSize: 13 }}>⚠️ <SetupNotice detail="083_total_processor_sources.sql" /></div>}

        {/* ── PASTE ONCE, MANY LOGINS (§COMMCALC-83) ────────────────────────────────────────────
            A tenant whose every store has its OWN portal login (29 of them, for the per-store
            download console) cannot be asked to fill the form below 29 times. The password is
            sealed by the same writer the form uses, and the answer quotes each line back with the
            password replaced by its LENGTH — the value is never echoed, logged or stored anywhere
            but the sealed column. */}
        <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <button className="btn btn-secondary" style={{ fontSize: 12 }}
                  onClick={() => setImpOpen(o => !o)}>
            {impOpen ? '▾' : '▸'} 📋 Import many logins at once
          </button>
          <button className="btn btn-secondary" style={{ fontSize: 12, marginLeft: 8 }}
                  onClick={() => setDecOpen(o => !o)}>
            {decOpen ? '▾' : '▸'} 🗺️ Declare the same reports on every login
          </button>
          {decOpen && (
            <div style={{ marginTop: 10 }}>
              <p style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 10px' }}>
                For a connector where every store has its own login. Set one login up the way you
                want it — its reports, where their rows land, the menu words, the filters — then copy
                that declaration onto every other login on the same connector. Until a login
                declares where a report&apos;s rows land, an uploaded file has nowhere to go.
              </p>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
                <label style={{ fontSize: 12 }}>Copy from
                  <select value={decFrom} onChange={e => setDecFrom(e.target.value)}
                          style={{ display: 'block', minWidth: 280, padding: '6px 8px', marginTop: 4 }}>
                    <option value="">— pick the login you set up —</option>
                    {sources.map((s: SourceChoice) => (
                      <option key={s.id} value={s.id}>
                        {s.store_code ? s.store_code + ' — ' : ''}{s.label || s.processor} ({s.processor})
                      </option>
                    ))}
                  </select>
                </label>
                <label style={{ fontSize: 12, display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={decOverwrite}
                         onChange={e => setDecOverwrite(e.target.checked)} />
                  Replace declarations that already exist
                </label>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8, flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" style={{ fontSize: 12 }}
                        disabled={!!decBusy || !decFrom}
                        onClick={() => declareAcross(true)}>
                  {decBusy === 'check' ? 'Checking…' : 'Check without changing anything'}
                </button>
                <button className="btn" style={{ fontSize: 12 }}
                        disabled={!!decBusy || !decFrom}
                        onClick={() => declareAcross(false)}>
                  {decBusy === 'apply' ? 'Applying…' : 'Apply to every login'}
                </button>
                <span style={{ fontSize: 11, color: 'var(--text3)' }}>
                  A login that already declares reports is left alone unless you tick the box.
                </span>
              </div>
              {decResult && (
                <div style={{ marginTop: 10, fontSize: 13 }}>
                  <div style={{ fontWeight: 600, marginBottom: 6 }}>
                    {decResult.ok === false ? '⚠️ ' : decResult.dry_run ? '👀 ' : '✅ '}
                    {decResult.note || ''}
                  </div>
                  <ul style={{ margin: 0, paddingLeft: 18, maxHeight: 260, overflowY: 'auto' }}>
                    {(decResult.logins || []).map(l => (
                      <li key={l.login} style={{ marginBottom: 2,
                            color: l.verdict.startsWith('could not') ? 'var(--c-fg-92400e)' : 'var(--text)' }}>
                        {l.login}: {l.verdict}{l.note ? ' — ' + l.note : ''}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
          {impOpen && (
            <div style={{ marginTop: 10 }}>
              <p style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 10px' }}>
                For a connector where every store has its own login. Paste one store per line —
                store code (or a store name this organisation has declared), username, password —
                separated by tabs, commas or pipes. A header row is optional. Check first: nothing
                is stored until you press Import. A store that already has a login for this
                connector is updated rather than given a second one.
              </p>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 8 }}>
                <label style={{ fontSize: 12 }}>Connector
                  <select value={impProcessor} onChange={e => setImpProcessor(e.target.value)}
                          style={{ display: 'block', minWidth: 200, padding: '6px 8px', marginTop: 4 }}>
                    <option value="">— pick a connector —</option>
                    {connectors.visible.map(r => (
                      <option key={r.key} value={r.key}>{r.label || r.key}</option>
                    ))}
                  </select>
                </label>
                <label style={{ fontSize: 12, flex: 1, minWidth: 260 }}>Portal address (applied to every login)
                  <input value={impPortal} onChange={e => setImpPortal(e.target.value)}
                         placeholder="https://…"
                         style={{ display: 'block', width: '100%', padding: '6px 8px', marginTop: 4 }} />
                </label>
              </div>
              <textarea value={impText} onChange={e => setImpText(e.target.value)} rows={8}
                        spellCheck={false} autoComplete="off"
                        placeholder={'B-1115\tstore1115\t••••••••\nB-1598\tstore1598\t••••••••'}
                        style={{ width: '100%', padding: 8, fontFamily: 'monospace', fontSize: 12,
                                 borderRadius: 7, border: '1px solid var(--border)' }} />
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8, flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" style={{ fontSize: 12 }}
                        disabled={!!impBusy || !impProcessor || !impText.trim()}
                        onClick={() => importSources(true)}>
                  {impBusy === 'check' ? 'Checking…' : 'Check without storing'}
                </button>
                <button className="btn" style={{ fontSize: 12 }}
                        disabled={!!impBusy || !impProcessor || !impText.trim()}
                        onClick={() => importSources(false)}>
                  {impBusy === 'import' ? 'Importing…' : 'Import'}
                </button>
                <span style={{ fontSize: 11, color: 'var(--text3)' }}>
                  Passwords are encrypted as they are stored, and never shown back to you here.
                </span>
              </div>
              {impResult && (
                <div style={{ marginTop: 10, fontSize: 13 }}>
                  <div style={{ fontWeight: 600, marginBottom: 6 }}>
                    {impResult.ok === false ? '⚠️ ' : impResult.dry_run ? '👀 ' : '✅ '}
                    {impResult.note || ''}
                  </div>
                  {impResult.dry_run && (
                    <div style={{ marginBottom: 6 }}>
                      {impResult.would_create ?? 0} to create, {impResult.would_update ?? 0} to update.
                    </div>
                  )}
                  {/* Deliberately a LIST and not a table: it is a per-line account of one action,
                      not data to sort or compare across rows. */}
                  <ul style={{ margin: 0, paddingLeft: 18, maxHeight: 260, overflowY: 'auto' }}>
                    {(impResult.lines || []).map(l => (
                      <li key={l.line} style={{ marginBottom: 2,
                            color: l.verdict === 'ready' ? 'var(--text)' : 'var(--c-fg-92400e)' }}>
                        Line {l.line}: {(l.cells || []).join(' · ')} — {l.reason}
                      </li>
                    ))}
                  </ul>
                  {(impResult.failed?.length ?? 0) > 0 && (
                    <ul style={{ margin: '6px 0 0', paddingLeft: 18, color: 'var(--c-fg-92400e)' }}>
                      {(impResult.failed || []).map(f => (
                        <li key={f.store_code}>{f.store_code}: {f.note}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
        {srcMsg && <div style={{ fontSize: 13, marginBottom: 8 }}>{srcMsg}</div>}
        {addedSource ? <SetupNextSteps kind="email_import" itemId={addedSource}
          onDismiss={() => setAddedSource('')} /> : null}

        {sources.length > 0 && (
          <table style={{ width: '100%', borderCollapse: 'collapse', marginBottom: 10 }}>
            <thead><tr style={{ background: 'var(--surface2)' }}>{['Label', 'Processor', 'Distributor', 'Carrier', 'Login', 'Status', ''].map(h => <th key={h} style={{ textAlign: 'left', padding: '6px 8px', fontSize: 11, color: 'var(--text2)' }}>{h}</th>)}</tr></thead>
            <tbody>
              {sources.map((s: any) => (
                <tr key={s.id} style={{ borderTop: '1px solid var(--border)', fontSize: 13 }}>
                  <td style={{ padding: '6px 8px', fontWeight: 600 }}>{s.label || '—'}{!s.enabled && <span style={{ fontSize: 11, color: 'var(--c-fg-b45309)' }}> (off)</span>}</td>
                  <td style={{ padding: '6px 8px' }}>{s.processor}
                    {/* connector_scope (mig 1014): a stored login for a connector that does not apply to this
                        tenant's declared POS / carrier is kept, and SAYS so — never hidden, never judged. */}
                    {s.connector_scope && s.connector_scope.applies === false && <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)' }}>not applicable to this tenant — {s.connector_scope.why}</div>}
                  </td>
                  <td style={{ padding: '6px 8px', color: 'var(--text3)' }}>{distributors.find((d: any) => d.id === s.distributor_id)?.name || '—'}</td>
                  <td style={{ padding: '6px 8px', color: 'var(--text3)' }}>{carriers.find((c: any) => c.id === s.carrier_id)?.name || '—'}</td>
                  <td style={{ padding: '6px 8px', color: 'var(--text3)' }}>{s.account_id ? `${s.account_id} / ` : ''}{s.username || '—'}{s.has_password ? ' 🔑' : ''}</td>
                  <td style={{ padding: '6px 8px', fontSize: 12 }}>
                    {authBadge(s)}
                    {/* "Connected" describes the LOGIN. Whether anything was IMPORTED is a separate
                        fact, and it is the one that matters — so a 0-row pull is amber here, never a
                        green success line under a green chip. */}
                    {/* With the login route switched off the stored last_status is the LAST attempt
                        made before it was closed — showing it as a live fault is the misleading error
                        that keeps people retrying. It is kept, but labelled as history. */}
                    {s.last_status && <div style={{ color: routeOff(s) ? 'var(--text3)' : (s.last_pull_delivered === false ? 'var(--c-fg-9a3412)' : 'var(--text3)'), background: (!routeOff(s) && s.last_pull_delivered === false) ? 'var(--c-bg-fff7ed)' : undefined, borderRadius: 6, padding: (!routeOff(s) && s.last_pull_delivered === false) ? '3px 6px' : undefined, fontSize: 11, marginTop: 2, maxWidth: 240, whiteSpace: 'normal' }}>{routeOff(s) ? `Last attempt before the login was switched off: ${s.last_status}` : s.last_status}</div>}
                    {s.has_pull_diag && <button className="btn btn-secondary" style={{ fontSize: 11, padding: '1px 7px', marginTop: 4 }} onClick={() => openPullDiag(s)}>🔧 What the pull saw</button>}
                  </td>
                  <td style={{ padding: '6px 8px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                    {/* ROUTE GATE (mig 998): when the automatic login is switched off for this
                        connector, the three buttons that would attempt it are replaced by the route
                        that IS supported. The backend refuses them anyway — this stops a person
                        spending an afternoon on a remedy that no longer applies. */}
                    {routeOff(s) ? (
                      <a className="btn btn-secondary" href={s.route_policy?.remedy_href || '/commcalc/email-imports'} title={routeOffTitle(s)} style={{ fontSize: 12, padding: '3px 9px', fontWeight: 700 }}>
                        📨 Use {s.route_policy?.remedy_label || 'the supported route'}
                      </a>
                    ) : (<>
                    {/* THE LIVE-LOGIN BUTTON (§COMMCALC-101). Dereferenced from `s.live_login`, the ONE
                        answer the backend computes per row (connector_registry.live_login_offered) —
                        never re-derived here. It used to ask whether the registry OFFERS this tenant
                        this connector, which is the question for ＋ Add login below and NOT for a row
                        that already exists: a tenant with no POS declared is offered nothing, so all
                        five of NY Logistics' live logins lost their button while the backend act
                        happily permitted them, and the blind 🔐 Log in's own error told the operator
                        to press the button that was missing. */}
                    {s.live_login?.offered !== false && (
                      <><button className="btn btn-secondary" title="Watchable LIVE login: one browser stays open from login through the 2FA code — the code is sent ONCE (no re-send). Best for portals that send a single-use code." style={{ fontSize: 12, padding: '3px 9px', color: 'var(--c-fg-dc2626)', fontWeight: 700 }} onClick={() => startLive(s)}>🔴 Live login</button>{' '}</>
                    )}
                    {s.live_login?.offered === false && s.live_login?.why && (
                      <span style={{ fontSize: 11, color: 'var(--text3)' }} title={s.live_login.why}>no live login</span>
                    )}
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px' }} disabled={authBusy === s.id} onClick={() => startLogin(s)}>{authBusy === s.id ? '…' : (s.auth_status === 'authenticated' ? '🔁 Re-auth' : '🔐 Log in')}</button>{' '}
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => runSource(s)}>▶ Pull now</button>{' '}
                    </>)}
                    <button className="btn btn-secondary" title="See the page the headless login browser last saw (2FA screen / bot-wall / error)" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => openShot(s)}>📷</button>{' '}
                    <button className="btn btn-secondary" title="Which reports this login pulls, and the filters each one needs — editable, stored as this tenant's configuration" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => setReportsFor(s)}>📄 Reports</button>{' '}
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => setSrcDraft({ ...s, password: '' })}>Edit</button>{' '}
                    <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px', color: 'var(--c-fg-dc2626)' }} onClick={() => delSource(s)}>✕</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {sources.length === 0 && srcReady && <div style={{ fontSize: 13, color: 'var(--text3)', marginBottom: 8 }}>No processor logins yet — add your processor portal login(s), one row per login.</div>}

        {srcDraft && (
          <div style={{ border: '1px dashed var(--border)', borderRadius: 8, padding: 12 }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(180px,1fr))', gap: 10, marginBottom: 10 }}>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Label<br />
                <input style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} placeholder="Processor — login 1 (NY stores)" value={srcDraft.label || ''} onChange={e => setSrcDraft({ ...srcDraft, label: e.target.value })} /></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Processor<br />
                {/* RULE THREE §3b: pick a KNOWN processor (mis-filing a tenant/processor routes data wrong);
                    a genuinely new processor stays available via the explicit create affordance. */}
                <div style={{ marginTop: 4 }}>
                  <EntityPicker
                    options={(() => {
                      // the declared POS's own login first, then every PORTAL connector the registry offers this
                      // tenant (label + host from the registry row), then 'other' — never a list kept here
                      const o: { id: string; label: string }[] = declaredPos ? [{ id: declaredPos, label: `${declaredPos} — your ${posWord} (sales & inventory exports)` }] : []
                      for (const r of connectors.visible) {
                        if (r.kind !== 'portal' || (declaredPos && posSquash(r.key) === posSquash(declaredPos))) continue
                        o.push({ id: r.key, label: `${r.key} — ${r.label}` })
                      }
                      o.push({ id: 'other', label: 'other' })
                      if (srcDraft.processor && !o.some(x => x.id === srcDraft.processor)) o.unshift({ id: srcDraft.processor, label: srcDraft.processor })
                      return o
                    })()}
                    value={srcDraft.processor || null} allowCreate width="100%"
                    onChange={proc => { const patch: any = { processor: proc || '' }; const h = connectors.byKey(proc)?.host; if (h && !srcDraft.portal_url) patch.portal_url = `https://${h}/`; setSrcDraft({ ...srcDraft, ...patch }) }}
                    onCreate={proc => { const patch: any = { processor: proc }; const h = connectors.byKey(proc)?.host; if (h && !srcDraft.portal_url) patch.portal_url = `https://${h}/`; setSrcDraft({ ...srcDraft, ...patch }) }}
                    placeholder="pick or type a processor…" ariaLabel="Processor" />
                </div></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Distributor<br />
                <select style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} value={srcDraft.distributor_id || ''} onChange={e => setSrcDraft({ ...srcDraft, distributor_id: e.target.value })}>
                  <option value="">—</option>
                  {distributors.map((d: any) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Carrier<br />
                <select style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} value={srcDraft.carrier_id || ''} onChange={e => setSrcDraft({ ...srcDraft, carrier_id: e.target.value })}>
                  <option value="">—</option>
                  {carriers.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Portal URL<br />
                <input style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} placeholder="https://…" value={srcDraft.portal_url || ''} onChange={e => setSrcDraft({ ...srcDraft, portal_url: e.target.value })} /></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Account ID<br />
                <input style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} placeholder="Processor Account ID" value={srcDraft.account_id || ''} onChange={e => setSrcDraft({ ...srcDraft, account_id: e.target.value })} /></label>
              {/* A LOGIN CAN BELONG TO A STORE, AND CAN BE ASKED FOR HISTORY (index §COMMCALC-59,
                  mig 1116). Both are per-login config: a portal that issues one login per store makes
                  the login itself the store attribution, and a login that declares where its history
                  starts is caught up one window at a time by the daily pull. Blank = today's
                  behaviour exactly (a company-wide login, recent window only). */}
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Store this login belongs to (blank = the whole company)<br />
                <input style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} placeholder="store code, e.g. B-1115" value={srcDraft.store_code || ''} onChange={e => setSrcDraft({ ...srcDraft, store_code: e.target.value })} /></label>
              <div style={{ display: 'flex', gap: 8 }}>
                <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)', flex: 1 }}>Pull history from (blank = recent days only)<br />
                  {/* DateField, not a bare date input: the calendar must open on a click anywhere in
                      the field (§the one home for picking a date). */}
                  <DateField style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} value={srcDraft.history_from || ''} onChange={e => setSrcDraft({ ...srcDraft, history_from: e.target.value })} /></label>
                <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)', width: 150 }}>Days per catch-up run<br />
                  <input type="number" min={1} max={45} style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} placeholder="7" value={srcDraft.history_chunk_days ?? ''} onChange={e => setSrcDraft({ ...srcDraft, history_chunk_days: e.target.value === '' ? null : Number(e.target.value) })} /></label>
              </div>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>User ID<br />
                <input style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} value={srcDraft.username || ''} onChange={e => setSrcDraft({ ...srcDraft, username: e.target.value })} /></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Password{srcDraft.id ? ' (blank = keep saved)' : ''}<br />
                <input type="password" style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} value={srcDraft.password || ''} onChange={e => setSrcDraft({ ...srcDraft, password: e.target.value })} /></label>
              {/* §COMMCALC-112 — the authenticator secret this login signs in with when nobody is at
                  the keyboard. WRITE-ONLY: the API accepts it and strips it from every read, so this
                  field is blank on an edit and the chip beside the label is all the page ever learns
                  about it. Only ever paste a secret for an account YOU enrolled in an authenticator
                  app — it is the same shared secret your own app holds. */}
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>
                Authenticator secret{srcDraft.id ? ' (blank = keep saved)' : ''}{' '}
                {srcDraft.has_totp && (srcDraft.totp_valid
                  ? <span style={{ color: 'var(--c-fg-16794a)' }}>✓ saved</span>
                  : <span style={{ color: 'var(--c-fg-b91c1c)' }}>⚠ saved but unusable</span>)}
                <br />
                <input type="password" autoComplete="new-password" style={{ width: '100%', padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, marginTop: 4 }} placeholder="only if this portal account uses an authenticator app" value={srcDraft.totp_secret || ''} onChange={e => setSrcDraft({ ...srcDraft, totp_secret: e.target.value })} />
                <span style={{ display: 'block', fontSize: 10.5, color: 'var(--text3)', marginTop: 2 }}>
                  {srcDraft.has_totp && !srcDraft.totp_valid
                    ? 'The saved secret cannot be read as base32 (letters A–Z, digits 2–7) — paste it again from the portal.'
                    : 'Paste the setup key the portal showed beside its QR code (an otpauth:// link works too). With it saved, a scheduled pull can get past 2FA on its own instead of waiting for you.'}
                </span></label>
              <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Egress proxy (optional)<br />
                <div style={{ display: 'flex', gap: 6, marginTop: 4 }}>
                  <input style={{ flex: 1, padding: '7px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13 }} placeholder="http://user:pass@host:port" value={srcDraft.proxy_url || ''} onChange={e => setSrcDraft({ ...srcDraft, proxy_url: e.target.value })} />
                  <button type="button" className="btn btn-secondary" style={{ fontSize: 12, whiteSpace: 'nowrap' }} disabled={proxyBusy} onClick={testProxy}>{proxyBusy ? 'Testing…' : '🧪 Test proxy'}</button>
                </div></label>
            </div>
            {proxyTest && (
              <div style={{ margin: '0 0 8px', padding: '8px 10px', borderRadius: 8, fontSize: 12.5,
                background: proxyTest.proxy?.ok ? (proxyTest.routed_through_proxy && proxyTest.is_us ? 'var(--c-bg-ecfdf5)' : 'var(--c-bg-fffbeb)') : 'var(--c-bg-fef2f2)',
                border: `1px solid ${proxyTest.proxy?.ok ? (proxyTest.routed_through_proxy && proxyTest.is_us ? 'var(--c-bg-a7f3d0)' : 'var(--c-bg-fde68a)') : 'var(--c-bg-fecaca)'}` }}>
                <div style={{ fontWeight: 600 }}>{proxyTest.summary}</div>
                {proxyTest.proxy?.ok && (
                  <div style={{ color: 'var(--text2)', marginTop: 3 }}>
                    Egress IP <b>{proxyTest.proxy.ip}</b> · {proxyTest.proxy.city || '?'}, {proxyTest.proxy.region || '?'} {proxyTest.proxy.country || '?'} · {proxyTest.proxy.org || ''} · {proxyTest.proxy.elapsed_ms}ms
                    {proxyTest.direct?.ip && <span style={{ color: 'var(--text3)' }}> · (server’s own IP: {proxyTest.direct.ip})</span>}
                  </div>
                )}
              </div>
            )}
            <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 8px' }}>
              💡 If Log in returns “Something doesn&apos;t look right” / an anti-bot page, the portal is blocking the
              server&apos;s datacenter IP. Enter a <b>residential / allow-listed proxy</b> above to route the login
              through it (leave blank otherwise).
            </p>
            {/* mig 307 — unattended 2FA: read the code the portal emails out of the ingestion mailbox so a
                scheduled pull can re-login with nobody at the keyboard. Off by default: automating the second
                factor is a deliberate operator trade (anyone who can read the mailbox can finish this login). */}
            <div style={{ margin: '0 0 8px', padding: '8px 10px', borderRadius: 8, border: '1px dashed var(--border)' }}>
              <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center', fontWeight: 600 }}
                title="When a scheduled pull finds the session expired, log in headlessly and read the 2-factor code from the ingestion mailbox configured above — no human needed. Anyone able to read that mailbox can then complete this login, which is why this is per-login and off by default.">
                <input type="checkbox" checked={!!srcDraft.oob_enabled} onChange={e => setSrcDraft({ ...srcDraft, oob_enabled: e.target.checked })} />
                🤖 Unattended login — read the 2FA code from the ingestion mailbox</label>
              <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>
                Only needed when the portal <b>e-mails</b> its code. If you saved an authenticator
                secret above, that is used instead and nothing here has to be filled in.
              </div>
              {!!srcDraft.oob_enabled && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginTop: 8 }}>
                  <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Code mail — sender contains<br />
                    <input style={{ width: '100%', padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, marginTop: 3 }} placeholder="the portal's sender domain" value={srcDraft.oob_from_contains || ''} onChange={e => setSrcDraft({ ...srcDraft, oob_from_contains: e.target.value })} /></label>
                  <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }}>Subject contains<br />
                    <input style={{ width: '100%', padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, marginTop: 3 }} placeholder="e.g. verification code" value={srcDraft.oob_subject_contains || ''} onChange={e => setSrcDraft({ ...srcDraft, oob_subject_contains: e.target.value })} /></label>
                  <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }} title="Only needed when the portal's code isn't a plain 4–8 digit number (group 1 wins if the pattern has one).">Code pattern (optional regex)<br />
                    <input style={{ width: '100%', padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, marginTop: 3 }} placeholder="leave blank to auto-detect digits" value={srcDraft.oob_code_regex || ''} onChange={e => setSrcDraft({ ...srcDraft, oob_code_regex: e.target.value })} /></label>
                  <div style={{ display: 'flex', gap: 10 }}>
                    <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }} title="Exact digit count when known (blank = accept 4–8).">Code length<br />
                      <input type="number" min={3} max={10} style={{ width: 64, padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, marginTop: 3 }} value={srcDraft.oob_code_length ?? ''} onChange={e => setSrcDraft({ ...srcDraft, oob_code_length: e.target.value === '' ? null : Number(e.target.value) })} /></label>
                    <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)' }} title="Security control: a code older than this is refused outright — raising it widens the replay window.">Max code age (s)<br />
                      <input type="number" min={30} max={3600} style={{ width: 80, padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, marginTop: 3 }} value={srcDraft.oob_max_age_seconds ?? 300} onChange={e => setSrcDraft({ ...srcDraft, oob_max_age_seconds: Number(e.target.value) || 300 })} /></label>
                  </div>
                </div>
              )}
            </div>
            <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
              <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center' }}>
                <input type="checkbox" checked={!!srcDraft.enabled} onChange={e => setSrcDraft({ ...srcDraft, enabled: e.target.checked })} /> Enabled (auto-pull once the scraper is wired)</label>
              {/* mig 242 — a signed-in session that expires before anything is pulled is worthless. */}
              <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center' }} title="As soon as a live login succeeds, pull this login's reports on that same trusted browser. Turn off only if you want to sign in without importing.">
                <input type="checkbox" checked={srcDraft.auto_pull_after_login !== false} onChange={e => setSrcDraft({ ...srcDraft, auto_pull_after_login: e.target.checked })} /> Pull reports right after login</label>
              <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center' }} title="How many months back each pull covers (each report's own cap still applies).">
                Months back
                <input type="number" min={1} max={12} value={srcDraft.months_back ?? 2} onChange={e => setSrcDraft({ ...srcDraft, months_back: Number(e.target.value) || 2 })} style={{ width: 56, padding: '4px 6px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13 }} /></label>
              <div style={{ flex: 1 }} />
              <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setSrcDraft(null)}>Cancel</button>
              <button className="btn btn-primary" style={{ fontSize: 12 }} onClick={saveSource}>💾 Save login</button>
            </div>
            {/* Processor-specific how-tos render only for processors this tenant actually has a login
                row for — a tenant never sees another carrier's processor vocabulary (owner 2026-09-04). */}
            <p style={{ fontSize: 12, color: 'var(--text3)', margin: '8px 0 0' }}>
              {/* A how-to that tells someone to sign in is WRONG for a connector whose login route is
                  switched off, so the two variants are chosen by `route_policy`, never by the vendor
                  name (mig 998). The sign-in instructions are kept verbatim for the day the route is
                  re-opened — the config row is the switch, not this copy. */}
              {sources.some((s: any) => !!declaredPos && posSquash(s.processor) === posSquash(declaredPos) && routeOff(s)) ? <>
                <b>POS sales reports (daily Sales Transaction Details):</b> the automatic portal login for this
                connector is <b>switched off</b> — {sources.find((s: any) => routeOff(s))?.route_policy?.reason}
                {' '}Do not try to sign in or re-authenticate it; nothing is broken. These reports arrive through
                the <b>email subscription</b> instead: schedule them from the portal to the ingestion mailbox
                configured at the top of this page, and they import automatically (→ daily feed + Sales Feed
                Recon). If the vendor re-opens the login later, one config row switches it back on and the
                instructions below apply again.<br /><br /></>
              : sources.some((s: any) => !!declaredPos && posSquash(s.processor) === posSquash(declaredPos)) && <>
                <b>{posWord} (daily sales export):</b> processor <code>{declaredPos}</code>, the portal URL your {posWord}
                reports site uses, fill User ID + Password (Account ID optional), Save, then
                click <b>🔐 Log in</b> in the table above and enter the 2-factor code when prompted. A POS portal often
                blocks the server&apos;s datacenter IP, so set a <b>residential / allow-listed proxy</b> above first —
                otherwise Log in returns an anti-bot page. The signed-in session is saved and reused (~90 days) so
                sales stops relying on the email feed.<br /><br /></>}
              {sources.some((s: any) => ['vidapay', 'total_access'].includes((s.processor || '').toLowerCase())) && <>
                For VidaPay / Total Access: fill Account ID + User ID + Password, Save, then click <b>🔐 Log in</b> in the
                table above. The portal will text/email a 2-factor code — enter it when prompted. The signed-in session
                is saved and reused for scheduled pulls; when it expires the status shows <b>🔒 Needs 2FA</b> and you just
                log in again.<br /><br /></>}
              {/* The generic "click Log in" line is suppressed when EVERY login on this page has its
                  route switched off — otherwise the page's closing instruction would be the one
                  remedy that no longer applies to anything the tenant has. */}
              {(sources.length === 0 || sources.some((s: any) => !routeOff(s))) ? <>
                Fill the login fields, Save, then click <b>🔐 Log in</b> in the table above and enter the 2-factor code
                when prompted. Credentials are never hard-coded — they live only in this form.</>
              : <>Every portal login configured here has its automatic sign-in switched off by config, so there is
                nothing to log in to. These reports arrive through the email subscription above. Credentials are
                never hard-coded — they live only in this form, and are kept for the day a route re-opens.</>}
            </p>
          </div>
        )}
      </div>

      {/* ── Custom-sheet → standard-report mapper (header-at-setup wiring) ── */}
      {mapper && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }} onClick={() => { setMapper(null); setMapData(null) }}>
          <div className="card" style={{ padding: 18, width: 820, maxWidth: '94vw' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
              <div style={{ fontWeight: 700, fontSize: 15 }}>🔗 Map “{mapper.label}” to a standard report</div>
              <div style={{ flex: 1 }} />
              <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => { setMapper(null); setMapData(null) }}>Close</button>
            </div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 12 }}>
              Pick the standard report this sheet feeds, then confirm which incoming column maps to each field. Saving wires
              the backend — captured rows flow into that report automatically, no developer needed.
            </div>
            {!mapData ? <div style={{ color: 'var(--text3)', fontSize: 13 }}>Reading the report header…</div>
              : mapData.error ? <div style={{ color: 'var(--c-fg-dc2626)', fontSize: 13 }}>❌ {mapData.error}</div>
              : (
                <div>
                  {/* detected header */}
                  <div style={{ fontSize: 12, marginBottom: 10 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <b>Detected columns</b>
                      <span style={{ color: 'var(--text3)' }}>
                        ({mapData.source === 'captured' ? 'from captured data'
                          : String(mapData.source || '').startsWith('email') ? 'auto-read from the mailbox'
                          : String(mapData.source || '').startsWith('sample') ? 'from your uploaded sample'
                          : 'none yet'})
                      </span>
                      <div style={{ flex: 1 }} />
                      <label className="btn btn-secondary" style={{ fontSize: 11, padding: '2px 8px', cursor: 'pointer', opacity: mapBusy === 'sample' ? 0.6 : 1 }}>
                        {mapBusy === 'sample' ? 'Reading…' : '⬆ Upload a sample'}
                        <input type="file" accept=".csv,.txt,.xlsx,.xls" style={{ display: 'none' }} disabled={mapBusy === 'sample'}
                          onChange={e => { const inp = e.target as HTMLInputElement; const f = inp.files?.[0]; if (f) uploadSample(f); inp.value = '' }} />
                      </label>
                    </div>
                    <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {(mapData.columns || []).length === 0
                        ? <span style={{ color: 'var(--text3)' }}>No header found yet — <b>upload a sample</b> of this report (right), or run a sweep so the file arrives from email, then reopen this.</span>
                        : (mapData.columns || []).map((c: string) => <code key={c} style={{ background: 'var(--surface2)', padding: '1px 6px', borderRadius: 4, fontSize: 11 }}>{c}</code>)}
                    </div>
                  </div>
                  {/* dataset picker */}
                  <div style={{ marginBottom: 12 }}>
                    <label style={{ fontSize: 12, fontWeight: 600, marginRight: 8 }}>Standard report / dataset</label>
                    <select value={mapData._sel || ''} disabled={mapBusy === 'load'}
                      onChange={e => { const ds = e.target.value; if (ds) openMapper(mapper, ds); else setMapData((d: any) => ({ ...d, _sel: '', fields: [], suggestions: [] })) }}
                      style={{ ...sel, minWidth: 260 }}>
                      <option value="">— capture only (no mapping) —</option>
                      {(mapData.datasets || []).map((d: any) => <option key={d.dataset} value={d.dataset}>{d.dataset} → {sourceLabel(d.table)} ({d.fields} fields)</option>)}
                    </select>
                    {mapBusy === 'load' && <span style={{ fontSize: 12, color: 'var(--text3)', marginLeft: 8 }}>loading…</span>}
                  </div>
                  {/* field mapping */}
                  {mapData._sel && (mapData.fields || []).length > 0 && (
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                      <thead><tr style={{ background: 'var(--surface2)' }}>{['Standard field', 'Incoming column', ''].map(h => <th key={h} style={{ textAlign: 'left', padding: '5px 8px', color: 'var(--text2)', fontSize: 11 }}>{h}</th>)}</tr></thead>
                      <tbody>
                        {(mapData.fields || []).map((f: any) => {
                          const sug = (mapData.suggestions || []).find((s: any) => s.target_field === f.target_field)
                          const src = (mapData._rules || {})[f.target_field] || ''
                          const sampleVal = src ? String(((mapData.sample || [])[0] || {})[src] ?? '') : ''
                          return (
                            <tr key={f.target_field} style={{ borderTop: '1px solid var(--border)' }}>
                              <td style={{ padding: '4px 8px' }}>{f.label}{f.required ? <span style={{ color: 'var(--c-fg-dc2626)' }}> *</span> : ''} <span style={{ color: 'var(--text3)' }}>({f.target_field})</span></td>
                              <td style={{ padding: '4px 8px' }}>
                                <select value={src} onChange={e => mapSetSource(f.target_field, e.target.value)} style={{ ...sel, minWidth: 200 }}>
                                  <option value="">— none —</option>
                                  {(mapData.columns || []).map((c: string) => <option key={c} value={c}>{c}</option>)}
                                </select>
                              </td>
                              <td style={{ padding: '4px 8px', color: 'var(--text3)', fontSize: 11 }}>
                                {sampleVal ? <span title="first sample value">e.g. “{sampleVal.length > 24 ? sampleVal.slice(0, 24) + '…' : sampleVal}”</span> : (sug?.confidence ? `auto: ${sug.confidence}` : '')}
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  )}
                  <div style={{ marginTop: 14, display: 'flex', gap: 8, alignItems: 'center' }}>
                    <button className="btn btn-primary" disabled={mapBusy === 'save'} onClick={saveMapping} style={{ fontSize: 13 }}>
                      {mapBusy === 'save' ? 'Saving…' : (mapData._sel ? 'Save mapping & wire it' : 'Save (capture only)')}
                    </button>
                    <span style={{ fontSize: 11, color: 'var(--text3)' }}>Required fields marked <span style={{ color: 'var(--c-fg-dc2626)' }}>*</span>. Unmapped fields stay empty.</span>
                  </div>
                </div>
              )}
          </div>
        </div>
      )}

      {/* ── Custom-sheet data viewer ── */}
      {viewer && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }} onClick={() => setViewer(null)}>
          <div className="card" style={{ padding: 18, width: 900, maxWidth: '94vw' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
              <div style={{ fontWeight: 700, fontSize: 15 }}>👁 {viewer.label} <span style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 12 }}>({viewer.report_key})</span></div>
              <div style={{ flex: 1 }} />
              <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setViewer(null)}>Close</button>
            </div>
            {!viewData ? <div style={{ color: 'var(--text3)', fontSize: 13 }}>Loading…</div>
              : viewData.error ? <div style={{ color: 'var(--c-fg-dc2626)', fontSize: 13 }}>❌ {viewData.error}</div>
              : (viewData.rows || []).length === 0 ? <div style={{ color: 'var(--text3)', fontSize: 13 }}>No data captured yet for this sheet. Add a matching filename pattern above and run the sweep.</div>
              : (
                <div style={{  }}>
                  <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 6 }}>{viewData.count} row(s){viewData.periods?.length ? ` · periods: ${viewData.periods.join(', ')}` : ''} · showing first 500</div>
                  <table style={{ borderCollapse: 'collapse', fontSize: 12, minWidth: '100%' }}>
                    <thead><tr style={{ background: 'var(--surface2)' }}>{(viewData.columns || []).map((c: string) => <th key={c} style={{ textAlign: 'left', padding: '5px 8px', whiteSpace: 'nowrap', borderBottom: '1px solid var(--border)' }}>{c}</th>)}</tr></thead>
                    <tbody>
                      {(viewData.rows || []).slice(0, 500).map((row: any, i: number) => (
                        <tr key={i} style={{ borderTop: '1px solid var(--border)' }}>
                          {(viewData.columns || []).map((c: string) => <td key={c} style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>{String(row[c] ?? '')}</td>)}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
          </div>
        </div>
      )}

      {/* ── 2FA challenge modal: entered after 🔐 Log in reaches the verification step ── */}
      {twoFa && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }} onClick={() => { if (!authBusy) { setTwoFa(null); setCode('') } }}>
          <div className="card" style={{ padding: 22, width: 380, maxWidth: '92vw' }} onClick={e => e.stopPropagation()}>
            <div style={{ fontWeight: 700, fontSize: 16, marginBottom: 6 }}>🔒 Two-factor verification</div>
            <p style={{ fontSize: 13, color: 'var(--text2)', margin: '0 0 12px' }}>
              Enter the verification code the portal just sent{twoFa.hint ? <> to <b>{twoFa.hint}</b></> : ' to you'} for
              login <b>{twoFa.source?.label || twoFa.source?.username || twoFa.source?.processor}</b>.
            </p>
            <input autoFocus inputMode="numeric" value={code} onChange={e => setCode(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') verify2fa() }}
              placeholder="123456" style={{ width: '100%', padding: '10px 12px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 18, letterSpacing: 3, textAlign: 'center', marginBottom: 12 }} />
            <details style={{ marginBottom: 12, fontSize: 12, color: 'var(--text2)' }}>
              <summary style={{ cursor: 'pointer', fontWeight: 600 }}>Not receiving the code?</summary>
              <div style={{ marginTop: 6, lineHeight: 1.6 }}>
                The portal sends the code to the phone/email registered <b>on that portal account</b>{twoFa.hint ? <> — it shows <b>{twoFa.hint}</b></> : ''}, not to this device. If you don’t get it:
                <ul style={{ margin: '6px 0 0 16px', padding: 0 }}>
                  <li>Confirm the destination above is a phone/email <b>you control</b>. If it’s stale/someone else’s, log into the portal directly (normal browser) and update the 2-factor contact in its <b>account / security settings</b>, or have that person relay the code.</li>
                  <li>For an <b>email</b> code, check <b>spam/junk</b>. For <b>SMS</b>, make sure the number can receive short-code texts.</li>
                  <li>If the portal uses an <b>authenticator app</b> (no text is sent), open that app and enter the current 6-digit code.</li>
                  <li>Each <b>↻ Resend</b> sends a <b>new</b> code and voids the previous one — use the latest, and don’t press Log in repeatedly.</li>
                </ul>
              </div>
            </details>
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', alignItems: 'center' }}>
              <button className="btn btn-secondary" style={{ fontSize: 13 }} disabled={authBusy === 'verify'} onClick={() => startLogin(twoFa.source)}>↻ Resend</button>
              <button className="btn btn-secondary" title="See the exact 2FA screen the headless browser is on" style={{ fontSize: 13 }} onClick={() => openShot(twoFa.source)}>📷</button>
              <div style={{ flex: 1 }} />
              <button className="btn btn-secondary" style={{ fontSize: 13 }} disabled={!!authBusy} onClick={() => { setTwoFa(null); setCode('') }}>Cancel</button>
              <button className="btn btn-primary" style={{ fontSize: 13 }} disabled={authBusy === 'verify' || !code.trim()} onClick={verify2fa}>{authBusy === 'verify' ? 'Verifying…' : 'Verify'}</button>
            </div>
          </div>
        </div>
      )}

      {/* ── 🔴 LIVE login: one persistent browser, watched via a streamed screenshot; code sent ONCE ── */}
      {live && (() => {
        const ph = liveState?.phase || 'starting'
        const showCode = ph === 'awaiting_code' || (ph === 'error' && liveState?.shot) || ph === 'verifying'
        const done = ph === 'authenticated'
        const badge: Record<string, { t: string; c: string; b: string }> = {
          starting: { t: '⏳ Starting…', c: 'var(--c-fg-1e40af)', b: 'var(--c-bg-dbeafe)' },
          login: { t: '⏳ Signing in…', c: 'var(--c-fg-1e40af)', b: 'var(--c-bg-dbeafe)' },
          human_action: { t: '🧑 Your turn — solve the check', c: 'var(--c-fg-9a3412)', b: 'var(--c-bg-ffedd5)' },
          awaiting_code: { t: '🔒 Enter the code', c: 'var(--c-fg-9a3412)', b: 'var(--c-bg-ffedd5)' },
          verifying: { t: '⏳ Verifying…', c: 'var(--c-fg-1e40af)', b: 'var(--c-bg-dbeafe)' },
          action_needed: { t: '👆 Click Next in the view', c: 'var(--c-fg-9a3412)', b: 'var(--c-bg-ffedd5)' },
          authenticated: { t: '✅ Signed in', c: 'var(--c-fg-166534)', b: 'var(--c-bg-dcfce7)' },
          pulling: { t: '⏳ Pulling reports…', c: 'var(--c-fg-1e40af)', b: 'var(--c-bg-dbeafe)' },
          error: { t: '⚠️ Error', c: 'var(--c-fg-991b1b)', b: 'var(--c-bg-fee2e2)' },
          cancelled: { t: '○ Cancelled', c: 'var(--text3)', b: 'var(--surface2)' },
          idle: { t: '○ Idle', c: 'var(--text3)', b: 'var(--surface2)' },
        }
        const bd = badge[ph] || badge.starting
        return (
          <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 60 }} onClick={() => closeLive(true)}>
            <div className="card" style={{ padding: 18, width: 720, maxWidth: '95vw', maxHeight: '92vh', overflow: 'auto' }} onClick={e => e.stopPropagation()}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                <div style={{ fontWeight: 700, fontSize: 15 }}>🔴 Live login — <span style={{ fontWeight: 400 }}>{live.source?.label || live.source?.username || live.source?.processor}</span></div>
                <span style={{ display: 'inline-block', padding: '1px 8px', borderRadius: 999, fontSize: 11, fontWeight: 700, color: bd.c, background: bd.b }}>{bd.t}</span>
                <div style={{ flex: 1 }} />
                {/* THE CAPTURE BELONGS WHERE THE SESSION IS (owner, 2026-10-31: "opening 2 tabs is
                    not a good relaible way for a user , it is a work around"). The report filters are
                    read THROUGH this live session, so sending the operator out of this window to find
                    the button meant closing the window — and closing it during the post-login pull
                    cancelled the session the capture needed. This opens the SAME PortalReportEditor
                    (one home for folding a captured declaration into the rows, no copy of it here) on
                    top of this window, which stays open underneath with the session alive. */}
                {liveState?.signed_in && live?.source && (
                  <button className="btn btn-secondary" style={{ fontSize: 12 }}
                          title="Read this login's report pages through THIS live session and fill in each report's filters — the window stays open and the session stays signed in"
                          onClick={() => setReportsFor(live.source)}>📄 Reports &amp; filters</button>
                )}
                {/* One exit, labelled for what it actually does. While the session is NOT signed in,
                    leaving ends the login attempt; once it IS signed in the browser stays open on the
                    server for the report capture and the pull, so the button says so. The green
                    "Signed in" bar further down also carries a Done, but only once the pull has
                    RESULTS — during the pull this was the only control on screen, and it cancelled. */}
                {liveState?.signed_in
                  ? <button className="btn btn-secondary" style={{ fontSize: 12 }} title="Closes this window and LEAVES the portal session signed in on the server, so Reports → Read this page and ▶ Pull now can use it" onClick={() => closeLive(false)}>Done — keep the session</button>
                  : <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => closeLive(true)}>Close</button>}
              </div>
              <p style={{ fontSize: 12.5, color: 'var(--text2)', margin: '0 0 4px' }}>{liveState?.message || 'Starting…'}</p>
              {/* §COMMCALC-31 — the owner's 2026-10-26 report was "it should show what is going on, it
                  seems nothing is moving". The phase line above is a standing instruction and does not
                  move; this one is the step in flight and the age of the newest frame, so a stalled
                  session and a working one no longer look identical. Rendered only when the backend
                  sends it — never a fabricated "working…". */}
              {!done && liveState?.activity?.doing && (
                <p style={{ fontSize: 11.5, color: 'var(--text2)', margin: '0 0 10px', fontVariantNumeric: 'tabular-nums' }}>
                  ⏳ {liveState.activity.doing}
                  {typeof liveState.activity.doing_age_s === 'number' ? ` · ${liveState.activity.doing_age_s.toFixed(1)}s` : ''}
                  {typeof liveState.activity.frame_age_s === 'number' ? ` · screen updated ${liveState.activity.frame_age_s.toFixed(1)}s ago` : ' · no frame yet'}
                </p>
              )}
              {/* §COMMCALC-106 — the two things the live view used to say nothing about. */}
              {liveEnded && (
                <div style={{ fontSize: 12.5, color: 'var(--c-fg-9a3412)', margin: '0 0 8px', fontWeight: 700, padding: '8px 10px', borderRadius: 8, background: 'var(--c-bg-fff7ed)', border: '1px solid var(--c-bg-fdba74)' }}>
                  ⌛ {liveEnded}
                </div>
              )}
              {!liveEnded && liveRefused && (
                <div style={{ fontSize: 12.5, color: 'var(--c-fg-9a3412)', margin: '0 0 8px', fontWeight: 600, padding: '8px 10px', borderRadius: 8, background: 'var(--c-bg-fff7ed)', border: '1px solid var(--c-bg-fdba74)' }}>
                  ⚠️ The live browser did not accept that click: {liveRefused}
                </div>
              )}
              {ph === 'human_action' ? (
                <div style={{ fontSize: 12.5, color: 'var(--c-fg-9a3412)', margin: '0 0 6px', fontWeight: 700, padding: '8px 10px', borderRadius: 8, background: 'var(--c-bg-fff7ed)', border: '1px solid var(--c-bg-fdba74)' }}>
                  🧑 Human check detected. <b>Solve the “I’m not a robot” box directly in the live view below</b>, then click the portal’s <b>Sign in</b> button. You’re driving this login now — clicks, typing and scrolling all go straight to the live browser.
                </div>
              ) : !done && liveState?.shot && (
                <div style={{ fontSize: 11.5, color: 'var(--c-fg-9a3412)', margin: '0 0 6px', fontWeight: 600 }}>
                  👆 Click, type and scroll directly on the screen below to drive the live browser (click once to focus it, then type — e.g. press the portal’s <b>Next</b>/<b>Sign in</b> button).
                </div>
              )}
              <div
                ref={liveViewRef}
                tabIndex={done ? -1 : 0}
                onKeyDown={done ? undefined : keyLive}
                onWheel={done ? undefined : wheelLive}
                onFocus={() => setLiveFocused(true)}
                onBlur={() => setLiveFocused(false)}
                style={{ position: 'relative', minHeight: 220, background: 'var(--surface2)', borderRadius: 8, border: `2px solid ${(!done && liveFocused) ? 'var(--c-bg-f97316)' : 'var(--border)'}`, display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 12, outline: 'none' }}>
                {liveState?.shot
                  // eslint-disable-next-line @next/next/no-img-element
                  ? <img src={liveState.shot} alt="Live login screen" draggable={false} onClick={done ? undefined : clickLive} onDoubleClick={done ? undefined : dblClickLive} style={{ maxWidth: '100%', borderRadius: 6, cursor: done ? 'default' : 'crosshair', userSelect: 'none' }} />
                  : <div style={{ color: 'var(--text3)', fontSize: 13, padding: 30 }}>Opening the portal in a live browser… the screen appears here in a moment.</div>}
                {!done && liveState?.shot && (
                  <div style={{ position: 'absolute', top: 6, right: 8, fontSize: 10.5, fontWeight: 600, padding: '1px 7px', borderRadius: 999, color: liveFocused ? 'var(--c-fg-9a3412)' : 'var(--text3)', background: liveFocused ? 'var(--c-bg-ffedd5)' : 'var(--surface)', border: '1px solid var(--border)' }}>
                    {liveFocused ? '⌨ typing here' : 'click to type here'}
                  </div>)}
              </div>
              {done ? (() => {
                // SIGNED IN IS NOT IMPORTED. The reports are now pulled automatically the moment the
                // login succeeds (mig 242 auto_pull_after_login), and this block reports THAT outcome —
                // a 0-row pull is amber with the next step, never a green "session saved" full stop.
                const p = liveState?.pull || {}
                const green = p.ran && p.delivered
                const amber = p.ran && p.delivered === false
                return (
                  <div style={{ padding: '10px 12px', borderRadius: 8, background: amber ? 'var(--c-bg-fff7ed)' : 'var(--c-bg-dcfce7)', color: amber ? 'var(--c-fg-9a3412)' : 'var(--c-fg-166534)', fontSize: 13, border: amber ? '1px solid var(--c-bg-fdba74)' : undefined }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <span style={{ fontWeight: 700 }}>
                        {green ? `✅ Signed in and imported ${p.rows ?? ''} row(s).`
                          : amber ? '⚠️ Signed in — but nothing was imported.'
                            : liveState?.auto_pull === false ? '✅ Signed in — the session is saved (automatic pull is switched off for this login).'
                              : '✅ Signed in — the session is saved and reused until it expires.'}
                      </span>
                      <div style={{ flex: 1 }} />
                      {(green || amber) && <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => live?.source && openPullDiag(live.source)}>🔧 What the pull saw</button>}
                      <button className="btn btn-primary" style={{ fontSize: 13 }} onClick={() => closeLive(false)}>Done</button>
                    </div>
                    {p.ran && p.status && <div style={{ marginTop: 6, fontSize: 12.5, whiteSpace: 'normal' }}>{p.status}</div>}
                    {amber && (
                      <div style={{ marginTop: 6, fontSize: 12 }}>
                        {p.reason === 'report_not_listed' && p.options?.length > 0
                          ? <>This portal&apos;s Reports list actually offers: <b>{p.options.slice(0, 8).join(', ')}</b>. Put those exact names on <a href="/commcalc/report-mappings">Report mapping</a>, then press ▶ Pull now.</>
                          : p.reason === 'no_reports_page'
                            ? <>The pull could not open the portal&apos;s Reports page from where the login landed. Open <b>🔧 What the pull saw</b> — it lists the menu links this login really has.</>
                            : ['results_never_rendered', 'run_control_missing', 'export_link_missing', 'export_download_failed', 'report_select_missing'].includes(p.reason)
                              /* NOT a naming problem and NOT "the portal has no data" — the reports could not be
                                 scraped. Sending the operator to Report mapping here is what wasted a day. */
                              ? <>The portal <b>was reached and the reports were selected</b>, but their results could not be scraped (<code>{p.reason}</code>). This is <b>not</b> a statement that the portal has no data, and the report names are fine. Open <b>🔧 What the pull saw</b> for the per-report detail.</>
                              : p.reason === 'portal_reported_empty'
                                ? <>The portal ran the reports and displayed its own “no records” message — there genuinely is nothing to import for this window.</>
                                : <>Open <b>🔧 What the pull saw</b> for the per-report detail, or fix the report names on <a href="/commcalc/report-mappings">Report mapping</a>.</>}
                      </div>
                    )}
                  </div>
                )
              })() : showCode ? (
                <div>
                  <input autoFocus inputMode="numeric" value={liveCode} onChange={e => setLiveCode(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter') submitLive() }} placeholder="123456"
                    style={{ width: '100%', padding: '10px 12px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 18, letterSpacing: 3, textAlign: 'center', marginBottom: 10 }} />
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <button className="btn btn-secondary" style={{ fontSize: 13 }} disabled={liveBusy} onClick={resendLive}>↻ Resend</button>
                    {live?.source?.has_totp && (
                      <button className="btn btn-secondary" style={{ fontSize: 13 }} disabled={liveBusy} onClick={submitTotp}
                        title="This login has an authenticator-app secret configured — submit the code your authenticator would show right now.">🔑 Use authenticator code</button>
                    )}
                    <span style={{ fontSize: 11.5, color: 'var(--text3)' }}>The code is sent ONCE to this same live browser — enter the latest code; Resend voids the previous one.</span>
                    <div style={{ flex: 1 }} />
                    <button className="btn btn-primary" style={{ fontSize: 13 }} disabled={liveBusy || !liveCode.trim() || ph === 'verifying'} onClick={submitLive}>{ph === 'verifying' ? 'Verifying…' : 'Submit code'}</button>
                  </div>
                </div>
              ) : ph === 'action_needed' ? (
                <div style={{ padding: '10px 12px', borderRadius: 8, background: 'var(--c-bg-ffedd5)', color: 'var(--c-fg-9a3412)', fontSize: 13 }}>
                  ✅ Your code was accepted — just <b>click the blue Next button</b> on the screen above to finish trusting this device. (The click is sent straight to the live browser.)
                </div>
              ) : ph === 'human_action' ? (
                <div style={{ padding: '10px 12px', borderRadius: 8, background: 'var(--c-bg-ffedd5)', color: 'var(--c-fg-9a3412)', fontSize: 13 }}>
                  🧑 <b>Solve the “I’m not a robot” check in the live view above</b>, then click the portal’s <b>Sign in</b> button. Everything you click, type or scroll goes straight to the live browser — take your time, nothing is auto-submitted past the check.
                </div>
              ) : (
                <div style={{ fontSize: 12.5, color: 'var(--text3)' }}>{ph === 'error' || ph === 'cancelled' ? 'Close this and try again, or use 🔐 Log in as a fallback.' : 'Watch the live screen above — the code box appears here once the portal challenges.'}</div>
              )}
            </div>
          </div>
        )
      })()}

      {/* ── 🔧 What the pull saw — the last pull's per-report outcome + the portal's own vocabulary ── */}
      {pullDiag && (() => {
        const d = pullDiag.diag || null
        const opts: string[] = (d?.calibration?.portal_report_options || d?.probe?.report_options || [])
        const navs: any[] = (d?.probe?.nav_links || [])
        return (
          <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 60 }} onClick={() => setPullDiag(null)}>
            <div className="card" style={{ padding: 18, width: 880, maxWidth: '94vw' }} onClick={e => e.stopPropagation()}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10, flexWrap: 'wrap' }}>
                <div style={{ fontWeight: 700, fontSize: 15 }}>🔧 What the pull saw — <span style={{ fontWeight: 400 }}>{pullDiag.label}</span></div>
                {pullDiag.at && <span style={{ color: 'var(--text3)', fontSize: 12 }}>{new Date(pullDiag.at).toLocaleString()}</span>}
                <div style={{ flex: 1 }} />
                <a href="/commcalc/report-mappings" className="btn btn-secondary" style={{ fontSize: 12 }}>🗺️ Report mapping</a>
                <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setPullDiag(null)}>Close</button>
              </div>
              {pullDiag.loading ? <div style={{ color: 'var(--text3)', fontSize: 13 }}>Loading…</div> : (<>
                {pullDiag.note && <div style={{ padding: 10, marginBottom: 10, background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde68a)', borderRadius: 8, fontSize: 13 }}>{pullDiag.note}</div>}
                {d && (
                  <div style={{ padding: '10px 12px', borderRadius: 8, marginBottom: 12, fontSize: 13, background: d.delivered ? 'var(--c-bg-dcfce7)' : 'var(--c-bg-fff7ed)', color: d.delivered ? 'var(--c-fg-166534)' : 'var(--c-fg-9a3412)', border: d.delivered ? undefined : '1px solid #fdba74' }}>
                    <b>{d.delivered ? `✅ Imported ${d.rows_ingested ?? 0} row(s).` : '⚠️ This pull imported nothing.'}</b>
                    <div style={{ marginTop: 4, whiteSpace: 'normal' }}>{d.status}</div>
                    {d.reports_page_reachable === false && <div style={{ marginTop: 4 }}>The portal&apos;s <b>Reports page was not reachable</b> from the page this login landed on — see the menu links below.</div>}
                  </div>
                )}
                {opts.length > 0 && (
                  <div style={{ marginBottom: 12 }}>
                    <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>Reports this portal login actually offers ({opts.length})</div>
                    <p style={{ fontSize: 12, color: 'var(--text2)', margin: '0 0 6px' }}>These are the names in the portal&apos;s own dropdown. A report whose <b>display name</b> on Report mapping is not one of these can never be selected — copy the right name across.</p>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {opts.map((o, i) => <code key={i} style={{ fontSize: 12, background: 'var(--surface2)', padding: '2px 7px', borderRadius: 6 }}>{o}</code>)}
                    </div>
                  </div>
                )}
                {(d?.reports || []).length > 0 && (
                  <table style={{ width: '100%', borderCollapse: 'collapse', marginBottom: 12 }}>
                    <thead><tr style={{ background: 'var(--surface2)' }}>{['Report', 'Target table', 'Rows', 'Outcome'].map(h => <th key={h} style={{ textAlign: 'left', padding: '6px 8px', fontSize: 11, color: 'var(--text2)' }}>{h}</th>)}</tr></thead>
                    <tbody>
                      {d.reports.map((r: any, i: number) => {
                        // HONESTY (2026-07-28): a report that was never submitted, or whose grid never
                        // rendered, is NOT "ran, returned no rows" — the backend now sends the exact
                        // outcome sentence, and match_debug carries the repr() of both names so an
                        // invisible-character mismatch is visible instead of self-contradicting.
                        const md = r.match_debug || (r.name_match || {}).debug || null
                        const tone = r.rows_ingested ? '#166534' : (r.ok ? 'var(--text2)' : '#9a3412')
                        return (
                        <tr key={i} style={{ borderTop: '1px solid var(--border)', fontSize: 12.5 }}>
                          <td style={{ padding: '6px 8px', fontWeight: 600 }}>{r.report_key}</td>
                          <td style={{ padding: '6px 8px', color: 'var(--text3)' }}>{sourceLabel(r.target_table) || '—'}</td>
                          <td style={{ padding: '6px 8px' }}>{r.rows_ingested ?? 0}</td>
                          <td style={{ padding: '6px 8px', color: tone, whiteSpace: 'normal' }}>
                            {r.rows_ingested ? `imported ${r.months_covered?.length || 0} month(s)` : (r.outcome || r.error || (r.ok ? 'ran, returned no rows' : 'failed'))}
                            {r.calibration && !r.rows_ingested && <span style={{ color: 'var(--c-fg-b45309)' }}> · params not calibrated yet</span>}
                            {r.name_match?.tier && <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 3 }}>name matched the portal’s <b>{r.name_match.tier}</b> spelling <code>{r.name_match.matched}</code> (invisible characters normalised)</div>}
                            {md?.wanted?.repr && (
                              <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 3, fontFamily: 'ui-monospace, monospace' }}>
                                wanted {md.wanted.repr}{md.wanted.odd_chars?.length ? ` [${md.wanted.odd_chars.join(', ')}]` : ''}
                                {md.nearest_offered?.repr && <> · closest offered {md.nearest_offered.repr}{md.nearest_offered.odd_chars?.length ? ` [${md.nearest_offered.odd_chars.join(', ')}]` : ''}{typeof md.similarity === 'number' ? ` · ${Math.round(md.similarity * 100)}% alike` : ''}</>}
                              </div>
                            )}
                            {r.options_changed && <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', marginTop: 3 }}>⚠ the portal’s report list CHANGED between the start of the pull and this report’s turn — the page state moved, the name may be fine.</div>}
                          </td>
                        </tr>
                      )})}
                    </tbody>
                  </table>
                )}
                {navs.length > 0 && (
                  <details>
                    <summary style={{ fontSize: 13, fontWeight: 700, cursor: 'pointer' }}>Menu links this login has ({navs.length})</summary>
                    <p style={{ fontSize: 12, color: 'var(--text2)', margin: '6px 0' }}>Captured from the signed-in page. If none of these looks like a Reports menu, this login may not have report access at all.</p>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {navs.slice(0, 60).map((l: any, i: number) => <span key={i} style={{ fontSize: 11.5, background: 'var(--surface2)', padding: '2px 7px', borderRadius: 6 }}>{l.t}</span>)}
                    </div>
                  </details>
                )}
                {d?.probe?.url && <p style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 10 }}>Seen at <code>{d.probe.url}</code>{d.probe.title ? ` · “${d.probe.title}”` : ''} · {d.probe.frames || 1} frame(s). No password or field value is ever recorded here.</p>}
              </>)}
            </div>
          </div>
        )
      })()}

      {/* ── Login-screenshot viewer: the page the headless Playwright browser last saw for a source ── */}
      {shotView && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 60 }} onClick={() => setShotView(null)}>
          <div className="card" style={{ padding: 18, width: 860, maxWidth: '94vw', maxHeight: '90vh', overflow: 'auto' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
              <div style={{ fontWeight: 700, fontSize: 15 }}>📷 What the browser saw — <span style={{ fontWeight: 400 }}>{shotView.label}</span></div>
              {shotView.at && <span style={{ color: 'var(--text3)', fontSize: 12 }}>{new Date(shotView.at).toLocaleString()}</span>}
              <div style={{ flex: 1 }} />
              {shotView.id && <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => openShot({ id: shotView.id, label: shotView.label })}>↻ Refresh</button>}
              <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setShotView(null)}>Close</button>
            </div>
            {shotView.loading ? <div style={{ color: 'var(--text3)', fontSize: 13 }}>Loading…</div>
              : shotView.src ? (
                <>
                  <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 8px' }}>
                    This is the page the <b>headless login browser</b> was on when it last stopped (2FA challenge,
                    bot-wall, or error). If a code was never sent, this shows the button/choice the portal is waiting on.
                  </p>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={shotView.src} alt="Last login screenshot" style={{ maxWidth: '100%', border: '1px solid var(--border)', borderRadius: 8 }} />
                </>
              )
              : <div style={{ color: 'var(--text3)', fontSize: 13 }}>{shotView.note || 'No screenshot available yet.'}</div>}
          </div>
        </div>
      )}
      {reportsFor && (
        <PortalReportEditor sourceId={reportsFor.id}
                            label={reportsFor.label || reportsFor.username || reportsFor.processor || 'this login'}
                            processor={reportsFor.processor}
                            onClose={() => setReportsFor(null)} />
      )}
      {/* Stage 5 of the tenant-implementation runbook: this is where a proven upload becomes an
          automation. The prompt reads that same stage list — no second copy of the order here. */}
      <WorkflowNext here="/commcalc/email-imports" />
    </div>
  )
}
