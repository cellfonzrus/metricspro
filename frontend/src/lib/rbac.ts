// RBAC: nav definition (module-tagged) + access helpers. Permissions come from
// storeops.roles.permissions (resolved by the backend /core/me for the logged-in user).
export type Scope = 'all' | 'market' | 'store' | 'self'
// SCHEDULING reach — deliberately SEPARATE from `scope` (which is the REPORTING span). See
// backend app/core/scope.py for the full rationale. Short version: one store-grant set used to
// answer both "whose numbers may this person see?" (must be narrow) and "whom may this person put
// on a shift?" (must be wide, because employees move around), so an operator who wanted a DM to
// schedule a borrowed rep had to grant that DM every store — silently widening their reporting
// access too. 'org' (DEFAULT) = the employee roster/picker is span-exempt, which is what every
// scheduling surface already does today via /storeops/employees?all_company=true; 'span' = the old
// coupling, for tenants that want the roster locked to the reporting span.
export type SchedulingReach = 'org' | 'span'
export type PeopleVisibility = 'self' | 'span' | 'all'
export type Permissions = {
  modules?: Record<string, boolean>
  reports?: Record<string, boolean>   // per-AREA report access (separate from the operational module)
  data?: Record<string, boolean>      // per-KEY sensitive-data grants (e.g. carrier_residual) — see DATA_GRANTS
  pages?: Record<string, boolean>     // per-FUNCTION override (by nav href): explicit true/false wins over module
  settings?: Record<string, boolean>  // per-AREA settings-editing grants (core SETTING_AREAS, e.g. 'menu_layout')
  scope?: Scope                       // REPORTING span (whose numbers) — NOT scheduling reach
  scheduling_reach?: SchedulingReach  // SCHEDULING reach (whom you may schedule); default 'org'
  people_visibility?: PeopleVisibility  // whose SHIFTS this role may READ; default derived, fails narrow
  home?: string
  impersonate?: boolean               // "Sign in as an employee" — DEFAULT-DENY, no bypass (see below)
  // WHO THIS VIEWER IS TO A PAYOUT SURFACE (index §6j, §6m) — stamped by the SERVER on /me
  // (`payout_audience.viewer_payload`): the audience it will serve them, whether they hold the carrier permission
  // (`carrier_view`) and the carrier pages it refuses them (THE registry `payout_audience.MANAGER_ONLY_SURFACES`).
  // The client decides nothing; it hides these.
  payout?: { audience?: 'employee' | 'manager'; carrier_view?: boolean; refused_pages?: string[] }
  // WHAT AN INDIVIDUAL CONTRIBUTOR MAY REACH, AND WHERE A STORE-LEVEL VIEWER LANDS (owner
  // 2026-11-04, index §CORE-33) — stamped by the SERVER on /me from THE one declaration
  // `backend/app/core/rep_surface.py`, which is the same list the API middleware refuses on. There
  // is deliberately NO copy of these pages in this file: the previous copy (`SELF_ALLOWED`) plus a
  // PREFIX match on a parent nav row is exactly how a rep reached /storeops/timeclock (Hours
  // Adjustment) and 32 other manager pages by URL. Absent for a market/company role and for an
  // older backend ⇒ every gate below behaves exactly as it did before this payload existed.
  rep_surface?: { confined?: boolean; landing?: string; pages?: string[]; page_except?: string[]
                  tiles?: { key: string; label: string; icon: string; page?: string | null; what?: string }[] }
}
/** Is this viewer's reach the server's declared employee list? (Never derived here — the SERVER says.) */
export function repConfined(perms: Permissions | undefined): boolean {
  return !!perms?.rep_surface?.confined
}
/** The pages the server declared for a confined viewer. Empty ⇒ not confined. */
export function repPages(perms: Permissions | undefined): string[] {
  return (perms?.rep_surface?.confined && perms.rep_surface.pages) ? perms.rep_surface.pages : []
}
// The subtree marker of the server's page grammar, assembled from parts ON PURPOSE, and never as a
// quoted literal: spelled out, the sequence opens a block comment to a plain text scan (two
// source-text locks read this file that way, and one silently swallowed everything after it), and
// the quoted pair alone reads as a filename glob to harness_report_kind_lock.py. Both caught
// 2026-11-04. Pinned by harness_rep_surface_lock.py check 2g.
const REP_STAR = String.fromCharCode(42)
export const REP_SUBTREE = '/' + REP_STAR + REP_STAR
/** The server's page grammar, mirrored exactly (`backend/app/core/rep_surface.py` — SUBTREE):
 *  `"/storeops/timeoff"` is that page and NO other; an entry suffixed with REP_SUBTREE is that page
 *  and everything below it; a `page_except` entry carves a manager screen out of a subtree. There is
 *  no prefix match on a page's PARENT — that prefix is the defect this replaces, where the
 *  `/storeops` menu row admitted `/storeops/timeclock`. The lock pins both sides against each other. */
function repEntryMatches(path: string, entry: string): boolean {
  const p = (path || '').split('?')[0].replace(/\/+$/, '') || '/'
  if (entry.endsWith(REP_SUBTREE)) {
    const b = entry.slice(0, -REP_SUBTREE.length).replace(/\/+$/, '')
    return p === b || p.startsWith(b + '/')
  }
  return p === entry.replace(/\/+$/, '')
}
export function repPageAllowed(perms: Permissions | undefined, path: string): boolean {
  const ex = (perms?.rep_surface?.confined && perms.rep_surface.page_except) || []
  if (ex.some(e => repEntryMatches(path, e))) return false
  return repPages(perms).some(e => repEntryMatches(path, e))
}
// Is this path a carrier page the SERVER refuses this viewer (index §6j, §6m)? The pages come from /me — the same
// registry the server's 403 reads, refused to every viewer without the carrier permission (reps and store managers
// alike) — so the menu never offers a report the server will refuse. No bypass: a per-function grant or the admin
// module cannot reopen what the server refuses.
export function payoutRefused(perms: Permissions | undefined, path: string): boolean {
  for (const h of perms?.payout?.refused_pages || []) if (path === h || path.startsWith(h + '/')) return true
  return false
}
// ── Admin "view as employee" (owner directive 2026-08-06) ────────────────────────────────────────
// MIRROR of backend `app.modules.core.impersonation_api.can_impersonate` — KEEP IN SYNC.
//
// This is the ONE permission in the product with NO bypass path. Deliberately:
//   • `isSuperAdmin` does NOT grant it — a platform super-admin still has to be given it;
//   • `scope: 'all'` does NOT grant it (unlike DATA_GRANTS / settings areas, which default-open for
//     company-wide roles);
//   • nothing seeds it onto any role, and seeded role modules are forward-only anyway.
// So on the day this ships, nobody can sign in as anybody until an administrator consciously ticks
// "Sign in as an employee" on a role at /admin/roles. Entering someone else's session is not the kind
// of capability that should arrive switched on because a role happened to be called "admin".
export function canImpersonate(perms: Permissions | undefined): boolean {
  return perms?.impersonate === true
}
// MIRROR of backend app/core/scope.scheduling_reach() — KEEP IN SYNC. Unknown/absent/garbage → 'org',
// which is byte-identical to today's behaviour for every existing role.
// ── Daily closing: whose name the closing is submitted under (owner 2026-09-26, index §29.7) ─────────
// MIRROR of backend app/modules/closing/closer_pick.may_pick_any — KEEP IN SYNC (harness_closing_closer_pick.py
// fails the build if the scope tiers or the grant key drift). Presentation only: the server refuses a
// closing submitted under someone else's name by a caller this returns false for.
export const CLOSER_PICK_ANY_GRANT = 'closing_pick_any_employee'
export const CLOSER_PICK_ANY_SCOPES: readonly string[] = ['market', 'region', 'regional', 'all']
export function canPickAnyCloser(perms: Permissions | undefined, platformAdmin = false): boolean {
  if (platformAdmin) return true
  const explicit = perms?.data?.[CLOSER_PICK_ANY_GRANT]
  if (typeof explicit === 'boolean') return explicit
  return CLOSER_PICK_ANY_SCOPES.includes(String(perms?.scope || 'all').trim().toLowerCase())
}
export function schedulingReach(perms: Permissions | undefined): SchedulingReach {
  const v = String(perms?.scheduling_reach || '').trim().toLowerCase()
  return v === 'span' ? 'span' : 'org'
}
// True when a scheduling roster / employee-picker read may ignore the reporting span.
export function rosterSpanExempt(perms: Permissions | undefined): boolean {
  return schedulingReach(perms) === 'org'
}
// MIRROR of backend app/core/scope.people_visibility() — KEEP IN SYNC
// (harness_people_visibility_lock.py fails the build if the two derivations drift).
// "Whose SHIFTS may this role READ" — a third question, separate from both the reporting scope and
// the scheduling reach: a manager must be able to PUT a borrowed rep on a shift (reach 'org') while
// a rep may READ only their own week. An explicit declaration wins; with none, derive from scope and
// FAIL NARROW, because scope 'store' covers a rep and their manager alike.
export function peopleVisibility(perms: Permissions | undefined): PeopleVisibility {
  const v = String(perms?.people_visibility || '').trim().toLowerCase()
  if (v === 'self' || v === 'span' || v === 'all') return v
  const scope = String(perms?.scope || '').trim().toLowerCase()
  if (scope === 'all' || scope === 'company') return 'all'
  if (scope === 'market' || scope === 'region' || scope === 'regional') return 'span'
  return 'self'
}

// ── THE GRANT MODEL (owner rulings #5 / #6 / #7, 2026-08-08) ─────────────────────────────────────
// MIRROR of backend app/core/scope.py — KEEP IN SYNC.
//
// A person's REPORTING span comes from TWO independent grants that used to be fused into one
// undifferentiated set:
//
//   'market' — storeops.app_users.market   → every store in those markets
//   'store'  — storeops.app_users.store_code / .store_codes → those stores
//
// #6, verbatim: "if it is slected then it is granted of not then separate them and let the managers
// assign it as required". A market on a manager's record IS a market grant — it was selected, so it
// is granted, and nothing here strips it. What was wrong is that the two were welded: with one set
// coming out, nobody could see WHICH grant produced WHICH store. Live today: all 13 Luxelink
// `store_manager` logins (a scope-'store' role) also carry `market = Chicago`/`NY`, so each spans
// their whole market — 26 store codes against a store grant of 1. `grantWidening()` is what lets the
// Roles page SAY that out loud, so narrowing a person stays a deliberate click by the owner.
export type GrantKind = 'market' | 'store'
export const GRANT_KINDS: GrantKind[] = ['market', 'store']
export type GrantBreakdown = {
  market?: { granted?: string[]; codes?: string[]; unresolved?: string[]; per_market?: Record<string, string[]> }
  store?: { granted?: string[]; codes?: string[]; unresolved?: string[] }
  market_widens_beyond_store_scope?: boolean
  own_store?: string[]
  own_store_why?: string
}
// Does this person's MARKET grant reach past what their role's scope tier is for? Returns null when
// there is nothing to say. Advisory only — it never changes access, it explains it.
export function grantWidening(scope: Scope | undefined, g: GrantBreakdown | undefined):
  { markets: string[]; marketStores: number; ownStores: number } | null {
  if (!g) return null
  const s = scope || 'all'
  const markets = g.market?.granted || []
  const marketStores = (g.market?.codes || []).length
  if (!(s === 'store' || s === 'self') || !markets.length || !marketStores) return null
  return { markets, marketStores, ownStores: (g.store?.codes || []).length }
}
// A grant value that names nothing real. Ruling #5: these are shown, never silently honoured —
// live examples are `Floating`, `3738 26th Street` and the `15` fragment in `market = "15, NYC, LI"`.
export function deadGrants(g: GrantBreakdown | undefined): string[] {
  return [...(g?.market?.unresolved || []), ...(g?.store?.unresolved || [])]
}

// ── #7 "they shoudl see their own store" — the ADOPTION REGISTRY, not a widening ─────────────────
// A scope-'self' person resolves to an EMPTY store keyset, which every span-filtered read treats as
// deny-all. Ruling #7 says a rep must resolve to their OWN store instead. That resolution is
// deliberately OPT-IN PER SURFACE on the backend (`reporting_span_codes(..., self_own_store=True)`),
// because ~54 reads share the same primitive and a global flip would hand every rep the payroll,
// hours and colleagues' commission at their store.
//
// THE PAIRED RULE, and it is not optional: a surface listed here shows STORE-LEVEL data. If it also
// carries a per-employee pay / commission / compensation / PII column, that column is filtered to
// the caller's own employee_id (`self_employee_ids()`), so a rep sees their own row and nobody
// else's. Adding a surface to this list without that filter is a payroll leak between colleagues.
export const SELF_OWN_STORE_SURFACES: { path: string; note: string }[] = [
  { path: '/commcalc/targets/my', note: 'My Targets — store-level target vs achieved for the rep\'s own store. Per-rep rows are their own only.' },
  { path: '/commcalc/commissions', note: 'My Commission — already self-bypassed by rep name; the rep\'s own rows only.' },
]
export function selfSurfaceAdopted(path: string): boolean {
  return SELF_OWN_STORE_SURFACES.some(s => path === s.path || path.startsWith(s.path + '/'))
}

// Report (analytical) pages are gated by a per-area `reports` permission that is SEPARATE from the
// operational module, so e.g. a market manager can run schedules/targets but see no reports.
// Operational pages (targets entry, schedule, My Team, time clock…) are NOT listed here.
export const REPORT_AREAS: { key: string; label: string }[] = [
  { key: 'commissions', label: 'Commission reports' },
  { key: 'asset', label: 'Asset reports' },
  { key: 'vip', label: 'Distributor reports' },
  { key: 'accounts', label: 'Accounting reports (P&L / BS)' },
  { key: 'storeops', label: 'StoreOps reports (hours / payroll)' },
  { key: 'closing', label: 'Daily Closing reports' },
]
// Exact report pages (a bare path that is a report but whose tree also holds non-reports).
const REPORT_EXACT: Record<string, string> = { '/commcalc': 'commissions', '/reports': '*' }
// Report page TREES (prefix → area), boundary-matched; longest prefix wins.
const REPORT_TREES: [string, string][] = [
  ['/commcalc/exec', 'commissions'], ['/commcalc/activations', 'commissions'], ['/commcalc/schematic', 'commissions'], ['/commcalc/onboarding', 'commissions'], ['/commcalc/reports', 'commissions'], ['/commcalc/gp', 'commissions'],
  ['/commcalc/coaching', 'commissions'], ['/commcalc/sales-analyzer', 'commissions'],
  ['/commcalc/sales-comparison', 'commissions'],
  ['/commcalc/peer-comparison', 'commissions'],
  ['/commcalc/targets/report-cards', 'commissions'],
  ['/commcalc/spiff-impact', 'commissions'],
  ['/commcalc/weekly-review', 'commissions'],
  ['/commcalc/month-review', 'commissions'],
  ['/commcalc/month-focus', 'commissions'],
  ['/commcalc/trade-in-returns', 'commissions'],
  ['/commcalc/accessory-target-plan', 'commissions'],
  ['/commcalc/product-mix', 'commissions'],
  ['/commcalc/accessory-order-plan', 'commissions'],
  ['/commcalc/store-takeover', 'commissions'],
  ['/commcalc/device-line-reimbursement', 'commissions'],
  ['/commcalc/device-line-reimbursement?view=transferred', 'commissions'],
  ['/commcalc/mdf-entitlement-coverage', 'commissions'],
  ['/commcalc/comp-trend', 'commissions'], ['/commcalc/flags', 'commissions'], ['/commcalc/chargebacks', 'commissions'],
  ['/commcalc/kpi-failing', 'commissions'],
  ['/commcalc/dlar-vs-platform', 'commissions'],
  ['/commcalc/zero-sales', 'commissions'],
  ['/commcalc/spiff-units', 'commissions'],
  ['/commcalc/carrier-expected-comp', 'commissions'],
  ['/commcalc/mr-bracket', 'commissions'],
  ['/commcalc/mr-bracket-standing', 'commissions'],
  ['/commcalc/mr-bracket-projection', 'commissions'],
  ['/commcalc/mr-bracket-plan', 'commissions'],
  ['/commcalc/mr-bracket-contacts', 'commissions'],
  ['/commcalc/mr-bracket-setup', 'commissions'],
  ['/commcalc/discrepancy', 'commissions'], ['/commcalc/sales-recon', 'commissions'],
  ['/commcalc/epay-fee-recon', 'commissions'],
  ['/commcalc/processor-ledger', 'asset'],
  ['/commcalc/asset', 'asset'], ['/commcalc/vip', 'vip'], ['/accounts', 'accounts'],
  ['/storeops/reports', 'storeops'], ['/storeops/reviews', 'storeops'],
  ['/storeops/payroll', 'storeops'], ['/storeops/payroll-tax', 'storeops'],
  ['/closing/recon', 'closing'],
  ['/closing/accountability', 'closing'],
  ['/closing/closing-pickup-status', 'closing'],
  // MANAGEMENT WATCHDOG (owner 2026-10-05, index §53). The whole /watchdog tree is one report
  // area — the board, every area page under the dynamic route, and the void register — gated as
  // 'commissions', byte-identical to /commcalc/flags, because it is the same findings table read
  // another way. A separate area key would let a tenant grant the watchdog to somebody it denies
  // the Flags page, which is the same rows.
  ['/watchdog', 'commissions'],
]
// The report area for a path, or null if it's an operational (non-report) page.
export function reportAreaForPath(path: string): string | null {
  if (REPORT_EXACT[path]) return REPORT_EXACT[path]
  let best: string | null = null, bestLen = -1
  for (const [pre, area] of REPORT_TREES) {
    if ((path === pre || path.startsWith(pre + '/')) && pre.length > bestLen) { best = area; bestLen = pre.length }
  }
  return best
}
// May this user see report area `area`? Explicit `reports` config wins; otherwise default by scope —
// company-wide ('all') leadership keeps reports, everyone else (market/store/self) gets none. So a
// market manager has NO default report access, while admins/execs keep theirs, with no re-seeding.
//
// Split in two on 2026-10-01. `reportGrantedByConfig` is the CONFIGURED answer, WITHOUT the super-admin bypass: an explicit `reports` map wins; otherwise
// company-wide ('all') leadership keeps reports and everyone else gets none. ONE home for that default
// rule — `hasReport` adds the bypass on top of it, and the Roles & Access screen reads THIS so its
// checkbox cannot drift from the gate. It was a hand-copy in admin/roles/page.tsx until 2026-10-01
// (same second-copy class as the module list, §44.1), which is why it is exported rather than inlined.
export function reportGrantedByConfig(perms: Permissions, area: string): boolean {
  const r = perms.reports
  if (r && Object.keys(r).length) {
    return area === '*' ? Object.values(r).some(Boolean) : !!r[area]
  }
  return (perms.scope || 'all') === 'all'
}
export function hasReport(perms: Permissions, area: string): boolean {
  if (isSuperAdmin(perms)) return true
  return reportGrantedByConfig(perms, area)
}

// ── Sensitive-data grants (separate from module/report access) ────────────────────────────────────
// Some data is carrier/finance-sensitive and gated by its OWN per-key grant, independent of whether a
// role can open the operational module. `carrier_residual` is the first: the raw_mi-derived carrier
// residual reports (backend commcalc `_can_view_carrier_residual`, commission-0 P1) are visible to
// everyone by default (tenant setting residual_visibility='all'), but a tenant that flips it to
// 'permissioned' requires this grant. Company-wide leadership (scope 'all') and admins always pass;
// grant it here to let a scoped manager see it too. Register a new sensitive-data key by adding a row
// AND gating the matching backend read (same contract as REPORT_AREAS + settings).
export const DATA_GRANTS: { key: string; label: string; help?: string }[] = [
  { key: 'carrier_residual', label: 'Carrier residual (raw carrier data)',
    help: 'Raw carrier/processor residual reports (from the MI & ATU report). Only enforced when the tenant sets residual visibility to "permissioned".' },
  // THE carrier-commission permission (owner 2026-09-28, index §6m). Registered here ONLY so the Roles editor can
  // tick / untick it per role; the decision is the server's (`payout_audience.carrier_view_allowed`) and reaches
  // the client as /me `permissions.payout` — never read it with hasDataGrant (the lock fails the build if you do).
  { key: 'carrier_commission_view', label: 'Carrier commission (what the carrier paid)',
    help: 'Carrier Earned vs Employee Paid, Pay Discrepancy, Commission Discrepancy, the device commission story and the Price / GP / MA cross-reference on "How was this calculated?" (backend commcalc `_require_carrier_view`). DEFAULT: top management only — company-wide roles hold it until unticked; grant it to a scoped role to open it. The Rep Incentive report never shows carrier commission to anyone, with or without this.' },
  { key: 'device_commission', label: 'Device history commission amounts',
    help: 'Per-period commission & rebate $ on the Device History Lookup (backend commcalc `_can_view_device_commission`). DEFAULT-CLOSED — admin-only until granted; the device history / prompts / tenure stay visible to everyone regardless.' },
  { key: 'statement_held', label: 'Incentive statement — held / not-yet-paid section',
    help: 'Show the "Held / not yet paid" section on the incentive statement PDF + view (backend commcalc `_can_view_statement_held`). DEFAULT-CLOSED — hidden for everyone until granted; admins/company-wide always see it. The employee-facing statement omits held items entirely for ungranted callers, on both the PDF and the JSON view.' },
  { key: 'imei_rebates', label: 'IMEI rebate reconciliation report',
    help: 'Access to /commcalc/imei-rebates — the whole report, not just the $ (backend commcalc `_can_view_imei_rebates`). DEFAULT-CLOSED — admin-only until granted; money columns additionally ride the carrier-residual gate when the tenant sets residual visibility to "permissioned".' },
  { key: 'residual_per_sub', label: 'Residual per Subscriber report',
    help: 'Access to /accounts/residual-per-sub. DEFAULT-CLOSED — admin-only until granted.' },
  { key: 'account_trends', label: 'Trends report (all metrics)',
    help: 'Access to /accounts/trends and /accounts/analysis (charts, margins, projections). DEFAULT-CLOSED — admin-only until granted.' },
  { key: 'company_valuation', label: 'Company valuation (estimate range)',
    help: 'The valuation section of /accounts/analysis (backend GET /account/valuation — TTM multiples, asset floor, DCF). The single most sensitive finance read; deliberately NOT bundled under account_trends. DEFAULT-CLOSED — admin-only until granted.' },
  { key: 'ma_handset_cogs', label: 'Marketplace handset COGS report',
    help: 'Access to /commcalc/ma-handsets — the whole report (lines, quantities and handset costs), not just the totals (backend commcalc `_can_view_ma_handset_cogs`). DEFAULT-CLOSED — admin-only until granted.' },
  { key: 'device_cost_recon', label: 'Device cost reconciliation',
    help: 'Access to /commcalc/device-cost-recon — every device-cost row from all four sources at once (marketplace purchase price, consignment/VIP billing, POS-derived cost, inventory unit cost) plus the policy delta preview (backend commcalc `_can_view_device_cost_recon`). DEFAULT-CLOSED — admin-only until granted. Strictly MORE sensitive than the per-source reports it reconciles.' },
  { key: 'whatif_employee_payout', label: 'What-If — Employee Payout scenario',
    help: 'The 🎯 Employee Payout tab of /commcalc/whatif: the per-carrier payout template (Boost components or the carrier\'s Commission-Plan rules/tiers) and the projector. DEFAULT-CLOSED — admin-only until granted.' },
  { key: 'whatif_byod_residual', label: 'What-If — BYOD → Residuals',
    help: 'The 📶 BYOD → Residuals tab of /commcalc/whatif. DEFAULT-CLOSED — admin-only until granted; the raw carrier-residual money additionally rides "carrier_residual" when the tenant sets residual visibility to "permissioned".' },
  { key: 'whatif_accessory_corr', label: 'What-If — Accessories ↔ BYOD ↔ Revenue',
    help: 'The 🔗 correlation tab of /commcalc/whatif (per store/period BYOD activations vs accessory revenue vs total revenue). DEFAULT-CLOSED — admin-only until granted.' },
  { key: 'customer_360', label: 'Customer lookup (full customer history by phone)',
    help: 'Access to /crm/lookup — type a phone number and see everything we know about that customer: purchases, devices, plan, tickets and CRM history (backend crm `customer_360_allowed`). DEFAULT-CLOSED — admin / company-wide only until granted. A tenant can open it to everyone by turning OFF "lookup requires permission" in CRM Settings. Every lookup is written to the audit trail either way.' },
  { key: 'customer_360_financial', label: 'Customer lookup — money columns',
    help: 'The $ inside a customer lookup: margin, cost, extended price, lifetime value (backend crm `customer_360_financial_allowed`). DEFAULT-CLOSED with NO tenant toggle. Without it the lookup still shows what/when/where/who-sold-it — the money is listed as withheld, never shown as zero.' },
  { key: 'whatif_carrier_income', label: 'What-If — Company Payout / Carrier Income',
    help: 'The 💵 Company Payout / Carrier Income tab of /commcalc/whatif — what the carrier / master-agent pays the COMPANY. DEFAULT-CLOSED — admin-only until granted; also rides "carrier_residual" when the tenant sets residual visibility to "permissioned".' },
  { key: 'closing_pick_any_employee', label: 'Daily closing — submit under another employee\'s name',
    help: 'Pick any employee on the daily closing form. When never set on a role, DM and above (market / region / company-wide scope) may, and store managers and reps submit under their own name only (backend closing/closer_pick.may_pick_any). Tick or untick to override per role.' },
  { key: 'finance_statements', label: 'Finance — the books (P&L, balance sheet, cash flow, journal)',
    help: 'The whole Accounts module: the P&L and its drill-downs, balance sheet, cash flow, the finance overview and its store/market filters, manual journal entries, the chart of accounts, inventory values, reconciliations, credit memos, device purchases/payable, franchise royalty and the cost/profit centres (backend account/router.require_finance_access). Also the books\' net income quoted on the Gross Profit report and the P&L panel of the commission dashboard — without it those keep every other column and say the one figure is withheld. DEFAULT-CLOSED — admin-only until granted, and a company-wide reporting scope does NOT grant it.' },
  { key: 'asset_invoice_due', label: 'Distributor invoices due',
    help: 'The Invoices Due report under Assets \u2014 what the dealer owes each distributor, per invoice (backend asset `invoice_due_allowed`). DEFAULT-CLOSED \u2014 admin-only until granted. Registered 2026-12-14: the gate already existed and could not be ticked from this screen, so a non-admin had no way to be given it.' },
  // ★ THE SALARY DRILL-DOWN (owner directive 2026-12-16) ★ — *"only admin can drill down, the others
  // do not even have the option to click … gate them out as defualt but add option in roles to
  // change"*. ITS OWN KEY, not `finance_statements`: reading a store's wages line and reading your
  // colleagues' pay are two permissions. An ungranted reader is served the figure with NO drill
  // affordance at all — no lock note, no refusal message, nothing to click.
  { key: 'salary_drilldown', label: 'Salary drill-down (who makes up a labour figure)',
    help: 'Click a salary / wages figure on the P&L, the Gross Profit report or the finance dashboard and see the people behind it: each person\'s hours, pay rate, what answered for those hours and what they cost that store (backend GET /account/labour-breakdown, account/report_gates.SALARY_DRILLDOWN). DEFAULT-CLOSED — admin-only until granted, and a company-wide reporting scope does NOT grant it. Without it the figure is shown as plain text with nothing to click.' },
  // THE BRACKET DECLARATIONS (index §COMMCALC-147). Owner directive 2027-01-01: the grid is
  // customizable WITH ADMIN RIGHTS. Its key is the declaration's own, not a finance key — the finance
  // registry's lock goes red if a commission key is put in it. Ticking this lets a role change the
  // rule and the bands; READING them needs only the commissions module, because a band threshold is a
  // target a manager has to see to chase it.
  { key: 'mr_bracket_declare', label: 'Replenishment bracket rule and grid (changing it)',
    help: 'Change the replenishment-bracket window rule and the band grid on /commcalc/mr-bracket-setup (backend POST /commcalc/mr-bracket-policy and /commcalc/mr-bracket-grid-row, commcalc/mr_bracket_store.DECLARE_GRANT). DEFAULT-CLOSED — admin-only until granted, and a company-wide reporting scope does NOT grant it. Without it the five bracket screens still READ every threshold; only the forms to change them are withheld.' },
  { key: 'employee_pay_rates', label: 'Employee pay rates & gross pay',
    help: 'See pay-per-hour, gross pay and salary across payroll & workforce reports. Without it those columns are removed server-side.' },
]

// ── Master admin (owner 2026-08-29) ──────────────────────────────────────────────────────────────
// A single NAMED all-access role: it holds every module (including `admin`, which trips isSuperAdmin),
// every data grant, company-wide scope and every capability. It is created from a one-click template on
// /admin/roles — nothing seeds it automatically — and it is the ONLY role approved to reveal the on-page
// help/comments (see help-context). The slug is canonical here so the roles page and the help gate agree.
export const MASTER_ADMIN_ROLE = 'master_admin'
export const MASTER_ADMIN_DISPLAY = 'Master admin'
// Tolerant match on either the role slug or its display name ('master_admin' / 'Master admin' /
// 'masteradmin'), normalising away case, spaces, hyphens and underscores so a tenant that typed the name
// slightly differently still resolves.
export function isMasterAdminRole(role?: string | null, roleDisplay?: string | null): boolean {
  const norm = (s?: string | null) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '')
  return norm(role) === 'masteradmin' || norm(roleDisplay) === 'masteradmin'
}

// Frontend mirror of backend commcalc `_can_view_carrier_residual` — KEEP IN SYNC. Super-admins /
// company-wide ('all') roles / admins always pass; otherwise the grant is honored under either the
// `data` bucket (what the roles UI writes) or a `modules` key of the same name (backend also accepts it).
// ── A REPORTING SCOPE IS NOT A PERMISSION (owner directives 2026-12-13 / 2026-12-14) ─────────────
// MIRROR of backend `app/core/data_grant.holds` — KEEP IN SYNC (the lock
// `harness_scope_is_never_a_grant.py` fails the build if the two sides disagree).
//
// `scope` is the REPORTING SPAN — whose stores a role may report on. It was being read as a
// permission, so every company-wide role passed every default-closed grant below having never been
// granted one, on keys whose own help text here already said "DEFAULT-CLOSED — admin-only until
// granted". §CORE-80 closed the four finance keys; the owner then asked for the rest.
//
// DECLARE WHAT IS OPEN, NOT WHAT IS CLOSED. The first version of this listed the tightened keys,
// which put the burden on a key added later to remember the rule — and a permission that forgets
// defaults OPEN, which is the wrong direction for a mistake to fall. So the declaration is now the
// SHORT list: the grants a company-wide scope legitimately does open, each of which says so in its
// own help text above. Everything else in DATA_GRANTS is closed, and a key added tomorrow is closed
// without anybody editing this file.
export const SCOPE_OPENS_THESE_GRANTS: string[] = [
  // "DEFAULT: top management only — company-wide roles hold it until unticked."
  'carrier_commission_view',
  // Open for market/region/company scopes by its own tier list (CLOSER_PICK_ANY_SCOPES).
  'closing_pick_any_employee',
  // Only enforced at all when a tenant sets residual visibility to 'permissioned'.
  'carrier_residual',
  // The payroll domain's own ruling (backend storeops/pay_visibility), not this defect.
  'employee_pay_rates',
]

/** Every DATA_GRANT a company-wide reporting scope does NOT open — derived, never hand-listed. */
export const SCOPE_IS_NEVER_A_GRANT: string[] =
  DATA_GRANTS.map(g => g.key).filter(k => !SCOPE_OPENS_THESE_GRANTS.includes(k))

/** The finance module's own keys, in the order its gate tries them. The /accounts layout gates on
 *  THIS set and not on every closed key: holding `customer_360` is not holding the books. */
export const FINANCE_GRANTS: string[] = [
  'finance_statements', 'residual_per_sub', 'account_trends', 'company_valuation',
]

export function hasDataGrant(perms: Permissions, key: string): boolean {
  // `isSuperAdmin` reads the `admin` MODULE, which is how an administrator is spelled on the client.
  // It is deliberately wider than the server's test (which reads the role NAME and the super-admin
  // column), because this mirror is a hint: an optimistic pass is answered by the backend's 403 and
  // the lock note, while an optimistic REFUSAL would hide a page from someone entitled to it.
  if (isSuperAdmin(perms)) return true
  if (!SCOPE_IS_NEVER_A_GRANT.includes(key) && (perms.scope || 'all') === 'all') return true
  if (perms.modules?.[key]) return true
  if (perms.data?.[key]) return true
  return false
}

/** Holding ANY one of a page's keys opens it, so a role granted only `residual_per_sub` still
 *  reaches that one report without being handed the whole module. */
export function hasAnyDataGrant(perms: Permissions, keys: string[]): boolean {
  return keys.some(k => hasDataGrant(perms, k))
}

// `cap` (optional) is a tenant CAPABILITY gate, separate from RBAC: the sidebar hides the item only when
// the tenant's capability is explicitly false (e.g. asset_lending=false → no consignment distributor).
// Unknown/true → shown, so it never hides anything by default. RBAC (module/scopes) still applies first.
// `tileOnly` (optional, Phase W2.1 — owner feedback 2026-09-01 "cleaner look"): the page is covered by a
// master tile on its hub dashboard (/payroll or /storeops), so the sidebar's default rendering SKIPS it.
// DISPLAY-ONLY, render-time-only: the item stays in NAV, so canSeeItem / navModuleForPath /
// canAccessPath gating, the ⌘K search index, active-group (longest-prefix) detection and the Reports
// directory duplicates all still see it — and the renderer deliberately keeps tileOnly items visible
// inside the 'Reports · …' directory categories (applyNavLayout reuses the SAME item objects there).
// `tile` (optional, index §38): the master tile this item sits on in its group's /hub dashboard when no
// layout is saved and the tenant menu names no sub-category (tile-hubs.subsFromItemTiles). DATA only —
// the Dashboard Designer's saved layout still wins over it.
// `workflow` + `blurb` (optional, index §CORE-58, owner 2026-11-30 "make schduling and payroll workflos as
// a separate tiles under schdueling and payroll & hr respectively"): THIS ROW IS THE ONE HOME for where a
// guided workflow (core/workflow_index.WORKFLOWS) lives. `workflow` is that index's key, `tile` is the
// master tile the workflow IS — not one it sits inside — and `blurb` is the line that tile shows. The two
// hand-woven hubs (/storeops, /payroll) DEREFERENCE these rows through tile-hubs.workflowTileGroups, so
// the group a workflow belongs to is stated once, here, and cannot disagree with the hub that renders it.
// Before this the payroll-run board sat in the Workforce group AND inside the Workforce hub's 'Schedule'
// tile, because the two lists were written by hand. harness_workflow_tiles.py fails the build if a
// workflow has no row, has two, or if a hub page stops reading them.
// `platformOnly` (optional, index §38.6): the PAGE itself is for the platform super admin alone (its
// endpoints call _require_super_admin), so every other viewer never sees it — in the sidebar, search,
// any hub, or by URL (platformPathOK). Same field and same surface answer (`navOffered`) as
// NavGroup.platformOnly.
export type NavItem = { href: string; label: string; icon: string; module: string; scopes?: Scope[]; cap?: string; tileOnly?: boolean; tile?: string; workflow?: string; blurb?: string; platformOnly?: boolean }

// ── DEEP-LINK ENTRIES — a second DOOR into a page, never a second GATE (owner 2026-10-02, index §19.40) ──
// Owner: *"make Employees & Pay its own menu item"*. Employees & Pay is a TAB of /hr, so its menu entry is
// `/hr?tab=employees`: a door into a page that already has its own NAV entry. Every gate keys on the PATH
// half (`navPath`), and a deep-link entry is visible exactly when its page's OWN entry is (`canSeeItem`
// delegates to `deepLinkPage`). So a per-function grant/deny on `/hr` governs every door into /hr, the
// Roles screen lists no separate switch for the door, and nobody can reach a page through a menu entry
// they could not reach before. The tab key must be one the page declares (`lib/useUrlTab.ts`) and the
// entry repeats the page's module + scopes verbatim — harness_nav_deep_link_lock.py fails the build if not.
/** The path a NAV href (or any in-app href) gates on: the query and the #anchor removed. ONE home. */
export function navPath(href: string): string {
  return String(href || '').split('#')[0].split('?')[0]
}
/** True for a NAV entry that opens a tab/anchor of a page rather than a page of its own. */
export function isDeepLinkItem(item: { href: string }): boolean {
  return navPath(item.href) !== item.href
}
/** The page entry a deep-link entry opens (the first NAV entry whose href IS its path); null otherwise. */
export function deepLinkPage(item: { href: string }): NavItem | null {
  if (!isDeepLinkItem(item)) return null
  const path = navPath(item.href)
  for (const g of NAV) for (const it of g.items) if (it.href === path) return it
  return null
}

// A named sub-category INSIDE a group (owner directive 2026-08-12 — roadmap #5). Sub-groups are a
// LAYOUT-level concept only: the built-in NAV literal below stays structurally two-level, so a
// newly-shipped item still lands in its group with no code change and no tenant re-configuration.
// INVARIANT: `NavGroup.items` always carries EVERY item in the group, including the ones a sub claims.
// The search index and the active-group detection in (platform)/layout.tsx both read `.items`, so
// widening it would change what they see. `subs` is therefore an ADDITIONAL view over the same objects
// and the renderer treats anything no sub claims as loose (rendered directly under the group header).
export type NavSub = { name: string; items: NavItem[] }
// `platformOnly` (index §38): the WHOLE group is for the platform super admin (AppUser.super_admin —
// NOT modules.admin, which every tenant admin role holds). It never reaches a tenant's sidebar, search,
// hub, role editor or menu editor: every consumer reads it through `navOffered` / `TENANT_NAV` below.
// `frontDoor` — THE PAGE THIS GROUP'S TILE OPENS (§POS-24, owner ask 2026-12-19). A converted group's
// tile opens its hub DASHBOARD by default, which is right for a group you browse and wrong for one
// you WORK in: the person at the counter pressed POS, read a page of tiles, then pressed Register.
// A group may instead declare a WORKING SURFACE as its front door. The href must be one of the
// group's own items (locked), and the hub stays declared so a viewer who cannot open the front door
// still has a door — ★ NO LOCKOUT ★. Resolved in ONE place, `tile-hubs.groupFrontDoorHref`; a group
// that declares none is byte-identical to before.
export type NavGroup = { group: string; icon?: string; module: string; items: NavItem[]; subs?: NavSub[]; platformOnly?: boolean; frontDoor?: string }

// scopes (when present) further restricts an item to those scope tiers, e.g. settings = admin only.
// ── NAV taxonomy (reorganized 2026-06-28) ──────────────────────────────────────────────
// Grouping is purely an information-architecture concern: a group renders if ANY of its
// items passes canSeeItem(), which keys on item.module — so regrouping/relabeling here is a
// ZERO-RBAC-CHANGE operation as long as each item keeps its existing `module` + `scopes`.
// group.module is a representative tag only (not a gate). The old single /commcalc menu was a
// catch-all spanning Commissions / Finance / Assets / VIP / Targets / Integrations; it's split
// into those real domains below. Pages keep their URLs (a deeper re-home is a separate phase).
export const NAV: NavGroup[] = [
  // ── ORDER (owner directive 2026-08-10): Point of Sale FIRST, Reports LAST. Group order in this
  // array IS the sidebar order — applyNavLayout() walks `defaultOrder` (this array) before appending
  // any tenant-created or Reports-directory groups, so moving a block here moves it in the sidebar.
  // POS module (mig 724/725) — the point-of-sale port (Phase 1: register, customers, inventory,
  // settings). Activations/vendors/POs/reports arrive in Phase 2; see pos-system INTEGRATION_PLAN.md.
  // Store Operations (mig 1020, index §35) — a franchise store's day on one screen. Module `franchise_ops`
  // is scoped to its vertical as DATA (core.module_catalog.applies_to_vertical), so verticalOK hides this
  // group for every other kind of business; nothing here names one.
  { group: 'Store Operations', icon: '🏪', module: 'franchise_ops', items: [
    { href: '/franchise', label: 'Operations Dashboard', icon: '🏪', module: 'franchise_ops' },
  ] },
  { group: 'Point of Sale', icon: '🛒', module: 'pos', frontDoor: '/pos/sales', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/point-of-sale', label: 'Point of Sale Dashboard', icon: '🛒', module: 'pos', scopes: ['all', 'market', 'store'] },
    // Setup wizard (mig 733, owner directive 2026-08-09). FIRST in the group deliberately: a tenant
    // whose POS is not configured is redirected here by (platform)/pos/layout.tsx, and this entry is
    // how they get BACK to it afterwards. Scoped 'all' + 'market' — a store-scoped cashier is not the
    // person who defines the tenant's departments and tax rates.
    { href: '/pos/onboarding', label: 'Setup Wizard', icon: '🛠️', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/sales', label: 'Register', icon: '🛒', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/customers', label: 'Customers', icon: '👤', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/inventory', label: 'Inventory', icon: '📦', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/products', label: 'Products & Services', icon: '🏷️', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/activations', label: 'Activations', icon: '📱', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Customer Special Order (owner directive 2026-08-19). The store-facing flow is available to every
    // POS scope (a cashier rings one). The HQ management surface (catalog vendor linkage + connectors)
    // is 'all'/'market' in the nav AND gated server-side by pos_special_order_admin — that permission,
    // which store roles don't hold, is what keeps the back-end vendor hidden from stores.
    { href: '/pos/special-orders', label: 'Special Orders', icon: '🧾', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/special-orders/manage', label: 'Special Order Setup', icon: '🗂️', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/vendors', label: 'Vendors', icon: '🏭', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/reports', label: 'POS Reports', icon: '📈', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/tender-mismatch', label: 'Cash / Credit Mismatch Log', icon: '💵', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/register-reports', label: 'Register X & Z Reports', icon: '🧾', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/open-balances', label: 'Open Balances — Terms', icon: '⏳', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/w9-status', label: 'W-9 Status — Wholesale', icon: '📄', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/import', label: 'Import', icon: '📥', module: 'pos', scopes: ['all'], tileOnly: true },
    { href: '/pos/receipts', label: 'POS sales / receipts', icon: '🧾', module: 'pos', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/pos/activation-report', label: 'Activation / Rebate Report', icon: '📶', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
    { href: '/pos/settings', label: 'POS Settings', icon: '⚙️', module: 'pos', scopes: ['all', 'market'], tileOnly: true },
  ]},
  // CRM (mig 800, owner directive 2026-08-12) — the sales pipeline + follow-up system + the
  // phone-number Customer 360. Placed directly after Point of Sale: it is the surface a rep touches
  // BEFORE a sale exists, and the register is where it ends up.
  // 'Customer Lookup' carries no extra nav scope on purpose — the real gate is the server-side
  // `customer_360` data grant (default-closed), so widening the nav here cannot widen access.
  { group: 'CRM', icon: '🤝', module: 'crm', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/crm', label: 'CRM Dashboard', icon: '🎯', module: 'crm' },
    { href: '/crm', label: 'Dashboard', icon: '🎯', module: 'crm', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/crm/my-followups', label: 'My Follow-ups', icon: '🔔', module: 'crm', tileOnly: true },
    { href: '/crm/leads', label: 'Leads', icon: '📇', module: 'crm', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/crm/leads/new', label: 'Log a Lead', icon: '➕', module: 'crm', tileOnly: true },
    { href: '/crm/pipeline', label: 'Pipeline Board', icon: '🗂️', module: 'crm', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/crm/lookup', label: 'Customer Lookup', icon: '🔎', module: 'crm', tileOnly: true },
    { href: '/crm/agencies', label: 'Outside Agencies', icon: '🤝', module: 'crm', scopes: ['all', 'market'], tileOnly: true },
    { href: '/crm/reports', label: 'CRM Reports', icon: '📈', module: 'crm', scopes: ['all', 'market'], tileOnly: true },
    { href: '/crm/settings', label: 'CRM Settings', icon: '⚙️', module: 'crm', scopes: ['all'], tileOnly: true },
  ]},
  // Marketing & Events (migs 986/987, owner directive 2026-09-06) — outside-store event management:
  // theme/venue/goals, a user-created checklist, planned creative links, the outside party, planned
  // staff with a NAMED BACKUP, transport + pickups, giveaways, and GPS check-in. Placed after CRM
  // because it is the other top-of-funnel surface: an event is where a lead is met before any sale
  // exists. Same block shape as the CRM/Referral groups, so regrouping is a ZERO-RBAC-CHANGE move as
  // long as each item keeps its `module: 'marketing'` + scopes.
  //
  // 'My check-ins' carries NO scope restriction on purpose: it shows a person only their OWN location
  // records (the backend filters to the caller's employee id and cannot be pointed at anyone else), so
  // every employee must be able to reach it. Restricting it would mean the people the data is about
  // are the only ones who cannot see it.
  //
  // Settings is 'all' only, like every other module's config surface; planning and approving are
  // ['all','market'] with the backend (_require_manager / _require_approver) as the real gate.
  { group: 'Marketing', icon: '📣', module: 'marketing', items: [
    { href: '/marketing', label: 'Events Dashboard', icon: '🎪', module: 'marketing', scopes: ['all', 'market', 'store'] },
    { href: '/marketing/events/new', label: 'Plan an Event', icon: '➕', module: 'marketing', scopes: ['all', 'market'], tileOnly: true },
    // Sales from Events (owner directive 2026-09-09, §23s) — the three event-register reports. Same
    // scopes as the dashboard: a store manager must be able to read their own store's event day.
    { href: '/marketing/sales-from-events', label: 'Sales from Events', icon: '📈', module: 'marketing', scopes: ['all', 'market', 'store'] },
    { href: '/marketing/my-checkins', label: 'My Check-ins', icon: '📍', module: 'marketing', tileOnly: true },
    { href: '/marketing/settings', label: 'Marketing Settings', icon: '⚙️', module: 'marketing', scopes: ['all'], tileOnly: true },
  ]},
  // Supply Ordering (mig 1021, index §36, owner request 2026-09-25) — the supply vendors (free-shipping
  // threshold + delivery time set per vendor), price compare across vendors, the cart that picks the
  // cheapest vendor INCLUDING shipping, and the orders placed at the vendor with the confirmation captured
  // back. module 'supply_ordering' is the entitlement key; which tenants have it is DATA (core.module_catalog
  // applies_to_vertical, mig 1020) — nothing here names a kind of tenant. Vendors (setup) is 'all'/'market',
  // like every other roster/config surface; the backend's vendor-roster admin gate is the real guard.
  { group: 'Supply Ordering', icon: '📦', module: 'supply_ordering', items: [
    { href: '/supply/compare', label: 'Price Compare', icon: '⚖️', module: 'supply_ordering', scopes: ['all', 'market', 'store'] },
    { href: '/supply/cart', label: 'Supply Cart', icon: '🛒', module: 'supply_ordering', scopes: ['all', 'market', 'store'] },
    { href: '/supply/orders', label: 'Supply Orders', icon: '📦', module: 'supply_ordering', scopes: ['all', 'market', 'store'] },
    { href: '/supply/vendors', label: 'Supply Vendors', icon: '🏭', module: 'supply_ordering', scopes: ['all', 'market'] },
  ]},
  // Referral (mig 850, owner directive 2026-08-13) — QR-code customer referrals + activation-gated,
  // approval-gated commission. Placed after CRM: it is a sibling top-of-funnel surface (a rep hands a
  // referrer a QR before any sale exists). Same shape as the CRM block, so regrouping/relabeling is a
  // ZERO-RBAC-CHANGE move as long as each item keeps its `module: 'referral'` + scopes.
  // Approvals is scoped ['all','market']: approving a payout is a manager act, and the backend
  // (_can_approve) is the real gate — the nav scope only decides who sees the tab. Settings is 'all'
  // only, like every other module's config surface.
  { group: 'Referral', icon: '🎁', module: 'referral', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/referral', label: 'Referral Dashboard', icon: '🎁', module: 'referral', scopes: ['all', 'market', 'store'] },
    { href: '/referral', label: 'Dashboard', icon: '🎁', module: 'referral', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/referral/new', label: 'New Referral', icon: '➕', module: 'referral', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/referral/list', label: 'Referrals', icon: '📇', module: 'referral', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/referral/approvals', label: 'Approvals', icon: '✅', module: 'referral', scopes: ['all', 'market'], tileOnly: true },
    { href: '/referral/settings', label: 'Referral Settings', icon: '⚙️', module: 'referral', scopes: ['all'], tileOnly: true },
  ]},
  // Vision (mig 900, owner directive 2026-08-19) — live Google Nest camera feeds, customer in/out
  // counting + floor heat map, and voice-transcript coaching. Placed after Referral: it is the last
  // top-of-funnel surface and the only one that is OFF for every tenant until an administrator turns
  // it on, so it sits below the modules a store uses every day.
  // 'Coaching' carries a manager scope on purpose — it names individual employees. An employee
  // reaches their OWN numbers through the server-side /vision/behavior/mine route, which needs no
  // manager role, so narrowing the nav here does not hide anyone's own data from them.
  { group: 'Vision', icon: '👁️', module: 'vision', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/vision', label: 'Vision Dashboard', icon: '📹', module: 'vision', scopes: ['all', 'market', 'store'] },
    // The setup wizard leads the group deliberately: a tenant whose cameras are not connected yet
    // has nothing to look at on any other page here, and connecting them spans three Google
    // consoles. Same 'all' scope as Vision Settings — it writes the company's Google credential.
    { href: '/vision/onboarding', label: 'Camera Setup', icon: '🎥', module: 'vision', scopes: ['all'], tileOnly: true },
    { href: '/vision', label: 'Live Cameras', icon: '📹', module: 'vision', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Counting Lines is 'all', not a viewer tier, because PUT /cameras/{id}/zones goes through
    // _require_settings: the line decides what "a customer came in" MEANS for that door, and a
    // whole-set replace can also delete the exclude polygons keeping the pavement out of the count.
    { href: '/vision/lines', label: 'Counting Lines', icon: '📏', module: 'vision', scopes: ['all'], tileOnly: true },
    { href: '/vision/heatmap', label: 'Traffic & Heat Map', icon: '🔥', module: 'vision', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Busy Hours reads Google's own person events (mig 907) — no analyzer, no video, every camera.
    // Same scope tiers as Live Cameras / Heat Map: it is store-level activity, names nobody, and a
    // store manager staffing their own floor is exactly who it is for.
    { href: '/vision/busy-hours', label: 'Busy Hours', icon: '🕐', module: 'vision', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Floor Activity (mig 908). Same manager scope as Coaching and for the same reason: when it is
    // about anybody at all it names them. An employee reaches their OWN rows through the
    // server-side /vision/activity/mine route, which needs no manager role.
    { href: '/vision/activity', label: 'Floor Activity', icon: '🧍', module: 'vision', scopes: ['all', 'market'], tileOnly: true },
    { href: '/vision/behavior', label: 'Coaching', icon: '🎧', module: 'vision', scopes: ['all', 'market'], tileOnly: true },
    { href: '/vision/settings', label: 'Vision Settings', icon: '⚙️', module: 'vision', scopes: ['all'], tileOnly: true },
  ]},
  // ── Management Overview (owner directive 2026-09-03, mig 948) ───────────────────────────────
  // A NEW top-level dashboard category: the management reports on one tiled hub. TILE CONTENT is
  // D1 CONFIG (house layout seeded by mig 948, tenant-editable in the Dashboard Designer); this
  // group only gives the hub its NAV identity + the interior pages' RBAC. Every non-new item is a
  // tileOnly DUPLICATE of its original entry keeping module + scopes byte-identical (the Reports-
  // directory duplicate precedent — zero RBAC change); the "Rep Incentive" relabel of Owner
  // Overview lives in the mig-948 tile-layout DATA (layout item label > NAV label), never here.
  { group: 'Management Overview', icon: '🧭', module: 'commissions', items: [
    { href: '/hub/management-overview', label: 'Management Overview Dashboard', icon: '🧭', module: 'commissions' },
    { href: '/commcalc/sales-report', label: 'Sales Report', icon: '🧾', module: 'commissions', tileOnly: true },
    { href: '/commcalc/exec/mtd', label: 'Executive MTD', icon: '📅', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/sales-comparison', label: 'Sales Comparison', icon: '📈', module: 'commissions', tileOnly: true },
    // PEER SALES COMPARISON (owner directive 2026-10-08) — stores of comparable bill-payment traffic
    // ranked on what they do with it. Listed in BOTH management review and Targets & Coaching, as the
    // owner asked: it is a review surface and a coaching surface, and one page serves both.
    { href: '/commcalc/peer-comparison', label: 'Peer Sales Comparison', icon: '🏁', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // MANAGER REPORT CARDS (owner directive 2026-10-08) — what each DM was assigned per store and
    // whether the system says it was met, then the same roll-up one level up. Listed in BOTH
    // Management Overview and Targets & Coaching, like the comparison it reads: one href, one report.
    { href: '/commcalc/targets/report-cards', label: 'Manager Report Cards', icon: '🗂️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // SPIFF IMPACT (owner ask 2026-10-08) — one carrier pay type against a store's commission revenue
    // and its net profit, and which stores are not earning it on the sales they make. A management
    // review surface and a coaching surface, so it is listed in BOTH groups as ONE href.
    { href: '/commcalc/spiff-impact', label: 'Spiff Impact', icon: '🎁', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // WEEKLY PERFORMANCE REVIEW (owner ask 2026-11-16, index §COMMCALC-76) — the Monday review pack:
    // one review per market and one consolidated, with inventory aging per carrier among its items.
    // The gate is MIRRORED, not invented here: this href is in REVIEW_GATED, so canSeeItem asks
    // `canOpenWeeklyReview` — the one mirror of the server's `weekly_review.review_access` — rather
    // than a module tick of its own. `module` is kept for ⌘K/report grouping only; it grants nothing
    // on its own for this href (owner 2026-11-30: a regional manager reaches their own markets).
    { href: '/commcalc/weekly-review', label: 'Weekly Performance Review', icon: '📋', module: 'admin', tileOnly: true },
    // MONTH REVIEW (owner ask 2026-12-07, index §COMMCALC-103) — every store, four months side by
    // side, with each store's own profit and loss, and the same pack as an on-demand PDF. Owner,
    // verbatim: *"i need this month over momnth pdf in the management dashboard as an on demand pdf
    // in the same format"* and *"also need the p&l for each store for teh last 4 months"*. SAME
    // GATE as the Weekly Performance Review, because it is the same kind of pack — per-store money
    // for management — so this href is in REVIEW_GATED too and invents no gate of its own.
    { href: '/commcalc/month-review', label: 'Month Review', icon: '📓', module: 'admin', tileOnly: true },
    // STACK RANKER (owner ask 2026-12-11, index COMMCALC-114) — every person ranked on what they
    // produced per hour they were SCHEDULED, beside their own apportioned target. Owner, verbatim:
    // *"Where is the stack ranker , put it in thr management dashboard also"*. A tileOnly DUPLICATE
    // of the Productivity & Reviews row in Targets & Coaching, module and scopes BYTE-IDENTICAL to
    // it, so this changes what is REACHABLE from the hub and nothing about who may see a figure --
    // the same zero-RBAC-change duplicate rule the rest of this group uses. The `?tab=ranking` names
    // a tab `PROD_TABS` really declares (harness_nav_deep_link_lock.py proves it), and the gate is
    // asked on the PATH, never on the query: canSeeItem and the backend both see
    // `/commcalc/productivity`, which is exactly the page this duplicates.
    { href: '/commcalc/productivity?tab=ranking', label: 'Stack Ranker', icon: '🏅', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // ...and the PAGE the door opens, listed in this group too. That is not decoration: a deep-link
    // row may never advertise a wider tier than the page it opens, so `deep_link_problems` requires
    // the bare path to carry a NAV entry IN THE DOOR'S OWN GROUP and the door to repeat its module
    // (the `Activated at Another Store` precedent, index 65). `canSeeItem` reads the PAGE entry, so
    // the door's own module grants nothing on its own.
    { href: '/commcalc/productivity', label: 'Productivity & Reviews', icon: '🏅', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // THIS MONTH'S FOCUS (owner ask 2026-10-09, index §63) — what the month is about, which pay type
    // is driving its spiffs, which stores have a target, the temporary spiffs on the table, and the
    // weekly check-in. Scoped ['all','market'] because the owner asked for "market manager or above";
    // the backend enforces the same tier through `core.scope.is_market_or_wider`, so this row decides
    // what is SHOWN and never what is allowed. Listed in Management Overview and in Targets &
    // Coaching as ONE href, like the two reports it reads.
    { href: '/commcalc/month-focus', label: "This Month's Focus", icon: '🧭', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // ACCESSORY TARGET ALLOCATION (owner ask 2026-10-09, index §61) — one company accessory goal,
    // split across stores on each store's own accessories-per-box history against the boxes it sells.
    // A planning surface for management and for targets, so it is listed in BOTH groups as ONE href.
    { href: '/commcalc/accessory-target-plan', label: 'Accessory Target Allocation', icon: '🎯', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // PRODUCT MIX & PORTS (owner directive 2026-10-09) — what each store and rep sold, at what price to
    // the customer, against accessory $ per box and port share, with the lagging-store action plan. A
    // management review surface and a coaching surface, so it is listed in BOTH groups as ONE href.
    { href: '/commcalc/product-mix', label: 'Product Mix & Ports', icon: '📱', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/accessory-order-plan', label: 'Accessory Order Plan', icon: '📦', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // STORE TAKEOVER EVALUATION (owner directive 2026-10-12, index §COMMCALC-03) — a P&L for a store
    // CLOCK VARIANCES (owner directive 2026-10-10, index §14z) — the one management surface that says
    // whether payroll can be run at all this week. Listed here as a tileOnly DUPLICATE of its StoreOps
    // entry, module + scopes byte-identical, so it adds no permission surface (the Reports-directory
    // duplicate precedent). WHERE the tile sits on the hub is D1 CONFIG, editable in the Dashboard
    // Designer — this row only gives the hub the right to show it (RULE TWO: no layout in code).
    { href: '/storeops/payroll/clock-variances', label: 'Clock Variances', icon: '⏱', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/commcalc/exec', label: 'Owner Overview', icon: '🏆', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // NEW report (2026-09-03): high-level overview of every KPI below target, store → rep drill-down.
    { href: '/commcalc/kpi-failing', label: 'Failing KPIs', icon: '🎯', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // NEW report (owner 2026-09-27): what the carrier's report claims, beside what the store's own
    // transactions say, with every difference attributed — a counting definition, a stale feed slice,
    // or nothing (the finding). Composes the ONE activation count Executive MTD prints.
    { href: '/commcalc/dlar-vs-platform', label: 'Feed vs Transactions', icon: '⚖️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // NEW report (owner 2026-09-22): store-days and rep-days with no activation and no upgrade. A
    // store whose feed did not land reads "not reported", never zero — see commcalc/zero_sales.py.
    { href: '/commcalc/zero-sales', label: 'Zero Sales', icon: '🚫', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/spiff-units', label: 'Per-unit Spiffs', icon: '🎯', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/carrier-expected-comp', label: 'Expected Commission by Carrier', icon: '📐', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/mr-bracket', label: 'Replenishment Brackets', icon: '🪜', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/mr-bracket-standing', label: 'Replenishment Standing by Location', icon: '📍', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/mr-bracket-projection', label: 'Projected Commission by Bracket', icon: '📈', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/mr-bracket-plan', label: 'Getting to the Bracket You Want', icon: '🎯', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/mr-bracket-contacts', label: 'Who to Contact About Their Bill', icon: '📞', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/mr-bracket-setup', label: 'Bracket Rule and Grid Setup', icon: '⚙️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/closing/store-cash-on-hand', label: 'Store Cash on Hand', icon: '🏦', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // NEW report (2026-09-03): owed-to-distributor + payments/payroll/rents due this week per store.
    { href: '/accounts/liabilities-due', label: 'Current Monetary Liabilities', icon: '💳', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    // ALL FLAGS (owner directive 2026-09-10: "sales leak should not be in employee dashbaord, it
    // shoudl be in management overview under all flags tile which is not here right now"). NOT a new
    // page — /commcalc/flags already lists EVERY flag type with a type filter, sales_leak included,
    // and /compliance is the per-queue dashboard over it. These are the same tileOnly DUPLICATE rule
    // the rest of this group uses: module + scopes byte-identical to their Flags & Compliance
    // entries, so this changes what is REACHABLE from this hub and nothing about who may see it.
    // Migration 1002 seeds the "All Flags" tile itself into the house tile layout; until it runs
    // these surface under the hub's "not yet placed" tile rather than not at all.
    { href: '/commcalc/flags', label: 'Flags', icon: '🚩', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/compliance', label: 'Flags & Compliance Dashboard', icon: '🛡️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
  ]},
  // ── Flags & Compliance (owner directive 2026-09-03, mig 948) ────────────────────────────────
  // "every flag and compliance issue should be under that": a separate dashboard category whose
  // curated page (/compliance) shows per-queue counts (GET /commcalc/compliance-summary) over the
  // D1 tile layout (house layout seeded by mig 948). Same zero-RBAC-change duplicate rule as above.
  { group: 'Flags & Compliance', icon: '🚩', module: 'commissions', items: [
    { href: '/compliance', label: 'Flags & Compliance Dashboard', icon: '🛡️', module: 'commissions', scopes: ['all', 'market'] },
    // MANAGEMENT WATCHDOG (owner ask 2026-10-05, index §53). Its home is this group because it is
    // the SAME findings table, cut the other way: the dashboard above counts one row per QUEUE
    // across ten tables ("what is open?"), this gives one page per review AREA of commcalc.flags
    // ("which part of the business do I go and act on?"). The area pages are a single dynamic route
    // whose list comes from the backend flag registry, so a new detector cannot land without a page.
    // Scopes are byte-identical to the dashboard's, so this changes what is REACHABLE and nothing
    // about who may see it; the server span-scopes every row through the same get_flags filter.
    { href: '/watchdog', label: 'Management Watchdog', icon: '👀', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/watchdog/void-register', label: 'Void & Return Register', icon: '↩️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // TRADE-IN RETURNS (owner ask 2026-12-07, index §COMMCALC-108) — the handsets a store still
    // owes back, by deadline. NOT admin-gated: the owner asked for the DM to get it for the stores
    // under them, so it is scoped ['all', 'market'] and the BACKEND bounds every row to whatever the
    // caller's own reach resolves to. A rep reaches the same fact through their own dashboard widget
    // rather than through this screen, which is why this href is not in the rep surface: the widget
    // is already bounded to their store and needs no report page.
    //
    // ITS HOME IS THIS GROUP, and NOT the Management Overview hub where it first sat: every interior
    // row there is `tileOnly`, so that group renders as a hub and nothing else, and a non-tileOnly
    // row would have been the only one rendering in it. harness_nav_reachability F1 caught exactly
    // that — the pre-fix stranding it reproduces got SMALLER, which is the measurement saying this
    // row changed how a whole group draws. A deadline a store has missed is the same kind of fact as
    // the Void & Return Register above it: an exception a manager goes and acts on. First-class (not
    // tileOnly) on purpose, because a tileOnly row's only door is a configured hub TILE, and a
    // tenant whose hub layout lacks that tile would have no door to this page at all.
    { href: '/commcalc/trade-in-returns', label: 'Trade-In Returns', icon: '📦', module: 'commissions', scopes: ['all', 'market'] },
    // SEVERAL HANDSETS TO ONE BUYER — THE DRILL-DOWN (owner ask 2026-10-12: "we need to have the
    // drilldown to check who made the sale for how much"). Same group, same module and the same
    // scopes as the register above, for the same reason: the Fraud area page already shows the
    // finding, and this shows its LINES, which the findings table has no column for. Byte-identical
    // scopes mean this changes what is REACHABLE and nothing about who may see it; the endpoint
    // applies the district-manager span filter before it counts anything.
    { href: '/watchdog/multi-handset', label: 'Several Handsets To One Buyer', icon: '📱', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // A BROUGHT DEVICE AND AN UPGRADE ON ONE NUMBER (owner ask 2026-10-28, index §COMMCALC-43:
    // "check if a byod and an upgrade is done on the same day for the same phone number at the same
    // store"). Same group, same module and byte-identical scopes to the two entries above, for the
    // same reason: the Fraud area page already shows the finding, and this shows the two sales
    // behind it, which the findings table has no columns for. `tileOnly` so it lands as a tile on
    // the Flags & Compliance hub (the owner's 2026-09-01 "cleaner look" ruling) rather than as
    // another sidebar row — `mergeUnplacedItems` places it without a tile-layout migration.
    // Byte-identical scopes mean this changes what is REACHABLE and nothing about who may see it;
    // the endpoint applies the district-manager span filter before it counts anything.
    { href: '/watchdog/byod-upgrade', label: 'Brought Device Then Upgrade', icon: '🔁', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // FOLLOW UP WITH MANAGERS (owner 2026-10-03, index §47.14). Its home is this group because what
    // it follows up ON is this group's queues: the board rolls the SAME registry
    // (compliance_summary.CATEGORIES) up per manager and queue with an age, which is the one thing
    // the dashboard's counts cannot give. Scopes are byte-identical to the dashboard's, so this
    // changes what is REACHABLE and nothing about who may see it; the server span-scopes the rows.
    { href: '/commcalc/manager-followup', label: 'Follow Up With Managers', icon: '📌', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/flags', label: 'Flags', icon: '🚩', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/accessory-flags', label: 'Accessory Flags', icon: '🔖', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/chargebacks', label: 'Chargebacks & Fraud', icon: '🔻', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/commission-discrepancy', label: 'Commission Discrepancy', icon: '⚖️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // COMMISSION WITHHOLDING (owner ask 2026-10-06, index §55, mig 1060): the activations the
    // carrier took commission BACK on — what was taken, whether it came back in a later month, the
    // processor's own payment leg beside it, and the appeal state. Its home is this group because
    // the findings ARE flag rows (the registered CHARGEBACK type), so this is the queue's report
    // rather than a second store. Scopes are byte-identical to its Commission Discrepancy sibling,
    // so this changes what is REACHABLE and nothing about who may see it; the server additionally
    // refuses it to anyone without the carrier-commission grant (payout_audience).
    { href: '/commcalc/commission-withholding', label: 'Commission Withholding', icon: '🔙', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/discrepancy', label: 'Pay Discrepancy', icon: '⚠️', module: 'commissions', tileOnly: true },
    { href: '/commcalc/recovery', label: 'Appeal Recovery', icon: '💰', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // First NAV home for the ingest-guard quarantine queue (page pre-existed, menu-less; admin tier).
    { href: '/commcalc/ingest-guard', label: 'Ingest Guard', icon: '🛡️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/admin/control-box', label: 'System Control Box', icon: '🛎️', module: 'admin', tileOnly: true, platformOnly: true },
    { href: '/admin/billing-usage', label: 'Billing Usage & Pricing', icon: '💳', module: 'admin', tileOnly: true, platformOnly: true },
    { href: '/admin/import-health', label: 'Import Health', icon: '📡', module: 'admin', tileOnly: true },
    { href: '/failures', label: 'Failure Logs', icon: '🩺', module: 'admin', tileOnly: true },
    { href: '/storeops/attendance', label: 'Attendance Exceptions', icon: '🚨', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/accountability', label: 'Lateness %', icon: '🎓', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/payroll/approvals', label: 'Hours Approval', icon: '✅', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Clock variances (owner directive 2026-10-10, index §14z). Same scopes as its Hours Approval
    // sibling and for the same reason: the DM ('market') is who is ASKED to correct these, and from
    // the gate weekday a DM with uncorrected rows is confined to THIS page — so a scope that could
    // not reach it would be the lockout ★ NO LOCKOUT ★ (§22) exists to forbid. A store manager
    // standing in sees only their own span; the read is span-scoped server-side.
    { href: '/storeops/payroll/clock-variances', label: 'Clock Variances', icon: '⏱', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/approvals', label: 'Approvals', icon: '✅', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/closing/deposit-recon', label: 'Cash Deposit Recon', icon: '💵', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/envelope-report', label: 'Management Envelope Receipt', icon: '✉️', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/accountability', label: 'Cash Accountability Chain', icon: '🔗', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/external-credit-recon', label: 'Card Settlement Recon', icon: '💳', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/tender-recon-3way', label: '3-Way Tender Recon', icon: '🧮', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/recon', label: 'Reconciliation', icon: '🔎', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
  ]},
  // ── Sales & Performance ────────────────────────────────────────────────────────────────────
  // OWNER DIRECTIVE 2026-12-17: *"move sales and performance to its own tab on the side bar out of
  // the icnentives"*. These thirteen pages were Incentives rows, reachable only as the mig-947
  // "Sales & Performance" master tile two clicks inside the Incentives dashboard — sales reporting
  // filed under pay. A page's group has ONE answer, its own NAV row (§CORE-58), so the move is the
  // whole fix: the sidebar, /home tiles, ⌘K, the Reports directory and /hub/[group] all read this
  // row. RBAC is untouched — every row keeps the module and scopes it carried in Incentives, so the
  // move widens nothing. Index §CORE-98; mig 1169 follows the declaration with the house tile layout.
  { group: 'Sales & Performance', icon: '📈', module: 'commissions', items: [
    // D2 hub entry: the group's tiled dashboard is the primary entry; every other item is tileOnly
    // (sidebar render-skip only — NAV membership, gating, ⌘K and the Reports directory are untouched).
    { href: '/hub/sales-performance', label: 'Sales & Performance Dashboard', icon: '📈', module: 'commissions' },
    { href: '/commcalc', label: 'Dashboard', icon: '📊', module: 'commissions', tileOnly: true },
    { href: '/commcalc/sales-report', label: 'Sales Report', icon: '🧾', module: 'commissions', tileOnly: true },
    { href: '/commcalc/sales-comparison', label: 'Sales Comparison', icon: '📈', module: 'commissions', tileOnly: true },
    { href: '/commcalc/custom-report', label: 'Custom Report', icon: '🧩', module: 'commissions', tileOnly: true },
    { href: '/commcalc/exec', label: 'Owner Overview', icon: '🏆', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/exec/mtd', label: 'Executive MTD', icon: '📅', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/activations', label: 'Activations', icon: '📲', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/kpi', label: 'KPI Metrics', icon: '🎯', module: 'commissions', tileOnly: true },
    { href: '/commcalc/device-history', label: 'Device History', icon: '📱', module: 'commissions', tileOnly: true },
    { href: '/commcalc/productivity', label: 'Productivity & Reviews', icon: '🏅', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/productivity-insights', label: 'Productivity Insights', icon: '💡', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/sales-analyzer', label: 'Retention Analysis', icon: '📉', module: 'commissions', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/commcalc/whatif', label: 'What‑If Analysis', icon: '🔮', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
  ]},
  { group: 'Incentives', icon: '🏆', module: 'commissions', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/incentives', label: 'Incentives Dashboard', icon: '📊', module: 'commissions' },
      { href: '/commcalc/pay-simulator', label: 'What Would I Make?', icon: '🎚️', module: 'commissions', tileOnly: true },
    { href: '/commcalc/schematic', label: 'System Schematic', icon: '🗺️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/reports-index', label: 'Reports Index', icon: '🗂️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/onboarding', label: 'Setup Wizard', icon: '🧭', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/reports', label: 'Rep Incentive Report', icon: '📋', module: 'commissions', tileOnly: true },
    { href: '/commcalc/ma-handsets', label: 'Handset COGS', icon: '📦', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/device-cost-recon', label: 'Device Cost Recon', icon: '🧮', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // Inventory vs Sold answers PRESENCE ("is this unit still here"), which is a different question
    // from Device Cost Recon's ("what did it cost, and whose number is right"). Carrier-agnostic: it
    // compares an on-hand snapshot with sale lines, neither of which is a carrier concept.
    { href: '/commcalc/inventory-sold-recon', label: 'Inventory vs Sold', icon: '🧹', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // Bill Payments — the bill-pay lines EXTRACTED from the sales export by the ONE bill_payment rule, beside the
    // carrier's own bill-pay report when one is present (owner 2026-09-20). Carrier-agnostic: the rule is config.
    { href: '/commcalc/bill-payments', label: 'Bill Payments', icon: '🧾', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/coaching', label: 'Rep Coaching', icon: '🎓', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/comp-trend', label: 'Total Compensation', icon: '📡', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/commission-ledger', label: 'Commission Ledger', icon: '🧾', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/ma-commission', label: 'Total Processor', icon: '📡', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/ma-overview-recon', label: 'MA Overview cross-check', icon: '🧾', module: 'commissions', scopes: ['all'], tileOnly: true },
    // Renamed per owner directive 2026-09-03 ("Commission legs to be renamed as Commission received
    // over M1-M12"). Built-in default only — mig 947 also ships the same wording as a HOUSE
    // 'nav_default' label preset (mig 068/945 machinery), and a tenant's own scope='nav' nickname
    // still overrides both. href/report_key/routes untouched (display-only, mig-068 doctrine).
    { href: '/commcalc/commission-legs', label: 'Commission received over M1-M12', icon: '🧩', module: 'commissions', scopes: ['all'], tileOnly: true },
    // DM GATE — OWNER DIRECTIVE 2026-08-07, verbatim: "all flags need to be fed thru the dm, so yes
    // route it thru the dm and then visible to the scoped user." Flags now carries the SAME scope gate
    // its Chargebacks & Fraud sibling below has always had (admin 'all' + DM 'market'), so a flag
    // reaches a store/self-scoped user THROUGH their DM instead of straight off the raw list. Until
    // now Flags was the only review-queue row in this group with no `scopes`, and its only backstop
    // was the soft `commissions` REPORT-AREA gate — which an admin defeats the moment they tick
    // "Commission reports" for a store role, silently handing that role the un-reviewed queue.
    // Shape byte-identical to the chargebacks row: an EXACT per-function grant still lifts it, exactly
    // as it lifts chargebacks (that override is an admin's deliberate act, not the default posture).
    { href: '/commcalc/flags', label: 'Flags', icon: '🚩', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/chargebacks', label: 'Chargebacks & Fraud', icon: '🔻', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/accessory-flags', label: 'Accessory Flags', icon: '🔖', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/accessory-cost-audit', label: 'Accessory Cost Audit', icon: '🧾', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/expected-commission', label: 'Expected vs Earned', icon: '⏳', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/daily-commission', label: 'Daily Incentive', icon: '📅', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/training', label: 'Training Center', icon: '🎓', module: 'targets', tileOnly: true },
    { href: '/commcalc/discrepancy', label: 'Pay Discrepancy', icon: '⚠️', module: 'commissions', tileOnly: true },
    // Commission Discrepancy HUB (owner directive 2026-09-03, mig 947): one place for commission
    // NOT received across a period range + the per-row appeal workflow (filed/won/denied/written
    // off) + the /recovery open-claims chase list. Management scope (all/market) — it exposes the
    // org-wide unpaid ledger and appeal actions, same tier as its recon siblings above.
    { href: '/commcalc/commission-discrepancy', label: 'Commission Discrepancy', icon: '⚖️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // COMMISSION WITHHOLDING (owner ask 2026-10-06, index §55, mig 1060): the activations the
    // carrier took commission BACK on — what was taken, whether it came back in a later month, the
    // processor's own payment leg beside it, and the appeal state. Its home is this group because
    // the findings ARE flag rows (the registered CHARGEBACK type), so this is the queue's report
    // rather than a second store. Scopes are byte-identical to its Commission Discrepancy sibling,
    // so this changes what is REACHABLE and nothing about who may see it; the server additionally
    // refuses it to anyone without the carrier-commission grant (payout_audience).
    { href: '/commcalc/commission-withholding', label: 'Commission Withholding', icon: '🔙', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/imei-rebates', label: 'IMEI Rebates', icon: '🔁', module: 'commissions', tileOnly: true },
    // Vendor Rebate History (index §27, mig 1005) — what the carrier statement says it OWES, landed
    // per line. A LANDING view: it books nothing, so it is not gated like the money reports; it is
    // the sibling of IMEI Rebates above, which answers the PAID side from the feeds that prove payment.
    { href: '/commcalc/carrier-vs-pay', label: 'Carrier Earned vs Employee Paid', icon: '⚖️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/vendor-rebates', label: 'Vendor Rebate History', icon: '🧾', module: 'commissions', tileOnly: true },
    { href: '/commcalc/recovery', label: 'Appeal Recovery', icon: '💰', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/sales-recon', label: 'Sales Feed Recon', icon: '🔁', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/epay-fee-recon', label: 'ePay Fee Recon', icon: '🧾', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/imei-recon', label: 'IMEI Reconciliation', icon: '📲', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // The per-DEVICE side of the same reconciliation (index §65) — listed here beside the carrier
    // reconciliations as well as under Assets, because the claim is an inventory unit and the paid
    // side is the carrier statement, and the owner asked for it in both places.
    { href: '/commcalc/device-line-reimbursement', label: 'Reimbursement per Line', icon: '📱', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/device-line-reimbursement?view=transferred', label: 'Activated at Another Store', icon: '⇄', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // An entitlement is a COUNT OF MONTHS per store (index §68, owner instruction 2026-10-10): which
    // store-month inside a store's own term never arrived. Listed beside the carrier reconciliations
    // because the evidence is the carrier's own two records of the payment.
    { href: '/commcalc/mdf-entitlement-coverage', label: 'Subsidy Months Missing', icon: '📆', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/carrier-recon', label: 'Carrier Reconciliation', icon: '🔁', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // Agency (Master/Sub-Agent) console — config + billing, admin/owner scope only (NEEDS CORE for
    // agency-phase1). Intentionally NOT in REPORT_DIRECTORY: it is a config+invoicing surface, not a report.
    { href: '/commcalc/agency', label: 'Agency', icon: '🏢', module: 'commissions', scopes: ['all'], tileOnly: true },
  ]},
  // ── Commission Payout Plans ────────────────────────────────────────────────────────────────
  // ONE home for HOW reps get paid, per carrier. 'Overview' maps each enabled carrier to the engine
  // that actually pays it (Boost KPI-tier rates vs configurable Commission Plans / Payout Schedules).
  // Boost Rates is carrier-gated to Boost tenants (NAV_CARRIERS) so a Total-only tenant never sees the
  // hardcoded Boost tiers. Regroup is a ZERO-RBAC-CHANGE move — every item keeps its module + scopes.
  { group: 'Incentive Payout Plans', icon: '💵', module: 'commissions', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/incentive-payout-plans', label: 'Incentive Payout Plans Dashboard', icon: '💳', module: 'commissions', scopes: ['all', 'market'] },
    // FRONT DOOR (owner directive 2026-08-26): one guided place to set up the ENTIRE commission structure
    // in the UI — pick/create the plan, set activation + accessory payouts, choose the per-plan Activation
    // source, confirm accessory classification, assign reps, see the estimate. Composes/deep-links the
    // existing plan editor, accessory settings and coverage wizard — additive, nothing else changes.
    { href: '/commcalc/commission-structure', label: 'Employee Commission Structure', icon: '🧭', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/payout-plans', label: 'Overview', icon: '💳', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    // THE GUIDED WORKFLOW (owner directive 2026-11-01): which plan is active, what can replace it,
    // and creating the replacement — three steps instead of the full settings page. The settings page
    // stays, reached from here as "advanced"; index §COMMCALC-54.
    { href: '/commcalc/incentive-plan', label: 'Your Incentive Plan', icon: '🧭', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/commission-plans', label: 'Incentive Plans', icon: '🧮', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/management-incentive', label: 'Management Incentives', icon: '🏆', module: 'commissions', scopes: ['all'], tileOnly: true },
    // Daily incentive on the categories this business declares (mig 1072, index §74). Every rule is a
    // config row; the categories come from the closing metric catalog, never a list kept in the page.
    { href: '/commcalc/incentive-rules', label: 'Daily Incentive Rules', icon: '🎯', module: 'commissions', scopes: ['all'], tileOnly: true },
    // What one store-day actually pays, run through those rules (index §COMMCALC-78). The engine has
    // answered this since mig 1072 and nothing in the browser called it, so a rule could be declared
    // and its payout never seen. Same module and same scope as the rules it reads — a screen that
    // shows what a rule pays may not be reachable by anyone who cannot see the rule.
    { href: '/commcalc/daily-incentive', label: "What a Day Pays", icon: '💵', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/plan-installments', label: 'Multi‑Month Installments', icon: '🗓️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/payout-schedules', label: 'Payout Schedules', icon: '📆', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/settings', label: 'Boost Rates (KPI‑tier)', icon: '⚙️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/carrier-mapping', label: 'Carrier Mapping', icon: '📡', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/commission-category-map', label: 'Category → Bucket Map', icon: '🗺️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/ma-product-class', label: 'MA Product Name Classification', icon: '🏷️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/accessory-definition', label: 'Accessory Definition', icon: '🎧', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/commission-import', label: 'Import Wizard', icon: '🪄', module: 'commissions', scopes: ['all'], tileOnly: true },
  ]},
  { group: 'Targets & Coaching', icon: '🎯', module: 'targets', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/targets-coaching', label: 'Targets & Coaching Dashboard', icon: '📈', module: 'targets' },
    { href: '/commcalc/targets', label: 'Daily Targets', icon: '📈', module: 'targets', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/commcalc/financing', label: 'Financing', icon: '💳', module: 'commissions', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Autopay opportunity (owner 2026-08-12). Sits in Targets & Coaching, not Commissions: it states
    // revenue NOT collected and is a thing a rep is COACHED to fix, not a payout anyone is owed.
    { href: '/commcalc/atu-opportunity', label: 'Autopay Opportunity', icon: '🔁', module: 'targets', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/commcalc/targets/action-plan', label: 'Action Plan', icon: '✅', module: 'targets', scopes: ['all', 'market', 'store'], tileOnly: true },
    // The same page as the Management Overview row above (owner directive 2026-10-08: "this should be
    // under management review and targets and coaching"). One href, so RBAC and ⌘K see one report.
    { href: '/commcalc/peer-comparison', label: 'Peer Sales Comparison', icon: '🏁', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/targets/report-cards', label: 'Manager Report Cards', icon: '🗂️', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    // The same page as the Management Overview row above — one href, so RBAC and ⌘K see one report.
    { href: '/commcalc/spiff-impact', label: 'Spiff Impact', icon: '🎁', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    // The same page as the Management Overview row above — one href, so RBAC and ⌘K see one report.
    { href: '/commcalc/month-focus', label: "This Month's Focus", icon: '🧭', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    // The same page as the Management Overview row above — one href, so RBAC and ⌘K see one report.
    { href: '/commcalc/accessory-target-plan', label: 'Accessory Target Allocation', icon: '🎯', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/product-mix', label: 'Product Mix & Ports', icon: '📱', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/accessory-order-plan', label: 'Accessory Order Plan', icon: '📦', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/targets/accessories', label: 'Accessory Targets', icon: '🔖', module: 'targets', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/commcalc/targets/rep-map', label: 'Rep → Store Map', icon: '🗺️', module: 'targets', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/targets/settings', label: 'Target Settings', icon: '🎚️', module: 'targets', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/targets/my', label: 'My Targets', icon: '🙋', module: 'targets', tileOnly: true },
    { href: '/employee', label: 'Employee Dashboard', icon: '🧑‍💼', module: 'targets', tileOnly: true },
    // THE TILED LANDING (owner 2026-11-04, REP_LANDING) — where a rep and a store manager land when
    // they sign in. Registered here so it carries a page title and a hub tile like every other page;
    // reachability is NOT the module gate's to decide (canAccessPath admits it unconditionally, the
    // same as the password page), because it only ever shows a person their own things.
    { href: '/my', label: 'My Day', icon: '🙋‍♂️', module: 'targets', tileOnly: true },
    // The employee's own schedule (owner 2026-11-27) — the page the "My schedule" tile opens. Same
    // posture as the landing above: it shows a person only their OWN published shifts (the server
    // narrows them), so reachability is not the module gate's to decide.
    { href: '/my/schedule', label: 'My Schedule', icon: '📅', module: 'targets', tileOnly: true },
  ]},
  { group: 'Finance', icon: '💰', module: 'accounts', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/finance', label: 'Finance Dashboard', icon: '💼', module: 'accounts' },
    // STORE TAKEOVER EVALUATION (owner ask 2026-10-12, index COMMCALC-03) — the P&L of a store we
    // do not own yet, from its own uploaded MA feeds against OUR average store expenses with ITS
    // actual rent, plus the multi-line account sub-report. Scoped 'all' only: a prospect belongs to
    // nobody's market until a deal closes, and the figures are a company decision.
    // IN THE FINANCE GROUP at the owner's request ("create a tile in the finance dashboard",
    // 2026-10-12) — it builds a P&L, so Finance is where he looks for it. `module` stays
    // 'commissions' and `scopes` stays ['all'], so this regrouping is the ZERO-RBAC-CHANGE
    // operation this file's taxonomy note describes: a group is information architecture, and
    // canSeeItem gates on item.module, not on the group. Nobody gains or loses access. The Finance
    // group has NO saved tile layout, so its auto-derived dashboard picks this up as a real tile
    // item rather than the trailing 'More' catch-all, with no config row freezing that default.
    // RENAMED 2026-12-14 (OWNER DIRECTIVE, verbatim: *"Change the name store takeover module to
    // finance as that is mis represented"*) — "Store Takeover Evaluation" named the one occasion that
    // first called for it, not the work it does, which is a store's finances read from its own feeds.
    // NOT the bare word "Finance": this group is already called Finance and already holds a "Finance
    // Dashboard", and a group whose rows answer one name with two destinations is the duplicate this
    // file's taxonomy note forbids (the vitest in __tests__/nav-label-one-home.test.ts and
    // backend/harness_nav_label_one_home.py fail the build on it). ONLY the label moved: href, module
    // and scopes are byte-identical, so this is the same ZERO-RBAC-CHANGE operation as the regrouping
    // above — nobody gains or loses a page, on any tenant.
    { href: '/commcalc/store-takeover', label: 'Store Financial Evaluation', icon: '🏷️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/accounts', label: 'Dashboard', icon: '💼', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/trends', label: 'Trends', icon: '📊', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    // Financial Analysis + Cash Flow (finance roadmap Phases 2–5, 2026-09-02): charts/projections/
    // valuation hub (page rides the account_trends grant; the valuation section additionally its own
    // company_valuation grant) and the derived Cash Flow statement (stored snapshot since PR #179).
    { href: '/accounts/analysis', label: 'Financial Analysis', icon: '📊', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/cash-flow', label: 'Cash Flow', icon: '💧', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/pl', label: 'P&L Statement', icon: '📈', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/gp', label: 'Gross Profit', icon: '💰', module: 'commissions', tileOnly: true },
    { href: '/commcalc/expenses', label: 'Store Expenses', icon: '🏪', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/tax-collected', label: 'Tax Collected', icon: '🧾', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/balance-sheet', label: 'Balance Sheet', icon: '⚖️', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/inventory', label: 'Inventory Values', icon: '📦', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    // Device Purchases (owner directive 2026-09-11): what the distributor BILLED us in a period,
    // by company and by store. PURCHASES, deliberately not COGS — the page says so on itself.
    // Module + scopes are byte-identical to its Finance neighbours: ZERO RBAC change, no new grant.
    { href: '/accounts/device-purchases', label: 'Device Purchases', icon: '📱', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/device-payable', label: 'Device Payable as at a date', icon: '🧾', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/recon', label: 'Reconciliation', icon: '🔎', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/residual-per-sub', label: 'Residual per Subscriber', icon: '📉', module: 'accounts', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/journal', label: 'Journal', icon: '📒', module: 'accounts', scopes: ['all'], tileOnly: true },
    { href: '/accounts/companies', label: 'Companies', icon: '🏢', module: 'accounts', scopes: ['all'], tileOnly: true },
    // Franchise royalty, cost centers, profit centers (owner 2026-09-25, mig 1022, index §37). Module `royalty` —
    // the backend gates every endpoint with require_module('royalty'), and the module's vertical scope is DATA
    // (core.module_catalog.applies_to_vertical, mig 1020): the vertical nav gate hides these for a tenant whose
    // vertical the module does not apply to. Nothing here names a vertical.
    { href: '/accounts/royalty', label: 'Royalty Report', icon: '🧾', module: 'royalty', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/royalty/recon', label: 'Royalty vs Daily Sales', icon: '🔎', module: 'royalty', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/profit-centers', label: 'Profit Centers', icon: '🏬', module: 'royalty', scopes: ['all', 'market'], tileOnly: true },
    { href: '/accounts/cost-centers', label: 'Cost Centers', icon: '🗂️', module: 'royalty', scopes: ['all', 'market'], tileOnly: true },
  ]},
  { group: 'Assets', icon: '🏦', module: 'asset', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/assets', label: 'Assets Dashboard', icon: '📦', module: 'asset' },
    { href: '/commcalc/asset', label: 'Asset Ledger', icon: '📦', module: 'asset', tileOnly: true },
    // MA / VidaPay marketplace-purchase orders (mig 207). First-class nav entry per mod-asset NEEDS CORE
    // [asset-10] — was reachable only via a button on the VIP-styled landing. carrier-gated to Total in
    // NAV_CARRIERS (the one asset page that applies to luxelink/Total, and only to them).
    { href: '/commcalc/asset/marketplace-purchases', label: 'Marketplace Purchases', icon: '🛒', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/dashboard', label: 'Charges Dashboard', icon: '📊', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/owed-weekly', label: 'Weekly Owed-to-Distributor', icon: '📅', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/aging', label: 'Inventory Aging', icon: '⏳', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    // PHONES ON MY SHELF (owner 2026-11-27, §CORE-33.7) — the per-rep view of the same aging data,
    // narrowed server-side to the store the viewer is clocked into. Scoped to every tier INCLUDING
    // 'self', because the individual contributor is who it is for; the tile on /my opens it, and the
    // business type that sells no handsets hides it through its own nav_hidden row (mig 1136).
    { href: '/commcalc/asset/my-shelf', label: 'Phones on My Shelf', icon: '📦', module: 'asset', scopes: ['all', 'market', 'store', 'self'], tileOnly: true },
    { href: '/commcalc/asset/missing-phones', label: 'Missing Phones', icon: '📵', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/aging-rebate', label: 'Aging · Rebate Received', icon: '💵', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    // Per-DEVICE equipment reimbursement vs cost vs what the store charged (index §65, owner ask
    // 2026-10-09). Sits in Assets because the row IS an inventory unit, and is listed again under
    // Incentives beside the carrier reconciliations because the paid side is the carrier statement.
    { href: '/commcalc/device-line-reimbursement', label: 'Reimbursement per Line', icon: '📱', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    // The owner asked for the transferred phones as a report of their own (2026-10-09). A DEEP LINK
    // into the view above, not a second page: the derivation is one home, and two pages reading
    // the same two feeds would disagree the first time a verdict or the lag window changed (the
    // `/hr?tab=employees` precedent).
    { href: '/commcalc/device-line-reimbursement?view=transferred', label: 'Activated at Another Store', icon: '⇄', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/on-inventory', label: 'On-Inventory by Store', icon: '🏬', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/payables', label: 'Forecasting & Vendor Payables', icon: '📱', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    // CASH CALENDAR (owner ask 2026-11-09, index §PAYABLES-02) — expected money IN, money OWED out,
    // and the net position, day by day. Beside Vendor Payables deliberately: the OUT side IS that
    // report's figure, read through the one shared `owed_read.dated_owed`, so the two cannot
    // disagree. A tile rather than a sidebar row (owner's "cleaner look" ruling): a management
    // report nobody can find on the dashboard is a report nobody reads.
    { href: '/commcalc/cash-calendar', label: 'Cash Calendar', icon: '🗓️', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    // Processor Debits & Credits (owner directive 2026-09-04): the day × transaction-type ledger of
    // what the org's payment processor debited and credited on its account. Carrier-NEUTRAL by design
    // (every tenant has a processor; the NAME renders from the mig-953 report_term vocabulary) →
    // deliberately NOT in NAV_CARRIERS. NO `scopes` restriction, unlike its asset siblings: the
    // endpoint filters cells through the caller's store-span keyset, so a store-scoped manager sees
    // exactly their own stores' money and nothing else.
    { href: '/commcalc/processor-ledger', label: 'Processor Debits & Credits', icon: '📒', module: 'asset', tileOnly: true },
    { href: '/commcalc/asset/borrowed', label: 'Borrowed / Lending', icon: '🔁', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/lending', label: 'Asset Lending (PayGo)', icon: '📲', module: 'asset', scopes: ['all', 'market'], cap: 'asset_lending', tileOnly: true },
    { href: '/commcalc/asset/charges/rma', label: 'RMA', icon: '↩️', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/inventory-recon', label: 'Inventory Recon', icon: '🔎', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    // Purchase Orders (mig 301) — proposed PO → receiving → sold tally → unsold aging. First-class nav
    // entry per mod-asset NEEDS CORE [asset-11] (was reachable only via a button on /commcalc/asset).
    // Carrier-NEUTRAL by design (buying/receiving is universal) → deliberately NOT in NAV_CARRIERS.
    // scopes ['all','market'] mirrors every sibling asset item: the PO endpoints are ORG-scoped, not
    // store-scoped, so a store-scoped user would see other stores' POs. If store-level receiving is
    // wanted, mod-asset should store-scope the reads first and then file for the scope widening.
    { href: '/commcalc/asset/purchase-orders', label: 'Purchase Orders', icon: '📦', module: 'asset', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/asset/hotsheet-recon', label: 'Pricing Hotsheet', icon: '🏷️', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
  ]},
  { group: 'Distributors', icon: '🚚', module: 'vip', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/distributors', label: 'Distributors Dashboard', icon: '🏬', module: 'vip' },
    { href: '/commcalc/distributors', label: 'Distributors', icon: '🏬', module: 'vip', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/vip', label: 'Distributor · Invoices', icon: '🧾', module: 'vip', tileOnly: true },
    { href: '/commcalc/vip/paygo', label: 'Distributor · PayGo / Asset Lending', icon: '📲', module: 'vip', scopes: ['all', 'market'], cap: 'asset_lending', tileOnly: true },
    { href: '/commcalc/vip/sweep', label: 'Distributor · Sweep', icon: '🧹', module: 'vip', scopes: ['all'], tileOnly: true },
  ]},
  // Unified Approvals inbox (owner directive 2026-08-19) — cross-cutting, so its own group. Every
  // module's approval/intimation request surfaces here; approvers are managers (scope all/market/store).
  // Module 'storeops' gates it to workforce-entitled tenants (the pilot type is time-clock permissions).
  { group: 'Approvals', icon: '✅', module: 'storeops', items: [
    { href: '/approvals', label: 'Approvals', icon: '✅', module: 'storeops', scopes: ['all', 'market', 'store'] },
  ]},
  // Internal Chat (owner directive 2026-08-19) — everyone in the org can message; no extra nav scope
  // (the real gate is chat membership, enforced server-side). Module 'storeops' gates it to the
  // workforce entitlement so it shows wherever the people directory does.
  { group: 'Chat', icon: '💬', module: 'storeops', items: [
    { href: '/chat', label: 'Chat', icon: '💬', module: 'storeops', scopes: ['all', 'market', 'store', 'self'] },
  ]},
  // ── Phase W2 (owner directive 2026-09-01): the Workforce + Payroll TILED DASHBOARDS are now the
  // primary entry (each group's dashboard link FIRST); the per-page menu entries below stay as the
  // secondary path. Pure regrouping/relabeling — every item keeps its module + scopes, so this is a
  // ZERO-RBAC-CHANGE move (see the taxonomy note above). NOTHING here was deleted:
  // navModuleForPath/canAccessPath gate from the longest matching NAV href, so removing an item
  // (e.g. the scopes:['all'] payers row) would silently re-gate its whole subtree.
  // Phase W2.1 (owner feedback 2026-09-01, "cleaner look"): every page below that a /storeops hub
  // tile covers is `tileOnly` — the sidebar's DEFAULT render skips it, leaving essentially just the
  // Workforce Dashboard entry. NOTHING is deleted (longest-prefix gating, see above), search still
  // finds every page, and the 'Reports · …' directory copies still render. The Visits/Reviews rows
  // gained a hub tile ("Store Ops") in the same phase so they could be tileOnly too.
  { group: 'Workforce', icon: '👥', module: 'storeops', items: [
    { href: '/storeops', label: 'Workforce Dashboard', icon: '🏠', module: 'storeops' },
    { href: '/storeops/schedule', label: 'Schedule', icon: '📅', module: 'storeops', tileOnly: true },
    { href: '/storeops/timeoff', label: 'Time Off', icon: '🌴', module: 'storeops', tileOnly: true },
    { href: '/storeops/swaps', label: 'Shift Swaps', icon: '🔄', module: 'storeops', tileOnly: true },
    { href: '/storeops/shift-extensions', label: 'Shift Extensions', icon: '⏱️', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/storeops/hours-budget', label: 'Hours Budget', icon: '📊', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/storeops/timeclock-permissions', label: 'Time-clock Permissions', icon: '⏳', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/storeops/staffing', label: 'Staffing Heat Map', icon: '🔥', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/storeops/timeclock', label: 'Time Clock', icon: '⏱️', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/attendance', label: 'Attendance Exceptions', icon: '🚨', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    // Drop-off barcode rescue (index §STOREOPS-12, mig 1127). 'store' scope on purpose: the person
    // holding the unscanned package IS the store, and a tool only a district manager can open is a
    // tool that is not used at the counter.
    { href: '/storeops/dropoff-barcode', label: 'Drop-off Barcode Rescue', icon: '🏷️', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    // RENAMED from 'Accountability' (Phase W2) — same route, same module/scopes, label only.
    { href: '/storeops/accountability', label: 'Lateness %', icon: '🎓', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/employees', label: 'Employees', icon: '👥', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/team', label: 'My Team', icon: '🫂', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/storeops/visits', label: 'Store Visits', icon: '📝', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/visits/settings', label: 'Visit Checklist', icon: '🧾', module: 'storeops', scopes: ['all'], tileOnly: true },
    { href: '/storeops/visits/plan', label: 'DM Visit Plan', icon: '🗺️', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    { href: '/storeops/reviews', label: 'Google Reviews', icon: '⭐', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/storeops/reviews/config', label: 'Reviews Setup', icon: '⚙️', module: 'storeops', scopes: ['all'], tileOnly: true },
    { href: '/storeops/reports', label: 'Reports', icon: '📋', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    // /storeops/admin SPLIT (Phase W2): Store Setup + Employee Setup are the primary surfaces now;
    // the combined Admin page stays (backward compat — bookmarks/help docs) with a banner pointing
    // at the two. Same module + scopes on all three, so no role re-seeding.
    { href: '/storeops/setup/stores', label: 'Store Setup', icon: '🏬', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    // Employee Setup WORKFLOW (index §STOREOPS-14). Same module and scopes as the form it leads
    // into: it reads an employee's own setup state and nothing else, so anybody who may open the
    // form may read where it got to.
    { href: '/storeops/setup/employee-workflow', label: 'Employee Setup Workflow', icon: '🧭', module: 'storeops', scopes: ['all', 'market'], tileOnly: true, workflow: 'employee_setup', tile: 'Employee Setup Workflow', blurb: 'Six steps to a person being ready, ending with onboarding \u2014 leave it half-done and pick up where you left off.' },
    // SCHEDULING WORKFLOW (index §STOREOPS-15) — a tile of its OWN under Workforce (owner 2026-11-30),
    // not a card inside the Schedule tile. Same module + scopes as before: the move is placement only.
    { href: '/storeops/schedule-workflow', label: 'Scheduling Workflow', icon: '🧭', module: 'storeops', scopes: ['all', 'market'], tileOnly: true, workflow: 'schedule_week', tile: 'Scheduling Workflow', blurb: 'Five steps to a store\u2019s week being scheduled and the team told \u2014 leave it half-done and pick up where you left off.' },
    { href: '/storeops/setup/employees', label: 'Employee Setup', icon: '🧑‍🔧', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    // Insurance & Leases (owner directive 2026-09-05, migs 964-967): ONE insurance policy covering
    // MANY stores, its document + AI reading, and the lease/COI expiry notices. Same module +
    // scopes as Store Setup so no role re-seeding; the SERVER gate (store_lease.can_see_lease,
    // fail-closed) is the real protection — this row only decides who sees the tile.
    { href: '/storeops/setup/insurance', label: 'Insurance & Leases', icon: '🛡️', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    // tileOnly WITHOUT a tile of its own — deliberate (W2.1): this page is a backward-compat alias
    // whose two surfaces ARE the Store Setup + Employee Setup tiles, and its own banner points there.
    // Bookmarks, ⌘K search and direct links still reach it; a sidebar row would undo the cleanup.
    { href: '/storeops/admin', label: 'Admin (combined)', icon: '🛠️', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
  ]},
  { group: 'Payroll & HR', icon: '🧾', module: 'storeops', items: [
    // The Payroll tiled dashboard (Phase W2) — group's front door, FIRST on purpose. module
    // 'storeops' + ['all','market'] mirrors /storeops/payroll: the hub lists payroll surfaces, and
    // each destination keeps its own (sometimes stricter) gate — e.g. payers stays scopes:['all'].
    { href: '/payroll', label: 'Payroll Dashboard', icon: '🏠', module: 'storeops', scopes: ['all', 'market'] },
    // Owner 2026-10-02: *"make Employees & Pay its own menu item"* — the owner looked for it and found only
    // a TAB of /hr behind the "HR · Total Comp" tile. A DEEP-LINK entry (index §19.40): a door into /hr,
    // visible exactly when /hr is (canSeeItem delegates to the /hr entry below), so it carries /hr's module
    // + scopes verbatim and grants nothing new. Shown in the sidebar on purpose (not tileOnly).
    { href: '/hr?tab=employees', label: 'Employees & Pay', icon: '👥', module: 'hr', scopes: ['all', 'market'] },
    // Phase W2.1: everything below is tileOnly — covered by a /payroll hub tile (HR Communications
    // was ADDED to the Payroll Setup tile in the same phase so it could be hidden here too).
    { href: '/hr/people', label: 'People (add employees)', icon: '🧑‍💼', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    { href: '/hr/onboarding', label: 'Onboarding Checklist', icon: '🧩', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    { href: '/hr/compliance', label: 'Compliance', icon: '📋', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    { href: '/hr/employee-database', label: 'Employee Database', icon: '🗄️', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    // Employee Password Reset (owner 2026-10-14, index §CORE-09): *"provide a link to reset the password
    // for the employee login on payroll Dashboard … the admin should be able to assign a manual password"*.
    // module 'hr' + ['all','market'], byte-identical in shape to its Employee Database sibling above.
    // NOT tileOnly — OWNER REVERSAL 2026-10-19 (§CORE-09.6), his words: *"dont drop it from anywhere
    // jsut add a seaprate link under eh manage employee tile under Payroll & HR"*. It SHIPPED tileOnly on
    // 2026-10-14 (the "cleaner look" W2.1 ruling: the Manage Employees tile is its door), and he has now
    // asked for a visible side-menu row of its own IN ADDITION — so nothing was dropped: the hub tile keeps
    // all three doors, Employees & Pay keeps its §19.40 row, and Employee Database stays tileOnly because he
    // named one link, not two. A sidebar row grants NOTHING: same module + scopes as before, and the page
    // renders the shared AssignPasswordCard, whose server path (POST /core/users/set-password) gates
    // independently on _can_edit_setting(caller, 'security') — a per-role grant at
    // permissions.settings.security. An HR manager without that grant opens the page and is told so; the
    // same NAV-tier-mirrors-a-server-gate precedent as MGMT_ONLY below.
    { href: '/hr/employee-password', label: 'Employee Password Reset', icon: '🔑', module: 'hr', scopes: ['all', 'market'] },
    { href: '/hr/letters', label: 'HR Communications', icon: '✉️', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    { href: '/hr', label: 'HR · Total Comp', icon: '📊', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    { href: '/hr/payroll-expenses', label: 'Payroll Expenses', icon: '💼', module: 'hr', scopes: ['all', 'market'], tileOnly: true },
    // PAYROLL RUN WORKFLOW (index §STOREOPS-16) — MOVED HERE from the Workforce group (owner 2026-11-30:
    // *"make schduling and payroll workflos as a separate tiles under schdueling and payroll & hr
    // respectively"*). Running a pay period is payroll, so its row and its tile belong to this group; it sat
    // in Workforce and inside that hub's 'Schedule' tile, two clicks deep in a tile about next week's shifts.
    // module 'storeops' + ['all', 'market'] are BYTE-IDENTICAL to the row it replaces, so no role is
    // re-seeded and no permission surface moved with the tile.
    { href: '/storeops/payroll-workflow', label: 'Payroll Run Workflow', icon: '🧭', module: 'storeops', scopes: ['all', 'market'], tileOnly: true, workflow: 'payroll_run', tile: 'Payroll Run Workflow', blurb: 'Seven checks before a pay period can be run \u2014 punches, basis, exceptions, approvals, rates, the gate, then the run itself.' },
    { href: '/storeops/payroll', label: 'Payroll', icon: '💵', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
    // Weekly hours approval (mig 431, owner directive 2026-08-10). Scoped 'all' + 'market' + 'store':
    // the DM ('market') is the FIRST gate and must reach it, and a store manager standing in for an
    // absent DM sees only their own span anyway (the read is span-scoped server-side). Same shape as
    // its Payroll sibling, so it adds no permission surface an existing role did not already have.
    { href: '/storeops/payroll/approvals', label: 'Hours Approval', icon: '✅', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Clock variances (owner directive 2026-10-10, index §14z). Same scopes as its Hours Approval
    // sibling and for the same reason: the DM ('market') is who is ASKED to correct these, and from
    // the gate weekday a DM with uncorrected rows is confined to THIS page — so a scope that could
    // not reach it would be the lockout ★ NO LOCKOUT ★ (§22) exists to forbid. A store manager
    // standing in sees only their own span; the read is span-scoped server-side.
    { href: '/storeops/payroll/clock-variances', label: 'Clock Variances', icon: '⏱', module: 'storeops', scopes: ['all', 'market', 'store'], tileOnly: true },
    // Payer registry — admin-only config ('all'), like every other "who receives money" setting.
    { href: '/storeops/payroll/payers', label: 'Who Pays Payroll', icon: '🏦', module: 'storeops', scopes: ['all'], tileOnly: true },
    { href: '/storeops/payroll-tax', label: 'Payroll (Tax)', icon: '🧾', module: 'storeops', scopes: ['all', 'market'], tileOnly: true },
  ]},
  { group: 'Daily Closing', icon: '🔒', module: 'closing', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/daily-closing', label: 'Daily Closing Dashboard', icon: '🧾', module: 'closing' },
    { href: '/closing', label: 'Dashboard', icon: '🧾', module: 'closing', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/closing/submit', label: 'Submit Closing', icon: '➕', module: 'closing', tileOnly: true },
    { href: '/closing/verify', label: 'DM Verify', icon: '✅', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/management', label: 'Management Review', icon: '🛡️', module: 'closing', tileOnly: true },
    { href: '/closing/recon', label: 'Reconciliation', icon: '🔎', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/tender-recon', label: 'X-Tender Recon', icon: '🧾', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/tender-recon-3way', label: '3-Way Tender Recon', icon: '🧮', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/accessory-recon', label: 'Accessory Recon', icon: '🔖', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // mig 1102, index §CLOSING-02 — what each employee declared at closing vs what the sales feed
    // captured. Same module key and scope tiers as its recon siblings above.
    { href: '/closing/declared-vs-captured', label: 'Declared vs Captured', icon: '🔍', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/pickup', label: 'Cash Pickup', icon: '💵', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // Bill Payment Pickup (owner directive 2026-09-02, mig 942): "one more pick up for the bill
    // payment pickup and deposit menu, just under the cash pick up module, the same process same
    // wiring as the cash pick up" — same module key + scope tiers as its Cash Pickup sibling,
    // directly beneath it so both natural nav order and the default hub tiles keep them adjacent.
    { href: '/closing/billpay-pickup', label: 'Bill Payment Pickup', icon: '🧾', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/envelope-payout', label: 'Envelope Payouts', icon: '💸', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // Management Envelope Receipt (owner directive 2026-09-02; renamed from 'Envelope Report' 2026-10-01):
    // count each envelope's actual cash, comment,
    // mark short/over, assign a short envelope to the rep as a chargeback (existing ops_chargeback
    // machinery). Same scope tiers as DM Verify — DMs count envelopes for their span.
    { href: '/closing/envelope-report', label: 'Management Envelope Receipt', icon: '✉️', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/accountability', label: 'Cash Accountability Chain', icon: '🔗', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // CLOSING & CASH PICKUP STATUS (owner ask 2026-10-14): "which store did not submit closing and
    // which store got store cash picked ... which cash did not get [picked up]". Placed next to the
    // chain it is a view of — same module key and same scope tiers, because it reads the same
    // keyset-scoped endpoint and shows nothing the chain does not.
    { href: '/closing/closing-pickup-status', label: 'Closing & Cash Pickup Status', icon: '🔔', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/store-cash-on-hand', label: 'Store Cash on Hand', icon: '🏦', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // Management one-screen cash recon (owner 2026-09-02): "only market manager and above see it"
    // — the ENFORCEMENT is server-side (closing/billpay_pickup.can_see_cash_recon, the mig-434
    // pay-visibility posture, fail-closed 403). Nav scope tiers stay ['all','market'] because
    // DM-vs-market-manager is a ROLE distinction the scope vocabulary cannot express; a gated
    // role that opens the page sees the server's restriction message, never the data.
    { href: '/closing/cash-recon-management', label: 'Cash Recon (Management)', icon: '🧮', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // Card Settlement Recon (owner directive 2026-09-04): the declared closing card figures —
    // including the external credit machine — tallied against each processor's scraped daily
    // settlement totals. Server-side gate is the SAME market-manager-and-above rule as Cash Recon
    // (Management) (closing/billpay_pickup.can_see_cash_recon, fail-closed 403), so the nav scope
    // tiers match that sibling exactly; the page label is carrier-neutral (the tenant's own name
    // for the terminal comes from the mig-960 label preset, rendered inside the page).
    { href: '/closing/external-credit-recon', label: 'Card Settlement Recon', icon: '💳', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/expenses-report', label: 'Closing Expenses', icon: '📋', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // Bank Deposit (owner 2026-10-10) — the banking STEP, its own screen, sitting ABOVE both
    // recons because that is where it falls in the workflow: the DM takes the cash out of the
    // store, somebody banks it, and only then can a reconciliation ask whether the two agree.
    // Deliberately NOT between ePay Recon and Cash Deposit Recon: prove_deposit_recon_nav.mjs
    // locks those two as adjacent, and the two reconciliations belong together.
    // Same `module: 'closing'` key and scope tiers as the recons below it, so no role re-seeding
    // is needed: any role that already has the closing module sees it.
    // Cash Variance (owner ask 2026-10-10) — the assessment AFTER management recon, so it sits with
    // the recons rather than with the collection steps. Placed ABOVE Bank Deposit for the same reason
    // Bank Deposit is placed here: prove_deposit_recon_nav.mjs locks ePay Recon and Cash Deposit Recon
    // as adjacent, so nothing may be inserted between them.
    // Same `module: 'closing'` key and scope tiers as its siblings, so no role re-seeding is needed.
    { href: '/closing/cash-variance', label: 'Cash Variance', icon: '💵', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/bank-deposit', label: 'Bank Deposit', icon: '🏦', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/epay-recon', label: 'ePay Bank-Deposit Recon', icon: '🏦', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    // Cash Deposit Recon + Deposit Categories (mig 509) — nav entries per mod-retail-ops NEEDS CORE
    // 2026-08-05 (both pages were reachable only via direct links on the Closing dashboard / ePay recon).
    // Same `module: 'closing'` key + scope tiers as every sibling above, so NO role re-seeding is needed
    // ([[seeded-role-modules-forward-only]]): any role that already has the closing module sees them, and
    // neither href falls under a REPORT_TREES prefix (`/closing/recon` boundary-matches only itself), so
    // there is no extra report-area gate — identical gating to Closing Expenses / Expense Categories.
    { href: '/closing/deposit-recon', label: 'Cash Deposit Recon', icon: '💵', module: 'closing', scopes: ['all', 'market'], tileOnly: true },
    { href: '/closing/cash-config', label: 'Cash Setup', icon: '⚙️', module: 'closing', scopes: ['all'], tileOnly: true },
    { href: '/closing/tender-config', label: 'Tender Setup', icon: '🧾', module: 'closing', scopes: ['all'], tileOnly: true },
    { href: '/closing/expense-categories', label: 'Expense Categories', icon: '🗂️', module: 'closing', scopes: ['all'], tileOnly: true },
    { href: '/closing/deposit-categories', label: 'Deposit Categories', icon: '🗂️', module: 'closing', scopes: ['all'], tileOnly: true },
    { href: '/closing/envelope-config', label: 'Envelope Payout Setup', icon: '⚙️', module: 'closing', scopes: ['all'], tileOnly: true },
    { href: '/closing/imports', label: 'Auto-Import', icon: '🔄', module: 'closing', scopes: ['all'], tileOnly: true },
  ]},
  { group: 'Integrations & Imports', icon: '🔌', module: 'commissions', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/integrations-imports', label: 'Integrations & Imports Dashboard', icon: '🧩', module: 'commissions', scopes: ['all', 'market'] },
    // Front door: ONE page listing every connection/import surface with a carrier-neutral purpose, a live
    // status probe, and a 2-step wizard (owner 2026-08-27). The individual pages below stay reachable — this
    // hub deep-links to each — but this is where setup should start.
    // GETTING ONE REPORT EMAILED IN AND MEASURED, as a flow (§COMMCALC-07.8). The owner, 2026-12-03:
    // *"make these steps as a work flow … in the integrations and uploads … since there are a lot
    // of confusion in that module"*. The confusion is structural — this group is organised by
    // MECHANISM, so the six facts one report needs live on six screens and nothing says how far a
    // report got. `workflow` makes it a tile in THIS group (§CORE-58) and gives every step screen
    // Back and Next through the one workflow index (§CORE-54).
    { href: '/commcalc/email-feed-workflow', label: 'Emailed Report Workflow', icon: '🧭', module: 'commissions', scopes: ['all'], tileOnly: true, workflow: 'email_feed_setup', tile: 'Emailed Report Workflow', blurb: 'Seven steps to a report that arrives by email being measured every day \u2014 leave it half-done and pick up where you left off.' },
    // THE READING OF WHAT THOSE FEEDS DELIVERED (§COMMCALC-107). The workflow row above asks
    // "how far is this report's setup"; this one asks "what arrived, and can anybody see it" —
    // the question that had no surface at all until a tenant's KPI report landed daily into a
    // landing nothing reads and every health screen stayed green.
    { href: '/commcalc/report-arrivals', label: 'Report Arrivals', icon: '📥', module: 'commissions', scopes: ['all'], tile: 'Report Arrivals', blurb: 'Every report that arrived — by email, FTP, portal pull or by hand — and whether anything in the portal reads it yet.' },
    { href: '/commcalc/integrations', label: 'Integrations', icon: '🧩', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/connectors', label: 'Connectors', icon: '🔌', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/onboarding', label: 'Onboarding Wizard', icon: '🚀', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/implementation', label: 'Implementation Wizard', icon: '🧭', module: 'commissions', scopes: ['all'], tileOnly: true },
    // The NEW tenant onboarding flow (design 2026-09-20), stage 3 = commission-statement intake. Its own
    // path (not /commcalc/onboarding, which is the older questionnaire wizard); admin scope, tile only.
    { href: '/onboarding/intake', label: 'Onboarding — Commission Intake', icon: '📥', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/upload', label: 'Upload Files', icon: '📁', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/upload/wizard', label: 'Upload Wizard', icon: '🧭', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/carrier-comm-file', label: 'Carrier Comm File → Table', icon: '📑', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/ftp-imports', label: 'FTP Auto-Import', icon: '🔁', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/email-imports', label: 'Email & Portal Logins (2FA)', icon: '📨', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/per-store-downloads', label: 'Per-Store Report Download', icon: '🏧', module: 'commissions', scopes: ['all', 'market'], tileOnly: true },
    { href: '/commcalc/epay/sweep', label: 'Payment Processor Sync', icon: '🧹', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/dlar/sweep', label: 'Metrics Rep/Store Sync', icon: '🧹', module: 'commissions', scopes: ['all'], tileOnly: true },
  ]},
  { group: 'Mapping', icon: '🗺️', module: 'commissions', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/mapping', label: 'Mapping Dashboard', icon: '🗺️', module: 'commissions', scopes: ['all'] },
    { href: '/commcalc/mapping', label: 'All Mappings', icon: '🗂️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/store-match', label: 'Store Matching', icon: '🏬', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/column-mapping', label: 'Column Mapping', icon: '🧩', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/target-fields', label: 'Custom Target Fields', icon: '🧱', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/gp-category-map', label: 'GP Category Map', icon: '💰', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/item-mapping', label: 'Item / Model Mapping', icon: '🧩', module: 'commissions', scopes: ['all'], tileOnly: true },
    // Catalog Categories (migs 230/231) — the per-tenant category-override layer on top of the uploaded
    // product catalog; feeds catalog-driven accessory classification. Nav entry per mod-commission
    // NEEDS CORE (catalog-accessory-byod). Filed under Mapping, not Commissions: it is a mapping/config
    // surface like GP Category Map / Item Mapping, so it is also intentionally NOT in REPORT_DIRECTORY
    // (config pages are excluded) and has no report-area gate. Carrier-NEUTRAL — the page accepts BOTH
    // the house (product-ID) and TOTAL (UPC) catalog files, so it must NOT go in NAV_CARRIERS.
    { href: '/commcalc/catalog', label: 'Catalog Categories', icon: '🏷️', module: 'commissions', scopes: ['all'], tileOnly: true },
    { href: '/commcalc/rep-aliases', label: 'Rep Aliases', icon: '🔗', module: 'commissions', scopes: ['all'], tileOnly: true },
  ]},
  { group: 'Notify', icon: '🔔', module: 'notify', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/notify', label: 'Notify Dashboard', icon: '📤', module: 'notify' },
    { href: '/notify', label: 'Notify', icon: '📤', module: 'notify', tileOnly: true },
    { href: '/notify/report-recipients', label: 'Report Recipients', icon: '📬', module: 'notify', tileOnly: true },
    // The company's notification inbox (mig 1129, owner 2026-11-24, index §CORE-49). The data-feed
    // alerts that used to be mailed daily land here instead, one item per standing problem. Gated
    // server-side by the import-health entitlement, which is who already hears about broken feeds.
    { href: '/notify/notifications', label: 'Notifications', icon: '🔔', module: 'notify' },
  ]},
  { group: 'Helpdesk', icon: '🛟', module: 'helpdesk', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/helpdesk', label: 'Helpdesk Dashboard', icon: '🎫', module: 'helpdesk' },
    { href: '/helpdesk', label: 'Tickets', icon: '🎫', module: 'helpdesk', tileOnly: true },
    { href: '/helpdesk/new', label: 'Raise a Ticket', icon: '➕', module: 'helpdesk', tileOnly: true },
    { href: '/helpdesk/dashboard', label: 'Dashboard', icon: '📊', module: 'helpdesk', scopes: ['all', 'market', 'store'], tileOnly: true },
    { href: '/helpdesk/settings', label: 'Settings', icon: '⚙️', module: 'helpdesk', scopes: ['all'], tileOnly: true },
    { href: '/remediation', label: 'Auto-Remediation', icon: '🤖', module: 'helpdesk', scopes: ['all', 'market'], tileOnly: true },
  ]},
  // Tech Support (mig 715) — the HOUSE support team's cross-tenant console + per-page help docs. Gated on
  // module 'support' (NOT 'admin'): support agents need not be admins. The console's backend endpoints are
  // additionally house-gated + super-admin-only cross-tenant, so a tenant user granted the module still
  // can't read another tenant's cases.
  { group: 'Support', icon: '🧰', module: 'support', items: [
    // D2 hub entry (dashboard-builder Phase D2, owner spec 2026-09-01): the group's tiled
    // dashboard is the primary entry; every other item below is tileOnly (sidebar render-skip
    // only — NAV membership, gating, ⌘K search and the Reports directory copies are untouched,
    // exactly the W2.1 Workforce/Payroll precedent). scopes = the BROADEST tier of the group's
    // items (omitted when any item is unrestricted), so the hub link never widens RBAC.
    { href: '/hub/support', label: 'Support Dashboard', icon: '🎧', module: 'support', scopes: ['all', 'market'] },
    { href: '/admin/support', label: 'Support Console', icon: '🎧', module: 'support', scopes: ['all', 'market'], tileOnly: true },
    { href: '/admin/support/failures', label: 'Fleet Failure Triage', icon: '🩺', module: 'support', scopes: ['all', 'market'], tileOnly: true },
    { href: '/admin/support/fix-requests', label: 'Fix Requests', icon: '🛠️', module: 'support', scopes: ['all', 'market'], tileOnly: true },
    { href: '/admin/support/docs', label: 'Help Docs', icon: '📚', module: 'support', scopes: ['all'], tileOnly: true },
  ]},
  // Super Admin Toolbox (owner 2026-09-25, index §38) — "duplicate all the items which are needed by the
  // superadmin only into that toolbox under different tiles". Every item below is a COPY of a page that
  // keeps its own home (Configuration, Support, the /operator console) — nothing is moved, so a tenant
  // admin's menu is byte-identical. `platformOnly` keeps the whole group off every tenant surface; each
  // item's `tile` is the built-in tiling of /hub/super-admin-toolbox, re-arrangeable in the Dashboard
  // Designer (module key 'super-admin-toolbox'). Every page still gates itself server-side.
  // harness_super_admin_toolbox.py locks: each copy has a home elsewhere, each route exists, and every
  // NAV consumer dereferences navOffered / TENANT_NAV.
  { group: 'Super Admin Toolbox', icon: '🧪', module: 'admin', platformOnly: true, items: [
    { href: '/hub/super-admin-toolbox', label: 'Super Admin Toolbox', icon: '🧰', module: 'admin' },
    { href: '/admin/tenants', label: 'Companies (Tenants)', icon: '🏢', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    { href: '/operator/tenants', label: 'Tenant List & Sign-in', icon: '🛰️', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    { href: '/admin/business-types', label: 'Business Types', icon: '🧭', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    // Tenant Gates (owner 2026-11-10, index §CORE-37) — WHAT EACH COMPANY IS OFFERED: modules,
    // connectors and report kinds, with a posture per company and a new company starting gated. The
    // backend gate is _require_super_admin on every endpoint; module 'admin' keeps it off every
    // tenant menu, and it carries NO `scopes`, the same shape as its siblings here, so it adds no
    // new permission surface and needs no SEED_VERSION bump.
    { href: '/admin/tenant-gates', label: 'Tenant Gates', icon: '🚪', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    // Carrier Documents (index §39) — THE per-carrier list of documents a new tenant uploads at setup (house rows of the
    // report-kind registry). Platform-only page: its only home is this toolbox.
    { href: '/admin/carrier-documents', label: 'Carrier Documents', icon: '📑', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    // Onboarding & Integrations (index §39.4) — the PER-COMPANY companion to Carrier Documents: what each
    // company owes because of what it declared, ticked off, plus the integrations it will have (owner 2026-11-28).
    { href: '/admin/tenant-readiness', label: 'Onboarding & Integrations', icon: '🧾', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    { href: '/admin/tenant-settings', label: 'Pay Period & Work-Week', icon: '📅', module: 'admin', tileOnly: true, tile: 'Companies & Onboarding' },
    { href: '/admin/billing', label: 'Billing (Tenants)', icon: '💳', module: 'admin', tileOnly: true, tile: 'Billing & Pricing' },
    { href: '/admin/pricing', label: 'Pricing & Free Trial', icon: '🏷️', module: 'admin', tileOnly: true, tile: 'Billing & Pricing' },
    { href: '/admin/billing-usage', label: 'Billing Usage & Pricing', icon: '💳', module: 'admin', tileOnly: true, tile: 'Billing & Pricing' },
    { href: '/operator/billing', label: 'Tenant Billing Dashboard', icon: '🧾', module: 'admin', tileOnly: true, tile: 'Billing & Pricing' },
    { href: '/operator', label: 'Operator Console', icon: '🛰️', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/operator/operators', label: 'Platform Operators', icon: '🧑‍✈️', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/operator/audit', label: 'Operator Audit Trail', icon: '📜', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/operator/notices', label: 'Platform Notices', icon: '📣', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/admin/security', label: 'Security Settings', icon: '🛡️', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/admin/access-log', label: 'Access Log', icon: '🧭', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/admin/impersonation', label: 'Sign-in-as Audit', icon: '🕵️', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/admin/roles', label: 'Roles & Access', icon: '🔐', module: 'admin', tileOnly: true, tile: 'Operators & Security' },
    { href: '/admin/control-box', label: 'System Control Box', icon: '🛎️', module: 'admin', tileOnly: true, tile: 'Platform Health' },
    { href: '/admin/import-health', label: 'Import Health', icon: '📡', module: 'admin', tileOnly: true, tile: 'Platform Health' },
    { href: '/failures', label: 'Failure Logs', icon: '🩺', module: 'admin', tileOnly: true, tile: 'Platform Health' },
    { href: '/admin/fix-requests', label: 'Auto-Fix Pipeline', icon: '🛠️', module: 'admin', tileOnly: true, tile: 'Platform Health' },
    { href: '/admin/support', label: 'Support Console', icon: '🎧', module: 'support', scopes: ['all', 'market'], tileOnly: true, tile: 'Support' },
    { href: '/admin/support/failures', label: 'Fleet Failure Triage', icon: '🩺', module: 'support', scopes: ['all', 'market'], tileOnly: true, tile: 'Support' },
    { href: '/admin/support/fix-requests', label: 'Fix Requests', icon: '🛠️', module: 'support', scopes: ['all', 'market'], tileOnly: true, tile: 'Support' },
    { href: '/admin/support/docs', label: 'Help Docs', icon: '📚', module: 'support', scopes: ['all'], tileOnly: true, tile: 'Support' },
    { href: '/admin/dashboards', label: 'Dashboard Designer', icon: '🎛️', module: 'admin', tileOnly: true, tile: 'Platform Defaults' },
    { href: '/admin/menu', label: 'Menu Layout', icon: '🧭', module: 'admin', tileOnly: true, tile: 'Platform Defaults' },
    { href: '/admin/labels', label: 'Display Labels', icon: '🏷️', module: 'admin', tileOnly: true, tile: 'Platform Defaults' },
    { href: '/admin/kpi-metrics', label: 'KPI Definitions', icon: '🎯', module: 'admin', tileOnly: true, tile: 'Platform Defaults' },
    { href: '/admin/training', label: 'Walk-throughs', icon: '🎓', module: 'admin', tileOnly: true, tile: 'Platform Defaults' },
    { href: '/admin/whats-new', label: "What's New", icon: '✨', module: 'admin', tileOnly: true, tile: 'Platform Defaults' },
  ]},
  { group: 'Configuration', icon: '⚙️', module: 'admin', items: [
    { href: '/configurations', label: 'All Settings', icon: '⚙️', module: 'admin' },
    { href: '/admin/tenants', label: 'Companies (Tenants)', icon: '🏢', module: 'admin', platformOnly: true },
    // Business Types (index §35) — the platform super-admin edits what each kind of business sees (pages, modules,
    // closing-form inputs). The backend gate is _require_super_admin; module 'admin' keeps it off every tenant menu.
    { href: '/admin/business-types', label: 'Business Types', icon: '🧭', module: 'admin', platformOnly: true },
    // Tenant Gates (owner 2026-11-10) — the per-company gate board. platformOnly for the same reason
    // as /admin/business-types above: a tenant admin has no business reaching another tenant's gates.
    { href: '/admin/tenant-gates', label: 'Tenant Gates', icon: '🚪', module: 'admin', platformOnly: true },
    { href: '/admin/tenant-settings', label: 'Pay Period & Work-Week', icon: '📅', module: 'admin' },
    { href: '/admin/billing', label: 'Billing (Tenants)', icon: '💳', module: 'admin', platformOnly: true },
    // Pricing & Free Trial (mig 908) — where the PUBLIC price list and the trial length are set.
    // module 'admin' with NO `scopes`, byte-identical in shape to its /admin/billing sibling above:
    // an existing admin role already carries modules.admin, so this line adds no new permission
    // surface and needs no SEED_VERSION bump. The page itself is super-admin-only (it renders an
    // explainer for anyone else) and every endpoint behind it gates independently — the one
    // exception being the anonymous read-only feed the marketing site uses.
    { href: '/admin/pricing', label: 'Pricing & Free Trial', icon: '🏷️', module: 'admin', platformOnly: true },
    // KPI Definitions (owner 2026-09-25) — the platform-wide registry (commcalc.carrier_kpi_metric,
    // mig 060) that decides WHICH KPIs each tenant has. module 'admin' with NO `scopes`, the same
    // shape as its /admin/pricing and /admin/roles siblings: an existing admin role already carries
    // modules.admin, so this line adds NO new permission surface and needs no SEED_VERSION bump.
    // The endpoints behind it are the pre-existing org-scoped /commcalc/carrier-kpi-metrics trio.
    { href: '/admin/kpi-metrics', label: 'KPI Definitions', icon: '🎯', module: 'admin' },
    { href: '/admin/roles', label: 'Roles & Access', icon: '🔐', module: 'admin' },
    { href: '/admin/security', label: 'Security Settings', icon: '🛡️', module: 'admin' },
    { href: '/admin/access-log', label: 'Access Log', icon: '🧭', module: 'admin', platformOnly: true },
    // "Sign in as an employee" audit log + policy (mig 730, owner directive 2026-08-06). Tagged
    // module 'admin' with NO `scopes`, byte-identical in shape to its /admin/security sibling: an
    // existing admin role already carries modules.admin, so this nav line adds NO new permission
    // surface and needs no SEED_VERSION bump. The ABILITY to impersonate is a completely separate,
    // DEFAULT-DENY grant (`permissions.impersonate`, canImpersonate below) that nothing seeds; this
    // page is only where an admin reads the trail and tunes the session length. Every backend
    // endpoint behind it gates independently.
    { href: '/admin/impersonation', label: 'Sign-in-as Audit', icon: '🕵️', module: 'admin' },
    { href: '/admin/org', label: 'Org Structure', icon: '🌳', module: 'admin' },
    { href: '/admin/org-chart', label: 'Employee Org Chart', icon: '👥', module: 'admin' },
    { href: '/admin/labels', label: 'Display Labels', icon: '🏷️', module: 'admin' },
    { href: '/admin/menu', label: 'Menu Layout', icon: '🧭', module: 'admin' },
    // Dashboard Designer (dashboard-builder Phase D2) — the drag-and-drop tile-layout designer for
    // every module's /hub dashboard. module 'admin' + no `scopes`, byte-identical in shape to its
    // /admin/menu sibling: an existing admin role already carries modules.admin, so no new
    // permission surface, no SEED_VERSION bump. The PAGE additionally opens for holders of the
    // 'menu_layout' settings grant (they reach it by URL / ⌘K); the backend PUT /tile-layout gates
    // authoritatively either way (tile_layout.tile_write_gate).
    { href: '/admin/dashboards', label: 'Dashboard Designer', icon: '🎛️', module: 'admin' },
    { href: '/failures', label: 'Failure Logs', icon: '🩺', module: 'admin' },
    // Import Health (mig 717) — the universal import-freshness registry behind the admin login popup.
    // module 'admin' + no `scopes`, IDENTICAL to its Failure Logs sibling: an existing admin role already
    // carries modules.admin, so this adds no new permission surface and needs no SEED_VERSION bump.
    // Deliberately NOT in REPORT_DIRECTORY — it edits import schedules, and the directory excludes
    // config/entry surfaces by design (one line to add if the operator prefers it listed).
    { href: '/admin/import-health', label: 'Import Health', icon: '📡', module: 'admin' },
    { href: '/admin/training', label: 'Walk-throughs', icon: '🎓', module: 'admin' },
    { href: '/admin/whats-new', label: "What's New", icon: '✨', module: 'admin' },
    // Auto-Fix Pipeline board (mig 718) — the fix-request registry + AI token/$ accounting. Tagged
    // module 'admin' with NO `scopes`, byte-identical in shape to its /admin/tenants sibling: the PAGE
    // itself is super-admin-only (it renders an explainer for anyone else, and every backend endpoint
    // 403s a non-super-admin independently), so this nav line adds no new permission surface and needs
    // no SEED_VERSION bump for roles. Deliberately NOT a new module key: it is a platform surface, not
    // a billable tenant module.
    // System Control Box (owner directive 2026-09-05, migs 970-972) — the red/green board over every
    // subsystem the platform can actually check, plus the scheduled daily run. Tagged module 'admin'
    // with NO `scopes`, byte-identical in shape to its Auto-Fix Pipeline sibling below: the PAGE is
    // super-admin-only (every backend endpoint calls core.router._require_super_admin and 403s a
    // non-super-admin independently), so this nav line adds no new permission surface and needs no
    // SEED_VERSION bump. Not a new module key: it is a platform surface, not a billable tenant module.
    { href: '/admin/control-box', label: 'System Control Box', icon: '🛎️', module: 'admin', platformOnly: true },
    // Billing usage & pricing (owner directives 2026-09-05, migs 972-975) — per-tenant AI and
    // per-module usage, the plan x module pricing grid, and the itemized statement. module 'admin'
    // with NO `scopes`, same shape as its siblings: every backend endpoint calls
    // _require_super_admin and 403s independently, so this adds no permission surface.
    { href: '/admin/billing-usage', label: 'Billing Usage & Pricing', icon: '💳', module: 'admin', platformOnly: true },
    { href: '/admin/fix-requests', label: 'Auto-Fix Pipeline', icon: '🛠️', module: 'admin', platformOnly: true },
    // Platform Operator Console (owner directive 2026-09-05, migs 980/981) — "make a separate view
    // for the super admin". APPENDED, never restructured: this single line is the only change this
    // work makes to the NAV registry, so it cannot collide with concurrent edits elsewhere in this
    // file. Tagged module 'admin' with NO `scopes`, byte-identical in shape to its System Control Box
    // and Auto-Fix Pipeline siblings above: an existing admin role already carries modules.admin, so
    // this adds NO new permission surface and needs no SEED_VERSION bump.
    //
    // The CONSOLE ITSELF is not gated by this line. /operator lives in its own route group with its
    // own shell, and asks the SERVER who it is talking to (`GET /core/operator/me` →
    // core.router._require_super_admin, unioned with the core.platform_operator registry). A tenant
    // admin who reaches it by URL gets a plain explanation and a way back, never a half-console; every
    // endpoint behind it 403s independently. This line only puts the door where an operator will
    // find it while the two personas still share one menu.
    { href: '/operator', label: 'Operator Console', icon: '🛰️', module: 'admin', platformOnly: true },
  ]},
  // Reports LAST (owner directive 2026-08-10) — the Report Center directory sits at the foot of the
  // sidebar, immediately above the per-category report groups applyNavLayout() appends after it.
  { group: 'Reports', icon: '📑', module: 'targets', items: [
    { href: '/reports', label: 'Report Center', icon: '📊', module: 'targets' },
  ]},
]

// Per-item override: `group` = the item's PRIMARY group (a MOVE); `also` = ADDITIONAL groups the SAME
// item also appears in (DUPLICATE links to the same href — never a second permission surface); `hidden`
// removes it everywhere. `groups` = admin-created group names that may have no items yet (kept so the
// designer can show an empty group); the sidebar ignores empty groups. BACKWARD-COMPATIBLE: a legacy
// layout carrying only `{group?, hidden?}` behaves exactly as before (`also`/`groups` absent → no-op).
// `hideReportsDirectory` (optional, per-tenant) suppresses the built-in Reports directory (below) for a
// tenant that doesn't want the duplicate categorized copies. Default OFF (every tenant gets the directory).
// It flows through the existing nav-layout JSON; wiring a designer toggle for it is an optional follow-up.
export type NavLayout = {
  // `sub` nests the item under a named sub-category within its group. Empty/absent ⇒ loose, as today.
  items?: Record<string, { group?: string; sub?: string; hidden?: boolean; also?: string[] }>
  groups?: string[]
  // Explicit drag-and-drop ordering. Each is OPTIONAL and ADDITIVE: anything a list does not name keeps
  // its natural (code-default) position, after the named entries. All three absent ⇒ applyNavLayout
  // returns exactly what it returned before sub-categories existed.
  groupOrder?: string[]                     // sidebar order of groups
  subOrder?: Record<string, string[]>       // group  → order of its sub-category names
  itemOrder?: Record<string, string[]>      // group  → order of its item hrefs
  hideReportsDirectory?: boolean
}

// ── Reports directory (OWNER DIRECTIVE 2026-07-17) ────────────────────────────────────────────────
// Every report/list/dashboard surface ALSO appears — as a DUPLICATE entry — under a categorized
// "Reports · <Category>" area, WITHOUT leaving its own module group. This is a CODE-LEVEL DEFAULT
// (no per-tenant rows, no migration): applyNavLayout injects each surviving report item into its
// category, reusing the SAME NavItem object AFTER access filtering, so every copy is byte-identically
// RBAC/carrier/entitlement-gated (never a second permission surface). A tenant whose role lacks module X
// therefore sees NO X entry in Reports either; a tenant admin can still hide/move any item on /admin/menu
// (a hide removes it from Reports too), or suppress the whole area via `hideReportsDirectory`.
// ONLY analytical reports + operational lists/dashboards are listed here — pure config/mapping/import/
// settings/entry pages are intentionally EXCLUDED (they are inputs, not reports; same exemption as
// RULES FOUR/FIVE). Category ORDER below is the sidebar order (categories render after the module groups).
export const REPORT_CATEGORIES: { key: string; label: string; icon: string }[] = [
  { key: 'sales',    label: 'Reports · Sales',                 icon: '📈' },
  { key: 'comm',     label: 'Reports · Commissions & Pay',     icon: '💱' },
  { key: 'targets',  label: 'Reports · Targets & Coaching',    icon: '🎯' },
  { key: 'assets',   label: 'Reports · Assets & Inventory',    icon: '🏦' },
  { key: 'finance',  label: 'Reports · Finance & Accounting',  icon: '💰' },
  { key: 'payroll',  label: 'Reports · Payroll & HR',          icon: '🧾' },
  { key: 'ops',      label: 'Reports · Store Operations',      icon: '🏪' },
  { key: 'admin',    label: 'Reports · Admin & System',        icon: '⚙️' },
]
// href → category KEY. Ordered by category (drives intra-area order). A duplicate is only rendered when
// the SAME href survives access filtering in a module group, so this map never widens visibility.
export const REPORT_DIRECTORY: [string, string][] = [
  // Sales
  ['/commcalc/sales-report', 'sales'], ['/commcalc/custom-report', 'sales'],
  ['/commcalc/sales-comparison', 'sales'], ['/commcalc/zero-sales', 'sales'],
  ['/commcalc/peer-comparison', 'sales'],
  ['/commcalc/targets/report-cards', 'sales'],
  ['/commcalc/spiff-impact', 'comm'],
  ['/commcalc/weekly-review', 'comm'],
  ['/commcalc/month-review', 'comm'],
  ['/commcalc/month-focus', 'comm'],
  ['/commcalc/trade-in-returns', 'assets'],
  ['/commcalc/accessory-target-plan', 'targets'],
  ['/commcalc/product-mix', 'sales'],
  ['/commcalc/accessory-order-plan', 'sales'],
  ['/commcalc/store-takeover', 'comm'],
  ['/commcalc/device-line-reimbursement', 'assets'],
  ['/commcalc/device-line-reimbursement?view=transferred', 'assets'],
  ['/commcalc/mdf-entitlement-coverage', 'comm'],
  ['/commcalc/sales-analyzer', 'sales'], ['/commcalc/sales-recon', 'sales'],
  ['/commcalc/bill-payments', 'sales'],
  ['/crm/reports', 'sales'],
  // Receivables — the two reports the Terms tender and the wholesale W-9 imply (§POS-19).
  ['/pos/open-balances', 'sales'], ['/pos/w9-status', 'sales'],
  // Commissions & Pay
  ['/commcalc', 'comm'], ['/commcalc/exec', 'comm'], ['/commcalc/exec/mtd', 'comm'], ['/commcalc/activations', 'comm'], ['/commcalc/schematic', 'comm'], ['/commcalc/onboarding', 'comm'],
  ['/commcalc/reports', 'comm'], ['/commcalc/comp-trend', 'comm'], ['/commcalc/commission-ledger', 'comm'],
  ['/commcalc/ma-commission', 'comm'], ['/commcalc/ma-overview-recon', 'comm'], ['/commcalc/financing', 'comm'],
  ['/commcalc/commission-legs', 'comm'],
  ['/commcalc/device-history', 'comm'], ['/commcalc/whatif', 'comm'],
  ['/commcalc/discrepancy', 'comm'], ['/commcalc/commission-discrepancy', 'comm'], ['/commcalc/carrier-vs-pay', 'comm'],
  ['/commcalc/commission-withholding', 'comm'],
  ['/commcalc/recovery', 'comm'], ['/commcalc/flags', 'comm'],
  ['/commcalc/epay-fee-recon', 'comm'],
  ['/commcalc/chargebacks', 'comm'], ['/commcalc/accessory-flags', 'comm'],
  ['/commcalc/accessory-cost-audit', 'comm'], ['/commcalc/accessory-definition', 'comm'],
  ['/commcalc/expected-commission', 'comm'], ['/commcalc/daily-commission', 'comm'],
  // Targets & Coaching
  ['/commcalc/targets', 'targets'], ['/commcalc/targets/action-plan', 'targets'],
  ['/commcalc/atu-opportunity', 'targets'],
  ['/commcalc/targets/accessories', 'targets'], ['/commcalc/targets/my', 'targets'],
  ['/commcalc/kpi', 'targets'], ['/commcalc/kpi-failing', 'targets'], ['/commcalc/dlar-vs-platform', 'targets'], ['/commcalc/productivity', 'targets'], ['/commcalc/coaching', 'targets'],
  // Assets & Inventory (incl. Distributors/VIP consignment)
  ['/commcalc/asset', 'assets'], ['/commcalc/asset/dashboard', 'assets'], ['/commcalc/asset/owed-weekly', 'assets'],
  ['/commcalc/asset/aging', 'assets'], ['/commcalc/asset/missing-phones', 'assets'],
  ['/commcalc/asset/aging-rebate', 'assets'], ['/commcalc/asset/on-inventory', 'assets'],
  ['/commcalc/asset/borrowed', 'assets'], ['/commcalc/asset/lending', 'assets'],
  ['/commcalc/asset/charges/rma', 'assets'], ['/commcalc/asset/inventory-recon', 'assets'],
  ['/commcalc/asset/hotsheet-recon', 'assets'], ['/commcalc/asset/marketplace-purchases', 'assets'],
  ['/commcalc/payables', 'assets'], ['/commcalc/processor-ledger', 'assets'],
  ['/commcalc/cash-calendar', 'assets'],
  ['/commcalc/distributors', 'assets'], ['/commcalc/vip', 'assets'], ['/commcalc/vip/paygo', 'assets'],
  // Finance & Accounting
  ['/accounts', 'finance'], ['/accounts/trends', 'finance'], ['/accounts/pl', 'finance'],
  ['/accounts/analysis', 'finance'], ['/accounts/cash-flow', 'finance'],
  ['/accounts/balance-sheet', 'finance'], ['/accounts/inventory', 'finance'], ['/accounts/recon', 'finance'],
  ['/accounts/residual-per-sub', 'finance'], ['/accounts/journal', 'finance'],
  ['/accounts/liabilities-due', 'finance'],
  ['/accounts/device-purchases', 'finance'],
  ['/accounts/device-payable', 'finance'],
  ['/accounts/royalty', 'finance'], ['/accounts/royalty/recon', 'finance'],
  ['/accounts/profit-centers', 'finance'], ['/accounts/cost-centers', 'finance'],
  ['/commcalc/gp', 'finance'], ['/commcalc/expenses', 'finance'], ['/commcalc/tax-collected', 'finance'],
  // Payroll & HR
  ['/hr', 'payroll'], ['/hr/people', 'payroll'], ['/hr/onboarding', 'payroll'], ['/hr/compliance', 'payroll'],
  ['/hr/payroll-expenses', 'payroll'], ['/storeops/payroll', 'payroll'], ['/storeops/payroll-tax', 'payroll'],
  ['/admin/org-chart', 'payroll'],
  // Store Operations (workforce + daily closing)
  ['/storeops', 'ops'], ['/storeops/schedule', 'ops'], ['/storeops/timeoff', 'ops'], ['/storeops/swaps', 'ops'],
  ['/storeops/shift-extensions', 'ops'], ['/storeops/timeclock-permissions', 'ops'], ['/storeops/hours-budget', 'ops'], ['/storeops/timeclock', 'ops'],
  ['/storeops/attendance', 'ops'], ['/storeops/dropoff-barcode', 'ops'],
  ['/storeops/setup/employee-workflow', 'ops'],
  ['/storeops/schedule-workflow', 'ops'],
  ['/storeops/payroll-workflow', 'ops'],
  ['/storeops/employees', 'ops'], ['/storeops/team', 'ops'], ['/storeops/visits', 'ops'], ['/storeops/reports', 'ops'],
  ['/storeops/visits/plan', 'ops'],
  ['/closing', 'ops'], ['/closing/verify', 'ops'], ['/closing/management', 'ops'], ['/closing/recon', 'ops'],
  ['/closing/tender-recon', 'ops'], ['/closing/tender-recon-3way', 'ops'], ['/closing/accessory-recon', 'ops'],
  ['/closing/declared-vs-captured', 'ops'],
  ['/closing/pickup', 'ops'], ['/closing/billpay-pickup', 'ops'],
  ['/closing/closing-pickup-status', 'ops'],
  ['/closing/cash-recon-management', 'ops'], ['/closing/epay-recon', 'ops'],
  ['/closing/envelope-report', 'ops'],
  ['/closing/external-credit-recon', 'ops'],
  // Admin & System
  ['/failures', 'admin'], ['/helpdesk', 'admin'], ['/helpdesk/dashboard', 'admin'], ['/remediation', 'admin'],
  ['/admin/tenants', 'admin'],
  // The fix-request board IS a report surface (status board + rollup tile + full ReportShell export set),
  // so it belongs in the directory — same treatment as its super-admin-only sibling /admin/tenants, and
  // unlike the pure config surfaces (Import Health, Roles & Access), which are deliberately excluded.
  // NOTE: do not name those config hrefs literally here — prove_import_health_nav.mjs asserts the
  // directory block does not CONTAIN that string, and a mention in a comment would trip it.
  ['/admin/fix-requests', 'admin'],
  // WHAT ARRIVED, AND CAN ANYBODY READ IT (§COMMCALC-107). A report, not a config surface: it
  // narrows with the standard bar, exports and sends like every other report, and states a
  // measured verdict per row. The feed CONFIG screens stay out of the directory, as the note
  // above says; this one is the reading of what those feeds delivered.
  ['/commcalc/report-arrivals', 'admin'],
]
const REPORT_CATEGORY_LABEL: Record<string, string> = Object.fromEntries(REPORT_CATEGORIES.map(c => [c.key, c.label]))

// WHICH ICON DOES A GROUP HAVE — the one home (index §CORE-14.5, owner ask 2026-10-21: the group
// headings "needs to be in bolder and with different colors and favicon"). Derived from the
// declarations above, never a second list: a NAV group declares `icon`, a report category declares
// `icon`, and a group a TENANT created at /admin/menu has no declaration at all, so it takes the
// fallback rather than rendering a ragged header with no icon where its neighbours have one. The
// sidebar reads this through applyNavLayout's returned `icon` and spells no icon of its own.
export const GROUP_ICON_FALLBACK = '📁'
const GROUP_ICON: Record<string, string> = {
  ...Object.fromEntries(NAV.filter(g => g.icon).map(g => [g.group, g.icon as string])),
  ...Object.fromEntries(REPORT_CATEGORIES.map(c => [c.label, c.icon])),
}
export function groupIcon(group: string): string { return GROUP_ICON[group] || GROUP_ICON_FALLBACK }

// IS THIS GROUP ONE OF THE DERIVED REPORT-DIRECTORY CATEGORIES? — the one home (§CORE-56).
// `applyNavLayout` duplicates the SAME NavItem objects into these categories, so a surface that
// walks the arranged groups sees every report page twice: once in its module group and once here.
// The sidebar wants that (the directory is a second way to find a report); a surface that draws ONE
// card per module does not, or every report would get a duplicate module tile. Both now ask this
// rather than keeping a private `new Set(REPORT_CATEGORIES.map(c => c.label))` — the platform layout
// had exactly that copy, which is one rename away from disagreeing with the declaration above.
const REPORT_CATEGORY_NAMES = new Set(REPORT_CATEGORIES.map(c => c.label))
export function isReportCategoryGroup(group: string): boolean {
  return REPORT_CATEGORY_NAMES.has(group)
}

// Apply a per-org sidebar layout (admin config) ON TOP of the already-filtered groups: move an item to
// a different group, DUPLICATE it into additional groups (`also`), or hide it. Items with no override
// keep their built-in group. Default group order is preserved; a brand-new group name lands at the end.
// A DUPLICATE reuses the SAME NavItem object — and applyNavLayout runs AFTER access filtering, so an item
// only exists here if it passed canSeeItem/carrierOK/capOK, meaning every copy is identically RBAC-gated.
// Returns groups ready to render. Empty groups (a created group with no items) are dropped from the
// sidebar; `layout.groups` is intentionally ignored here (it exists only for the designer's persistence).
export function applyNavLayout(groups: NavGroup[], layout?: NavLayout): NavGroup[] {
  const ov = layout?.items
  const moduleByGroup: Record<string, string> = {}
  const defaultOrder: string[] = []
  groups.forEach(g => { if (!(g.group in moduleByGroup)) { moduleByGroup[g.group] = g.module; defaultOrder.push(g.group) } })
  const targets: { group: string; it: NavItem }[] = []
  // Global (group|href) dedup so no href renders twice in one group — protects the built-in Reports
  // directory from ever double-placing an item a tenant already duplicated there via `also`.
  const placedGH = new Set<string>()
  const push = (group: string, it: NavItem) => {
    const k = group + '|' + it.href
    if (placedGH.has(k)) return
    placedGH.add(k); targets.push({ group, it })
  }
  const surviving = new Map<string, NavItem>()   // href → item that passed access filtering (for the directory)
  for (const g of groups) for (const it of g.items) {
    const o = ov?.[it.href]
    if (o?.hidden) continue
    surviving.set(it.href, it)
    const primary = (o?.group && o.group.trim()) || g.group
    push(primary, it)
    // Additional placements (duplicates). Dedup within one item so the same href never renders twice in
    // one group (React-key + visual dup), and never re-adds its own primary group.
    if (o?.also && o.also.length) {
      for (const a of o.also) { const ag = (a || '').trim(); if (ag) push(ag, it) }
    }
  }
  // Built-in Reports directory (code-level default, EVERY tenant unless opted out). Each surviving report
  // href is duplicated into its category — SAME object, so identical gating. Iterated in REPORT_DIRECTORY
  // order (grouped by category) so categories appear in REPORT_CATEGORIES order after the module groups.
  if (!layout?.hideReportsDirectory) {
    for (const [href, catKey] of REPORT_DIRECTORY) {
      const it = surviving.get(href)
      const cat = REPORT_CATEGORY_LABEL[catKey]
      if (it && cat) { moduleByGroup[cat] = moduleByGroup[cat] || it.module; push(cat, it) }
    }
  }
  const seen = new Set<string>(); const order: string[] = []
  defaultOrder.forEach(g => { if (targets.some(t => t.group === g)) { order.push(g); seen.add(g) } })
  targets.forEach(t => { if (!seen.has(t.group)) { order.push(t.group); seen.add(t.group) } })
  // Stable "listed first, in the listed order; everything else keeps its natural order after them".
  // Used for groups, sub-names and items alike. An EMPTY/absent list returns the input untouched, which
  // is what keeps the no-layout path byte-identical to the pre-sub-category behaviour.
  const rank = <T,>(arr: T[], want: string[] | undefined, key: (t: T) => string): T[] => {
    if (!want || !want.length) return arr
    const nat = new Map(arr.map((t, i) => [key(t), i]))
    return [...arr].sort((a, b) => {
      const ia = want.indexOf(key(a)), ib = want.indexOf(key(b))
      if (ia === -1 && ib === -1) return (nat.get(key(a)) ?? 0) - (nat.get(key(b)) ?? 0)
      if (ia === -1) return 1
      if (ib === -1) return -1
      return ia - ib
    })
  }
  const ordered = rank(order, layout?.groupOrder, g => g)
  return ordered.map(group => {
    const items = rank(targets.filter(t => t.group === group).map(t => t.it), layout?.itemOrder?.[group], it => it.href)
    // Sub-categories. An item nests when ITS OWN override names a `sub`; a sub therefore cannot capture
    // an item the admin never assigned, and an unknown/stale sub name simply reappears as its own
    // sub-category rather than swallowing the item. `items` above is left complete on purpose.
    const subOf = new Map<string, string>()
    for (const it of items) { const s = (ov?.[it.href]?.sub || '').trim(); if (s) subOf.set(it.href, s) }
    let subs: NavSub[] | undefined
    if (subOf.size) {
      const names: string[] = []
      for (const it of items) { const s = subOf.get(it.href); if (s && !names.includes(s)) names.push(s) }
      subs = rank(names, layout?.subOrder?.[group], n => n)
        .map(name => ({ name, items: items.filter(it => subOf.get(it.href) === name) }))
    }
    return {
      group,
      module: moduleByGroup[group] || (targets.find(t => t.group === group)?.it.module || ''),
      // The group's icon is REBUILT from its one home rather than carried off the input object: this
      // function keys everything by group NAME, so an item moved into another group, a tenant-created
      // group and a Reports category all resolve the same way.
      icon: groupIcon(group),
      items,
      // Spread so the key is ABSENT (not `undefined`) when the group has no sub-categories — the
      // returned object stays shape-identical to the old one for every untouched tenant.
      ...(subs ? { subs } : {}),
    }
  }).filter(g => g.items.length > 0)
}

export function moduleForPath(path: string): string {
  if (path.startsWith('/reports')) return 'targets'
  if (path.startsWith('/admin/support')) return 'support'   // tech-support console (mig 715), gated on 'support' not 'admin'
  if (path.startsWith('/admin')) return 'admin'
  if (path.startsWith('/configurations')) return 'admin'
  if (path.startsWith('/employee')) return 'targets'
  if (path.startsWith('/storeops')) return 'storeops'
  if (path.startsWith('/hr')) return 'hr'
  if (path.startsWith('/closing')) return 'closing'
  if (path.startsWith('/accounts')) return 'accounts'
  if (path.startsWith('/notify')) return 'notify'
  if (path.startsWith('/helpdesk')) return 'helpdesk'
  if (path.startsWith('/crm')) return 'crm'
  if (path.startsWith('/marketing')) return 'marketing'
  if (path.startsWith('/supply')) return 'supply_ordering'
  if (path.startsWith('/remediation')) return 'helpdesk'
  if (path.startsWith('/commcalc/targets')) return 'targets'
  if (path.startsWith('/commcalc/asset')) return 'asset'
  if (path.startsWith('/commcalc/vip')) return 'vip'
  if (path.startsWith('/commcalc')) return 'commissions'
  return 'commissions'
}

// The module that GOVERNS a path = the nav item whose href is the longest boundary-matched prefix
// (exact wins). This is the SAME source the sidebar gates on (canSeeItem keys off item.module), so the
// guard (canAccessPath) and the sidebar can never disagree about which module a page belongs to.
// Some items are placed in an information-architecture group whose URL prefix implies a DIFFERENT
// module than the item's real one (e.g. `/commcalc/payables` is an Asset feature, `/commcalc/distributors`
// a Distributor/vip feature, `/commcalc/asset/hotsheet-recon` a Commissions pricing page). Path-prefix
// derivation (moduleForPath) got those wrong, so a tab the sidebar SHOWED under module X was gated by
// the guard under module Y → clicking it failed canAccessPath and bounced to the dashboard. Returns null
// for paths no nav item governs (deep sub-pages of a module whose root isn't itself a nav href) → the
// caller falls back to moduleForPath.
export function navModuleForPath(path: string): string | null {
  let best: string | null = null, bestLen = -1
  for (const g of NAV) {
    for (const it of g.items) {
      if ((path === it.href || path.startsWith(it.href + '/')) && it.href.length > bestLen) {
        best = it.module; bestLen = it.href.length
      }
    }
  }
  return best
}

// A super-admin (role-management rights) implicitly has EVERY module. This keeps newly
// added modules (e.g. Accounts, added after the roles were seeded) visible to admins
// without re-seeding each role's permissions JSONB. Non-admin roles still need the flag.
export function isSuperAdmin(perms: Permissions): boolean {
  return !!perms?.modules?.admin
}

// MAY THIS VIEWER OPEN THE WEEKLY PERFORMANCE REVIEW? Frontend MIRROR of backend
// `commcalc/weekly_review.review_access` — KEEP IN SYNC. Owner 2026-11-16: "allow access only for
// the admins". Owner 2026-11-30: "Weekly Performance Review needs access by regional manager in
// cellfonzrus". Both hold, because they answer different questions:
//
//   · an administrator (the `admin` module, which is what `isSuperAdmin` reads, or a platform
//     super-admin) opens every market's pack, the config and the stored run;
//   · a manager at market level or wider opens the consolidated company pack and ONE pack per
//     market they are ASSIGNED to manage, and
//     the server bounds that by explicit `storeops.org_managers` rows — so this function cannot be
//     the whole answer and does not pretend to be: it decides what is OFFERED, and a manager with no
//     assignment opens the page and is told, in words, which assignment is missing.
//   · a per-role grant for this page decides either way, before the scope tier, as it does for every
//     other function on /admin/roles — except for a super-admin, who is never locked out.
//
// THE ONE PLACE THIS MIRROR CANNOT FOLLOW THE SERVER, stated rather than glossed (security pass
// 2026-11-30, F5): `isSuperAdmin` reads `perms.modules.admin`, which is a per-tenant grant. The
// PLATFORM super-admin is a different fact — `user.super_admin`, read by `isPlatformAdmin` — and
// `canSeeItem` is handed only `perms`, so this function cannot see it. The server answers the
// platform flag FIRST precisely so no stored permission can lock the platform's administrator out;
// here, a platform super-admin whose acting role lacks `modules.admin` and whose scope is narrower
// than market loses the TILE. It is cosmetic and nothing more: the page does not gate on this
// mirror — it renders the server's own `pack.access` — so the URL still opens. Widening it would
// mean threading the user object through every `canSeeItem` caller, which is a bigger change than
// a hidden tile is worth; the limit is tested, so it cannot be forgotten.
//
// The server refuses the read, the deck, the config and the on-demand run independently, and the
// config WRITE and the on-demand run stay administrators-only.
//
// THE HREF IS AN ARGUMENT (2026-12-07), because this gate now serves TWO pages: the Weekly
// Performance Review and the Month Review, both of which the server guards with the same
// `_require_weekly_review`. A per-role override is a fact about a PAGE, so reading it off a
// hard-coded href would have made every `/commcalc/month-review` grant and deny on the Roles
// screen silently inert — the "default copied into data" class, in a mirror. Callers reach this
// through REVIEW_GATED, which passes the item's own href.
export function canOpenWeeklyReview(perms: Permissions,
                                    href = '/commcalc/weekly-review'): boolean {
  if (isSuperAdmin(perms)) return true
  const ov = perms?.pages?.[href]
  if (typeof ov === 'boolean') return ov
  return ['market', 'region', 'regional', 'all'].includes(perms?.scope || '')
}

// May this user EDIT the given settings AREA (core SETTING_AREAS key, e.g. 'menu_layout')?
// MIRROR of backend core.router._can_edit_setting — KEEP IN SYNC. Precedence: super-admin always;
// an explicit per-role grant/deny (permissions.settings[area]) wins either way; default = a
// full-scope admin (scope 'all', or the literal 'admin' role) edits everything, anyone else nothing.
// CLIENT-SIDE CONVENIENCE ONLY (page affordances) — every settings write is gated server-side too.
export function canEditSettingArea(perms: Permissions, area: string, role?: string | null): boolean {
  if (isSuperAdmin(perms)) return true
  const s = perms?.settings
  if (s && area in s) return !!s[area]
  return (perms?.scope || 'all') === 'all' || String(role || '').toLowerCase() === 'admin'
}

// May this user see the ADMIN ATTENTION popup / indicator (overdue imports, pending mappings,
// duplicate-data signals)? MIRROR of backend `core.import_health.can_view_attention` — KEEP IN SYNC.
// It reuses the EXISTING admin-ish concept (no parallel gate is invented): an explicit per-page override
// for /admin/import-health wins, then the `admin` module, then company-wide scope. A non-admin gets
// `false` here and the component renders nothing; the backend 403s them independently.
// MAY THIS LOGIN DECLARE THE MONTH'S FOCUS (index §63)? "Market manager or above", which in this
// codebase is a reporting SCOPE of market / region / regional / company-wide.
//
// PRESENTATION ONLY. The authority is the server (`PUT /commcalc/month-focus/{period}` →
// `commcalc/month_focus.may_declare` → `app/core/scope.is_market_or_wider`), so a client that ignores
// this flag changes nothing. This mirrors it so the page can render read-only rather than offering a
// form that will be refused, and so the Monday banner only nags the people who can act on it.
//
// Deliberately NOT `canSeeAttention` below: that gate is company-wide only, which is why the reminder
// needs its own banner for the market and district tiers at all.
export function canDeclareMonthFocus(perms: Permissions): boolean {
  const ov = perms?.pages?.['/commcalc/month-focus']
  if (typeof ov === 'boolean') return ov
  if (isSuperAdmin(perms)) return true
  return ['market', 'region', 'regional', 'all'].includes(perms?.scope || 'all')
}

export function canSeeAttention(perms: Permissions): boolean {
  const ov = perms?.pages?.['/admin/import-health']
  if (typeof ov === 'boolean') return ov
  if (isSuperAdmin(perms)) return true
  return (perms?.scope || 'all') === 'all'
}

// ── Carrier-scoped nav ──────────────────────────────────────────────────────────────────────────
// Some pages belong to a specific carrier (Boost vs Total). An href listed here shows ONLY when the
// tenant has a matching carrier — UNLESS an admin override says otherwise. Everything not listed is
// generic (all carriers). Currently DLAR-driven reporting (KPI/coaching) lives under Boost; as another
// carrier gets its own DLAR/KPI reporting, add that carrier's code to the relevant hrefs.
export type CarrierRef = { name?: string; code?: string; is_default?: boolean }

// Mirror of backend _resolve_carrier_mode (commcalc/router.py): 'boost' = the legacy verified Boost
// KPI-tier engine; 'plan' = pay ONLY from configurable Commission Plans / Payout Schedules. Conservative
// so Boost tenants are never flipped. KEEP IN SYNC with the backend.
export function carrierMode(carriers: CarrierRef[] | undefined): 'boost' | 'plan' {
  const cs = carriers || []
  const isB = (c: CarrierRef) => /boost/i.test((c.code || '') + ' ' + (c.name || ''))
  if (cs.length === 0) return 'boost'
  const def = cs.find(c => c.is_default)
  if (def) return isB(def) ? 'boost' : 'plan'
  if (cs.some(isB)) return 'boost'
  return 'plan'
}
export const NAV_CARRIERS: Record<string, string[]> = {
  '/commcalc/vip': ['boost'], '/commcalc/vip/paygo': ['boost'], '/commcalc/vip/sweep': ['boost'],
  '/commcalc/distributors': ['boost'], '/commcalc/asset/lending': ['boost'],
  '/commcalc/asset/owed-weekly': ['boost'], '/commcalc/asset/hotsheet-recon': ['boost'],
  // The rest of the VIP(Boost)-financing asset reports (they read the VIP asset_ledger / ePay appeals
  // and are empty for a non-Boost tenant). Added per mod-asset NEEDS CORE [asset-10]. Boost-byte-identical:
  // a Boost tenant HAS the boost carrier → carrierOK stays true → these still show; only a Total-only
  // tenant (luxelink) loses them. Admin can override per item at /admin/labels (caps['carrier:<href>']).
  '/commcalc/asset/dashboard': ['boost'], '/commcalc/asset/aging': ['boost'],
  '/commcalc/asset/missing-phones': ['boost'], '/commcalc/asset/aging-rebate': ['boost'],
  '/commcalc/asset/on-inventory': ['boost'], '/commcalc/asset/charges/rma': ['boost'],
  // Vocabulary sweep (owner 2026-09-04): the remaining VIP/Boost-fed asset surfaces — the Asset
  // Ledger landing itself, the VIP invoice-due report, and the POS/VIP inventory recons — are
  // whole-feature Boost-side pages; a Total tenant must never see their vocabulary at all.
  '/commcalc/asset': ['boost'], '/commcalc/asset/invoice-due': ['boost'],
  '/commcalc/asset/inventory-recon': ['boost'], '/commcalc/asset/oninv-3way-recon': ['boost'],
  // ePay (Boost processor) reconciliation reports — their body copy names the "Boost portal" and a
  // "Boost" column, and they read Boost/ePay data that is empty for a non-Boost tenant. Gate to boost so
  // a Total-only tenant never sees Boost language here (admin can re-enable per tenant at /admin/labels).
  '/commcalc/epay-fee-recon': ['boost'], '/commcalc/carrier-recon': ['boost'],
  '/commcalc/epay/sweep': ['boost'], '/closing/epay-recon': ['boost'],
  '/commcalc/kpi': ['boost'], '/commcalc/coaching': ['boost'],
  // MA / VidaPay (T-CETRA) pages — the mirror gate of Boost's ePay pages. Total-processor only.
  // Marketplace Purchases reads commcalc.raw_ma_marketplace_orders (VidaPay MA orders), so it is
  // processor-specific just like ma-commission → gated to Total, NOT ungated. STEWARD JUDGMENT (differs
  // from mod-asset's "leave ungated" note): an ungated item would add a permanently-empty tab to the
  // Boost sidebar, violating "Boost byte-identical"; ['total'] shows it for luxelink/Total (the actual
  // goal) and any admin can widen it per tenant at /admin/labels if a non-Total tenant ever needs it.
  '/commcalc/ma-commission': ['total'],
  '/commcalc/asset/marketplace-purchases': ['total'],
  // Vocabulary sweep (owner 2026-09-04): the rest of the MA/VidaPay (Total-processor) report and
  // config surfaces — their body copy correctly names MA Commission Details / MA Daily Tx /
  // VidaPay, which must never render for a Boost tenant.
  '/commcalc/ma-overview-recon': ['total'], '/commcalc/ma-product-class': ['total'],
  '/commcalc/commission-category-map': ['total'], '/commcalc/report-mappings': ['total'],
  // Boost Rates page = the hardcoded Boost KPI-tier config; only meaningful for Boost tenants. A
  // Total-only tenant (e.g. luxelink) never sees it — they configure pay via Commission Plans instead.
  '/commcalc/settings': ['boost'],
}
// Carrier gate: admin per-item override wins (caps['carrier:<href>'] true/false); else a carrier-scoped
// item shows only when the tenant has a matching carrier. No carrier chosen yet → hide nothing.
export function carrierOK(href: string, tenantCarriers: CarrierRef[] | undefined, caps: Record<string, boolean | null>): boolean {
  href = navPath(href)   // a deep-link entry gates as its page (index §19.40); identity for every page href
  const ov = caps['carrier:' + href]
  if (ov === true) return true
  if (ov === false) return false
  const need = NAV_CARRIERS[href]
  if (!need || need.length === 0) return true
  if (!tenantCarriers || tenantCarriers.length === 0) return true
  const have = tenantCarriers.map(c => (c.code || c.name || '').toLowerCase()).filter(Boolean)
  return need.some(k => have.some(t => t.includes(k) || k.includes(t)))
}

// ── Active-carrier lens (carrier-scoping compliance rewrite) ──────────────────────────────────────
// The house org legitimately holds BOTH Boost and Total (Total Wireless is a carrier IN the house org),
// so carrierOK — which only hides a carrier a tenant LACKS — cannot keep the two apart on screen. The
// fix is an ACTIVE-CARRIER lens: one carrier is "in view" at a time, and every carrier-scoped surface
// shows only that carrier's clause/figure/vendor. A single-carrier tenant's active carrier is fixed to
// its only carrier, so these helpers reduce to the old behaviour for them.

// Normalized lowercase carrier CODE for a CarrierRef. Prefers an explicit code, else derives a
// canonical token from the name so 'Boost Mobile' → 'boost', 'Total Wireless' → 'total'. This is the
// value carried in activeCarrier and matched against NAV_CARRIERS.
export function carrierCode(c: CarrierRef | undefined): string {
  if (!c) return ''
  const raw = (c.code || c.name || '').toLowerCase().trim()
  if (!raw) return ''
  if (/boost/.test(raw)) return 'boost'
  if (/total|vidapay/.test(raw)) return 'total'
  if (/cricket/.test(raw)) return 'cricket'
  return raw.replace(/\s+/g, '-')
}

// The DEFAULT active carrier for a tenant: the is_default carrier's code, else the sole carrier's
// code, else 'boost'. Pure — the persisted per-(user,org) choice overrides this at the call site.
// A tenant whose VERTICAL does not use carriers (mig 1020, `usesCarriers === false`) has NO active carrier:
// the old 'boost' fallback would otherwise have put a non-wireless tenant in the Boost lens.
export function defaultActiveCarrier(carriers: CarrierRef[] | undefined, usesCarriers?: boolean): string {
  if (usesCarriers === false) return ''
  const cs = carriers || []
  const def = cs.find(c => c.is_default)
  if (def) { const k = carrierCode(def); if (k) return k }
  if (cs.length === 1) { const k = carrierCode(cs[0]); if (k) return k }
  return 'boost'
}

// Active-aware nav carrier gate — the sidebar uses this INSTEAD of carrierOK. Admin per-item override
// still wins (caps['carrier:<href>']); else a carrier-scoped item shows only when the ACTIVE carrier
// matches its required carrier(s). Unlisted hrefs are generic (all carriers). For a single-carrier
// tenant (active = its only carrier) this returns exactly what carrierOK returned.
export function carrierOKActive(href: string, activeCarrier: string | undefined, caps: Record<string, boolean | null>): boolean {
  href = navPath(href)   // a deep-link entry gates as its page (index §19.40); identity for every page href
  const ov = caps['carrier:' + href]
  if (ov === true) return true
  if (ov === false) return false
  const need = NAV_CARRIERS[href]
  if (!need || need.length === 0) return true
  const a = (activeCarrier || '').toLowerCase().trim()
  if (!a) return true
  return need.some(k => a.includes(k) || k.includes(a))
}

// ── Tenant VERTICAL gate (mig 1020, index §35) ────────────────────────────────────────────────────
// WHAT KIND OF BUSINESS the tenant is decides which modules and pages exist for it. The facts come from
// GET /core/me → tenant.vertical (core/verticals.py): `hidden_modules` (modules whose applies_to_vertical
// excludes this vertical), `nav_hidden` (page hrefs the vertical does not see — 'x$' = exactly x, else x
// and everything under x/) and `uses_carriers`. This file spells NO vertical: the lists are DATA in
// core.tenant_vertical. Same override shape as the carrier gate: caps['vertical:<href>'] true/false wins.
// No vertical payload (older backend / failed read) → hide nothing (today's behaviour).
export type VerticalInfo = {
  key?: string | null; label?: string | null; source?: string | null
  uses_carriers?: boolean; nav_hidden?: string[]; hidden_modules?: string[]
  closing_hidden?: string[]   // mig 1024 — closing-form inputs this vertical does not use (ClosingSubmitForm)
  choices?: { key: string; label: string }[]; registry_ready?: boolean
  closing_sections?: { key: string; label: string; kind: string }[]   // what a company may override (Display Labels)
}
// Mirror of core/verticals.href_hidden (harness_tenant_vertical.py §E compares the two).
export function hrefHiddenByVertical(href: string, navHidden: string[] | undefined): boolean {
  const h = ((href || '').split('?')[0].replace(/\/+$/, '')) || '/'
  for (const p of navHidden || []) {
    if (p.endsWith('$')) {
      if (h === (p.slice(0, -1).replace(/\/+$/, '') || '/')) return true
    } else {
      const q = p.replace(/\/+$/, '')
      if (h === q || h.startsWith(q + '/')) return true
    }
  }
  return false
}
function moduleHiddenByVertical(module: string, v: VerticalInfo): boolean {
  const hid = v.hidden_modules || []
  return hid.some(m => m === module || MODULE_ALIASES[m] === module)
}
// ── Platform-only NAV (index §38) ────────────────────────────────────────────────────────────────
// THE one predicate for "may this viewer see this NAV group?". A `platformOnly` group opens only for the
// platform super admin (AppUser.super_admin, the flag the backend's _require_super_admin reads) — never
// for modules.admin, which every tenant admin role holds. Presentation only: every page gates itself
// server-side too. harness_super_admin_toolbox.py fails the build if a NAV consumer stops calling it.
export function isPlatformAdmin(user: { super_admin?: boolean } | null | undefined): boolean {
  return !!user?.super_admin
}
// ★ ONE HOME: WHICH SURFACE OFFERS THIS SCREEN ★ (OWNER DIRECTIVE 2026-12-16, index §CORE-95)
//
// This REPLACES `platformOK(entry, user)`, which asked who is looking. §38 marked a screen
// `platformOnly` and then hid it from every tenant admin — so the platform's own tools stayed
// INSIDE the company application, chrome and all, for the one person holding platform authority.
// "rather than a part of main functioning platform" is not satisfied by hiding it from everybody
// else.
//
// THE CLASS: which surface a screen belongs to is a fact about THE SCREEN. A question that takes a
// user can be answered two ways for two people, and that is exactly how it went wrong. So this
// takes NO user, and the two surfaces PARTITION every entry: the company application offers what is
// not platform-only, the operator console offers what is, and neither offers both.
//
// Presentation only, as `platformOK` was — every page still gates itself server-side, and the
// console's own authority check (`GET /core/operator/me`) and its door are what actually refuse.
export type NavSurface = 'tenant' | 'console'
// Takes a NAV group OR a NAV item — both carry the same `platformOnly` field.
export function navOffered(entry: { platformOnly?: boolean }, surface: NavSurface): boolean {
  return surface === 'console' ? !!entry.platformOnly : !entry.platformOnly
}
// The NAV a TENANT configures (role editor, menu editor, label editor): every platform-only group removed,
// so its duplicate copies never masquerade as tenant pages or overwrite an item's real home group.
export const TENANT_NAV: NavGroup[] = NAV.filter(g => !g.platformOnly)
  .map(g => ({ ...g, items: g.items.filter(it => !it.platformOnly) }))
// The PAGES that are platform-only: an href every NAV occurrence of which is platform-only (item flag,
// or a platform-only group). A toolbox copy of a tenant page (e.g. /admin/roles) is NOT one.
export const PLATFORM_ONLY_HREFS: ReadonlySet<string> = (() => {
  const occ = new Map<string, boolean>()
  for (const g of NAV) for (const it of g.items) {
    const po = !!(g.platformOnly || it.platformOnly)
    occ.set(it.href, (occ.get(it.href) ?? true) && po)
  }
  return new Set([...occ].filter(([, po]) => po).map(([h]) => h))
})()
// Route-guard twin: may this viewer open this PATH? The page is the longest platform-only
// href the path sits under (e.g. /admin/billing-usage/x → /admin/billing-usage, never /admin/billing).
export function platformPathOK(path: string, user: { super_admin?: boolean } | null | undefined): boolean {
  if (isPlatformAdmin(user)) return true
  for (const h of PLATFORM_ONLY_HREFS) if (path === h || path.startsWith(h + '/')) return false
  return true
}

export function verticalOK(item: { href: string; module: string }, v: VerticalInfo | null | undefined,
                           caps: Record<string, boolean | null>): boolean {
  const path = navPath(item.href)   // a deep-link entry gates as its page (index §19.40); identity for every page href
  const ov = caps['vertical:' + path]
  if (ov === true) return true
  if (ov === false) return false
  if (!v) return true
  if (moduleHiddenByVertical(item.module, v)) return false
  if (hrefHiddenByVertical(path, v.nav_hidden)) return false
  if (v.uses_carriers === false && (NAV_CARRIERS[path] || []).length > 0) return false
  return true
}
// Route guard twin: may this PATH be opened by this tenant's vertical? The page's module is the module of
// the longest NAV href the path sits under (the same longest-prefix rule the active-group detection uses).
export function verticalPathOK(path: string, v: VerticalInfo | null | undefined): boolean {
  if (!v || !path || path === '/') return true
  if (hrefHiddenByVertical(path, v.nav_hidden)) return false
  let best: NavItem | undefined
  for (const g of NAV) for (const it of g.items) {
    if ((path === it.href || path.startsWith(it.href + '/')) && (!best || it.href.length > best.href.length)) best = it
  }
  if (best && moduleHiddenByVertical(best.module, v)) return false
  if (best && v.uses_carriers === false && (NAV_CARRIERS[best.href] || []).length > 0 && path === best.href) return false
  return true
}

// Pages restricted to management (company-wide leadership by default; DMs excluded), but still
// grantable/revocable per role via a `pages` override — mirrors the backend _can_mgmt_review gate.
const MGMT_ONLY = new Set<string>(['/closing/management'])
// Pages gated by `canOpenWeeklyReview` rather than by a module tick — the mirror of
// `commcalc/weekly_review.review_access`, which admits two tiers an operational module cannot express.
export const REVIEW_GATED = new Set<string>(['/commcalc/weekly-review', '/commcalc/month-review'])
export function canManage(perms: Permissions, href: string): boolean {
  if (isSuperAdmin(perms)) return true
  const ov = perms.pages?.[href]
  if (typeof ov === 'boolean') return ov
  return (perms.scope || 'all') === 'all'
}

// Canonical module keys mirror the backend core.module_catalog (mig 700). The frontend historically
// tagged Finance nav + roles with `accounts`; the backend canonical entitlement key is `account`.
// This read-side alias map treats them as ONE module so a grant under either key is honored — no data
// migration of stored role permissions. Behavior-neutral today (no role stores `account`), forward-safe.
export const MODULE_ALIASES: Record<string, string> = { accounts: 'account', account: 'accounts' }
export function moduleGranted(mods: Record<string, boolean> | undefined, key: string): boolean {
  if (!mods) return false
  return !!(mods[key] || mods[MODULE_ALIASES[key]])
}

// ── The operational modules an admin may GRANT a role — ONE home (owner report 2026-10-01) ────────
// "im trying to add finance module to market manager but not happening". Two mechanisms were wrong,
// and the second is the one that made the first invisible.
//
// (1) THE LIST WAS RETYPED. `/admin/roles` carried its own literal of 12 module keys while NAV gates
// on 20, so 8 modules covering 70 pages had NO checkbox and were UNGRANTABLE from the Roles UI at
// all: closing (31 pages), crm (10), vision (9), referral (6), marketing (5), royalty (4),
// supply_ordering (4), franchise_ops (1). Four of those royalty pages are IN the Finance group, so
// "add Finance" could never be completed from that screen whatever the admin ticked. The keys are now
// DERIVED from NAV — the same literal the sidebar gates on — so a newly-shipped module gets its
// checkbox with no edit here and the two can never drift again.
//
// Only the human LABEL is declared, because it is the one fact NAV does not carry. Declaration ORDER
// is the render order (the first 12 keep the order the Roles page has always shown).
// `harness_roles_module_catalog.py` fails the build when a module NAV gates on has no label here, or
// a label names a module NAV does not gate.
export const MODULE_LABELS: Record<string, string> = {
  commissions: 'Commissions',
  targets: 'Targets',
  asset: 'Asset',
  vip: 'Distributors',
  accounts: 'Accounts',
  storeops: 'StoreOps',
  pos: 'Point of Sale',
  hr: 'HR (salary + comp)',
  notify: 'Notify',
  helpdesk: 'Helpdesk',
  support: 'Tech Support (cross-tenant console)',
  admin: 'Admin (role mgmt)',
  // Previously ungrantable — NAV gated on these with no checkbox anywhere (owner report 2026-10-01).
  closing: 'Daily Closing',
  crm: 'CRM',
  marketing: 'Marketing',
  referral: 'Referral',
  royalty: 'Royalty & Profit Centers',
  franchise_ops: 'Store Operations',
  supply_ordering: 'Supply Ordering',
  vision: 'Vision',
}

// Every module NAV actually gates on, in MODULE_LABELS order. THE source for the Roles UI's module
// checkboxes — nothing re-lists module keys anywhere else.
export function grantableModules(): { key: string; label: string }[] {
  const gated = new Set<string>()
  for (const g of NAV) for (const it of g.items) gated.add(it.module)
  const out: { key: string; label: string }[] = []
  for (const key of Object.keys(MODULE_LABELS)) {
    if (gated.has(key)) out.push({ key, label: MODULE_LABELS[key] })
  }
  return out
}

// (2) THE SECOND GATE WAS SILENT. A module tick is NOT sufficient for a report page: canSeeItem also
// requires the per-AREA `reports` grant (hasReport), and a role with ANY explicit reports entry is
// judged ONLY by that map — so a market manager with `reports: {closing: true}` who is granted the
// `accounts` module sees the Finance link open onto an EMPTY dashboard (1 of 21 items), with nothing
// on screen saying which gate closed. That is the same defect the 2026-08-03 "KPI Metrics is allowed
// for the DM role but doesn't show" report named; the fix then covered only the SCOPE gate.
//
// DERIVED, never declared: the report areas that additionally gate a module's pages are read off NAV
// through reportAreaForPath — the same function canSeeItem itself calls. A page re-homed into another
// report area therefore moves this answer with it, and no second copy can disagree.
export function reportAreasForModule(key: string): string[] {
  const out = new Set<string>()
  for (const g of NAV) for (const it of g.items) {
    if (it.module !== key) continue
    const area = reportAreaForPath(it.href)
    if (area && area !== '*') out.add(area)
  }
  return [...out].sort()
}

// The report areas a role has been granted the module for but NOT the reports of — i.e. exactly the
// ticks still missing before the module's report pages appear. Empty when nothing is missing, so the
// Roles UI can show the requirement instead of leaving the admin to guess.
export function missingReportAreasForModule(perms: Permissions, key: string): string[] {
  if (!moduleGranted(perms.modules, key)) return []
  return reportAreasForModule(key).filter(a => !hasReport(perms, a))
}

export function canSeeItem(perms: Permissions, item: NavItem): boolean {
  // A deep-link entry (`/hr?tab=employees`) is a door into its page: visible exactly when the page is
  // (index §19.40). No page entry → refused rather than guessed.
  if (isDeepLinkItem(item)) { const page = deepLinkPage(item); return !!page && canSeeItem(perms, page) }
  if (payoutRefused(perms, item.href)) return false   // the server refuses it to this viewer (index §6j)
  // A CONFINED employee sees exactly the rows the server declared and nothing else — so the menu and
  // the route guard can never disagree, in either direction (index §CORE-33).
  if (repConfined(perms)) return repPageAllowed(perms, item.href)
  if (isSuperAdmin(perms)) return true
  if (MGMT_ONLY.has(item.href)) return canManage(perms, item.href)
  // A page whose server gate is NOT a module tick asks that gate's one mirror instead, the same way
  // MGMT_ONLY does — otherwise the sidebar and the server disagree in one direction or the other.
  if (REVIEW_GATED.has(item.href)) return canOpenWeeklyReview(perms, item.href)
  // Per-function override wins (either direction) — lets an admin grant/deny each function per role.
  // It is checked BEFORE the item's scope tier: the docs (and the Roles UI) have always promised
  // "these per-function settings override the module/report toggles", but the scope gate used to
  // sit in front and silently veto an explicit grant. An admin who ticked e.g. Rep Coaching for a
  // store-scoped District Manager saw the box stay ticked and the tab never appear (owner report,
  // 2026-08-03). Only an EXACT-href grant can lift a scope gate; an inherited/prefix override
  // cannot, since it was never aimed at this item. Everything else is byte-identical: with no
  // pages[href] entry, or with an entry of `false`, the outcome is exactly what it was before.
  const ov = perms.pages?.[item.href]
  if (item.scopes && !item.scopes.includes(perms.scope || 'all') && ov !== true) return false
  if (typeof ov === 'boolean') return ov
  // Default: operational module gate (alias-aware) + (for report pages) the report-area gate.
  if (!moduleGranted(perms.modules, item.module)) return false
  const area = reportAreaForPath(item.href)
  if (area && !hasReport(perms, area)) return false
  return true
}

// WHY is this nav item hidden for this role? Returns null when it IS visible. Exists so the Roles
// admin UI can explain a hidden function instead of leaving the operator to guess — the 2026-08-03
// "KPI Metrics is allowed for the DM role but doesn't show" / "Rep Coaching doesn't show either"
// reports were both invisible-by-configuration, but nothing on screen said which gate closed.
// Ordered to MATCH canSeeItem exactly; keep the two in lockstep.
export type NavBlockReason =
  | { gate: 'scope'; detail: string }
  | { gate: 'page'; detail: string }
  | { gate: 'module'; detail: string }
  | { gate: 'report'; detail: string }
  | { gate: 'payout'; detail: string }
export function navBlockReason(perms: Permissions, item: NavItem): NavBlockReason | null {
  if (isDeepLinkItem(item)) {   // a door into its page — the page's own reason (index §19.40)
    const page = deepLinkPage(item)
    return page ? navBlockReason(perms, page) : { gate: 'page', detail: `opens ${navPath(item.href)}, which has no menu entry of its own` }
  }
  if (payoutRefused(perms, item.href)) {
    return { gate: 'payout', detail: 'carrier commission — the server refuses it to anyone without the "Carrier commission" permission' }
  }
  if (isSuperAdmin(perms)) return null
  if (MGMT_ONLY.has(item.href)) {
    return canManage(perms, item.href) ? null
      : { gate: 'scope', detail: 'management-only page (company-wide scope, or grant it per function)' }
  }
  if (REVIEW_GATED.has(item.href)) {
    return canOpenWeeklyReview(perms, item.href) ? null
      : { gate: 'scope', detail: 'administrators, and managers at market level or wider (who see the company pack and only their own assigned markets) — or tick this function to grant it anyway' }
  }
  const ov = perms.pages?.[item.href]
  const scope = perms.scope || 'all'
  if (item.scopes && !item.scopes.includes(scope) && ov !== true) {
    return { gate: 'scope', detail: `built for scope ${item.scopes.join('/')} — this role is "${scope}". Tick this function to grant it anyway.` }
  }
  if (ov === false) return { gate: 'page', detail: 'explicitly denied for this role (untick/tick this function)' }
  if (ov === true) return null
  if (!moduleGranted(perms.modules, item.module)) {
    return { gate: 'module', detail: `the "${item.module}" module is off for this role` }
  }
  const area = reportAreaForPath(item.href)
  if (area && !hasReport(perms, area)) {
    return { gate: 'report', detail: `report area "${area}" is off (Reports column) — separate from the module` }
  }
  return null
}

// The per-function override for a path (exact href, else the longest matching nav-href prefix).
/** The NAV item that governs a path: the longest href that is the path or a parent of it. One home
 *  for "which declared page am I inside", shared by the scope gate and the override resolution. */
export function governingNavItem(path: string): NavItem | undefined {
  const p = (path || '').split('?')[0].replace(/\/+$/, '') || '/'
  let best: NavItem | undefined, bestLen = -1
  for (const g of NAV) for (const it of g.items) {
    const h = it.href.replace(/\/+$/, '')
    if ((p === h || p.startsWith(h + '/')) && h.length > bestLen) { best = it; bestLen = h.length }
  }
  return best
}

function pageOverrideForPath(perms: Permissions, path: string): boolean | undefined {
  const pages = perms.pages
  if (!pages) return undefined
  if (path in pages) return pages[path]
  let best: boolean | undefined, bestLen = -1
  for (const g of NAV) for (const it of g.items) {
    if ((path === it.href || path.startsWith(it.href + '/')) && it.href.length > bestLen && (it.href in pages)) {
      best = pages[it.href]; bestLen = it.href.length
    }
  }
  return best
}

// THE TILED LANDING (owner 2026-11-04). The route a confined employee and a store manager land on.
// It is a route, so the frontend must name it once; `harness_rep_surface_lock.py` fails the build if
// this string and `backend/app/core/rep_surface.LANDING_PAGE` ever differ. Everything ABOUT the
// landing (who lands there, which tiles it carries) comes from the server, never from here.
export const REP_LANDING = '/my'

// THE MODULE LANDING (owner 2026-11-29, index §CORE-56). Where a viewer with no landing of their own
// arrives: one tile per module they have, instead of a module's report. Named ONCE, here beside
// REP_LANDING and for the same reason — it is a route, so the frontend must spell it in one place and
// `backend/harness_landing_tiles_lock.py` fails the build if the literal appears a second time.
//
// WHY IT IS THE DEFAULT HOME. Before this, `homeFor` fell back to '/commcalc' — the Commissions
// dashboard. That is a POLICY default (a page), not a tenant's vocabulary, so changing it is a
// house-wide decision and not the per-tenant code RULE TWO forbids. A role with a configured `home`
// keeps it; a viewer the server declares a landing for (`rep_surface.landing`) keeps theirs.
export const MODULE_LANDING = '/home'

export function canAccessPath(perms: Permissions, path: string): boolean {
  if (path === '/' || path.startsWith('/account/password')) return true
  // THE MODULE LANDING is never refusable, for the same reason the rep landing above is not: it
  // shows a person only tiles for modules they can ALREADY open, and it is where this app lands a
  // viewer with no home of their own. Without this it would fall through to the module ladder,
  // match no nav item, and bounce every non-super-admin straight off the page they were sent to —
  // the "Redirecting…" loop the comment below this function's fallback already warns about.
  // What a tile may CONTAIN is gated elsewhere, by `lib/hub-gate`, which every tiled surface shares.
  if (path === MODULE_LANDING) return true
  // The landing shows a person their own things only, so it is never refusable — the same posture as
  // the password page. Without this a store manager, who is NOT confined and therefore gated on a
  // nav item's module like anyone else, could be bounced off the page they are being landed on.
  //
  // AND ITS SUBTREE, since 2026-11-27 (§CORE-33.2). This was an EXACT match, so `/my/schedule` — the
  // employee's own schedule, linked from the landing itself — fell through to the module ladder and
  // `moduleGranted(perms.modules, 'targets')`. A store manager on a tenant without that module
  // landed on `/my`, saw the "See my whole schedule" link rendered, clicked it and was bounced: the
  // precise "the tab is there but clicking it does nothing" class this function cites twice. Found
  // by the security pass on PR #755.
  //
  // THE INVARIANT THAT MAKES IT SAFE, stated once: every page under the landing shows a person only
  // their OWN things, so none of them is refusable to anyone. `harness_my_schedule.py` 1h fails the
  // build if a page appears in that subtree without being declared there, so a future `/my/<x>` that
  // broke the invariant cannot ride in on this line unnoticed.
  const repLanding = perms.rep_surface?.landing || REP_LANDING
  if (path === repLanding || path.startsWith(repLanding + '/')) return true
  if (payoutRefused(perms, path)) return false   // the server refuses it to this viewer (index §6j)
  // THE CONFINED EMPLOYEE (owner 2026-11-04, index §CORE-33). Asked BEFORE the super-admin bypass is
  // irrelevant — a confined viewer never carries the admin module — but it is asked before the scope
  // ladder because it REPLACES it: the server has already said, in one list, every page this person
  // may open, and nothing in this file may widen that. This is the one gate here that is CLOSED.
  if (repConfined(perms)) return repPageAllowed(perms, path)
  // Super-admin bypass FIRST — mirrors canSeeItem's own precedence (isSuperAdmin checked before scope).
  // Keeping it ahead of the per-item scope loop guarantees the operator/super-admin (who sees every tab)
  // can never be bounced by a scope-restricted nav item → the sidebar and the guard stay consistent.
  if (isSuperAdmin(perms)) return true
  const scope = perms.scope || 'all'
  if (scope === 'self') {
    // LEGACY SELF BRANCH — reached only when the server sent no `rep_surface` payload, i.e. an older
    // backend. With RBAC on (the only state in which this guard runs at all) a scope-'self' role IS
    // an individual contributor, so the server always declares its reach and the branch above
    // returns first. Kept so a browser ahead of its backend degrades to the old behaviour rather
    // than to a lockout; `harness_rep_surface_lock.py` pins that nothing new may rely on it.
    const home = perms.home || '/commcalc/targets/my'
    const SELF_ALLOWED = ['/commcalc/targets/my', '/commcalc/kpi', '/account/password', '/reports', '/helpdesk', '/chat']
    // An EXPLICIT per-function grant reaches a self-scoped rep too. Without this the sidebar shows a
    // page the admin granted (canSeeItem honors `pages[href] === true` for every scope) and the guard
    // then bounces it — the "the tab is there but clicking it does nothing" class. WIDENING ONLY:
    // an explicit `false` is deliberately NOT honored here, so this can never remove access a rep has
    // today (that half stays exactly as shipped).
    if (perms.pages?.[path] === true) return true
    if (SELF_ALLOWED.some(p => path.startsWith(p)) || path.startsWith(home)) return true
    // ALSO reach any nav item the sidebar actually shows this rep. canSeeItem already hides items
    // whose scope tier excludes 'self' (e.g. the manager Daily Targets), so this only opens the
    // module-gated, no-scope-tier items a rep legitimately sees — Time Off, Employee Dashboard,
    // Training, etc. Without it those render in the sidebar and then dead-end back home (the "the
    // tab is there but clicking it does nothing" class — TKT-1009 'week off', TKT-1012 'none of the
    // options work'). WIDENING ONLY: every branch above already returned, so this can never REMOVE
    // a path a rep can reach today — it only adds the ones the sidebar promised.
    for (const g of NAV) for (const it of g.items) {
      if ((path === it.href || path.startsWith(it.href + '/')) && canSeeItem(perms, it)) return true
    }
    return false
  }
  // For settings/manager-only sub-pages, honor the matching nav item's scope restriction — unless an
  // EXACT per-function grant lifts it, mirroring canSeeItem's precedence exactly. Without this
  // mirror, a function an admin explicitly granted would render in the sidebar and then be bounced
  // by the guard (sidebar and guard MUST agree; that disagreement is the "clicking it does nothing"
  // class). Byte-identical whenever pages[path] is not exactly `true`.
  const exactOv = perms.pages?.[path]
  // THE GOVERNING item, not an exact href (owner 2026-11-04). This loop used to compare `path ===
  // it.href`, so a page's own scope restriction stopped applying one segment deeper: `/storeops/
  // payroll` is declared `['all','market']`, and `/storeops/payroll/approvals` — Hours Approval —
  // matched nothing and fell through to the module gate. Same class as the prefix hole in the self
  // branch: a path below a restricted page escaped its restriction. The LONGEST-prefix item governs,
  // exactly as `pageOverrideForPath` already resolves an override, so an exact entry still wins over
  // a shorter parent and an EXACT per-function grant still lifts it.
  const gov = governingNavItem(path)
  if (gov?.scopes && !gov.scopes.includes(scope) && exactOv !== true) return false
  for (const g of NAV) {
    for (const it of g.items) {
      if (path === it.href && it.scopes && !it.scopes.includes(scope) && exactOv !== true) return false
    }
  }
  if (MGMT_ONLY.has(path)) return canManage(perms, path)   // management-only pages, DMs excluded
  const ov = pageOverrideForPath(perms, path)   // per-function override wins
  if (typeof ov === 'boolean') return ov
  const area = reportAreaForPath(path)   // report pages need the separate report permission
  if (area && !hasReport(perms, area)) return false
  // Gate on the GOVERNING nav item's module (same source the sidebar uses), not the path-prefix guess —
  // so any tab the sidebar shows is guaranteed reachable. Fall back to moduleForPath for un-navved paths.
  return moduleGranted(perms.modules, navModuleForPath(path) ?? moduleForPath(path))
}

export function homeFor(perms: Permissions): string {
  // The SERVER decides whether this viewer is landed on the tiled page (owner 2026-11-04: "when the
  // sales reps or the store manager logs in they land on that landing page"). It sends `landing`
  // only for a viewer that applies to, so a market/company role keeps its configured home exactly.
  // The house default is the MODULE LANDING (owner 2026-11-29, §CORE-56) — one tile per module this
  // viewer has, rather than one module's report. '/commcalc' was the old fallback, which landed every
  // role without a configured home inside the Commissions dashboard whether or not commissions were
  // their work (and bounced the ones whose report clearance did not reach it, into safeHomeFor's
  // first-nav-item fallback).
  //
  // A role WITH a configured `home` is untouched — and `perms.home` ARRIVES ALREADY RESOLVED (owner
  // 2026-11-30, §CORE-56.10). Changing this fallback alone reached nobody: every role row carried a
  // landing the SETUP had written, and a stored value wins, so the tiled page the new checkboxes
  // control was a page no login ever opened. The server now answers that question once, in
  // `core/role_home.landing`, which is why this file holds NO list of retired seed values: a second
  // copy of that policy is what the lock forbids.
  return perms.rep_surface?.landing || perms.home || MODULE_LANDING
}

// A landing the user can actually open. The configured home may be gated off — e.g. it
// defaults to '/commcalc', which is the report-gated 'commissions' area, so a role without
// commission-report clearance can't enter it. The (platform) guard would then redirect to that
// same home forever (infinite "Redirecting…", presenting as "can't log in"). Fall back to the
// first nav item the user can open, then to the always-allowed password page so we never loop.
export function safeHomeFor(perms: Permissions, vertical?: VerticalInfo | null): string {
  // The tenant's VERTICAL (mig 1020) can hide a role's configured home (e.g. a rep's targets page does not
  // exist for a non-wireless business) — such a home is skipped exactly like one RBAC forbids, so the
  // guard never redirects to a page it will bounce again.
  const vOK = (p: string) => isSuperAdmin(perms) || verticalPathOK(p, vertical)
  const home = homeFor(perms)
  if (canAccessPath(perms, home) && vOK(home)) return home
  for (const g of NAV) {
    for (const it of g.items) {
      if (canSeeItem(perms, it) && canAccessPath(perms, it.href) && vOK(it.href)) return it.href
    }
  }
  return '/account/password'   // canAccessPath() always allows this → guaranteed non-looping
}


// ── THE PAGE TITLE — derived from THIS registry, never typed a second time ────────────────────────
// Owner 2026-09-27 ("generic page titles"). 328 pages shipped one title: every browser tab read
// "MetricsPro — Commission Intelligence", so a user with eight tabs open could not tell them apart.
//
// WHY NOT `export const metadata` PER PAGE: 324 of the 328 are `'use client'`, and a client component
// cannot export metadata in the app router. The honest options were 328 new server layouts or ONE
// derivation — and the label is already here, beside the href, for the nav. So the title reads the
// SAME entry the sidebar reads: rename a nav item and its tab renames itself. A second list of
// route titles would be the duplicate this file's own invariant forbids.
//
// Longest-prefix match, so `/commcalc/kpi/detail` inherits "KPI Metrics" rather than falling back,
// while an exact `/commcalc/kpi` still wins over a shorter parent.
//
// §CORE-82 WIDENED THIS TO THE ICON WITHOUT ADDING A SECOND WALK. A page HEADING needs both the name
// and the glyph the row carries, and the Store Takeover rename proved what happens when it types them
// instead: the nav row said one thing and the <h1> another, and renaming the row would have left the
// old name on the screen. `navEntryForPath` is the one home; `navLabelForPath` is its label, so the
// tab title and the heading can never disagree.
export function navEntryForPath(path: string): NavItem | null {
  const p = (path || '').split('?')[0].replace(/\/+$/, '') || '/'
  let best: { href: string; item: NavItem } | null = null
  for (const g of NAV) {
    for (const it of g.items) {
      const h = it.href.replace(/\/+$/, '')
      if (p === h || p.startsWith(h + '/')) {
        if (!best || h.length > best.href.length) best = { href: h, item: it }
      }
    }
  }
  return best ? best.item : null
}

export function navLabelForPath(path: string): string | null {
  return navEntryForPath(path)?.label ?? null
}

/** The full document title for a route. Falls back to the product name alone rather than to a
 *  half-built string, so an unregistered route never shows "— MetricsPro" with nothing in front. */
export function documentTitleForPath(path: string): string {
  const label = navLabelForPath(path)
  return label ? `${label} · MetricsPro` : 'MetricsPro'
}
