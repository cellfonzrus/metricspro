import type { MePayload } from '@/api/core'
import { moduleOffered } from '@/lib/module-visibility'

// ── Module registry ──────────────────────────────────────────────────────────────────────────────
// The extensibility backbone. Every feature area (POS, CRM, Time Clock today; admin/back-office
// modules later) is declared here as data. The tab bar, the home grid and the route guard all read
// this ONE list, so "add a module" means: (1) add an entry here, (2) drop its screen(s) under
// app/(app)/<key>/, (3) — when the backend gate lands — set `permission`. Nothing else changes.
//
// `visible(me)` decides whether the signed-in user sees the module. Today POS/CRM/Time Clock have no
// server-side entitlement gate (see pos/router.py docstring), so they default to visible for any
// provisioned user; fine-grained actions (PII reveal, void) still gate at the action. When the
// backend `modules.<key>` entitlement is seeded, tighten `visible` to check it — the UI is already
// wired to respect it.
export type ModuleKey =
  | 'timeclock'
  | 'schedule'
  | 'closing'
  | 'hr'
  | 'pos'
  | 'crm'
  | 'earnings'
  | 'dropoff'

export type ModuleDef = {
  key: ModuleKey
  title: string
  short: string
  // Expo-router route (relative to the (app) group).
  route: string
  // A lucide-style glyph name is overkill here; we use an emoji for zero-dependency icons in v1.
  icon: string
  description: string
  // Show in the primary bottom tab bar (max ~4; the rest live on the Home grid + More).
  primaryTab: boolean
  // Gate. Return true to show. Kept a function so future entries can read me.permissions.
  visible: (me: MePayload | null) => boolean
  // Reserved for when server-side module entitlements land (core.module_catalog / roles.modules).
  entitlementKey?: string
  // Roadmap flag — renders as "coming soon" on the Home grid, never routed to.
  comingSoon?: boolean
  // THE PLATFORM ADDRESS OF THE SAME SURFACE, and the `rep_surface` surface key it belongs to.
  //
  // Not decoration. They are how this registry stopped being a SECOND answer to "what may a store
  // person reach" and became a dereference of the server's own declarations: the tenant's declared
  // business type names pages (`tenant.vertical.nav_hidden`, mig 1136) and a confined employee's
  // tile list names surfaces and pages (`permissions.rep_surface.tiles`), both in this vocabulary.
  // `visibleModules` applies both, once, for every entry — see `lib/module-visibility.ts` for the
  // class this fixed and why the phone keeps the matching rule itself.
  webPath?: string
  surfaceKey?: string
}

// An EXTRA subtraction an entry may make for itself, on top of the two the server declares. Today
// every module's own answer is "the login is provisioned", which `moduleOffered` already asks; it
// stays a function so a future entry can add a condition of its own — and it can only subtract,
// never widen past the declaration (§CORE-33.6).
const provisioned = (me: MePayload | null) => Boolean(me?.provisioned)

export const MODULES: ModuleDef[] = [
  {
    key: 'timeclock',
    title: 'Time Clock',
    short: 'Clock',
    route: '/timeclock',
    icon: '⏱️',
    description: 'Clock in and out, see your status and hours.',
    primaryTab: true,
    visible: provisioned,
    entitlementKey: 'modules.storeops',
    webPath: '/portal',
    surfaceKey: 'clock',
  },
  {
    key: 'schedule',
    title: 'My Schedule',
    short: 'Schedule',
    route: '/schedule',
    icon: '🗓️',
    description: 'The week you are rostered for, time off, and asking for cover.',
    primaryTab: true,
    visible: provisioned,
    entitlementKey: 'modules.storeops',
    webPath: '/my/schedule',
    surfaceKey: 'schedule',
  },
  {
    // The STORE's own side of the day. The DM's sign-off on it is app/(app)/dm/verify.tsx, reached
    // from the DM hub — two jobs with two gates, so two entries, not one screen with a mode.
    key: 'closing',
    title: 'Daily Closing',
    short: 'Closing',
    route: '/closing/submit',
    icon: '🧮',
    description: 'Submit your day: money collected, what you sold, expenses, envelope photo.',
    primaryTab: false,
    visible: provisioned,
    entitlementKey: 'modules.closing',
    webPath: '/closing/submit',
    surfaceKey: 'closing',
  },
  {
    // The rep's own HR RECORD — paperwork, documents, details. Their PAY and performance record is
    // app/(app)/dashboards/me.tsx and stays there; these are two different questions about one
    // person, not one screen with two tabs.
    key: 'hr',
    title: 'My HR',
    short: 'HR',
    route: '/hr',
    icon: '🧾',
    description: 'Your paperwork, documents and details.',
    primaryTab: false,
    visible: provisioned,
    entitlementKey: 'modules.hr',
  },
  {
    key: 'pos',
    title: 'Point of Sale',
    short: 'POS',
    route: '/pos',
    icon: '🛒',
    description: 'Ring up a sale, search the catalog, take payment.',
    primaryTab: true,
    visible: provisioned,
    entitlementKey: 'modules.pos',
    webPath: '/pos/sales',
  },
  {
    key: 'crm',
    title: 'CRM',
    short: 'CRM',
    route: '/crm',
    icon: '📇',
    description: 'Work your leads and follow-up tasks.',
    primaryTab: true,
    visible: provisioned,
    entitlementKey: 'modules.crm',
    webPath: '/crm',
  },
  {
    key: 'earnings',
    title: 'Earnings',
    short: 'Earnings',
    route: '/earnings',
    icon: '💰',
    description: 'Your commission, targets and how close you are to hitting them.',
    primaryTab: true,
    visible: provisioned,
    entitlementKey: 'modules.commcalc',
    webPath: '/commcalc/targets/my',
    surfaceKey: 'targets',
  },
  {
    // BARCODE RESCUE ON THE PHONE (owner 2026-12-16: *"nylogistics barcode rscue is not on the app
    // ... it is on teh desktop not on teh ios ap or android"*). The surface has been declared a rep
    // tile since 2026-11-20 (§CORE-33.1) and the one device it is actually performed on — a camera,
    // in a hand, at the counter, with the package in the other hand — did not offer it.
    //
    // NOTHING HERE DECIDES WHO GETS IT. `webPath` is the platform address the tenant's business type
    // already places (mig 1136: a wireless store does not take carrier packages over the counter) and
    // `surfaceKey` is the surface the server names in a confined employee's tile list. Both are read
    // by `visibleModules`, so this entry carries no tenant, no role and no vertical key.
    key: 'dropoff',
    title: 'Barcode rescue',
    short: 'Rescue',
    route: '/dropoff',
    icon: '🏷️',
    description: 'A drop-off label that will not scan: photograph it, confirm the reference, print a code.',
    primaryTab: false,
    visible: provisioned,
    entitlementKey: 'modules.storeops',
    webPath: '/storeops/dropoff-barcode',
    surfaceKey: 'dropoff',
  },
]

// ── DECLARED REP SURFACES THAT ARE NOT A MODULE HERE, AND WHY ────────────────────────────────────
//
// `backend/app/core/rep_surface.py` declares which surfaces belong to a store person. Until
// 2026-12-16 this registry was a SECOND answer to that question and nothing compared the two, which
// is how barcode rescue — declared a rep tile on 2026-11-20, in daily use on the web — reached the
// phone's home screen never. The comparison now runs in CI
// (`backend/harness_mobile_rep_surface_parity.py`), and a declared tile must either have a module
// above or an entry here SAYING WHY NOT.
//
// This is a record of decisions, not a silencer. An entry goes stale the moment the surface stops
// being declared or gains a module, and the lock fails the build when it does — so the list cannot
// quietly become the place gaps go to be forgotten. Each reason is the honest one; "not brought over
// yet" is a legitimate answer and is written as such rather than dressed up.
export const NOT_ON_THE_PHONE: Record<string, string> = {
  commissions:
    'The Employee dashboard (/dashboards/me) is the phone\'s half of this surface — the rep\'s own commission, hours, targets and flags on one screen — so it is answered, just not as a module tile.',
  tier_target:
    'The Earnings tab carries the rep\'s targets; the tier LADDER itself (§COMMCALC-88) has not been brought over to the app yet. Reported here rather than left to be noticed.',
  action_plan:
    'The daily action plan has not been brought over to the app yet. It is a desk screen today; the web carries it.',
  shelf:
    'Phones on my shelf belongs to the Assets & Inventory area, which is on this app\'s roadmap list below and has not been brought over yet.',
  device_history:
    'Device lookup has not been brought over to the app yet. The web carries it.',
  helpdesk:
    'Raising and following a ticket has not been brought over to the app yet. The web carries it.',
  chat:
    'Chat has not been brought over to the app yet. The web carries it.',
  training:
    'Training has not been brought over to the app yet. The web carries it.',
  password:
    'Changing your own password is done through the sign-in screen on this app, not as a module tile; the web has a page for it.',
  register:
    'Ringing a sale at the till (\u00a7POS-22) is a COUNTER surface, not a phone one: it needs the cash drawer, the receipt printer and the barcode scanner that sit at the register, and the close asks a human to count the money in front of them. Stated rather than left to be noticed \u2014 if a tenant asks for a phone till, the shape it needs is its own job, not a smaller copy of this one.',
}

// ── MODULES WITH NO WEB TWIN, AND WHY ────────────────────────────────────────────────────────────
// The mirror image of the list above, kept for the same reason: a module with no `webPath` has
// nothing for a tenant's business type to place, and that must be a stated fact rather than a field
// somebody forgot to fill in.
export const NO_WEB_TWIN: Record<string, string> = {
  hr:
    'The rep\'s own paperwork is reached through the /hr/onboarding/me family, which resolves the person from their token and has no page of its own on the web — `rep_surface`\'s own `own_paperwork` surface declares no page either, for the same reason.',
}

// ── Roadmap ──────────────────────────────────────────────────────────────────────────────────────
// Admin / back-office modules that the platform already has on the web and that will be ported. Listed
// so the Home grid can show a truthful "coming soon" provision (the user asked for a path to add all
// items eventually) without pretending they exist yet.
// The store VISIT inspection shipped as app/(app)/dm/checklist.tsx and the daily CLOSING as the
// `closing` module above, so neither is listed here any more — a "coming soon" tile for something
// that has arrived sends a rep looking for it in the wrong place.
export type RoadmapModule = { id: string; title: string; icon: string; description: string }
export const ROADMAP_MODULES: RoadmapModule[] = [
  { id: 'commcalc', title: 'Commission Admin', icon: '📊', description: 'CommCalc reports, payouts & rates' },
  // Shifts, time off and cover requests shipped as the `schedule` module above, and the rep's own HR
  // record as `hr`. What is still only on the web is EDITING the rota (publish, assign, approve) and
  // the HR-SIDE screens — the employee database, letters, payroll expenses and compliance review.
  { id: 'storeops-admin', title: 'Rota & HR Admin', icon: '🗂️', description: 'Publish shifts, employee database, letters' },
  { id: 'assets', title: 'Assets & Inventory', icon: '📦', description: 'Phone lending, transfers' },
]

// THE ONE PLACE the server's declarations are applied, so no entry can forget to and no entry can
// hold a second copy of the rule. `moduleOffered` subtracts what the tenant's business type hides and
// what a confined employee's published tile list omits; `visible` is the entry's own extra condition
// on top. Both must say yes.
export function visibleModules(me: MePayload | null): ModuleDef[] {
  return MODULES.filter((m) => !m.comingSoon && moduleOffered(m, me) && m.visible(me))
}

export function primaryTabs(me: MePayload | null): ModuleDef[] {
  return visibleModules(me).filter((m) => m.primaryTab)
}
