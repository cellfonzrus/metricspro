'use client'
import { Suspense, useState, useEffect, useMemo, useRef, useCallback, type CSSProperties } from 'react'
import ThemeToggle from '@/components/ThemeToggle'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { PeriodProvider, usePeriod } from '@/lib/period-context'
import { HelpProvider } from '@/lib/help-context'
import HelpToggle from '@/components/HelpToggle'
import DocumentTitle from '@/components/DocumentTitle'
import AskBar from '@/components/AskBar'
import { useAuth, useActiveCarrier } from '@/lib/auth-context'
import { setActiveOrg, api } from '@/lib/client'
import { setupRedirect, setupGateApplies, confineRedirect, clockGateConfinement, type SetupGate } from '@/lib/setup-gate'
import { apiCached, CONFIG } from '@/lib/cache'
import { NAV, navOffered, platformPathOK, isPlatformAdmin, canSeeItem, canAccessPath, carrierOKActive, verticalOK, verticalPathOK, isSuperAdmin, safeHomeFor, applyNavLayout, carrierCode, isReportCategoryGroup, type NavItem, type NavLayout, type Scope } from '@/lib/rbac'
import { carrierDisplayName } from '@/lib/carrier-scope'
import { actingCompany, switcherOptions, switcherVisible, switchConfirmText } from '@/lib/tenant-scope'
import HelpPanel from '@/components/HelpPanel'
import AdminAttention from '@/components/AdminAttention'
import ChatEnvelope from '@/components/ChatEnvelope'
import NotificationBell from '@/components/NotificationBell'
import PlatformBanners from '@/components/PlatformBanners'
import FlowReturnBar from '@/components/FlowReturnBar'
import WorkflowStepBar from '@/components/WorkflowStepBar'
import { apiUrl } from '@/lib/apiBase'
import { menuFrame, useNarrowViewport } from '@/lib/viewport'
import { tileOnlySkipped } from '@/lib/tile-hubs'
// THE TILED LANDING (owner 2026-11-29, index §CORE-56). The checkbox beside each module here and the
// tile on /home are ONE fact: the modules come from `useViewerModules`, which of them are shown comes
// from `moduleChoices`, and the person's choice is stored once by `LandingPrefProvider`. Nothing about
// the landing is decided in this file — it only draws the switch.
import { sidebarRail, peekApplies } from '@/lib/sidebar-mode'
import { moduleChoices, setModuleShown } from '@/lib/landing-tiles'
import { useViewerModules } from '@/lib/viewer-modules'
import { LandingPrefProvider, useLandingPref } from '@/lib/ui-pref'
// ONE findable world for BOTH search boxes (§54.12). The sidebar's ⌘K search used to build its own
// index from NAV alone and rank it with its own private ladder, so 27 menu-less pages could not be
// found here while ⌘/ found every one of them. Both now gate and fold through `viewerCatalog` and
// rank through `search-rank.rank`.
import { viewerCatalog, destinations, type NavReg } from '@/lib/search-catalog'
import { rank as rankSearch } from '@/lib/search-rank'
// The report CATALOGUE (category + report defs). rbac also exports a REPORT_CATEGORIES, but that one
// is the {key,label} list of category NAMES — a different fact, so this is aliased rather than shadowed.
import { REPORT_CATEGORIES as REPORT_DEFS } from '@/lib/reports'
import { searchableRoutes } from '@/lib/route-index'
import { SCREENS } from '@/components/ScreenLink'

// How many colours the sidebar rotation cycles through. The colours themselves live in
// globals.css (.mp-sidebar --nav-accent-1..N); this must match how many are declared there,
// and prove_nav_accents.mjs fails the build if the two ever disagree.
const NAV_ACCENT_SLOTS = 2


// Reports-directory category names ('Reports · Sales', …) now come from rbac's one home
// (`isReportCategoryGroup`, §CORE-56) rather than the private `new Set(REPORT_CATEGORIES.map(…))`
// that used to sit here: the tiled landing asks the SAME question (one card per module, so the
// duplicated report categories must not draw a second tile), and one rename of a category label
// would have left two answers to it. tileOnly filtering (below) never applies inside these groups:
// applyNavLayout duplicates the SAME NavItem objects into them, and the owner's W2.1 cleanup targets
// the MODULE groups only — the categorized report directory must stay complete.

function Splash({ text }: { text: string }) {
  return (
    <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
      color: 'var(--text3)', fontSize: 14, background: 'var(--bg)' }}>{text}</div>
  )
}

// One full-screen explanatory card. `actionLabel` renames the primary button (the "session expired"
// state says "Sign in again", not "Sign out"); `secondary` adds an optional extra action; `hint`
// adds a smaller line under the body. All optional — existing call sites are unchanged.
// `onSignOut` is OPTIONAL: the §40.12 "can't reach the server" notice has nothing to sign out of — the
// app never established who you are — so it offers only its own retry. Every other caller passes it and
// is unchanged.
function Notice({ title, body, onSignOut, actionLabel, hint, secondary }: {
  title: string; body: string; onSignOut?: () => void
  actionLabel?: string; hint?: string
  secondary?: { label: string; onClick: () => void }
}) {
  return (
    <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg)' }}>
      <div className="card" style={{ maxWidth: 440, padding: 32, textAlign: 'center' }}>
        <div style={{ fontSize: 18, fontWeight: 700, marginBottom: 8 }}>{title}</div>
        <div style={{ fontSize: 14, color: 'var(--text2)', marginBottom: hint ? 10 : 20 }}>{body}</div>
        {hint && <div style={{ fontSize: 12.5, color: 'var(--text3)', marginBottom: 20 }}>{hint}</div>}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'center', flexWrap: 'wrap' }}>
          {secondary && <button className="btn" onClick={secondary.onClick}>{secondary.label}</button>}
          {onSignOut && <button className="btn" onClick={onSignOut}>{actionLabel || 'Sign out'}</button>}
        </div>
      </div>
    </div>
  )
}

// Banner-only onboarding gate (mig 085): prompt a tenant admin to define the pay period / work-week
// when the tenant hasn't been set up. Nothing is blocked — the admin decides when to proceed.
function SetupBanner() {
  const { tenant, user } = useAuth()
  const pathname = usePathname()
  if (!tenant || tenant.setup_complete) return null
  if ((user?.role || '').toLowerCase() !== 'admin') return null
  if (pathname?.startsWith('/admin/tenant-settings')) return null
  return (
    <div style={{ background: 'var(--c-bg-fffbeb)', borderBottom: '1px solid var(--c-bg-fde68a)', padding: '10px 24px',
      display: 'flex', alignItems: 'center', gap: 12, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
      <span style={{ fontWeight: 700 }}>⚙️ Finish setup:</span>
      <span>Define {tenant.name ? <b>{tenant.name}</b> : 'your company'}&apos;s pay period &amp; work-week so schedules and payroll line up.</span>
      <Link href="/admin/tenant-settings" style={{ marginLeft: 'auto', fontWeight: 700, color: 'var(--c-fg-92400e)',
        border: '1px solid var(--c-bg-fbbf24)', borderRadius: 8, padding: '5px 12px', textDecoration: 'none', whiteSpace: 'nowrap' }}>
        Set pay period →
      </Link>
    </div>
  )
}

// Free-trial countdown (mig 908). Banner-only, exactly like SetupBanner above: NOTHING is blocked
// when a trial lapses. Whether a lapsed customer keeps working stays the operator's explicit call
// through the existing tenant on/off switch — an automatic lockout is not something this banner, or
// anything else in this change, decides on their behalf.
//
// Shown to admins only: a sales rep can do nothing about the subscription, so the countdown would be
// noise on their screen. Silent for a tenant with no trial (every pre-907 tenant) because
// `tenant.trial` is null there.
function TrialBanner() {
  const { tenant, user } = useAuth()
  const trial = tenant?.trial
  if (!trial) return null
  if (trial.status !== 'trialing' && trial.status !== 'trial_expired') return null
  if ((user?.role || '').toLowerCase() !== 'admin') return null
  const expired = trial.status === 'trial_expired'
  const days = trial.days_left ?? 0
  // Quiet for most of the trial — it only earns a bar in the last week, or once it has lapsed.
  if (!expired && days > 7) return null
  const tone = expired
    ? { bg: 'var(--c-bg-fef2f2)', border: 'var(--c-bg-fecaca)', text: 'var(--c-fg-b91c1c)' }
    : { bg: 'var(--c-bg-eff6ff)', border: 'var(--c-bg-bfdbfe)', text: 'var(--c-fg-1d4ed8)' }
  return (
    <div style={{ background: tone.bg, borderBottom: `1px solid ${tone.border}`, padding: '10px 24px',
      display: 'flex', alignItems: 'center', gap: 12, fontSize: 13, color: tone.text, flexWrap: 'wrap' }}>
      <span style={{ fontWeight: 700 }}>{expired ? '⏳ Your free trial has ended.' : '⏳ Free trial:'}</span>
      <span>
        {expired
          ? 'Everything still works — talk to us to keep it that way.'
          : `${days} day${days === 1 ? '' : 's'} left on ${tenant?.name || 'your company'}'s trial.`}
      </span>
    </div>
  )
}

// ── Admin "view as employee" banner (owner directive 2026-08-06) ─────────────────────────────────
// Requirement: it must be IMPOSSIBLE to forget you are inside someone else's session. So this bar is
// high-contrast, sticky above everything, names the employee, counts down to the hard server-side
// expiry, and carries a one-click exit. It is driven by `impersonationInfo` — what the SERVER said on
// /core/me — not by anything the browser stored, so it cannot be dismissed by editing localStorage.
function ImpersonationBanner() {
  const { impersonationInfo, impersonation, stopImpersonation, unlockClockPunch } = useAuth()
  const [unlockOpen, setUnlockOpen] = useState(false)
  const [pw, setPw] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [ok, setOk] = useState('')
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!impersonationInfo) return
    const t = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(t)
  }, [impersonationInfo])
  if (!impersonationInfo) return null
  const who = impersonationInfo.target_name || impersonationInfo.target_email
    || impersonation?.target_name || 'this employee'
  const expTs = impersonationInfo.expires_at ? Date.parse(impersonationInfo.expires_at) : 0
  const minsLeft = expTs ? Math.max(0, Math.round((expTs - now) / 60000)) : null

  async function submitUnlock() {
    setBusy(true); setErr(''); setOk('')
    try {
      const r = await unlockClockPunch(pw)
      setOk(`Unlocked — good for ONE clock in or clock out in the next ${r.valid_minutes} minutes. Open 🕐 Clock in.`)
      setPw(''); setUnlockOpen(false)
    } catch (e) {
      setErr((e as { message?: string } | null)?.message || 'That password did not work.')
    } finally { setBusy(false) }
  }

  return (
    <div data-tour-id="impersonation-banner" style={{ position: 'sticky', top: 0, zIndex: 40,
      background: 'var(--c-bg-7f1d1d)', color: 'var(--c-fg-ffffff)', borderBottom: '3px solid var(--c-bg-fca5a5)' }}>
      <div style={{ padding: '9px 20px', display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap', fontSize: 13 }}>
        <span style={{ fontWeight: 800, letterSpacing: '0.03em' }}>👁️ VIEWING AS</span>
        <span style={{ fontWeight: 700, background: 'rgba(255,255,255,0.16)', padding: '3px 10px', borderRadius: 999 }}>
          {who}{impersonationInfo.target_role ? ` · ${impersonationInfo.target_role}` : ''}
        </span>
        <span style={{ opacity: 0.85 }}>
          You are seeing exactly what they see. Anything you change is recorded against
          {' '}<b>{impersonationInfo.actor_email || 'your account'}</b>.
        </span>
        {minsLeft !== null && (
          <span style={{ opacity: 0.85 }}>Ends automatically in <b>{minsLeft} min</b>.</span>
        )}
        <button data-tour-id="impersonation-unlock" onClick={() => { setUnlockOpen(o => !o); setErr(''); setOk('') }}
          style={{ marginLeft: 'auto', background: 'rgba(255,255,255,0.12)', color: 'var(--c-fg-ffffff)', fontWeight: 700,
            border: '1px solid rgba(255,255,255,0.5)', borderRadius: 8, padding: '5px 12px', cursor: 'pointer', fontSize: 13 }}>
          🔓 Unlock clock in/out
        </button>
        <button data-tour-id="impersonation-exit" onClick={() => stopImpersonation()}
          style={{ background: 'var(--c-bg-ffffff)', color: 'var(--c-fg-7f1d1d)', fontWeight: 800, border: 'none', borderRadius: 8,
            padding: '6px 14px', cursor: 'pointer', fontSize: 13 }}>
          ✕ Exit — back to my account
        </button>
      </div>
      {ok && <div style={{ padding: '0 20px 9px', fontSize: 12.5, color: 'var(--c-fg-dcfce7)' }}>{ok}</div>}
      {unlockOpen && (
        <div style={{ padding: '0 20px 12px' }}>
          <div style={{ background: 'rgba(0,0,0,0.25)', borderRadius: 10, padding: 12, maxWidth: 640 }}>
            <div style={{ fontSize: 12.5, marginBottom: 8, lineHeight: 1.5 }}>
              Clocking in or out is the one thing you cannot do on someone&apos;s behalf. A punch is a
              record that <b>{who}</b> was physically at work, so <b>they</b> must type their own password
              here — once per punch. Nothing else in the app needs this.
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <input value={impersonationInfo.target_email || ''} readOnly aria-label="Employee email"
                style={{ padding: '6px 10px', borderRadius: 8, border: '1px solid rgba(255,255,255,0.4)',
                  background: 'rgba(255,255,255,0.1)', color: 'var(--c-fg-ffffff)', fontSize: 13, width: 240 }} />
              <input type="password" value={pw} autoFocus placeholder="Their password"
                aria-label="Employee password"
                onChange={e => setPw(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter' && pw && !busy) submitUnlock() }}
                style={{ padding: '6px 10px', borderRadius: 8, border: '1px solid rgba(255,255,255,0.4)',
                  background: 'rgba(255,255,255,0.1)', color: 'var(--c-fg-ffffff)', fontSize: 13, width: 200 }} />
              <button disabled={!pw || busy} onClick={submitUnlock}
                style={{ background: 'var(--c-bg-ffffff)', color: 'var(--c-fg-7f1d1d)', fontWeight: 800, border: 'none', borderRadius: 8,
                  padding: '6px 14px', cursor: pw && !busy ? 'pointer' : 'not-allowed', fontSize: 13, opacity: pw && !busy ? 1 : 0.6 }}>
                {busy ? 'Checking…' : 'Unlock one punch'}
              </button>
            </div>
            {err && <div style={{ marginTop: 8, fontSize: 12.5, color: 'var(--c-fg-fecaca)' }}>{err}</div>}
          </div>
        </div>
      )}
    </div>
  )
}

function PlatformShell({ children, open }: { children: React.ReactNode; open: boolean }) {
  const { period, setPeriod, periods } = usePeriod()
  const { user, permissions, signOut, tenants, activeOrg, impersonationInfo, tenant } = useAuth()
  // Active-carrier lens: the sidebar is gated on the ACTIVE carrier, not the tenant's whole carrier
  // set, so a dual-carrier tenant sees one carrier's cluster at a time. Single-carrier tenants are
  // pinned to their only carrier (multi=false), so this is byte-identical to the old carrierOK gate.
  const { activeCarrier, setActiveCarrier, carrierList, multi } = useActiveCarrier()
  // THE RAIL ON A PHONE (owner report 2026-10-30, index §CORE-25). The sidebar is a hard 248px with
  // `flexShrink: 0`, so on a 390px screen it left every page ~94px — enough to clip the POS
  // register's cart away entirely. A narrow viewport now gets the icon rail the collapse button
  // already builds, so the fix reuses the existing layout rather than inventing a phone one. The
  // button still works on a desk; narrow simply wins while it lasts, and a rotation restores it.
  const narrow = useNarrowViewport()
  // The icon rail is a DESK control (see menuFrame): collapsing is the operator's choice on a wide
  // screen, and a phone never shows the rail at all — it opens the full, labelled menu OVER the
  // page. So `collapsed` is simply ignored while narrow, and the phone's open/shut is its own
  // state, defaulting shut so the page starts with its whole width.
  // THE LEFT BAR'S TWO CONTROLS (owner 2026-11-29, §CORE-56): *"when you click on the button it
  // stays opened when you hiover over it it opes and closes"*. The CLICK is a pin, persisted per
  // person; the HOVER is a peek, which lives for as long as the pointer does. Which of the two (and
  // the viewport) wins is `lib/sidebar-mode.sidebarRail` — one answer, so this file cannot forget
  // the third input, which is exactly what it used to do: a plain `collapsed` boolean was ignored by
  // `menuFrame` on a phone but still read by every `{!collapsed && …}` label below, so a desk user
  // who collapsed the menu and then picked up a phone got §CORE-25's unlabelled icon wall back.
  const { pref: landingPref, save: saveLandingPref } = useLandingPref()
  const pinned = landingPref.sidebar_pinned
  const [peek, setPeek] = useState(false)
  const collapsed = sidebarRail(pinned, peek, narrow)
  // Pinning is the person's own choice and is REMEMBERED. Setting it also drops any peek, so the bar
  // does not sit hover-open over a pin the user just released.
  const setPinned = useCallback((v: boolean) => {
    setPeek(false)
    saveLandingPref({ ...landingPref, sidebar_pinned: v })
  }, [landingPref, saveLandingPref])
  // The phone menu's own open/shut. Named for the NAV so it cannot be confused with `menuOpen`,
  // which is the account dropdown in the top bar.
  const [navOpen, setNavOpen] = useState(false)
  const [openGroup, setOpenGroup] = useState<string | null>(null)  // accordion: only one group's items shown at a time
  const [menuOpen, setMenuOpen] = useState(false)
  const [navCfg, setNavCfg] = useState<{ labels?: Record<string, string>; capabilities?: Record<string, boolean | null>; layout?: NavLayout }>({})
  const pathname = usePathname()
  const router = useRouter()

  // Per-tenant display config: nickname labels + capability flags. Best-effort — any failure leaves
  // navCfg empty, so built-in labels show and every item stays visible (today's behavior). Never blocks.
  useEffect(() => {
    let alive = true
    apiCached('/api/v1/commcalc/nav-config', CONFIG).then(c => { if (alive && c) setNavCfg(c) }).catch(() => {})
    return () => { alive = false }
  }, [])
  // Memoized on `navCfg` so `caps`/`capOK`/`labelOf` keep a stable identity between renders (the memos
  // below list them as deps; a fresh `navCfg.capabilities || {}` each render would defeat them).
  const caps = useMemo(() => navCfg.capabilities || {}, [navCfg])
  const labelOf = useCallback((key: string, fallback: string) => navCfg.labels?.[key] || fallback, [navCfg.labels])
  // Hide an item ONLY when its capability is explicitly false; unknown/null/true → show (default-safe).
  const capOK = useCallback((it: NavItem) => !it.cap || caps[it.cap] !== false, [caps])

  // When login isn't enforced (open), show the full nav (today's behavior); otherwise gate it. Then
  // apply tenant capability gating (e.g. hide Asset Lending when no consignment distributor).
  // Memoized: this walks all 219 NAV items through RBAC/capability/carrier predicates, and a fresh
  // reference every render (e.g. on every search keystroke) would also defeat the `index` useMemo below.
  const filteredGroups = useMemo(
    () => (open ? NAV : NAV.map(g => ({ ...g, items: g.items.filter(it => canSeeItem(permissions, it)) })))
      // Platform-only groups (the Super Admin Toolbox, index §38) reach the platform super admin alone.
      // OWNER DIRECTIVE 2026-12-16 — the company application offers the company's own screens
      // and nothing of the platform's, for EVERYBODY including its one platform operator; the
      // operator console offers those (index §CORE-95). One home, and it takes no user.
      .filter(g => navOffered(g, 'tenant'))
      .map(g => ({ ...g, items: g.items.filter(it => navOffered(it, 'tenant')).filter(capOK).filter(it => carrierOKActive(it.href, activeCarrier, caps))
        .filter(it => verticalOK(it, tenant?.vertical, caps)) }))
      .filter(g => g.items.length > 0),
    // `caps`/`capOK` derive from `navCfg` (a new `navCfg.capabilities || {}` each render would defeat
    // this memo), so they are themselves memoized on the stable `navCfg` state object.
    // `user` is gone from this list on purpose: which surface offers a group or item no longer
    // depends on who is looking (§CORE-95), so re-deriving it when the user changes is dead work.
    [open, permissions, activeCarrier, caps, capOK, tenant?.vertical])
  // Per-org admin layout override (move items between groups / hide) — applied AFTER all access gating,
  // so anything an admin hasn't touched keeps its built-in placement and a newly-enabled item still shows.
  const groups = useMemo(
    () => applyNavLayout(filteredGroups, navCfg.layout),
    [filteredGroups, navCfg.layout])

  // Accordion: keep every module group collapsed and open only the one holding the current page
  // (so the user is never lost) — clicking another header opens that one and closes the rest.
  // ALTERNATING ROW COLOUR (owner 2026-10-19: "make the colors of the side menu alternate ... switch
  // between logo colors so it stands out"). This names no colour: it only picks which slot of the
  // palette a row uses, and globals.css (.mp-sidebar) is the one home for what those slots are.
  // The index is the row's position in its OWN group's render order, so neighbours never share a
  // colour and a row keeps its colour whatever else is open.
  const accentStyle = (i: number): CSSProperties =>
    ({ ['--mp-accent']: `var(--nav-accent-${(i % NAV_ACCENT_SLOTS) + 1})` } as CSSProperties)

  // Pick the group owning the MOST SPECIFIC (longest-href) matching nav item, not merely the FIRST
  // group with any prefix match. The Commissions "Dashboard" item (/commcalc) is a prefix of every
  // /commcalc/* page, so a first-match would always resolve Asset/Distributor/Targets/Mapping/
  // Integrations sub-pages to the Commissions group (highlighting Dashboard) — the sidebar "jumps back
  // to the dashboard" and the user has to hunt for the module they were in. Longest-prefix resolves to
  // the real sub-module group so navigating between a module's tabs keeps that module expanded.
  let activeGroup: string | null = null
  {
    let bestLen = -1
    for (const g of groups) for (const it of g.items) {
      if ((pathname === it.href || pathname.startsWith(it.href + '/')) && it.href.length > bestLen) {
        activeGroup = g.group; bestLen = it.href.length
      }
    }
  }
  // Open the current page's group whenever it changes (during render — React's "adjust state when a
  // value changes" pattern — rather than an effect's cascading second render). A null activeGroup
  // leaves the accordion as the user left it, exactly as before.
  const [syncedGroup, setSyncedGroup] = useState<string | null>(null)
  if (activeGroup !== syncedGroup) {
    setSyncedGroup(activeGroup)
    if (activeGroup) setOpenGroup(activeGroup)
  }

  // THE LANDING SWITCHES (owner 2026-11-29, §CORE-56). `useViewerModules` is the ONE derivation of
  // "which modules does this viewer have", shared with /home, so a checkbox here and a tile there
  // cannot disagree — and it is gated by `lib/hub-gate`, the one home every tiled surface shares.
  // Keyed by the HOUSE group name, which is what the preference stores: a tenant renaming its menu
  // must not forget the person's choice.
  const viewerModules = useViewerModules()
  const tileChoice = useMemo(() => {
    const m = new Map<string, boolean>()
    for (const c of moduleChoices(viewerModules, landingPref)) m.set(c.group, c.shown)
    return m
  }, [viewerModules, landingPref])

  const initials = (user?.full_name || user?.email || '?').split(/[\s@.]+/).filter(Boolean)
    .slice(0, 2).map(s => s[0]?.toUpperCase()).join('') || 'U'

  // ── MODULE SEARCH (owner directive 2026-08-10) ─────────────────────────────────────────────────
  // Jump straight to any page in the sidebar without hunting through the accordion. The index is
  // built from `groups` — i.e. AFTER RBAC gating, tenant capability gating, carrier gating and the
  // admin layout override — so search can never surface a page the user could not already see and
  // click. It matches the DISPLAYED label (tenant nicknames from navCfg), not the built-in one.
  const [query, setQuery] = useState('')
  const [hi, setHi] = useState(0)                       // highlighted result (keyboard)
  const searchRef = useRef<HTMLInputElement>(null)

  // The viewer's own sidebar, shaped as a registry: already through RBAC, capability, carrier and the
  // admin layout override, and carrying the DISPLAYED label (tenant nicknames from navCfg). This one
  // value is what both search boxes search — the ⌘/ console takes it as a prop, so the two cannot
  // disagree about which nav a page is in or what it is called.
  const navSearch: NavReg = useMemo(
    () => groups.map(g => ({
      group: labelOf('group:' + g.group, g.group),
      items: g.items.map(it => ({ href: it.href, label: labelOf(it.href, it.label),
                                  module: it.module, scopes: it.scopes })),
    })),
    [groups, labelOf])
  // The icon a result row shows. The nav owns it; a page the nav does not list has none, and the
  // generic page glyph is honest about that rather than borrowing another page's icon.
  const iconOf = useMemo(() => {
    const m = new Map<string, string>()
    for (const g of groups) for (const it of g.items) if (!m.has(it.href)) m.set(it.href, it.icon)
    return (href: string) => m.get(href) || '▦'
  }, [groups])

  // EVERY destination this viewer can open, gated and folded in the one home (§54.12) — the nav, the
  // report catalogue, the prose spellings, and every page that exists from the generated route
  // registry. The last of those is the fix: a page in no menu is findable here now.
  const searchCatalog = useMemo(
    () => destinations(viewerCatalog(
      {
        nav: navSearch,
        reports: REPORT_DEFS.map(c => ({ category: c.category, reports: c.reports })),
        screens: Object.values(SCREENS)
          .map(sc => ({ href: sc.href, label: sc.label, blurb: sc.blurb, aliases: sc.aliases })),
        routes: searchableRoutes(),
      },
      { open, canSee: it => canSeeItem(permissions, { ...it, icon: '', scopes: it.scopes as Scope[] | undefined }),
        canAccess: path => canAccessPath(permissions, path) },
    )),
    [navSearch, open, permissions])

  // ONE ranker for both boxes (`search-rank.rank`, §54.2): stopwords earn nothing alone, a digit run
  // is always content, coverage beats loudness, and a loose match is a word prefix rather than a
  // substring. The private `startsWith / includes / group-includes` ladder this replaced was a second
  // answer to "what did they mean", and it could rank a page differently from the ⌘/ box for the
  // same typed words.
  const results = useMemo(() => {
    if (!query.trim()) return []
    return rankSearch(searchCatalog, query, 12).map(h => ({
      href: h.item.href, icon: iconOf(h.item.href), label: h.item.label,
      group: h.item.category || 'Page',
    }))
  }, [searchCatalog, query, iconOf])

  // Reset the keyboard highlight whenever the query changes (adjusted during render, not in an effect).
  const [hiQuery, setHiQuery] = useState(query)
  if (hiQuery !== query) { setHiQuery(query); setHi(0) }

  const go = (href: string) => { setQuery(''); router.push(href) }

  // ⌘K / Ctrl-K from anywhere focuses the box (expanding the icon rail first, since the input only
  // renders when the sidebar is open). Ignored while typing in another field so it never steals a key.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        // ⌘K is an explicit "give me the menu", so it PINS rather than peeks: a peek ends the
        // moment the pointer moves, which would collapse the box mid-keystroke.
        e.preventDefault(); setPinned(true)
        setTimeout(() => searchRef.current?.focus(), 0)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setPinned])

  return (
    <div style={{ display: 'flex', minHeight: '100vh', background: 'var(--bg)', flexDirection: 'column' }}>
    <ImpersonationBanner />
    {/* PLATFORM BANNERS (owner directive 2026-09-05) — the operator-entry indicator and the platform
        status notice. Rendered directly under the impersonation banner so the same rule applies to
        both: anything that changes WHOSE data you are looking at, or whether the platform is healthy,
        is stated at the top of every page and cannot be navigated away from. Renders nothing for an
        ordinary employee with no live notice, and never polls an endpoint that would 403 them. */}
    <PlatformBanners />
    {/* THE WAY BACK (owner 2026-09-13) — "if im a new tenant i dont know how to navaagte … the
        modules if they take you to the next module then they shoudl have the option of continuing
        with thier original work". Generalises the ONE working instance of this (pos/layout.tsx's
        "← Back to setup") to every hand-off, in one place, so no link site has to opt in and a flow
        that ships later is covered the day it exists. Renders nothing until a setup flow has
        actually been visited — it never invents a destination. */}
    <FlowReturnBar />
    {/* BACK AND NEXT ON A WORKFLOW STEP (owner 2026-11-28, index §CORE-54) — "when you leave one
        step to go the next it does not let you go anywhere and yth euser has to search what next".
        Mounted here for the same reason as the bar above: the eleven screens the three workflows
        hand off to would otherwise be eleven edits, and the next workflow a twelfth. It renders
        nothing unless the link that opened the page names a workflow and a step.

        ITS OWN SUSPENSE BOUNDARY. It reads the query string — three scheduling steps share one path,
        so the step changes without the path changing — and the framework renders the tree up to the
        nearest boundary on the client when a component does that. Giving it one of its own is the
        documented fix and keeps every page above it unaffected. */}
    <Suspense fallback={null}>
      <WorkflowStepBar />
    </Suspense>
    <div style={{ display: 'flex', flex: 1, minHeight: 0, background: 'var(--bg)' }}>
      {/* THE SCRIM. A phone's menu covers the page, so there has to be somewhere to tap that means
          "put it back" — the usual way out of an overlay, and the one a thumb finds first. */}
      {narrow && navOpen && (
        <div onClick={() => setNavOpen(false)} aria-hidden
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.5)', zIndex: 299 }} />
      )}
      <aside className="mp-sidebar"
        // THE PEEK. Only while the bar is unpinned on a desk (`peekApplies`), so a pinned menu never
        // flickers under a passing pointer and a phone — whose menu is an overlay with its own
        // open/shut — is never touched by a hover at all.
        onMouseEnter={() => { if (peekApplies(pinned, narrow)) setPeek(true) }}
        onMouseLeave={() => setPeek(false)}
        style={{ ...menuFrame(narrow, collapsed, navOpen),
        display: 'flex', flexDirection: 'column',
        transition: narrow ? 'transform 0.2s ease' : 'width 0.18s ease', overflow: 'hidden' }}>
        {/* Brand + collapse. The mark keeps the rail identifiable when the wordmark is hidden. */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10,
          padding: collapsed ? '16px 0' : '16px 14px', justifyContent: collapsed ? 'center' : 'flex-start' }}>
          {/* THE WAY HOME (§CORE-56). The mark is the one thing on screen in every state of this
              bar — full, rail and phone overlay — so it carries the link to the landing page, and
              it goes through `safeHomeFor` rather than naming a route: a viewer the server lands on
              their OWN page (`rep_surface.landing`) must not be sent to the module landing by the
              logo. */}
          <Link href={safeHomeFor(permissions, tenant?.vertical)} title="Home" aria-label="Home"
            onClick={() => { if (narrow) setNavOpen(false) }}
            style={{ width: 28, height: 28, flexShrink: 0, borderRadius: 8, display: 'flex',
            alignItems: 'center', justifyContent: 'center', color: 'var(--c-fg-ffffff)', fontSize: 13, fontWeight: 800,
            letterSpacing: '-0.02em', background: 'linear-gradient(135deg,var(--c-bg-3b82f6),var(--c-bg-2e75b6))',
            boxShadow: '0 1px 3px rgba(0,0,0,0.35)', textDecoration: 'none' }}>M</Link>
          {!collapsed && (
            <div style={{ minWidth: 0, flex: 1 }}>
              <div style={{ color: 'rgba(255,255,255,0.95)', fontWeight: 650, fontSize: 14, letterSpacing: '-0.01em' }}>MetricsPro</div>
              <div style={{ color: 'rgba(255,255,255,0.42)', fontSize: 10.5, whiteSpace: 'nowrap',
                overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {/* NEVER `|| tenants[0]?.name`. Memberships arrive oldest-first, so that fallback made
                    the rail name whichever company this login joined FIRST whenever the active org had
                    not resolved — for every multi-company login on this platform, the house org. The
                    most prominent label on screen must name the company being acted as or nothing.
                    Proof: frontend/prove_tenant_scope.mjs §1. */}
                {actingCompany(tenants, activeOrg).name || 'Commission Intelligence'}
              </div>
            </div>
          )}
          {!collapsed && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 2 }}>
              {/* The way back to the light app, beside the collapse control because both are about how
                  the app LOOKS rather than what it shows. index §CORE-15. */}
              <ThemeToggle />
              {/* ONE control, two states. Pinned → collapse it. Unpinned (so this row is only on
                  screen because the pointer is here) → pin it open. Without the second state a peek
                  would have no way to become a stay, which is the owner's whole ask. */}
              <button className="mp-icon-btn" onClick={() => narrow ? setNavOpen(false) : setPinned(!pinned)}
                title={narrow ? 'Close menu' : pinned ? 'Collapse menu' : 'Keep menu open'}
                aria-label={narrow ? 'Close menu' : pinned ? 'Collapse menu' : 'Keep menu open'}
                aria-pressed={narrow ? undefined : pinned}>{narrow ? '✕' : pinned ? '‹' : '📌'}</button>
            </div>
          )}
        </div>

        {/* MODULE SEARCH. In the rail it degrades to a button that expands + focuses (⌘K does the same). */}
        {collapsed ? (
          <button className="mp-icon-btn" title="Search modules (⌘K)" aria-label="Search modules"
            onClick={() => { setPinned(true); setTimeout(() => searchRef.current?.focus(), 0) }}
            style={{ margin: '0 auto 6px', fontSize: 14 }}>⌕</button>
        ) : (
          <div style={{ padding: '0 12px 10px', position: 'relative' }}>
            <span aria-hidden style={{ position: 'absolute', left: 22, top: 7, fontSize: 12.5,
              color: 'rgba(255,255,255,0.4)', pointerEvents: 'none' }}>⌕</span>
            <input ref={searchRef} value={query} onChange={e => setQuery(e.target.value)}
              placeholder="Search modules…" aria-label="Search modules"
              onKeyDown={e => {
                if (e.key === 'ArrowDown') { e.preventDefault(); setHi(h => Math.min(h + 1, results.length - 1)) }
                else if (e.key === 'ArrowUp') { e.preventDefault(); setHi(h => Math.max(h - 1, 0)) }
                else if (e.key === 'Enter' && results[hi]) { e.preventDefault(); go(results[hi].href) }
                else if (e.key === 'Escape') { setQuery(''); searchRef.current?.blur() }
              }}
              className="mp-search" style={{ width: '100%', padding: '6px 30px 6px 26px' }} />
            {query
              ? <button className="mp-icon-btn" onClick={() => { setQuery(''); searchRef.current?.focus() }}
                  title="Clear" aria-label="Clear search"
                  style={{ position: 'absolute', right: 15, top: 3 }}>×</button>
              : <span aria-hidden style={{ position: 'absolute', right: 19, top: 7, fontSize: 9.5, fontWeight: 600,
                  letterSpacing: '0.04em', color: 'rgba(255,255,255,0.32)', pointerEvents: 'none' }}>⌘K</span>}
          </div>
        )}

        {/* Ask bar — natural-language query / report jump (⌘/). Deterministic quick answers + report search. */}
        <AskBar collapsed={collapsed} nav={navSearch} openApp={open} />

        {/* Global help-text toggle (approved roles only) — reveals the gated on-page explanations app-wide. */}
        <HelpToggle collapsed={collapsed} />

        {!collapsed && !query && (
          <div style={{ padding: '0 12px 12px' }}>
            <label style={{ display: 'block', color: 'rgba(255,255,255,0.38)', fontSize: 9.5, fontWeight: 600,
              textTransform: 'uppercase', letterSpacing: '0.09em', marginBottom: 4 }}>Period</label>
            <select value={period} onChange={e => setPeriod(e.target.value)} className="mp-search"
              style={{ width: '100%', padding: '6px 8px', cursor: 'pointer' }}>
              {/* No colour of its own: a row's colours come from globals.css's one `option` rule, which
                  reaches every select in the app rather than the one that remembered to ask. */}
              {periods.map(p => <option key={p} value={p}>{p}</option>)}
            </select>
          </div>
        )}

        <nav className="mp-nav" style={{ flex: 1, overflowY: 'auto', padding: '2px 8px 8px' }}>
          {/* SEARCH RESULTS replace the accordion while a query is active — one flat, ranked list, so
              the user never has to know which group a page lives in. Gated on !collapsed as well as on
              the query: the input is hidden in the icon rail, so a stale query must not leave the user
              staring at two-line result rows in a 60px column with no way to see or clear the box. */}
          {query && !collapsed ? (
            results.length === 0 ? (
              <div style={{ color: 'rgba(255,255,255,0.4)', fontSize: 12, padding: '14px 8px', lineHeight: 1.5 }}>
                No module matches “{query}”.
              </div>
            ) : results.map((r, i) => (
              <button key={r.href} onClick={() => go(r.href)} onMouseEnter={() => setHi(i)}
                className={'mp-nav-item' + (i === hi ? ' is-active' : '')}
                style={{ ...accentStyle(i), width: '100%', textAlign: 'left', border: 'none', cursor: 'pointer' }}>
                <span className="mp-nav-icon">{r.icon}</span>
                <span style={{ minWidth: 0, flex: 1 }}>
                  <span style={{ display: 'block', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.label}</span>
                  <span style={{ display: 'block', fontSize: 10.5, fontWeight: 400, color: 'rgba(255,255,255,0.42)',
                    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.group}</span>
                </span>
              </button>
            ))
          ) : groups.map(({ group, icon: groupIconGlyph, items, subs }, groupIndex) => {
            // In the icon rail (collapsed) every item shows as an icon (no headers); in the full
            // sidebar only the open group's items render.
            const isOpen = collapsed || openGroup === group
            // Phase W2.1 (owner feedback 2026-09-01, "cleaner look"): a `tileOnly` item — one a hub
            // tile on /payroll or /storeops covers — is skipped at RENDER time only. The item stays
            // in `groups`, so canSeeItem/canAccessPath gating, ⌘K search, and active-group detection
            // are untouched, and the 'Reports · …' directory categories (same item objects, injected
            // by applyNavLayout) still show it. A tenant /admin/menu layout that lists/moves the item
            // (itemOrder/group/sub) does not resurrect it: the skip is unconditional because the
            // designer never persists an explicit `hidden: false` (it stores `hidden: true` or omits
            // the key — see admin/menu setHidden), so there is no "un-hide" flag to mirror.
            // §CORE-06.5 (owner report 2026-11-27): the skip's PRECONDITION is that the group's hub
            // dashboard still covers the page. When a gate removed the hub — the tenant vertical's
            // hide-list, a tenant menu layout, its own module/scopes — nothing covers it and the skip
            // strands every surviving page in the group (the `return null` below drops the header too).
            // ONE home: lib/tile-hubs.tileOnlySkipped, which derives the hub href the same way
            // /hub/[group] resolves it. It reveals nothing a gate hid: `items` is already gated.
            const declaredItems = NAV.find(g => g.group === group)?.items
            const shown = (it: NavItem) =>
              !tileOnlySkipped(it, group, declaredItems, items, isReportCategoryGroup(group))
            // Sub-categories (tenant layout, roadmap #5). `items` carries EVERY item in the group, so
            // the loose list is whatever no sub claimed — that keeps a group with no subs identical to
            // before, and an item whose sub was deleted still renders instead of vanishing.
            const claimed = new Set((subs || []).flatMap(s => s.items.map(i => i.href)))
            const loose = (subs?.length ? items.filter(i => !claimed.has(i.href)) : items).filter(shown)
            const shownSubs = (subs || []).map(s => ({ ...s, items: s.items.filter(shown) })).filter(s => s.items.length > 0)
            // Everything tileOnly (possible only via a tenant layout that regrouped hidden items):
            // drop the group entirely rather than render a header over nothing.
            if (loose.length === 0 && shownSubs.length === 0) return null
            // Render order of this group's rows (loose first, then each sub in order) — the same
            // order they appear on screen below, so the colour rotation reads as alternating.
            const rowOrder = new Map<string, number>(
              [...loose, ...shownSubs.flatMap(sub => sub.items)].map((it, i) => [it.href, i]))
            const renderItem = ({ href, label, icon }: NavItem, inSub = false) => {
              const active = pathname === href || pathname.startsWith(href + '/')
              const accent = accentStyle(rowOrder.get(href) ?? 0)
              return (
                <Link key={href} href={href} title={collapsed ? labelOf(href, label) : undefined}
                  // A destination was chosen, so the overlay has done its job — otherwise it stays
                  // over the page the person just asked for. Group headers do NOT close it: picking
                  // a module and then its page is two taps.
                  onClick={() => { if (narrow) setNavOpen(false) }}
                  className={'mp-nav-item' + (active ? ' is-active' : '')}
                  style={collapsed ? { ...accent, justifyContent: 'center', padding: '9px 0' }
                                   : (inSub ? { ...accent, paddingLeft: 30 } : accent)}>
                  <span className="mp-nav-icon">{icon}</span>
                  {!collapsed && <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap' }}>{labelOf(href, label)}</span>}
                </Link>
              )
            }
            return (
            <div key={group} style={{ marginBottom: collapsed ? 0 : 1 }}>
              {!collapsed && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 2, paddingRight: 6 }}>
                {/* The accent slot is handed over WHOLE and unspread, because prove_nav_accents.mjs
                    §H reads this spelling — and no inline override is needed to sit beside the
                    switch: `width: 100%` on .mp-nav-group with a flex item's default flex-shrink
                    of 1 already yields the space the switch takes. */}
                <button onClick={() => setOpenGroup(g => (g === group ? null : group))}
                  className="mp-nav-group" aria-expanded={isOpen}
                  style={accentStyle(groupIndex)}>
                  {/* The heading's own icon. It comes from rbac's one home through applyNavLayout, so a
                      tenant-created group gets the fallback instead of a gap where its neighbours have
                      one, and this file names no icon of its own. */}
                  <span className="mp-nav-group-icon" aria-hidden>{groupIconGlyph}</span>
                  <span style={{ minWidth: 0, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {labelOf('group:' + group, group)}
                  </span>
                  <span aria-hidden style={{ fontSize: 8, opacity: 0.75, display: 'inline-block',
                    transition: 'transform 0.15s ease', transform: isOpen ? 'rotate(90deg)' : 'none' }}>▶</span>
                </button>
                {/* THE CHECKBOX THE OWNER ASKED FOR: *"a checkbox against each module on the left
                    will either display that tile or hide that tile to reduce clutter"*. It does
                    nothing to the MENU — every page stays exactly where it is and stays openable —
                    it only decides whether this module draws a tile on the landing page. A group
                    with no tile of its own (the duplicated report-directory categories) offers no
                    switch, because there would be nothing to show.
                    A <button role="switch"> rather than an <input type="checkbox"> so it inherits
                    the rail's own control styling and names no colour of its own (§CORE-15). */}
                {tileChoice.has(group) && (
                  <button type="button" role="switch" aria-checked={!!tileChoice.get(group)}
                    className="mp-icon-btn"
                    onClick={() => saveLandingPref(setModuleShown(landingPref, group, !tileChoice.get(group)))}
                    title={tileChoice.get(group)
                      ? `Hide the ${labelOf('group:' + group, group)} tile on your landing page`
                      : `Show the ${labelOf('group:' + group, group)} tile on your landing page`}
                    aria-label={`Show the ${labelOf('group:' + group, group)} tile on the landing page`}
                    style={{ fontSize: 12, flexShrink: 0 }}>{tileChoice.get(group) ? '☑' : '☐'}</button>
                )}
                </div>
              )}
              {isOpen && loose.map(it => renderItem(it))}
              {/* Sub-categories render AFTER the loose items so an unassigned page never hides below a
                  heading. In the icon rail there are no headings at all — only the icons, in order. */}
              {isOpen && !!shownSubs.length && shownSubs.map(s => (
                <div key={s.name}>
                  {!collapsed && (
                    <div className="mp-nav-sub" style={{ padding: '7px 14px 3px 22px', fontSize: 10,
                      letterSpacing: '.08em', textTransform: 'uppercase', fontWeight: 600,
                      color: 'rgba(255,255,255,0.38)', overflow: 'hidden', textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap' }}>
                      {labelOf('sub:' + group + ':' + s.name, s.name)}
                    </div>
                  )}
                  {s.items.map(it => renderItem(it, true))}
                </div>
              ))}
            </div>
          )})}
        </nav>

        {/* ★ THE ONE WAY THROUGH TO THE CONSOLE ★ (OWNER DIRECTIVE 2026-12-16, index §CORE-95)
            The platform's own screens are no longer offered anywhere in this sidebar, for anybody
            — that is the directive. This is not one of them: it is the DOOR, and it exists because
            removing every path in while the console's own door is also switched on is how the
            platform's only operator gets stranded. It shows only for a platform operator, and it
            leaves the company application rather than nesting inside it. */}
        {isPlatformAdmin(user) && (
          <Link href="/operator" title="Leave this company and open the platform operator console"
            style={{ display: 'flex', alignItems: 'center', gap: 9,
              padding: collapsed ? '9px 0' : '9px 14px', textDecoration: 'none', fontSize: 12.5,
              justifyContent: collapsed ? 'center' : 'flex-start',
              borderTop: '1px solid rgba(255,255,255,0.08)', color: 'rgba(255,255,255,0.62)' }}>
            <span aria-hidden>🛰️</span>
            {!collapsed && <span>Platform Operator Console</span>}
          </Link>
        )}

        <div style={{ padding: collapsed ? '10px 0' : '10px 14px', borderTop: '1px solid rgba(255,255,255,0.08)',
          display: 'flex', alignItems: 'center', justifyContent: collapsed ? 'center' : 'space-between',
          color: 'rgba(255,255,255,0.34)', fontSize: 10.5 }}>
          {collapsed
            ? <button className="mp-icon-btn" onClick={() => setPinned(true)} title="Keep menu open"
                aria-label="Keep menu open">›</button>
            : <><span>v1.0</span><span>{searchCatalog.length} pages</span></>}
        </div>
      </aside>

      <main style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
        {/* The top bar is a single 56px row and does not wrap. On a phone its three groups were
            wider than the glass, and an overflowing page makes mobile Safari widen the layout
            viewport to fit — zooming every page out. Narrow trims the gutters and lets the groups
            shrink, so the page is laid out at the width the device actually has (§CORE-25). */}
        <header style={{ background: 'var(--c-bg-ffffff)', borderBottom: '1px solid var(--border)', padding: narrow ? '0 10px' : '0 24px',
          height: 56, display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          position: 'sticky', top: 0, zIndex: 10 }}>
          <div style={{ fontSize: 14, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: narrow ? 8 : 16, minWidth: 0, overflow: 'hidden' }}>
            {/* THE WAY IN. On a phone the menu is off screen, so the top bar carries the control
                that brings it back — the first thing in the bar, where a thumb reaches. */}
            {narrow && (
              <button onClick={() => setNavOpen(true)} title="Menu" aria-label="Open menu"
                aria-expanded={navOpen} style={{ background: 'none', border: '1px solid var(--border)',
                  borderRadius: 8, color: 'var(--text2)', cursor: 'pointer', fontSize: 16,
                  lineHeight: 1, padding: '6px 9px', flexShrink: 0 }}>☰</button>
            )}
            <span><span style={{ color: 'var(--text3)' }}>Period: </span><span style={{ fontWeight: 600, color: 'var(--accent)' }}>{period}</span></span>
            <Link href="/portal" title="Open the employee kiosk to clock in / out"
              style={{ fontSize: 13, fontWeight: 600, color: 'var(--text2)', textDecoration: 'none', border: '1px solid var(--border)', borderRadius: 8, padding: '5px 10px' }}>
              🕐 Clock in
            </Link>
            {/* Per-page help "?" panel (mig 715 tech-support) — fail-silent, never breaks the page. */}
            <HelpPanel />
            {/* Admin attention (mig 717, owner directive 2026-07-25): overdue/never-run imports, pending
                mappings and duplicate-data signals. Renders NOTHING for a non-admin or when there is
                nothing to report, pops ONCE per login session, and is fail-silent on any error — so it
                can never block a page or leak an item to a user who may not see it. */}
            <AdminAttention />
            {/* Chat envelope (owner directive 2026-09-10): unread messages across every DM and group
                the signed-in person belongs to, on EVERY page. Reads the chat module's own
                GET /chat/unread and rides its existing per-user realtime topic — no new count, no
                second notifier. Renders nothing for a login with no chat; fail-silent throughout. */}
            <ChatEnvelope />
            <NotificationBell />
            {(permissions?.modules?.admin || permissions?.scope === 'all') && (
              <Link href="/configurations" title="All settings & configuration in one place"
                style={{ fontSize: 13, fontWeight: 600, color: 'var(--text2)', textDecoration: 'none', border: '1px solid var(--border)', borderRadius: 8, padding: '5px 10px' }}>
                ⚙️ Settings
              </Link>
            )}
            {/* Active-carrier switcher (carrier-scoping compliance). Renders ONLY when the tenant has
                more than one carrier — a single-carrier tenant is pinned to its only carrier and sees
                nothing here. Quiet "Viewing: <Carrier> ▾" control: selecting re-scopes the whole app
                (nav + every carrier-scoped surface) to that carrier and persists the choice. */}
            {multi && (
              <label style={{ fontSize: 13, color: 'var(--text2)', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <span style={{ color: 'var(--text3)' }}>Viewing:</span>
                <select value={activeCarrier} title="Which carrier you're viewing"
                  onChange={e => setActiveCarrier(e.target.value)}
                  style={{ fontSize: 13, fontWeight: 600, color: 'var(--text2)', background: 'var(--c-bg-ffffff)',
                    border: '1px solid var(--border)', borderRadius: 8, padding: '5px 10px', cursor: 'pointer' }}>
                  {carrierList.map((c, i) => {
                    const code = carrierCode(c)
                    return <option key={code || i} value={code}>{carrierDisplayName(code)}</option>
                  })}
                </select>
              </label>
            )}
            {/* Multi-tenant login switcher (platform-core-9): only for a login that belongs to >1 tenant.
                Persist the choice + hard-reload so every page refetches under the new active tenant.
                HIDDEN while viewing as an employee: the acting tenant is pinned by the impersonation
                grant (the backend overrides both org_id and x-active-org from it), so offering a
                switcher there would be a control that visibly does nothing. */}
            {switcherVisible(tenants, !!impersonationInfo) && (() => {
              // WHICH COMPANY AM I IN — always on screen, never a guess. See lib/tenant-scope.ts for
              // the live incident this answers: a login that belongs to three companies spent five
              // minutes reading another one's employees and mailbox, and the only thing that could
              // have said so was this control — unlabelled, and able to DISPLAY the wrong company
              // (a <select> whose value matches no option shows the first one, and memberships
              // arrive oldest-first). Now: an explicit "Company:" label, a placeholder option the
              // empty value binds to, and a named confirmation before leaving.
              const acting = actingCompany(tenants, activeOrg)
              return (
                <label title="The company every page on screen belongs to"
                  style={{ fontSize: 13, display: 'inline-flex', alignItems: 'center', gap: 6,
                    border: `1px solid ${acting.resolved ? 'var(--border)' : 'var(--c-bg-f59e0b)'}`,
                    background: acting.resolved ? 'var(--c-bg-ffffff)' : 'var(--c-bg-fffbeb)',
                    borderRadius: 8, padding: '2px 4px 2px 9px' }}>
                  <span style={{ color: acting.resolved ? 'var(--text3)' : 'var(--c-fg-92400e)', fontWeight: 600 }}>Company:</span>
                  <select value={acting.resolved ? (activeOrg || '') : ''} aria-label="Company you are working in"
                    onChange={e => {
                      const to = e.target.value
                      if (!to || to === activeOrg) return
                      const warn = switchConfirmText(acting.name, tenants.find(t => t.org_id === to)?.name)
                      if (warn && !window.confirm(warn)) { e.target.value = acting.resolved ? (activeOrg || '') : ''; return }
                      setActiveOrg(to); window.location.reload()
                    }}
                    style={{ fontSize: 13, fontWeight: 700, color: acting.resolved ? 'var(--text2)' : 'var(--c-fg-92400e)',
                      background: 'transparent', border: 'none', borderRadius: 6, padding: '3px 4px', cursor: 'pointer' }}>
                    {switcherOptions(tenants, activeOrg).map(o => (
                      <option key={o.value || 'choose'} value={o.value} disabled={o.placeholder}>
                        {o.placeholder ? o.label : `🏢 ${o.label}`}
                      </option>
                    ))}
                  </select>
                </label>
              )
            })()}
          </div>
          {/* Ask bar — the always-visible natural-language query / report-jump entry on EVERY page.
              Opens the shared AskBar overlay (also reachable at ⌘/ or from the sidebar). Input-styled so
              it reads as a query bar; shrinks on narrow screens. */}
          <button onClick={() => window.dispatchEvent(new Event('askbar:open'))}
            title="Ask a question or jump to a report (⌘/)" aria-label="Ask a question"
            style={{ flex: '0 1 400px', maxWidth: 400, minWidth: narrow ? 0 : 150, display: 'flex', alignItems: 'center',
              gap: 8, margin: narrow ? '0 6px' : '0 16px', padding: '7px 12px', borderRadius: 9, cursor: 'text', fontSize: 13,
              color: 'var(--text3)', background: 'var(--c-bg-f1f5f9)', border: '1px solid var(--border)' }}>
            <span aria-hidden>🔎</span>
            <span style={{ flex: 1, textAlign: 'left', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>Ask a question…</span>
            <kbd style={{ fontSize: 10, opacity: 0.7, border: '1px solid var(--border)', borderRadius: 4, padding: '0 4px' }}>⌘/</kbd>
          </button>
          {open ? (
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>🔓 Login not enforced</span>
          ) : (
          <div style={{ position: 'relative' }}>
            <button onClick={() => setMenuOpen(o => !o)} style={{ display: 'flex', alignItems: 'center', gap: 10,
              background: 'none', border: 'none', cursor: 'pointer' }}>
              <div style={{ textAlign: 'right' }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text1)' }}>{user?.full_name || user?.email}</div>
                <div style={{ fontSize: 11, color: 'var(--text3)' }}>{user?.role_display || user?.role || ''}</div>
              </div>
              <div style={{ width: 32, height: 32, background: 'var(--accent)', borderRadius: '50%',
                display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--c-fg-ffffff)', fontSize: 12, fontWeight: 700 }}>
                {initials}
              </div>
            </button>
            {menuOpen && (
              <div style={{ position: 'absolute', right: 0, top: 44, background: 'var(--c-bg-ffffff)', border: '1px solid var(--border)',
                borderRadius: 10, boxShadow: '0 10px 30px rgba(0,0,0,0.12)', minWidth: 180, zIndex: 20, overflow: 'hidden' }}>
                <Link href="/account/password" onClick={() => setMenuOpen(false)}
                  style={{ display: 'block', padding: '10px 14px', fontSize: 13, color: 'var(--text1)', textDecoration: 'none' }}>
                  🔑 Change password
                </Link>
                <button onClick={() => signOut().then(() => router.replace('/login'))}
                  style={{ display: 'block', width: '100%', textAlign: 'left', padding: '10px 14px', fontSize: 13,
                    color: 'var(--c-fg-dc2626)', background: 'none', border: 'none', borderTop: '1px solid var(--border)', cursor: 'pointer' }}>
                  ↩︎ Sign out
                </button>
              </div>
            )}
          </div>
          )}
        </header>
        <TrialBanner />
        <SetupBanner />
        <div style={{ flex: 1, padding: 24, minWidth: 0 }}>{children}</div>
      </main>
    </div>
    </div>
  )
}

function Guard({ children }: { children: React.ReactNode }) {
  const { loading, session, user, permissions, provisioned, active, signOut, needsTenantChoice,
          rbacEnabled, sessionInvalid, refresh, tenant } = useAuth()
  const pathname = usePathname()
  const router = useRouter()
  // Master switch: until the admin turns enforcement ON, the app stays fully open (today's
  // behavior) so deploying this never locks anyone out. null = still checking.
  const [fetchedEnforce, setFetchedEnforce] = useState<boolean | null>(null)
  // UNREADABLE ≠ OFF (owner incident 2026-10-03, index §40.12). The catch below used to call
  // setFetchedEnforce(false), so a backend the browser could not reach rendered `<PlatformShell open>`
  // — the app dropped its sign-in gate because a request failed. Live that day: BACKEND_ORIGIN named a
  // host that did not resolve, every proxied call 502'd at the edge, and the owner saw "🔓 Login not
  // enforced" with no way to sign out while the stored flag was, and always had been, ON.
  // A FAILED read is now its own state: it never becomes a value, and it is never the open app.
  const [enforceUnreadable, setEnforceUnreadable] = useState(false)
  // Fast path: the ONE-call /api/v1/core/bootstrap (auth-context) already carried rbac_enabled —
  // use it and skip the extra round trip (derived, so no setState-in-effect). auth-context only ever
  // moves rbacEnabled null → boolean, never back.
  const enforce: boolean | null = rbacEnabled !== null ? rbacEnabled : fetchedEnforce

  useEffect(() => {
    // rbacEnabled === null ⇒ bootstrap didn't run/supply it
    // (older backend, waterfall path, signed-out) → keep the direct auth-config fetch as before so
    // nothing regresses. Explicit /api/v1 path — bare paths 404 silently in the UI.
    if (rbacEnabled !== null) return
    let on = true
    fetch(apiUrl(`/api/v1/core/auth-config`))
      // A non-2xx is a FAILED READ, not an answer. The edge serves HTML on a 502, which `.json()`
      // would reject on anyway — but a gateway that returns a JSON error body would otherwise parse
      // to `{}` and `!!undefined` would read as "enforcement off". Status is checked first.
      .then(r => { if (!r.ok) throw new Error(`auth-config ${r.status}`); return r.json() })
      .then(d => { if (on) setFetchedEnforce(!!d.rbac_enabled) })
      .catch(() => { if (on) setEnforceUnreadable(true) })
    return () => { on = false }
  }, [rbacEnabled])

  useEffect(() => {
    if (enforce !== true || loading) return
    // Dead client session: auth-context has already signed the stale session out, so `session` is
    // about to go null. HOLD here — otherwise this effect fires router.replace('/login') and the
    // user never sees why they were thrown out (the exact experience of the 2026-08-03 incident).
    // The "Sign in again" button below does the navigation deliberately.
    if (sessionInvalid) return
    if (!session) { router.replace('/login'); return }
    // Login belongs to >1 tenant and none chosen yet → the picker lives on /login.
    if (needsTenantChoice) { router.replace('/login'); return }
    if (!provisioned || !active) return
    if (user?.must_reset_password) { router.replace('/account/password'); return }
    // The tenant's VERTICAL (mig 1020) bounces a page that does not exist for this kind of business, the
    // same way RBAC does — a super-admin (who sees every tab) is never bounced.
    // A platform-only page (index §38.6) bounces everyone but the platform super admin.
    if (!canAccessPath(permissions, pathname) || (!isSuperAdmin(permissions) && !verticalPathOK(pathname, tenant?.vertical))
        || !platformPathOK(pathname, user)) {
      const dest = safeHomeFor(permissions, tenant?.vertical)
      if (dest !== pathname) router.replace(dest)   // guard against redirecting to a gated-off home (loop)
    }
  }, [enforce, loading, session, provisioned, active, user, permissions, pathname, router, needsTenantChoice, sessionInvalid, tenant?.vertical])

  // SETUP WIZARD FIRST (index §39): a new company's admin is walked to the Upload Wizard until its required documents
  // are in. The server answers whether (GET /commcalc/setup-documents/gate — one read for every company already done);
  // lib/setup-gate decides where. Re-asked on each navigation so the gate lifts the moment the last upload lands.
  const [setupGate, setSetupGate] = useState<SetupGate | null>(null)
  const gateOn = enforce === true && !!session && provisioned && active
    && setupGateApplies(isSuperAdmin(permissions), isPlatformAdmin(user))
  useEffect(() => {
    if (!gateOn) return
    let on = true
    api('/api/v1/commcalc/setup-documents/gate')
      .then((g: SetupGate) => { if (on) setSetupGate(g) })
      .catch(() => { if (on) setSetupGate(null) })     // unreadable → never trap anyone
    return () => { on = false }
  }, [gateOn, pathname, tenant?.org_id])
  useEffect(() => {
    if (!gateOn) return
    const dest = setupRedirect(setupGate, pathname)
    if (dest && dest !== pathname) router.replace(dest)
  }, [gateOn, setupGate, pathname, router])

  // THE CLOCK-VARIANCE GATE (owner directive 2026-10-10, index §14z). Owner: "the dm should be
  // notified as an alert as soon as they log in to fix it and block them from logging in unless they
  // fix it by tuesday so the payroll can be run on Wednesday."
  //
  // THIS IS A CONFINEMENT, NOT A REFUSED SIGN-IN — the one place the package does not do what the
  // owner literally said, and the reason is ★ NO LOCKOUT ★ (index §22): a person who cannot sign in
  // cannot fix what blocks them, so refusing the sign-in would make the Wednesday payroll
  // impossible rather than protected. The session signs in normally and is held on the correction
  // board until the rows are cleared.
  //
  // It goes through the SAME `confineRedirect` the setup wizard uses — one rule, one home. The
  // SERVER decides everything: the weekday, this org's own gate weekday, which roles are gated, the
  // exempt logins, and whether anything is still uncorrected. It answers `gated: false` when the
  // feature is off AND when it could not read the board, so an unreachable backend confines nobody.
  const [clockGate, setClockGate] = useState<{ alert?: boolean; gated?: boolean; reason?: string; allowed_paths?: string[]; correction_path?: string } | null>(null)
  const clockGateOn = enforce === true && !!session && provisioned && active && !isSuperAdmin(permissions)
  useEffect(() => {
    if (!clockGateOn) return
    let on = true
    api('/api/v1/storeops/payroll/clock-gate')
      .then((g: any) => { if (on) setClockGate(g) })
      .catch(() => { if (on) setClockGate(null) })      // unreadable → never trap anyone
    return () => { on = false }
  }, [clockGateOn, pathname, tenant?.org_id])
  useEffect(() => {
    if (!clockGateOn) return
    const dest = confineRedirect(clockGateConfinement(clockGate), pathname)
    if (dest && dest !== pathname) router.replace(dest)
  }, [clockGateOn, clockGate, pathname, router])

  // The backend could not be reached, so whether login is enforced is UNKNOWN (§40.12). Never the open
  // app, and never a page of $0.00: say the one true thing instead. Ordered before the `null` splash so
  // a dead backend stops at a readable notice rather than spinning on "Loading…" forever.
  if (enforce === null && enforceUnreadable) return <Notice title="Can't reach the server"
    body="The app loaded, but it cannot reach the server, so nothing here can be shown or trusted yet."
    hint="This is a connection problem, not lost data — your records are untouched. Try again in a moment; if it persists, the site's backend address needs checking."
    secondary={{ label: '↻ Try again', onClick: () => window.location.reload() }} />
  if (enforce === null) return <Splash text="Loading…" />
  if (enforce === false) return <PlatformShell open>{children}</PlatformShell>  // app open

  // enforcement ON ↓
  // The client held a session the backend rejects. Before 2026-08-03 this rendered the full shell
  // with EVERY page showing its own "authentication required" error — one clear card instead.
  if (sessionInvalid) return <Notice title="Session expired"
    body="Your session has expired or is no longer valid — please sign in again."
    hint="You have been signed out on this device. Nothing you were working on was submitted."
    actionLabel="Sign in again"
    onSignOut={() => signOut().then(() => router.replace('/login'))} />
  if (loading) return <Splash text="Loading…" />
  if (!session) return <Splash text="Redirecting to sign-in…" />
  if (needsTenantChoice) return <Splash text="Choose a company…" />
  // ZERO-DISCLOSURE (account-linking privacy doctrine): an unprovisioned visitor must learn NOTHING
  // about which companies exist, who administers them, or whether this email is known anywhere else.
  // So: no org name, no admin email, no "we couldn't find you in <tenant>". What it CAN do is tell
  // the person the one action that resolves it — ask whoever invited them — and let them re-check
  // without signing out and back in (the 2026-08-03 incident's second wall).
  if (!provisioned) return <Notice title="Account not set up"
    body="Your sign-in worked, but no role has been assigned to this account yet, so there is nothing to show you."
    hint="Ask the administrator who invited you to assign your role, then use “Check again”. You do not need a new password."
    secondary={{ label: '↻ Check again', onClick: () => { refresh() } }}
    onSignOut={() => signOut().then(() => router.replace('/login'))} />
  if (!active) return <Notice title="Access disabled"
    body="Your access has been turned off. Please contact your administrator."
    onSignOut={() => signOut().then(() => router.replace('/login'))} />
  if (user?.must_reset_password) return <Splash text="Redirecting…" />
  if (!canAccessPath(permissions, pathname)) return <Splash text="Redirecting…" />
  if (!isSuperAdmin(permissions) && !verticalPathOK(pathname, tenant?.vertical)) return <Splash text="Redirecting…" />
  if (!platformPathOK(pathname, user)) return <Splash text="Redirecting…" />
  return (
    <PlatformShell open={false}>
      {/* THE ALERT, ON ANY WEEKDAY (owner 2026-10-10: "notified as an alert as soon as they log in
          to fix it"). The alert fires the moment anything is uncorrected; the CONFINEMENT only
          starts on this org's gate weekday. Keeping them separate is deliberate — a manager told on
          Monday and confined on Monday has lost the day they were given to fix it. The sentence is
          the server's own, because it is what knows which weekday the gate falls on. */}
      {clockGate?.alert && (
        <div style={{ margin: '0 0 12px', padding: '10px 14px', borderRadius: 8,
                      border: `1px solid ${clockGate.gated ? 'var(--c-bg-f87171)' : 'var(--c-bg-f59e0b)'}`,
                      background: clockGate.gated ? 'rgba(248,113,113,0.10)' : 'rgba(245,158,11,0.08)',
                      fontSize: 13, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <strong style={{ color: clockGate.gated ? 'var(--c-fg-b42318)' : 'var(--c-fg-b45309)' }}>
            ⏱ {clockGate.gated ? 'Clock corrections are due now' : 'Clock corrections are waiting'}
          </strong>
          <span style={{ color: 'var(--text2)' }}>{clockGate.reason}</span>
          <div style={{ flex: 1 }} />
          <a href={clockGate.correction_path || '/storeops/payroll/clock-variances'}
             style={{ padding: '5px 11px', borderRadius: 7, background: 'var(--accent)', color: 'var(--c-fg-ffffff)',
                      fontWeight: 600, textDecoration: 'none' }}>Fix them →</a>
        </div>
      )}
      {children}
    </PlatformShell>
  )
}

export default function PlatformLayout({ children }: { children: React.ReactNode }) {
  return (
    <PeriodProvider>
      <HelpProvider>
        {/* THE PERSON'S OWN UI CHOICE, ABOVE BOTH SURFACES THAT READ IT (§CORE-56). The sidebar's
            checkboxes write it and the /home tiles read it; mounting the state here, over both the
            shell and the page, is what makes them one answer rather than two that drift. */}
        {/* Tab title from the route's OWN nav label (owner 2026-09-27, "generic page titles").
            Outside <Guard> so the tab is named even while the guard is deciding — a tab that reads
            the product name until auth resolves is fine; eight identical tabs are not. */}
        <LandingPrefProvider>
          <DocumentTitle />
          <Guard>{children}</Guard>
        </LandingPrefProvider>
      </HelpProvider>
    </PeriodProvider>
  )
}
