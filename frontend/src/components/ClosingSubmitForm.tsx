'use client'
import { useState, useEffect, useCallback, useMemo } from 'react'
import { api, fmt, localToday } from '@/lib/client'
import { storeCashNet } from '@/lib/cash-basis'
import { apiCached, LOOKUP, CONFIG } from '@/lib/cache'
import EntityPicker, { EntityOption } from '@/components/EntityPicker'
import { startTour } from '@/lib/tours'
import { useReportLabels } from '@/lib/report-labels'
import { useAuth } from '@/lib/auth-context'
import { canPickAnyCloser, isPlatformAdmin } from '@/lib/rbac'
import { visibleRoster } from '@/lib/roster-visibility'

// Rep-facing in-app closing form — one row per rep per day. Posts to /closing/row (source='manual').
// Money is captured by the 6 tender types that mirror the POS X-report (cash / credit / external CC /
// gift card / store account / zelle). Shared by the platform /closing/submit page AND the /portal kiosk.
const inp: React.CSSProperties = { padding: '8px 10px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 14, background: 'var(--surface)', width: '100%' }
const cell: React.CSSProperties = { padding: '6px 9px', borderBottom: '1px solid var(--border)', fontSize: 13 }

// The 6 tender fields, in display order — labels match the X-report vocabulary.
// Cash label per owner directive 2026-09-02, verbatim: "it should be recorded as Total cash in
// store including Bill Payments" (the declared cash total INCLUDES the ePay-on-cash dollars —
// epay_on_cash is a subset breakdown of t_cash, never additional money).
const TENDERS: { key: TenderKey; label: string }[] = [
  { key: 't_cash', label: 'Total cash in store including Bill Payments $' },
  { key: 't_credit', label: 'Credit $' },
  { key: 't_ext_cc', label: 'External Credit Card $' },
  { key: 't_gift', label: 'Gift Card $' },
  { key: 't_store_acct', label: 'Store Account $' },
  { key: 't_zelle', label: 'Zelle / CashApp $' },
  { key: 't_acima', label: 'ACIMA (lease) $' },
]
type TenderKey = 't_cash' | 't_credit' | 't_ext_cc' | 't_gift' | 't_store_acct' | 't_zelle' | 't_acima'

type State = {
  close_date: string; sfid: string; store_name: string; store_code: string; employee_name: string
  t_cash: string; t_credit: string; t_ext_cc: string; t_gift: string; t_store_acct: string; t_zelle: string; t_acima: string
  epay_on_cash: string; epay_on_credit: string; epay_on_acima: string
  acc_sale: string
  upgrade_count: string; new_line_count: string; postpaid_count: string; envelope_picture: string; remarks: string
}

const blank = (): State => ({
  close_date: localToday(), sfid: '', store_name: '', store_code: '', employee_name: '',
  t_cash: '', t_credit: '', t_ext_cc: '', t_gift: '', t_store_acct: '', t_zelle: '', t_acima: '', epay_on_cash: '', epay_on_credit: '', epay_on_acima: '', acc_sale: '',
  upgrade_count: '', new_line_count: '', postpaid_count: '', envelope_picture: '', remarks: '',
})

// EEP (mig 506) — categorized expense LINES replace the single expense_amount/description field for
// NEW submissions (the legacy field stays readable everywhere it already shows). One line per category.
type ExpLine = { category_id: string; amount: string; description: string; employee_id: string; employee_name: string }
const blankExpLine = (): ExpLine => ({ category_id: '', amount: '', description: '', employee_id: '', employee_name: '' })
// Total collected = the tender boxes ONLY. Accessory is declared separately (tallied vs sales), NOT a tender.
const MONEY_KEYS: (keyof State)[] = ['t_cash', 't_credit', 't_ext_cc', 't_gift', 't_store_acct', 't_zelle', 't_acima']
// The 7 built-in tender_keys that map to physical t_* columns; anything else is a custom tender (mig 111).
const STD_KEYS = ['cash', 'credit', 'ext_cc', 'gift', 'store_acct', 'zelle', 'acima']

// The 3 built-in activation-count fields, in display order (mig 501). field_key IS the physical
// daily_closing column name for these three.
const COUNTS: { key: 'upgrade_count' | 'new_line_count' | 'postpaid_count'; label: string }[] = [
  { key: 'upgrade_count', label: 'Upgrades #' },
  { key: 'new_line_count', label: 'New Lines #' },
  { key: 'postpaid_count', label: 'Postpaid #' },
]

// Draft persistence (owner-reported 2026-08-19, "Cellfonz r us": taking the envelope photo bounced the
// rep back to the main page and lost the closing). On mobile, opening the camera can let the OS reclaim
// the PWA's memory, so on return the app RELOADS to its start URL and the in-progress closing is gone —
// it looks like "the photo wasn't accepted". We snapshot the in-progress entry to localStorage so a
// reload can't lose it. On a shared kiosk we do NOT silently repopulate (that would bleed one rep's
// numbers into the next); instead we offer a Resume/Discard banner, and expire the draft after 30 min.
const DRAFT_KEY = 'mp_closing_draft_v1'
const DRAFT_TTL_MS = 30 * 60 * 1000
type Draft = { f: State; tv: Record<string, string>; cv: Record<string, string>; expLines: ExpLine[]
  envPreview: string; savedAt: number }
function readDraft(): Draft | null {
  try {
    if (typeof window === 'undefined') return null
    const raw = window.localStorage.getItem(DRAFT_KEY)
    if (!raw) return null
    const d = JSON.parse(raw) as Draft
    if (!d || typeof d.savedAt !== 'number' || Date.now() - d.savedAt > DRAFT_TTL_MS) return null
    return d
  } catch { return null }
}
function clearDraft() { try { window.localStorage.removeItem(DRAFT_KEY) } catch { /* private mode */ } }
// A draft worth offering: it carries real content (a photo, a tender amount or an expense line).
function draftHasContent(d: Draft | null): boolean {
  return !!d && !!(d.envPreview || d.f?.envelope_picture
    || MONEY_KEYS.some(k => d.f?.[k]) || Object.values(d.tv || {}).some(Boolean)
    || (d.expLines || []).length > 0)
}

// The API payloads this form reads (only the fields it uses).
// `closing_source` (owner 2026-10-02, mig 1035): who produces this store's daily closing. The picker
// already fetched it, so the form knows BEFORE a rep fills anything in — the backend refuses a
// submission for a feed-derived store, and letting someone count an envelope and type seven tender
// figures only to be told that is a worse outcome than saying so up front.
type StoreOpt = { sfid?: string; store_code?: string; store_address?: string; store_name?: string; market?: string; closing_source?: string; is_active?: boolean | null }
type TenderDef = { tender_key: string; label?: string; recon_class?: string }
type CountDef = { field_key: string; label?: string }
// mig 1072 — the declared-metric catalog. `storage` is the HOME's own answer to "where does this
// value live"; the form never works that out itself (harness_metric_catalog_lock.py §A8).
type Metric = {
  key: string; label: string; value_kind: string; declared_by: string
  unit_price: number; in_revenue: boolean; source: string; storage: string
}
// One person's declaration of one category on one day.
type MetricLine = { metric_key: string; employee_name: string; units: string; amount: string }
type Employee = { id?: string | number; name?: string; email?: string; home_store?: string }
type ExpenseCategory = { id: string; name: string; kind?: string }
type Coach = { needs_walkthrough?: boolean; message?: string; tour_slug?: string }
type RecentRow = {
  id?: string | number; employee_name?: string; store_address?: string; store_name?: string; store_code?: string
  t_cash?: number | null; t_credit?: number | null; t_ext_cc?: number | null; t_gift?: number | null
  t_store_acct?: number | null; t_zelle?: number | null; other_account?: number | null; acc_sale?: number | null
  store_cash?: number | null; epay_cash?: number | null; store_cc?: number | null; epay_cc?: number | null
  counts?: Record<string, number | string | null>; auto_accepted?: boolean; source?: string
  [col: string]: unknown
}

export default function ClosingSubmitForm({ defaultEmployeeName = '', onSubmitted }:
  { defaultEmployeeName?: string; onSubmitted?: () => void }) {
  // Carrier vocabulary (owner 2026-09-04): the bill-pay processor and financing-program names are
  // preset DATA per carrier (mig 953 — boost: ePay/ACIMA = byte-identical to today; total:
  // VidaPay/Edge), never hardcoded to one carrier's brand on this shared form.
  const { term, colLabel, pos } = useReportLabels()
  // Closing inputs the tenant's VERTICAL does not use (mig 1024, index §35) — DATA on the vertical, read from
  // /core/me: 'acc_sale' · 'bill_payments' · 'activation_counts' · 'tender:<built-in key>'. A hidden box
  // simply submits empty, exactly as a blank one does today. No vertical payload → nothing hidden.
  // A company's OWN exception rides the existing per-tenant cap overrides (ui_label_override scope 'cap', key
  // 'closing:<input>' → true = always show, false = always hide), edited on Display Labels; the business type's
  // list is the default. Same nav-config read the sidebar uses (cached), so this adds no request.
  const { tenant, permissions, user } = useAuth()
  // WHO the closing is submitted under (owner 2026-09-26, index §29.7): the signed-in person; only DM and
  // above (or a role granted it on the Roles page) may pick somebody else. The server enforces the same
  // rule (closing/closer_pick) — this only decides whether the picker is offered.
  const pickAny = canPickAnyCloser(permissions, isPlatformAdmin(user))
  const [closingCaps, setClosingCaps] = useState<Record<string, boolean | null>>({})
  useEffect(() => {
    let alive = true
    apiCached('/api/v1/commcalc/nav-config', CONFIG)
      .then((c: { capabilities?: Record<string, boolean | null> } | null) => { if (alive) setClosingCaps(c?.capabilities || {}) })
      .catch(() => {})
    return () => { alive = false }
  }, [])
  const closingHidden = useMemo(() => {
    const hidden = new Set<string>(tenant?.vertical?.closing_hidden || [])
    for (const [k, v] of Object.entries(closingCaps)) {
      if (!k.startsWith('closing:')) continue
      const key = k.slice('closing:'.length)
      if (v === true) hidden.delete(key)
      else if (v === false) hidden.add(key)
    }
    return hidden
  }, [tenant?.vertical?.closing_hidden, closingCaps])
  const builtinTenders = useMemo(() => TENDERS.filter(t => !closingHidden.has('tender:' + t.key.slice(2))), [closingHidden])
  const procName = term('processor', 'Bill-pay')
  const finName = term('financing', 'Financing')
  // EXTERNAL CREDIT MACHINE (owner 2026-09-04): the standalone third-party card terminal the POS
  // does not integrate. What a tenant CALLS it is a mig-960 carrier label PRESET on the existing
  // mig-945/953 machinery (registry key `closing_t_ext_cc`), tenant-overridable — never a tenant
  // or carrier branch here. No preset ⇒ the built-in wording below, byte-identical to today.
  const extCcName = colLabel('closing_t_ext_cc', 'External Credit Card')
  // One label rule for the tender boxes, so the grid, the totals and the export agree.
  const tenderLabel = (t: { key: TenderKey; label: string }) =>
    t.key === 't_acima' ? `${finName} (lease) $`
      : t.key === 't_ext_cc' ? `${extCcName} $`
        : t.label
  const [f, setF] = useState<State>(blank())
  const [stores, setStores] = useState<StoreOpt[]>([])
  const [recent, setRecent] = useState<RecentRow[]>([])
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [retry, setRetry] = useState<{ message: string } | null>(null)
  const [envPreview, setEnvPreview] = useState('')
  // BUG FIX (owner-reported 2026-08-07): photoUploading/photoError track the envelope-photo upload
  // SEPARATELY from `busy`/`msg` (the closing submission itself). Before this fix a rep could submit
  // while the photo was still uploading in the background (thumbnail painted instantly from the local
  // FileReader, so it LOOKED done) — the row saved with envelope_picture=NULL and the submit-success
  // message overwrote/hid any upload error a second later. See ClosingSubmitForm history + the
  // retail-ops handoff for the full mechanism.
  const [photoUploading, setPhotoUploading] = useState(false)
  const [photoError, setPhotoError] = useState('')
  const [envCfg, setEnvCfg] = useState<{ require_photo_if_cash?: boolean }>({})
  const [ocrCash, setOcrCash] = useState('')
  const [ocrAmounts, setOcrAmounts] = useState<number[]>([])
  const [ocrBusy, setOcrBusy] = useState(false)
  const [tdefs, setTdefs] = useState<TenderDef[] | null>(null)     // configured tenders (null = built-in 7, static)
  const [tv, setTv] = useState<Record<string, string>>({})   // amount per configured tender_key
  const [cdefs, setCdefs] = useState<CountDef[] | null>(null)      // configured count fields (null = built-in 3, static)
  const [cv, setCv] = useState<Record<string, string>>({})    // value per configured field_key
  const [metrics, setMetrics] = useState<Metric[]>([])        // mig 1072 declared-metric catalog
  const [mlines, setMlines] = useState<MetricLine[]>([])      // the richer (money / per-person) lines
  const [emps, setEmps] = useState<Employee[]>([])                 // employee roster (RULE THREE picker, see below)
  const [empsLoaded, setEmpsLoaded] = useState(false)         // fetch landed — tells "empty" apart from "loading"
  const [cats, setCats] = useState<ExpenseCategory[]>([])                 // expense categories (mig 506, lazy-seeded)
  // entry-quality coaching banner (mig 937) — kept WITH the name it was fetched for, so a cleared / changed name
  // reads as no banner without a synchronous reset inside the effect.
  const [coachFor, setCoachFor] = useState<{ name: string; data: Coach | null }>({ name: '', data: null })
  const [expLines, setExpLines] = useState<ExpLine[]>([])

  const set = (patch: Partial<State>) => setF(p => ({ ...p, ...patch }))

  // ── Draft persistence (see the note above DRAFT_KEY) ──────────────────────────────────────────
  // On first render, if a fresh draft with real content exists, OFFER to resume it (never auto-apply). Read in the
  // state initialiser (not an effect): this form only ever renders client-side, after a session exists — the
  // platform layout shows a splash until then and the kiosk mounts it after sign-in — and readDraft() returns
  // null without a window, so no server render can disagree.
  const [resumeDraft, setResumeDraft] = useState<Draft | null>(() => { const d = readDraft(); return draftHasContent(d) ? d : null })
  // Snapshot the in-progress entry whenever it changes, so a camera-induced reload can restore it.
  useEffect(() => {
    const hasContent = envPreview || f.envelope_picture || MONEY_KEYS.some(k => f[k])
      || Object.values(tv).some(Boolean) || expLines.length > 0
    if (!hasContent) return
    try {
      window.localStorage.setItem(DRAFT_KEY, JSON.stringify(
        { f, tv, cv, expLines, envPreview, savedAt: Date.now() }))
    } catch { /* quota / private mode — best-effort */ }
  }, [f, tv, cv, expLines, envPreview])
  function applyResume() {
    const d = resumeDraft; if (!d) return
    setF(d.f || blank()); setTv(d.tv || {}); setCv(d.cv || {}); setExpLines(d.expLines || [])
    setEnvPreview(d.envPreview || ''); setResumeDraft(null)
  }
  function discardResume() { clearDraft(); setResumeDraft(null) }

  // Prefill from the logged-in user's own name — but ONLY once the roster has loaded and it's an EXACT
  // (case-insensitive) match to a real roster entry. allowCreate is false on the picker, so a default that matches
  // nothing is never carried (it would look blank yet still be submitted). DERIVED, not copied into state by an
  // effect: it applies while the rep has not touched the picker; clearing the picker keeps it clear.
  const [nameTouched, setNameTouched] = useState(false)
  // The POS's own bill-pay cash reading, KEYED BY THE STORE-DAY IT IS ABOUT (the same shape as
  // `coachFor` above). Keyed rather than cleared, so switching store or date can never show the
  // previous store-day's figure while the new one is still in flight, and so the effect below never
  // calls setState in its own body. `cash: null` = the declared home has not answered for that
  // store-day — absence is not zero.
  const [billpayFor, setBillpayFor] = useState<{ key: string; cash: number | null }>({ key: '', cash: null })
  // Whether the rep has typed in the bill-pay cash box themselves. A prefill never replaces
  // a person's own entry.
  const [billpayTouched, setBillpayTouched] = useState(false)
  const prefillName = useMemo(() => {
    const want = (defaultEmployeeName || '').trim().toLowerCase()
    if (!want) return ''
    return emps.find(e => (e.name || '').trim().toLowerCase() === want)?.name || ''
  }, [defaultEmployeeName, emps])
  // Not allowed to pick: always the signed-in person — their roster name when it matches, else the name on
  // their login (a saved draft's name can never override it).
  const lockedName = prefillName || (defaultEmployeeName || '').trim()
  const employeeName = pickAny ? (f.employee_name || (nameTouched ? '' : prefillName)) : lockedName

  // ── WHAT THE REP ALREADY TYPED, FROM THE SERVER (index §29.12, owner 2026-10-04) ───────────────
  //    The draft above is localStorage: it survives the camera reloading the PWA, and nothing else.
  //    A rep the close gate sent back to recount often comes back later, on another device, or after
  //    the browser has been cleared — and then try three means retyping everything, which is a
  //    reason to stop at two. Abid stopped at two on 2026-10-01 and the day stayed empty.
  //    So the server hands back the last try's own entry. It returns the REP'S OWN numbers only:
  //    no POS figure, no variance, no attempt count beyond how many tries they made — the gate tells
  //    a rep the direction of a mismatch and never the amount, and that rule holds here.
  const [serverResume, setServerResume] = useState<{ resume: Record<string, any>; tries: number } | null>(null)
  useEffect(() => {
    const sc = f.store_code, nm = (employeeName || '').trim(), dt = f.close_date
    if (!sc || !nm || !dt) { setServerResume(null); return }
    let live = true
    const qs = new URLSearchParams({ store_code: sc, employee_name: nm, close_date: dt })
    api(`/api/v1/closing/resume?${qs.toString()}`)
      .then((d: any) => {
        if (!live) return
        const r = d?.resume || {}
        setServerResume(d?.state === 'awaiting_correction' && Object.keys(r).length
          ? { resume: r, tries: d.tries || 0 } : null)
      })
      .catch(() => { if (live) setServerResume(null) })
    return () => { live = false }
  }, [f.store_code, f.close_date, employeeName])

  function applyServerResume() {
    const r = serverResume?.resume; if (!r) return
    setF(prev => {
      const next: any = { ...prev }
      for (const k of [...MONEY_KEYS, 'acc_sale', 'upgrade_count', 'new_line_count',
                       'postpaid_count', 'remarks', 'envelope_picture'] as (keyof State)[]) {
        const v = (r as any)[k]
        if (v !== undefined && v !== null && v !== '') next[k] = String(v)
      }
      return next as State
    })
    // Configured tenders (mig 111): the standard seven come off the t_* keys, a custom one out of
    // the same `tenders` jsonb the submit endpoint accepts — so a tenant with its own tenders
    // resumes them rather than getting a form that looks restored but is missing amounts.
    if (tdefs) {
      setTv(prev => {
        const next = { ...prev }
        for (const d of tdefs) {
          const v = STD_KEYS.includes(d.tender_key)
            ? (r as any)['t_' + d.tender_key]
            : ((r as any).tenders || {})[d.tender_key]
          if (v !== undefined && v !== null && v !== '') next[d.tender_key] = String(v)
        }
        return next
      })
    }
    if ((r as any).envelope_picture) setEnvPreview('')
    setServerResume(null)
  }

  const enteredCash = parseFloat(tdefs ? (tv['cash'] || '') : f.t_cash) || 0
  const ocrNum = parseFloat(ocrCash) || 0
  const ocrMismatch = ocrCash !== '' && Math.abs(ocrNum - enteredCash) > 1

  async function onPickPhoto(file: File) {
    setPhotoUploading(true)
    setPhotoError('')
    set({ envelope_picture: '' })   // a re-pick invalidates whatever path (if any) was uploaded before
    const reader = new FileReader()
    reader.onload = async () => {
      const rawDataUrl = reader.result as string
      // Downscale BEFORE upload: a raw phone-camera JPEG is 4-12 MB over store LTE — resize to a
      // 1600px longest edge / JPEG q=0.8 (typically 200-400 KB) so the upload actually completes
      // quickly and reliably. Best-effort: if canvas decode fails for any reason, fall back to the
      // original full-size image rather than losing the photo entirely.
      let dataUrl = rawDataUrl
      try { dataUrl = await downscaleImage(rawDataUrl) } catch { /* keep rawDataUrl */ }
      setEnvPreview(dataUrl)
      try {
        const u = (await api('/api/v1/closing/envelope-photo', { method: 'POST', body: JSON.stringify({ image: dataUrl }) })) as { path?: string }
        set({ envelope_picture: u.path || '' })
      } catch (e: unknown) {
        // Sticky + visible: this error is NOT `msg` (the submit-result message), so a later
        // "✅ Closing submitted…" can never silently clobber it — see submit()'s reset.
        setPhotoError('📷 Photo upload failed: ' + (e instanceof Error ? e.message : String(e)) + ' — tap "Take / choose photo" again before submitting.')
      } finally {
        setPhotoUploading(false)
      }
      runOcr(dataUrl)   // same downscaled image → OCR runs faster too
    }
    reader.onerror = () => { setPhotoUploading(false); setPhotoError('📷 Could not read the selected photo — please try again.') }
    reader.readAsDataURL(file)
  }
  // Canvas resize to a max 1600px longest edge, re-encoded as JPEG q=0.8. Never upscales (scale is
  // capped at 1). Falls back to the original data URL if decode/encode fails for any reason.
  function downscaleImage(dataUrl: string, maxDim = 1600, quality = 0.8): Promise<string> {
    return new Promise((resolve) => {
      const img = new Image()
      img.onload = () => {
        try {
          const scale = Math.min(1, maxDim / Math.max(img.naturalWidth || img.width, img.naturalHeight || img.height))
          const w = Math.max(1, Math.round((img.naturalWidth || img.width) * scale))
          const h = Math.max(1, Math.round((img.naturalHeight || img.height) * scale))
          const canvas = document.createElement('canvas')
          canvas.width = w; canvas.height = h
          const ctx = canvas.getContext('2d')
          if (!ctx) { resolve(dataUrl); return }
          ctx.drawImage(img, 0, 0, w, h)
          resolve(canvas.toDataURL('image/jpeg', quality))
        } catch { resolve(dataUrl) }
      }
      img.onerror = () => resolve(dataUrl)
      img.src = dataUrl
    })
  }
  async function runOcr(dataUrl: string) {
    setOcrBusy(true); setOcrAmounts([])
    try {
      const T = await loadTesseract()
      const { data } = await T.recognize(dataUrl, 'eng')
      const nums = (String(data?.text || '').match(/\d[\d,]*\.?\d{0,2}/g) || [])
        .map((s: string) => parseFloat(s.replace(/,/g, ''))).filter((n: number) => !isNaN(n) && n >= 1)
      setOcrAmounts(nums)
      if (nums.length) setOcrCash(String(Math.max(...nums)))
    } catch { /* OCR best-effort */ } finally { setOcrBusy(false) }
  }

  // A CLOSED STORE IS NOT A CLOSING OPTION (owner directive 2026-12-16, index §CORE-94). The option
  // list carries each store's state rather than hiding anything, because fifteen REPORT screens read
  // the same list to filter past periods and a closed store's money must stay on those. The ENTRY
  // form is the one surface that drops them, through the frontend home for the predicate — never a
  // hand-rolled copy of the predicate. The server refuses the write as well: the form not offering a
  // store is a convenience, not the control (house security checklist, item 3).
  useEffect(() => { apiCached('/api/v1/closing/stores', LOOKUP).then((s: StoreOpt[] | null) => setStores(visibleRoster(s || [], false))).catch(() => {}) }, [])
  // Configured tenders (mig 111): render the tenant's own tender fields; null → the built-in 7 (static).
  // A company with its OWN list (`configured`) gets exactly its ACTIVE tenders — a switched-off tender never
  // reappears through the built-in fallback (index §29.9). No list at all → the built-in 7, as before.
  useEffect(() => { api('/api/v1/closing/tender-config').then((d: { defs?: TenderDef[]; configured?: boolean } | null) => setTdefs(d?.configured ? (d.defs || []) : ((d?.defs && d.defs.length) ? d.defs : null))).catch(() => setTdefs(null)) }, [])
  // Configured count fields (mig 501): render the tenant's own activation-count fields; null → the
  // built-in 3 (static), so an un-opted tenant's form is byte-identical to today.
  useEffect(() => { api('/api/v1/closing/count-config').then((d: { defs?: CountDef[]; configured?: boolean } | null) => setCdefs(d?.configured ? (d.defs || []) : ((d?.defs && d.defs.length) ? d.defs : null))).catch(() => setCdefs(null)) }, [])
  // The declared-metric catalog (mig 1072): the categories that carry money or are declared per
  // person. The plain count-only ones keep rendering through `cdefs` above, unchanged. An empty
  // catalog (or a pre-migration backend) leaves the form exactly as it is today.
  useEffect(() => {
    api('/api/v1/closing/metric-catalog')
      .then((d: { metrics?: Metric[] } | null) => setMetrics((d?.metrics || []).filter(m => m.source === 'count_field')))
      .catch(() => setMetrics([]))
  }, [])
  // Employee roster for the "Employee" picker (RULE THREE §3b — pick, don't type): company-wide,
  // same fetch/shape cash-config already uses for the store-closer picker. id === label = the
  // employee's name (daily_closing.employee_name stays a NAME STRING this wave — see handoff).
  // An EMPTY roster here is why nobody could close on 2026-09-12: the picker is required, so zero
  // names means zero submissions. The backend no longer returns an empty roster (core.scope
  // .roster_keyset degrades an unresolvable reach to the full roster rather than to a deny-all),
  // but a failed fetch still can — so record that the fetch LANDED and say so on screen instead of
  // showing an empty dropdown with no explanation. Loading and empty are not the same state.
  useEffect(() => {
    let alive = true
    apiCached('/api/v1/storeops/employees?all_company=true', LOOKUP)
      .then((r: Employee[] | { employees?: Employee[] } | null) => { if (alive) { setEmps(Array.isArray(r) ? r : (r?.employees || [])); setEmpsLoaded(true) } })
      .catch(() => { if (alive) setEmpsLoaded(true) })
    return () => { alive = false }
  }, [])
  // Expense categories (mig 506, EEP) — lazy-seeded 5 presets on first call.
  useEffect(() => { api('/api/v1/closing/expense-categories').then((d: { categories?: ExpenseCategory[] } | null) => setCats(d?.categories || [])).catch(() => setCats([])) }, [])
  // Entry-quality coaching (owner 2026-09-02, mig 937): once the rep's name is known, ask whether
  // their entries were incorrect for N days in a row — if so show the guidance banner + the
  // "Walk me through" tour launcher. Best-effort: any failure just means no banner.
  const coachName = employeeName.trim()
  useEffect(() => {
    if (!coachName) return
    let dead = false
    api(`/api/v1/closing/entry-quality/me?employee_name=${encodeURIComponent(coachName)}`)
      .then((d: Coach | null) => { if (!dead) setCoachFor({ name: coachName, data: d }) })
      .catch(() => { if (!dead) setCoachFor({ name: coachName, data: null }) })
    return () => { dead = true }
  }, [coachName])
  const coach = coachName && coachFor.name === coachName ? coachFor.data : null
  // Envelope config (mig 507/510) — org default merged with this store's override, re-fetched whenever
  // the picked store changes. `require_photo_if_cash` is OFF unless a tenant explicitly opted in (or
  // the migration hasn't run yet) — see submit()'s gate below.
  useEffect(() => {
    api(`/api/v1/closing/envelope-config${f.store_code ? `?store_code=${encodeURIComponent(f.store_code)}` : ''}`)
      .then((d: { effective?: { require_photo_if_cash?: boolean } } | null) => setEnvCfg(d?.effective || {})).catch(() => setEnvCfg({}))
  }, [f.store_code])
  // ── THE BILL-PAY CASH READING IS NOT TYPED (owner report 2026-12-09) ──────────────────────────
  //    Store 559, 2026-11-09: $422.00 declared against $342.37 on the POS screen, and every pickup
  //    and deposit gap below it unreadable as a result.
  //
  //    The form asks the rep for two different KINDS of fact and used to treat them the same. The
  //    cash in the envelope is a COUNT — only a human can make it. "How much of that cash was rung
  //    as a bill payment" is a READING — only the POS can make it, so a rep typing it is copying a
  //    screen or guessing. So the reading arrives from the server, dereferenced from the tenant's
  //    OWN declared bill-pay classification (GET /closing/pos-billpay, index §29.14).
  //
  //    IT PRE-FILLS, IT DOES NOT LOCK. The rep can still correct it: a feed that has not landed
  //    yet, or a figure they can see is wrong, must not be a wall. What it never does is replace
  //    something the rep already typed — `billpayTouched` below — because overwriting a person's
  //    own entry is how a form loses money silently.
  //
  //    ABSENCE IS NOT ZERO. `billpay_cash: null` means the declared home has not answered for this
  //    store-day (at closing time the feed often has not landed), and then NOTHING is pre-filled
  //    and the note says so. Pre-filling a $0.00 would be accepted without looking, which is worse
  //    than asking.
  //
  //    THIS IS NOT A HOLE IN THE CLOSE GATE. The gate tells a rep only the DIRECTION of a cash
  //    mismatch and never the amount, so a rep cannot back-fit a count to the POS. A reading has no
  //    second opinion to back-fit, which is the whole reason retyping it is the defect — and the
  //    endpoint is locked (harness_closing_pos_billpay.py §L) so it can never widen into the count.
  const billpayKey = f.store_code && f.close_date ? `${f.store_code}|${f.close_date}` : ''
  useEffect(() => {
    if (!billpayKey) return
    let dead = false
    const [store, day] = billpayKey.split('|')
    const qs = new URLSearchParams({ store_code: store, close_date: day })
    api(`/api/v1/closing/pos-billpay?${qs.toString()}`)
      .then((d: { billpay_cash?: number | null; basis?: string } | null) => {
        if (dead) return
        const cash = d && typeof d.billpay_cash === 'number' ? d.billpay_cash : null
        setBillpayFor({ key: billpayKey, cash })
        if (cash !== null && !billpayTouched) set({ epay_on_cash: cash.toFixed(2) })
      })
      .catch(() => { if (!dead) setBillpayFor({ key: billpayKey, cash: null }) })
    return () => { dead = true }
    // `billpayTouched` is deliberately NOT a dependency: a rep who has typed keeps their figure for
    // the rest of the entry, and re-running this effect the moment they type would fight them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [billpayKey])
  const posBillpay = billpayKey && billpayFor.key === billpayKey ? billpayFor.cash : null

  // (The logged-in user's name prefill is DERIVED above — `employeeName` — rather than copied in here.)

  const loadRecent = useCallback(() => {
    if (!f.close_date) return
    api(`/api/v1/closing/days?date=${f.close_date}`).then((r: RecentRow[] | null) => setRecent(r || [])).catch(() => {})
  }, [f.close_date])
  useEffect(() => { loadRecent() }, [loadRecent])

  function pickStore(idx: string) {
    const s = stores[Number(idx)]
    if (!s) { set({ sfid: '', store_code: '', store_name: '' }); return }
    // Values passed through exactly as the store list gives them (the submit payload is unchanged).
    set({ sfid: s.sfid as string, store_code: s.store_code as string, store_name: (s.store_address || s.store_code) as string })
  }

  // The catalog's own split. `simpleKeys` is what the mig-501 path still owns; `richMetrics` is
  // everything that needs a dollar figure or a person's name against it.
  const simpleKeys = new Set(metrics.filter(m => m.storage === 'counts_jsonb').map(m => m.key))
  const richMetrics = metrics.filter(m => m.storage !== 'counts_jsonb')
  const perEmployeeMetrics = richMetrics.filter(m => m.declared_by === 'employee')
  const storeMoneyMetrics = richMetrics.filter(m => m.declared_by !== 'employee')
  // Whoever has a line so far, in the order they were added — the people the rep says worked today.
  const declaredPeople = Array.from(new Set(mlines.map(l => l.employee_name).filter(Boolean)))
  const lineFor = (metric: string, who: string) =>
    mlines.find(l => l.metric_key === metric && l.employee_name === who)
  const setLine = (metric: string, who: string, patch: Partial<MetricLine>) =>
    setMlines(ls => {
      const i = ls.findIndex(l => l.metric_key === metric && l.employee_name === who)
      if (i < 0) return [...ls, { metric_key: metric, employee_name: who, units: '', amount: '', ...patch }]
      return ls.map((l, j) => j === i ? { ...l, ...patch } : l)
    })
  const addPerson = (who: string) => {
    if (!who || declaredPeople.includes(who) || !perEmployeeMetrics.length) return
    setMlines(ls => [...ls, { metric_key: perEmployeeMetrics[0].key, employee_name: who, units: '', amount: '' }])
  }
  const dropPerson = (who: string) => setMlines(ls => ls.filter(l => l.employee_name !== who))


  async function submit() {
    if (!f.close_date) { setMsg('❌ Pick a date.'); return }
    if (!f.sfid && !f.store_code) { setMsg('❌ Pick your store.'); return }
    if (!employeeName.trim()) { setMsg('❌ Enter your name.'); return }
    // BUG FIX (owner-reported 2026-08-07): never let a submit race the photo upload — the button is
    // already disabled while photoUploading, this is the belt-and-suspenders guard.
    if (photoUploading) { setMsg('❌ Please wait for the envelope photo to finish uploading, then submit.'); return }
    // Tenant-configurable hard gate (mig 510, OFF by default — see /closing/envelope-config): require
    // an envelope photo whenever cash > 0 is declared. Mirrors the server-side gate in create_row so
    // the rep gets an immediate, specific message instead of a generic 400.
    // The photo satisfies this gate whether it pre-uploaded (f.envelope_picture is a path) OR is still
    // held locally (envPreview) — in the latter case it rides the submit and is uploaded server-side.
    if (envCfg.require_photo_if_cash && enteredCash > 0 && !f.envelope_picture && !envPreview) {
      setMsg('❌ An envelope photo is required because cash was declared. Attach one before submitting.')
      return
    }
    // Categorized expense lines (mig 506) — client-side mirror of the server's _validate_expense_line
    // so a rep gets an immediate, specific message instead of a generic submit failure.
    const activeLines = expLines.filter(l => (parseFloat(l.amount) || 0) > 0 || l.description.trim() || l.category_id)
    for (const l of activeLines) {
      if (!l.category_id) { setMsg('❌ Pick a category for every expense line.'); return }
      if (!((parseFloat(l.amount) || 0) > 0)) { setMsg('❌ Every expense line needs an amount greater than zero.'); return }
      if (!l.description.trim()) { setMsg('❌ Every expense line needs a description.'); return }
      const cat = cats.find(c => c.id === l.category_id)
      if ((cat?.kind === 'payroll' || cat?.kind === 'commission') && !l.employee_id) {
        setMsg(`❌ "${cat?.name}" requires picking an employee.`); return
      }
    }
    setBusy(true); setMsg('')
    // Build the tender fields: configured tenders → standard keys to t_*, custom keys to custom_tenders;
    // no config → the static t_* fields (unchanged behaviour).
    let tenderFields: Record<string, string>
    let customTenders: Record<string, string> | undefined = undefined
    if (tdefs) {
      tenderFields = {}; customTenders = {}
      for (const d of tdefs) {
        const val = tv[d.tender_key] || ''
        if (STD_KEYS.includes(d.tender_key)) tenderFields['t_' + d.tender_key] = val
        else customTenders[d.tender_key] = val
      }
    } else {
      tenderFields = { t_cash: f.t_cash, t_credit: f.t_credit, t_ext_cc: f.t_ext_cc,
        t_gift: f.t_gift, t_store_acct: f.t_store_acct, t_zelle: f.t_zelle, t_acima: f.t_acima }
    }
    // Build the count fields: configured count fields (mig 501) → a single `counts` map keyed by
    // field_key (standard field_keys route to the physical column server-side, custom ones to jsonb);
    // no config → the static upgrade_count/new_line_count/postpaid_count fields (unchanged behaviour).
    let countFields: Record<string, unknown>
    if (cdefs) {
      // Only the plain count-only, store-level fields ride the mig-501 `counts` map; a category that
      // carries money or is declared per person is a metric LINE instead. The catalog says which is
      // which (`storage`) — this form never decides.
      const simple = cdefs.filter(d => simpleKeys.has(d.field_key))
      countFields = { counts: Object.fromEntries(simple.map(d => [d.field_key, cv[d.field_key] || '0'])) }
    } else {
      countFields = { upgrade_count: f.upgrade_count, new_line_count: f.new_line_count, postpaid_count: f.postpaid_count }
    }
    try {
      const r = await api('/api/v1/closing/row', { method: 'POST', body: JSON.stringify({
        close_date: f.close_date, sfid: f.sfid, store_code: f.store_code, store_name: f.store_name,
        employee_name: employeeName.trim(),
        ...tenderFields, custom_tenders: customTenders,
        epay_on_cash: f.epay_on_cash, epay_on_credit: f.epay_on_credit, epay_on_acima: f.epay_on_acima,
        acc_sale: f.acc_sale,
        expense_lines: activeLines.map(l => ({
          category_id: l.category_id, amount: l.amount, description: l.description.trim(),
          employee_id: l.employee_id || undefined, employee_name: l.employee_name || undefined,
        })),
        ...countFields,
        // Prefer the pre-uploaded path; fall back to the locally-held image (data URL) so the server
        // uploads it at submit — the photo no longer depends on the fragile pre-upload completing.
        envelope_picture: f.envelope_picture || envPreview, remarks: f.remarks,
        ocr_cash: ocrCash || undefined,
      }) })
      // Not accepted → recount (direction only, never the amount). Keep the form so they can re-enter.
      if (r && r.accepted === false && r.retry) {
        setRetry({ message: r.retry.message })
        setMsg('')
        return
      }
      setRetry(null)
      // The richer declarations (money, or a person's name against them) ride a second call, AFTER
      // the row is accepted — a refused closing must not leave half a day's declarations behind.
      // A failure here is SAID, never swallowed: the incentive is computed from these lines, so
      // losing them silently would mean somebody is paid less than they earned.
      const rich = mlines
        .map(l => ({ ...l, units: l.units.trim(), amount: l.amount.trim() }))
        .filter(l => l.metric_key && (l.units || l.amount))
      if (rich.length) {
        try {
          await api('/api/v1/closing/metric-lines', { method: 'PUT', body: JSON.stringify({
            store_code: f.store_code, close_date: f.close_date, closing_row_id: r?.id,
            lines: rich.map(l => ({
              metric_key: l.metric_key, employee_name: l.employee_name || undefined,
              units: l.units || 0, amount: l.amount || 0,
            })),
          }) })
        } catch (e: unknown) {
          setMsg('⚠️ The closing was submitted, but the per-category figures were not saved — '
            + (e instanceof Error ? e.message : String(e))
            + '. Enter the day again so the incentive is calculated on the full figures.')
          return
        }
      }
      const flags: string[] = r?.recon?.flags || []
      const pending = r?.recon?.status === 'recon_pending'
      const auto = r?.recon?.auto_accepted
      setMsg(auto ? `✅ Submitted — your report does not match the system and has been sent for management review.`
        : flags.length ? `⚠️ Submitted — ${flags.join('; ')}`
        : pending ? `✅ Submitted (${pos} sales not loaded yet — will reconcile once they land).`
        : '✅ Closing submitted and tallies with the system. You can enter another below.')
      setF(p => ({ ...p, t_cash: '', t_credit: '', t_ext_cc: '', t_gift: '', t_store_acct: '', t_zelle: '', t_acima: '', epay_on_cash: '', epay_on_credit: '', epay_on_acima: '', acc_sale: '',
        upgrade_count: '', new_line_count: '', postpaid_count: '', envelope_picture: '', remarks: '' }))
      setTv({}); setCv({}); setExpLines([]); setMlines([])
      setEnvPreview(''); setOcrCash(''); setOcrAmounts([]); setPhotoError('')
      clearDraft()   // submitted successfully → the saved draft is done
      loadRecent()
      onSubmitted?.()
    } catch (e: unknown) { setMsg('🚫 ' + (e instanceof Error ? e.message : String(e))) }
    finally { setBusy(false) }
  }

  // Employee options: id === label (the name) — matches the byte-identical daily_closing.employee_name
  // storage contract this wave. sublabel = email; EntityPicker auto-appends it only on a same-name clash.
  // An employee with no `home_store` is UNASSIGNED, not "works at no store" — the backend keeps them
  // pickable rather than silently dropping a real colleague (8 of the 52 active people in the house
  // org are in this state). Saying so on the row is what makes that honest instead of noisy: the
  // rep can tell a colleague apart from a record nobody has finished setting up.
  const empOptions: EntityOption[] = useMemo(
    () => emps.filter(e => (e.name || '').trim()).map(e => ({
      id: e.name as string, label: e.name as string,
      sublabel: (e.home_store || '').trim() ? (e.email || undefined) : 'no store assigned',
    })),
    [emps])
  // Employee options keyed by the REAL id (for the payroll/commission expense-line picker — those
  // lines carry commcalc.closing_expense.employee_id, a real FK, unlike the name-string rep picker above).
  const empOptionsById: EntityOption[] = useMemo(
    () => emps.filter(e => e.id && (e.name || '').trim()).map(e => ({ id: String(e.id), label: e.name as string, sublabel: e.email || undefined })),
    [emps])

  const storeIdx = stores.findIndex(s => (f.sfid && s.sfid === f.sfid) || (!f.sfid && f.store_code && s.store_code === f.store_code))
  // The picked store takes its closing from the sales feed — nobody submits here. A store with no
  // `closing_source` at all (an older backend, or the migration not run) reads as rep entry, so this
  // is a no-op for every tenant that has not switched a store over.
  const feedDerived = storeIdx >= 0 && stores[storeIdx]?.closing_source === 'b2b_derived'
  const total = tdefs
    ? tdefs.reduce((a, d) => a + (parseFloat(tv[d.tender_key] || '') || 0), 0)
    : MONEY_KEYS.reduce((a, k) => a + (parseFloat(f[k] as string) || 0), 0)
  // The "recent submissions" columns: configured count fields (mig 501), else the built-in 3.
  const countCols = cdefs
    ? cdefs.map(d => ({ key: d.field_key, label: d.label || d.field_key }))
    : COUNTS.map(c => ({ key: c.key as string, label: c.label.replace(' #', '') }))
  // A row's value for one count field_key: a standard key is a physical column, a custom one lives
  // in the `counts` jsonb (mig 501).
  function countVal(r: RecentRow, key: string): string {
    const v = key in r ? r[key] : (r.counts?.[key] ?? 0)
    return v == null ? '' : String(v)
  }

  return (
    <>
      {coach?.needs_walkthrough && (
        <div className="card" style={{ padding: 14, marginBottom: 12, border: '1px solid var(--amber)', background: 'var(--c-bg-fffbeb)', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 20 }}>🎓</span>
          <div style={{ flex: 1, minWidth: 220, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
            {coach.message || 'Your recent closing entries needed correction — take the quick walkthrough so tonight’s entry goes in right.'}
          </div>
          <button className="btn btn-primary" style={{ fontSize: 13 }}
            onClick={() => startTour(coach.tour_slug || 'closing-submit')}>🎓 Walk me through it</button>
        </div>
      )}
      {!resumeDraft && serverResume && (
        <div className="card" style={{ padding: 14, marginBottom: 12, border: '1px solid var(--amber)', background: 'var(--c-bg-fffbeb)', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 20 }}>✎</span>
          <div style={{ flex: 1, minWidth: 200, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
            <b>This closing was sent back to be corrected.</b> Nothing is recorded for the day yet.
            What you entered {serverResume.tries === 1 ? 'last time' : `on your last of ${serverResume.tries} tries`} is still saved — bring it back, change what needs changing, and submit again.
          </div>
          <button className="btn btn-primary" style={{ fontSize: 13 }} onClick={applyServerResume}>Bring it back</button>
          <button className="btn btn-secondary" style={{ fontSize: 13 }} onClick={() => setServerResume(null)}>Enter it fresh</button>
        </div>
      )}
      {resumeDraft && (
        <div className="card" style={{ padding: 14, marginBottom: 12, border: '1px solid var(--amber)', background: 'var(--c-bg-fffbeb)', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 20 }}>💾</span>
          <div style={{ flex: 1, minWidth: 200, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
            <b>You have an unfinished closing from a few minutes ago.</b> The app may have restarted while opening the camera. Resume where you left off, or start fresh.
          </div>
          <button className="btn btn-primary" style={{ fontSize: 13 }} onClick={applyResume}>Resume it</button>
          <button className="btn btn-secondary" style={{ fontSize: 13 }} onClick={discardResume}>Start fresh</button>
        </div>
      )}
      <div className="card" style={{ padding: 18 }}>
        <Row>
          <Field label="Date"><input type="date" style={inp} value={f.close_date} onChange={e => set({ close_date: e.target.value })} /></Field>
          <Field label="Store">
            <select style={inp} value={storeIdx >= 0 ? String(storeIdx) : ''} onChange={e => pickStore(e.target.value)}>
              <option value="">Select store…</option>
              {stores.map((s, i) => <option key={i} value={i}>{s.store_address || s.store_code}{s.market ? ` · ${s.market}` : ''}</option>)}
            </select>
          </Field>
          <Field label="Employee">
            {pickAny ? (
              <EntityPicker options={empOptions} value={employeeName || null}
                onChange={v => { setNameTouched(true); set({ employee_name: v || '' }) }} placeholder="Your name" width="100%" />
            ) : (
              <>
                <input style={{ ...inp, background: 'var(--bg2, var(--c-bg-f5f5f5))' }} value={lockedName} readOnly
                  placeholder="Your name" title="Closings are submitted under your own name" />
                <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 4 }}>
                  {lockedName ? 'Submitted under your name. A district manager or above can submit for someone else.'
                    : 'Your login has no name on file — ask an admin to set it (Admin → Roles & Access).'}
                </div>
              </>
            )}
            {pickAny && empsLoaded && !empOptions.length && (
              <div style={{ fontSize: 12, color: 'var(--c-fg-b91c1c)', marginTop: 4 }}>
                No employees available to pick. Ask an admin to check your store assignment
                (Admin → Roles) — the close cannot be submitted without a name.
              </div>
            )}
          </Field>
        </Row>

        <SectionLabel>Money collected — by tender (matches the X-report)</SectionLabel>
        {tdefs ? (
          <Row>
            {/* Owner directive 2026-09-02: the cash field reads "Total cash in store including
                Bill Payments". Applied ONLY when the configured label is still the stock "Cash"
                (a tenant's own custom label always wins — config over code). */}
            {tdefs.map(d => {
              const stock = (d.label || d.tender_key || '').trim().toLowerCase() === 'cash'
              const isCash = d.recon_class === 'cash' || d.tender_key === 'cash'
              const lbl = isCash && stock ? 'Total cash in store including Bill Payments' : (d.label || d.tender_key)
              return (
                <Field key={d.tender_key} label={`${lbl} $`}>
                  <input style={inp} inputMode="decimal" value={tv[d.tender_key] || ''} onChange={e => setTv(v => ({ ...v, [d.tender_key]: e.target.value }))} placeholder="0.00" />
                </Field>
              )
            })}
          </Row>
        ) : (
          <>
            <Row>
              {builtinTenders.slice(0, 3).map(t => (
                <Field key={t.key} label={tenderLabel(t)}><input style={inp} inputMode="decimal" value={f[t.key]} onChange={e => set({ [t.key]: e.target.value } as Partial<State>)} placeholder="0.00" /></Field>
              ))}
            </Row>
            <Row>
              {builtinTenders.slice(3).map(t => (
                <Field key={t.key} label={tenderLabel(t)}><input style={inp} inputMode="decimal" value={f[t.key]} onChange={e => set({ [t.key]: e.target.value } as Partial<State>)} placeholder="0.00" /></Field>
              ))}
            </Row>
          </>
        )}
        <Row>
          {!closingHidden.has('acc_sale') && (
          <Field label="Accessory Sale $ (declared — tallied vs sales, NOT in total)"><input style={inp} inputMode="decimal" value={f.acc_sale} onChange={e => set({ acc_sale: e.target.value })} placeholder="0.00" /></Field>
          )}
          <Field label="Total collected (tenders only)"><div style={{ ...inp, background: 'var(--surface2)', fontWeight: 700 }}>{fmt(total)}</div></Field>
        </Row>

        {/* Owner directive 2026-09-02, verbatim: "Below it says epay already included, it should
            say Bill Payments, already included above." */}
        {!closingHidden.has('bill_payments') && (<>
        <SectionLabel>Bill Payments, already included above (NOT added to the total)</SectionLabel>
        {/* Say where the figure came from, or that it is not available — never leave the rep guessing
            whether a filled box is the POS's answer or last entry's leftover. */}
        {f.store_code && f.close_date && (
          <div style={{ fontSize: 12.5, color: 'var(--text2)', margin: '-4px 0 8px' }}>
            {posBillpay !== null
              ? `${procName} on Cash is filled in from the POS sales feed for this store and day (${fmt(posBillpay)}). Correct it if you can see it is wrong.`
              : `The POS sales feed has nothing for this store and day yet, so ${procName} on Cash is yours to enter.`}
          </div>
        )}
        <Row>
          <Field label={`${procName} on Cash $`}><input style={inp} inputMode="decimal" value={f.epay_on_cash} onChange={e => { setBillpayTouched(true); set({ epay_on_cash: e.target.value }) }} placeholder="0.00" /></Field>
          <Field label={`${procName} on Credit $`}><input style={inp} inputMode="decimal" value={f.epay_on_credit} onChange={e => set({ epay_on_credit: e.target.value })} placeholder="0.00" /></Field>
          <Field label={`${procName} on Financing / ${finName} $`}><input style={inp} inputMode="decimal" value={f.epay_on_acima} onChange={e => set({ epay_on_acima: e.target.value })} placeholder="0.00" /></Field>
        </Row>
        {/* OWNER 2026-10-02: "add the store cash box on the daily closing also, which will be
            calculated and greyed out". The rep enters the WHOLE drawer above and the bill-payment
            cash here; this is the register cash that leaves — shown, never typed, so it can never
            disagree with the two figures it comes from. Read-only like "Total collected" above, and
            NOT submitted: the server recomputes it from t_cash and epay_on_cash, through the one
            home (deposit_recon.cash_components — index §47.9). The arithmetic is `lib/cash-basis`,
            the frontend's single home for it, never inline here. */}
        <Row>
          <Field label="Store cash (total cash less bill payments — calculated) $">
            <div style={{ ...inp, background: 'var(--surface2)', fontWeight: 700 }}>
              {fmt(storeCashNet(enteredCash, parseFloat(f.epay_on_cash) || 0))}
            </div>
          </Field>
        </Row>
        </>)}

        <SectionLabel>Transaction counts</SectionLabel>
        {cdefs ? (
          <Row>
            {cdefs.map(d => (
              <Field key={d.field_key} label={`${d.label || d.field_key} #`}>
                <input style={inp} inputMode="numeric" value={cv[d.field_key] || ''} onChange={e => setCv(v => ({ ...v, [d.field_key]: e.target.value }))} placeholder="0" />
              </Field>
            ))}
          </Row>
        ) : closingHidden.has('activation_counts') ? (
          // The built-in fallback counts are activation counts; a vertical that does not use them sees none
          // until the tenant defines its own (Daily Closing → Count Fields) — never a wireless count by default.
          <div style={{ fontSize: 12.5, color: 'var(--text2)', margin: '4px 0 10px' }}>
            No transaction counts are set up for this company yet — an admin can add them under Daily Closing → Count Fields.
          </div>
        ) : (
          <Row>
            {COUNTS.map(c => (
              <Field key={c.key} label={c.label}><input style={inp} inputMode="numeric" value={f[c.key]} onChange={e => set({ [c.key]: e.target.value } as Partial<State>)} placeholder="0" /></Field>
            ))}
          </Row>
        )}

        {/* mig 1072 — the categories that carry money, or that each person declares for themselves.
            Rendered entirely from the catalog: this form names no category and knows no business. */}
        {!!storeMoneyMetrics.length && (<>
          <SectionLabel>Today&apos;s sales by category</SectionLabel>
          <Row>
            {storeMoneyMetrics.map(m => (
              <Field key={m.key} label={m.value_kind === 'amount' ? `${m.label} $` : `${m.label} #`}>
                <input style={inp} inputMode="decimal"
                  value={(m.value_kind === 'amount'
                    ? lineFor(m.key, '')?.amount : lineFor(m.key, '')?.units) || ''}
                  placeholder="0"
                  onChange={e => setLine(m.key, '', m.value_kind === 'amount'
                    ? { amount: e.target.value } : { units: e.target.value })} />
              </Field>
            ))}
          </Row>
        </>)}

        {!!perEmployeeMetrics.length && (<>
          <SectionLabel>What each person did today</SectionLabel>
          <div style={{ fontSize: 12.5, color: 'var(--text2)', margin: '-4px 0 10px' }}>
            Add everyone who worked and enter their own figures. This is what decides each person&apos;s
            incentive, so a blank line is read as nothing sold, not as unknown.
          </div>
          {declaredPeople.map(who => (
            <div key={who} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 10, marginBottom: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <strong style={{ fontSize: 13 }}>{who}</strong>
                <button type="button" className="btn btn-secondary" style={{ fontSize: 12 }}
                  onClick={() => dropPerson(who)}>Remove</button>
              </div>
              <Row>
                {perEmployeeMetrics.map(m => (<span key={m.key} style={{ display: 'contents' }}>
                  {m.value_kind !== 'amount' && (
                    <Field label={`${m.label} #`}>
                      <input style={inp} inputMode="numeric" placeholder="0"
                        value={lineFor(m.key, who)?.units || ''}
                        onChange={e => setLine(m.key, who, { units: e.target.value })} />
                    </Field>
                  )}
                  {m.value_kind !== 'count' && (
                    <Field label={`${m.label} $`}>
                      <input style={inp} inputMode="decimal" placeholder="0.00"
                        value={lineFor(m.key, who)?.amount || ''}
                        onChange={e => setLine(m.key, who, { amount: e.target.value })} />
                    </Field>
                  )}
                </span>))}
              </Row>
            </div>
          ))}
          <select style={{ ...inp, maxWidth: 280 }} value="" onChange={e => { addPerson(e.target.value); }}>
            <option value="">＋ Add a person who worked today…</option>
            {emps.filter(x => x.name && !declaredPeople.includes(x.name))
              .map(x => <option key={String(x.id ?? x.name)} value={x.name}>{x.name}</option>)}
          </select>
          {!emps.length && empsLoaded && (
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 4 }}>
              No employees available to pick — ask an admin to check your store assignment.
            </div>
          )}
        </>)}

        <SectionLabel>Expenses taken from the envelope (categorized — DM approves each line)</SectionLabel>
        {expLines.map((l, i) => {
          const cat = cats.find(c => c.id === l.category_id)
          const needsEmp = cat?.kind === 'payroll' || cat?.kind === 'commission'
          return (
            <Row key={i}>
              <Field label="Category">
                <EntityPicker
                  options={cats.map(c => ({ id: c.id, label: c.name }))}
                  value={l.category_id || null}
                  onChange={v => setExpLines(ls => ls.map((x, j) => j === i ? { ...x, category_id: v || '' } : x))}
                  placeholder="Category…" width="100%" />
              </Field>
              <Field label="Amount $">
                <input style={inp} inputMode="decimal" value={l.amount}
                  onChange={e => setExpLines(ls => ls.map((x, j) => j === i ? { ...x, amount: e.target.value } : x))} placeholder="0.00" />
              </Field>
              {needsEmp && (
                <Field label="Employee (required)">
                  <EntityPicker
                    options={empOptionsById}
                    value={l.employee_id || null}
                    onChange={v => { const e = emps.find(x => String(x.id) === v); setExpLines(ls => ls.map((x, j) => j === i ? { ...x, employee_id: v || '', employee_name: e?.name || '' } : x)) }}
                    placeholder="Employee…" width="100%" />
                </Field>
              )}
              <Field label="Description (required)" wide>
                <input style={inp} value={l.description}
                  onChange={e => setExpLines(ls => ls.map((x, j) => j === i ? { ...x, description: e.target.value } : x))}
                  placeholder="What was this for?" />
              </Field>
              <div style={{ alignSelf: 'flex-end', paddingBottom: 8 }}>
                <button type="button" className="btn btn-secondary" style={{ fontSize: 12 }}
                  onClick={() => setExpLines(ls => ls.filter((_, j) => j !== i))}>✕ Remove</button>
              </div>
            </Row>
          )
        })}
        <button type="button" className="btn btn-secondary" style={{ fontSize: 13 }}
          onClick={() => setExpLines(ls => [...ls, blankExpLine()])}>＋ Add expense line</button>

        <SectionLabel>Envelope photo & remarks</SectionLabel>
        <Row>
          <Field label={envCfg.require_photo_if_cash && enteredCash > 0 ? 'Envelope photo (required — cash declared)' : 'Envelope photo'} wide>
            <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start', flexWrap: 'wrap' }}>
              <label className="btn btn-secondary" style={{ fontSize: 13, cursor: 'pointer' }}>
                📷 Take photo
                <input type="file" accept="image/*" capture="environment" style={{ display: 'none' }} onChange={e => { const file = e.target.files?.[0]; if (file) onPickPhoto(file); e.currentTarget.value = '' }} />
              </label>
              {/* Upload an existing photo — no `capture`, so mobile opens the gallery/file picker
                  instead of forcing the camera (owner directive 2026-08-19). */}
              <label className="btn btn-secondary" style={{ fontSize: 13, cursor: 'pointer' }}>
                🖼️ Upload from files
                <input type="file" accept="image/*" style={{ display: 'none' }} onChange={e => { const file = e.target.files?.[0]; if (file) onPickPhoto(file); e.currentTarget.value = '' }} />
              </label>
              {envPreview && (
                <div style={{ position: 'relative', display: 'inline-block' }}>
                  {/* next/image cannot optimise this: it is the rep's own photo as a local data: URL, shown before
                      (and while) it uploads — there is no remote source to resize. */}
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={envPreview} alt="envelope" style={{
                    height: 70, borderRadius: 8,
                    border: photoError ? '2px solid var(--c-bg-b42318)' : '1px solid var(--border)',
                    opacity: photoUploading ? 0.5 : 1,
                  }} />
                  {photoUploading && <span style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 18 }}>📤</span>}
                  {!photoUploading && photoError && <span title="Not uploaded — tap the photo button to retry" style={{ position: 'absolute', top: -6, right: -6, fontSize: 14, background: 'var(--c-bg-ffffff)', borderRadius: '50%' }}>⚠️</span>}
                </div>
              )}
              {photoUploading && <span style={{ fontSize: 13, color: 'var(--text3)', fontWeight: 600 }}>📤 Uploading photo…</span>}
              {ocrBusy && <span style={{ fontSize: 13, color: 'var(--text3)' }}>🔍 Reading envelope…</span>}
            </div>
            {photoError && (
              <div style={{ marginTop: 8, padding: 10, borderRadius: 8, background: 'var(--c-bg-fdeaea)', border: '1px solid var(--c-bg-f3b4b4)', fontSize: 13, color: 'var(--c-fg-b42318)', fontWeight: 600 }}>
                {photoError}
              </div>
            )}
            {(ocrCash !== '' || ocrAmounts.length > 0) && (
              <div style={{ marginTop: 8, padding: 10, borderRadius: 8, background: ocrMismatch ? 'var(--c-bg-fdeaea)' : 'var(--c-bg-e7f6ec)', fontSize: 13 }}>
                <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
                  <span>📸 OCR cash read: <b>$</b><input style={{ ...inp, width: 110, display: 'inline-block', padding: '4px 8px' }} inputMode="decimal" value={ocrCash} onChange={e => setOcrCash(e.target.value)} /></span>
                  <span>vs cash entered <b>${enteredCash.toFixed(2)}</b></span>
                  {ocrMismatch ? <span style={{ color: 'var(--c-fg-b42318)', fontWeight: 600 }}>⚠️ mismatch — off by ${Math.abs(ocrNum - enteredCash).toFixed(2)}</span> : <span style={{ color: 'var(--c-fg-16794a)' }}>✓ matches</span>}
                </div>
                {ocrAmounts.length > 0 && <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>amounts detected: {ocrAmounts.map(n => `$${n}`).join(', ')} — adjust the read above if wrong (handwriting reads roughly).</div>}
              </div>
            )}
          </Field>
        </Row>
        <Row>
          <Field label="Remarks" wide><input style={inp} value={f.remarks} onChange={e => set({ remarks: e.target.value })} placeholder="Optional note" /></Field>
        </Row>

        {retry && (
          <div style={{ marginTop: 14, padding: 12, borderRadius: 8, background: 'var(--c-bg-fdeaea)', border: '1px solid var(--c-bg-f3b4b4)' }}>
            <div style={{ fontWeight: 700, color: 'var(--c-fg-b42318)', fontSize: 14 }}>⚠️ Report doesn’t match — recount needed</div>
            <div style={{ fontSize: 13, marginTop: 4 }}>{retry.message}</div>
          </div>
        )}

        {feedDerived && (
          <div style={{ marginTop: 14, padding: 12, borderRadius: 8, background: 'var(--surface2)', border: '1px solid var(--border)' }}>
            <div style={{ fontWeight: 700, fontSize: 14 }}>🧾 Nothing to submit for this store</div>
            <div style={{ fontSize: 13, marginTop: 4 }}>
              This store’s daily closing is taken from the sales feed automatically, so there is no form
              to fill in. Cash pickup, envelopes and the closing reports all carry on as usual once the
              day is written. If that is wrong, a tenant admin can switch the store back to rep entry in
              Store Setup → Daily closing.
            </div>
          </div>
        )}

        <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 16 }}>
          <button className="btn btn-primary" style={{ fontSize: 14 }} disabled={busy || photoUploading || feedDerived} onClick={submit}>
            {busy ? '⏳ Submitting…' : photoUploading ? '📤 Uploading photo…' : retry ? '🔁 Re-submit count' : '✅ Submit closing'}
          </button>
          {msg && <span style={{ fontSize: 13 }}>{msg}</span>}
        </div>
        <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
          🔒 Your close is checked against the system. If your report does not match, it will be reviewed by management.
        </div>
      </div>

      <div style={{ marginTop: 20 }}>
        <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text2)', marginBottom: 8 }}>Submissions for {f.close_date} ({recent.length})</div>
        {recent.length === 0 ? (
          <div className="card" style={{ padding: 20, textAlign: 'center', color: 'var(--text3)', fontSize: 13 }}>No entries yet for this date.</div>
        ) : (
          <div className="card table-wrapper" style={{ padding: 0 }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead><tr style={{ background: 'var(--surface2)' }}>
                {['Employee', 'Store', 'Cash', 'Credit', extCcName, 'Gift', 'Acct', 'Zelle', 'Acc', ...countCols.map(c => c.label), ''].map((h, i) =>
                  <th key={i} style={{ textAlign: 'left', padding: '6px 9px', fontSize: 11, fontWeight: 600, color: 'var(--text2)' }}>{h}</th>)}
              </tr></thead>
              <tbody>
                {recent.map(r => (
                  <tr key={r.id}>
                    <td style={cell}>{r.employee_name || '—'}</td>
                    <td style={cell}>{r.store_address || r.store_name || r.store_code || '—'}</td>
                    <td style={cell}>{fmt(r.t_cash ?? ((r.store_cash || 0) + (r.epay_cash || 0)))}</td>
                    <td style={cell}>{fmt(r.t_credit ?? ((r.store_cc || 0) + (r.epay_cc || 0)))}</td>
                    <td style={cell}>{fmt(r.t_ext_cc ?? 0)}</td>
                    <td style={cell}>{fmt(r.t_gift ?? 0)}</td>
                    <td style={cell}>{fmt(r.t_store_acct ?? 0)}</td>
                    <td style={cell}>{fmt(r.t_zelle ?? r.other_account ?? 0)}</td>
                    <td style={cell}>{fmt(r.acc_sale ?? 0)}</td>
                    {countCols.map(c => <td key={c.key} style={cell}>{countVal(r, c.key)}</td>)}
                    <td style={cell}>{r.auto_accepted ? <span title="accepted after 3 tries — under management review" style={{ fontSize: 11, color: 'var(--c-fg-b42318)' }}>⚑ review</span> : <span style={{ fontSize: 11, color: 'var(--text3)' }}>{r.source === 'manual' ? 'form' : 'sheet'}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  )
}

const Row = ({ children }: { children: React.ReactNode }) => (
  <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>{children}</div>
)
const Field = ({ label, children, wide }: { label: string; children: React.ReactNode; wide?: boolean }) => (
  <label style={{ flex: wide ? '1 1 100%' : '1 1 200px', minWidth: 160 }}>
    <div style={{ fontSize: 11, color: 'var(--text3)', fontWeight: 600, marginBottom: 4 }}>{label}</div>
    {children}
  </label>
)
const SectionLabel = ({ children }: { children: React.ReactNode }) => (
  <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text2)', margin: '14px 0 8px', borderTop: '1px solid var(--border)', paddingTop: 12 }}>{children}</div>
)

// tesseract.js loaded on demand from CDN (in-browser OCR, no API key). Best-effort: printed digits
// read well, handwriting roughly — the rep confirms/edits the read before submitting.
type TesseractLike = { recognize: (image: string, lang: string) => Promise<{ data?: { text?: string } }> }
const tessWindow = () => window as unknown as { Tesseract?: TesseractLike }
let _tessP: Promise<TesseractLike> | null = null
function loadTesseract(): Promise<TesseractLike> {
  const loaded = tessWindow().Tesseract
  if (loaded) return Promise.resolve(loaded)
  if (_tessP) return _tessP
  _tessP = new Promise((resolve, reject) => {
    const s = document.createElement('script')
    s.src = 'https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js'
    s.onload = () => { const t = tessWindow().Tesseract; if (t) resolve(t); else reject(new Error('OCR library did not load')) }
    s.onerror = reject
    document.body.appendChild(s)
  })
  return _tessP
}
