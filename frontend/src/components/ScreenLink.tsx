'use client'
// ── ONE mechanism: when copy NAMES a screen, that name is a LINK ─────────────────────────────────
// Owner directive 2026-09-08: *"for dm verify it shows 'Asad Umar is still assigned as this store's
// closer but is no longer an employee — clear the assignment under Cash Setup.' — need to have a link
// for Cash setup if the option is presented for any menu"*.
//
// Telling somebody to "clear the assignment under Cash Setup" and leaving them to find Cash Setup is
// the defect. This file is the ONE way the fleet fixes it — there is deliberately no second one:
//
//   <ScreenLink to="cash_setup" />          inline link inside hand-written JSX copy
//   <LinkedText text={someNote} />          linkify a STRING (backend-authored notes included)
//   <Signpost to="sales_tax" />             the standalone button/affordance form
//
// WHY a frontend linkifier and not a structured `href` on every backend payload: a backend note is a
// sentence ("… clear the assignment under Cash Setup."), and the destination is already named inside
// it. Adding a parallel `href`/`link_label` field to every note-producing endpoint would (a) touch
// dozens of routers — several of which are owned by other agents right now — and (b) create a SECOND
// source of truth for "where does this screen live", which is exactly the drift the house rules
// forbid. The screen→href map already exists once, in `lib/rbac.ts` NAV; this reads it.
//
// RBAC — every link gates ITSELF, the same way `SalesTaxRateLink` always has: `canSeeItem` over the
// destination's own NAV entry, the SAME predicate the sidebar uses. A link can therefore never
// advertise a page its viewer would be bounced out of. Inline links degrade to PLAIN TEXT for such a
// viewer (deleting the words would maim the sentence); the standalone `Signpost` renders nothing.
//
// RULE TWO: nothing here branches on carrier/tenant/product. The registry is screen NAMES → the NAV
// hrefs that already exist.
import Link from 'next/link'
import { Fragment, useCallback, useMemo } from 'react'
import type { CSSProperties, ReactNode } from 'react'
import { useAuth } from '@/lib/auth-context'
import { TENANT_NAV, canSeeItem, navPath } from '@/lib/rbac'
import type { NavItem } from '@/lib/rbac'

// ── THE REGISTRY ────────────────────────────────────────────────────────────────────────────────
// One row per destination that user-facing copy actually names. `href` MUST be (or start with) a NAV
// href — that is what makes the self-gate possible. `aliases` are the exact spellings prose uses,
// including breadcrumb forms; they are matched case-insensitively, longest-first.
export type ScreenKey =
  | 'cash_setup' | 'tender_setup' | 'store_matching' | 'roles_access' | 'sales_tax' | 'pos_settings'
  | 'employees' | 'store_setup' | 'sales_report_settings' | 'connectors' | 'vision_settings'
  | 'comm_onboarding' | 'onboarding_intake' | 'menu_layout' | 'dashboard_designer' | 'target_settings'
  | 'org_structure' | 'billing_usage'
  // HR → Employees & Pay — where pay is SET, per row (index §19.35 / §19.40). A tab, so its href is a deep link.
  | 'employees_pay'
  // the CONSUMERS of a landing table (backend landing_identity.CONSUMERS names these keys — "this upload
  // will show in …" on every upload surface, and the way back from an empty report; 2026-09-20)
  | 'upload_files' | 'exec_mtd' | 'sales_report' | 'gp_report' | 'daily_targets' | 'rep_commissions' | 'sales_recon'
  | 'bill_payments' | 'tax_collected' | 'inventory_sold_recon' | 'imei_recon' | 'pl_statement' | 'device_history'
  | 'inventory_recon' | 'commission_ledger' | 'carrier_vs_pay' | 'whatif' | 'closing_recon' | 'vendor_rebates'
  | 'activations' | 'pay_discrepancy' | 'kpi' | 'ma_handsets'
  // the carrier's replenishment retention file, and the one screen that reads it (index §COMMCALC-145.2, 2027-01-01)
  | 'mr_bracket_standing'
  // the POS sales / receipts rebuilt from the two landed sales reports (index §30.14, 2026-09-21)
  | 'pos_receipts'
  // the POS inventory page — its Integrity flags tab reads the sales lines and the commission report (index §11b, 2026-09-24)
  | 'pos_inventory'
  // the two surfaces that present THE TWO WAYS to calculate employee commission (commcalc/_lib/commissionWays.ts, 2026-09-20)
  | 'commission_structure' | 'incentive_plans' | 'daily_incentive_rules' | 'daily_incentive_day'
  // the franchise royalty report and its reconciliation (mig 1022, index §37 — landing_identity.MODULE_PAGES / CONSUMERS)
  | 'royalty_report' | 'royalty_recon'
  // the per-DEVICE equipment reimbursement report (index §65, owner ask 2026-10-09)
  | 'device_line_reimbursement'
  | 'mdf_entitlement_coverage'
  // the devices a store still owes a trade-in portal, by deadline (index §COMMCALC-108, owner ask
  // 2026-12-07). The landing's only reader, so it is what "where does this upload show up" answers.
  | 'trade_in_returns'

export type ScreenDest = {
  /** Where the reader is sent. May carry a #anchor; the gate uses the path half. */
  href: string
  /** How the link reads when copy did not supply its own words. */
  label: string
  /** Tooltip — what the reader is being sent there to DO. */
  blurb: string
  /** Spellings that appear in prose. Longest match wins. */
  aliases: string[]
}

export const SCREENS: Record<ScreenKey, ScreenDest> = {
  cash_setup: {
    href: '/closing/cash-config', label: 'Cash Setup',
    blurb: 'Cash Setup: closing deadline + gate, the assigned closer per store, alert recipients, cash-aging',
    aliases: ['Cash Setup', 'Closing → Cash Setup'],
  },
  mr_bracket_standing: {
    href: '/commcalc/mr-bracket-standing', label: 'Replenishment Standing by Location',
    blurb: 'Where each location stands: which retention window governs it, what that window measured, which bracket it earns and how many lines short of the band above it is',
    aliases: ['Replenishment Standing by Location', 'Where each location stands', 'Commissions \u2192 Replenishment Standing by Location'],
  },
  trade_in_returns: {
    href: '/commcalc/trade-in-returns', label: 'Trade-In Returns',
    blurb: 'Trade-In Returns: the handsets each store still owes the portal, soonest deadline first, and whether that deadline is the portal\u2019s own or our cut-off day',
    aliases: ['Trade-In Returns', 'Trade In Returns', 'Flags & Compliance \u2192 Trade-In Returns'],
  },
  tender_setup: {
    href: '/closing/tender-config', label: 'Tender Setup',
    blurb: 'Closing → Tender Setup: map each POS tender label onto a tender class so its dollars reconcile',
    aliases: ['Closing → Tender Config', 'Closing → Tender Setup', 'Tender Config', 'Tender Setup'],
  },
  store_matching: {
    href: '/commcalc/store-match', label: 'Store Matching',
    blurb: 'Store Matching: point a raw store name from a data feed at the store it really is',
    aliases: ['Store Matching', 'store-matching', 'Mapping → Store Matching'],
  },
  roles_access: {
    href: '/admin/roles', label: 'Roles & Access',
    blurb: 'Roles & Access: roles, per-module and per-report permissions, logins, Employee ID links',
    aliases: ['Roles & Access', 'Administration → Roles', 'Roles &amp; Access'],
  },
  sales_tax: {
    href: '/pos/settings#sales-tax', label: 'POS Settings → Sales Tax',
    blurb: 'POS Settings → Sales Tax: set a rate for one store, a whole market, or the company',
    aliases: ['POS Settings → Sales Tax'],
  },
  pos_settings: {
    href: '/pos/settings', label: 'POS Settings',
    blurb: 'POS Settings: register, tax and receipt configuration',
    aliases: ['POS Settings', 'POS Configuration'],
  },
  employees: {
    href: '/storeops/employees', label: 'Employees',
    blurb: 'Employees: the StoreOps roster — home store, Employee ID, active/inactive',
    aliases: ['Employees module', 'the Employees module'],
  },
  store_setup: {
    href: '/storeops/setup/stores', label: 'Store Setup',
    blurb: 'Store Setup: the store roster — code, address, market',
    aliases: ['Store Setup', 'Settings → Stores'],
  },
  sales_report_settings: {
    href: '/commcalc/sales-report', label: 'Sales Report',
    blurb: 'Sales Report: the ⚙ settings panel where classification / accessory definitions are set',
    aliases: [
      'Sales Report → ⚙️ Classification settings', 'Sales Report → ⚙ Classification settings',
      'Sales Report → Classification settings', 'Sales Report → Accessory settings',
      'Classification settings',
    ],
  },
  connectors: {
    href: '/commcalc/connectors', label: 'Connectors',
    blurb: 'Connectors: which feed supplies each data set, and whether it derives automatically',
    aliases: ['Connectors → Sales Transactions', 'Connectors'],
  },
  vision_settings: {
    href: '/vision/settings', label: 'Vision Settings',
    blurb: 'Vision Settings: turn the module on and configure cameras',
    aliases: ['Vision → Settings', 'Vision Settings'],
  },
  comm_onboarding: {
    href: '/commcalc/onboarding', label: 'Onboarding Wizard',
    blurb: 'Onboarding Wizard: add carriers and the rest of the tenant setup',
    aliases: ['Onboarding → Carrier', 'Onboarding Wizard'],
  },
  onboarding_intake: {
    href: '/onboarding/intake', label: 'Onboarding — Commission Intake',
    blurb: 'Onboarding — Commission Intake: drop a carrier statement, confirm the columns, answer which sign is money earned, bucket every label, tie out to the file\'s total',
    aliases: ['Onboarding → Commission Intake', 'Commission Intake'],
  },
  menu_layout: {
    href: '/admin/menu', label: 'Menu Layout',
    blurb: 'Menu Layout: rename, reorder and hide menu items',
    aliases: ['Menu Designer', 'Menu Layout'],
  },
  dashboard_designer: {
    href: '/admin/dashboards', label: 'Dashboard Designer',
    blurb: 'Dashboard Designer: arrange the tiles on a hub dashboard',
    aliases: ['Configuration → Dashboard Designer', 'Dashboard Designer'],
  },
  target_settings: {
    href: '/commcalc/targets/settings', label: 'Target Settings',
    blurb: 'Target Settings: set the monthly targets each store and rep is measured against',
    aliases: ['Target Settings'],
  },
  org_structure: {
    href: '/admin/org', label: 'Org Structure',
    blurb: 'Org Structure: the reporting tree — which unit each manager and employee sits in',
    aliases: ['Org Structure'],
  },
  employees_pay: {
    href: '/hr?tab=employees', label: 'HR → Employees & Pay',
    blurb: 'HR → Employees & Pay: set each person\'s pay (hourly or salary), lunch and face settings — one Save per row',
    aliases: ['HR → Employees & Pay', 'Employees & Pay'],
  },
  billing_usage: {
    href: '/admin/billing-usage', label: 'Billing — Usage & Pricing',
    blurb: 'Billing — Usage & Pricing: your company\'s plan, metered usage and statements',
    aliases: ['Billing — Usage & Pricing', 'Billing Usage & Pricing'],
  },
  // ── the landing tables' CONSUMERS (backend landing_identity.CONSUMERS → these keys; hrefs are NAV's) ──
  upload_files: { href: '/commcalc/upload', label: 'Upload Files', blurb: 'Upload Files: every report tile this company may upload', aliases: ['Upload Files', 'Upload page'] },
  exec_mtd: { href: '/commcalc/exec/mtd', label: 'Executive MTD', blurb: 'Executive MTD: activations, phones, bill payments, accessories per store / employee', aliases: ['Executive MTD', 'Exec MTD'] },
  sales_report: { href: '/commcalc/sales-report', label: 'Sales Report', blurb: 'Sales Report: classified sales lines per store, rep and day', aliases: ['Sales Report'] },
  gp_report: { href: '/commcalc/gp', label: 'Gross Profit', blurb: 'Gross Profit: revenue and GP per store from the sales lines', aliases: ['Gross Profit report', 'Gross Profit'] },
  daily_targets: { href: '/commcalc/targets', label: 'Daily Targets', blurb: 'Daily Targets: actuals against target from the classified sales lines', aliases: ['Daily Targets'] },
  rep_commissions: { href: '/commcalc', label: 'Rep commissions', blurb: 'Commissions dashboard: each rep\'s pay from their sales lines', aliases: ['Rep commissions', 'Commissions Dashboard'] },
  sales_recon: { href: '/commcalc/sales-recon', label: 'Sales Feed Recon', blurb: 'Sales Feed Recon: the monthly file against the daily feed at transaction grain', aliases: ['Sales Feed Recon'] },
  bill_payments: { href: '/commcalc/bill-payments', label: 'Bill Payments', blurb: 'Bill Payments: extracted from the sales lines beside the processor feed', aliases: ['Bill Payments report', 'Bill Payments'] },
  tax_collected: { href: '/commcalc/tax-collected', label: 'Tax Collected', blurb: 'Tax Collected: sales tax summed from the tax column', aliases: ['Tax Collected'] },
  inventory_sold_recon: { href: '/commcalc/inventory-sold-recon', label: 'Inventory vs Sold', blurb: 'Inventory vs Sold: on-hand units checked against sales and activations', aliases: ['Inventory vs Sold'] },
  imei_recon: { href: '/commcalc/imei-recon', label: 'IMEI Reconciliation', blurb: 'IMEI Reconciliation: sold IMEIs against inventory and the carrier feeds', aliases: ['IMEI Reconciliation'] },
  pl_statement: { href: '/accounts/pl', label: 'P&L Statement', blurb: 'P&L Statement: revenue, COGS and expenses per period', aliases: ['P&L Statement'] },
  device_history: { href: '/commcalc/device-history', label: 'Device History', blurb: 'Device History: each unit\'s timeline', aliases: ['Device History'] },
  device_line_reimbursement: { href: '/commcalc/device-line-reimbursement', label: 'Reimbursement per Line', blurb: 'Reimbursement per Line: per device, what the carrier reimbursed against what it cost and what the store charged', aliases: ['Reimbursement per Line', 'equipment reimbursement per line', 'reimbursement per device', 'rebate per line', 'cost per line', 'which devices did not get paid', 'device payment charged in the store', 'paid to another store'] },
  mdf_entitlement_coverage: { href: '/commcalc/mdf-entitlement-coverage', label: 'Subsidy Months Missing', blurb: 'Subsidy Months Missing: which store-month inside a store’s own ramp-up subsidy term never arrived', aliases: ['Subsidy Months Missing', 'mdf', 'ramp up subsidy', 'ramp-up subsidy', 'missing subsidy month', 'subsidy entitlement', '12 months subsidy', 'which store did not get the subsidy'] },
  inventory_recon: { href: '/commcalc/asset/inventory-recon', label: 'Inventory Recon', blurb: 'Inventory Recon: on-hand value by store', aliases: ['Inventory Recon'] },
  commission_ledger: { href: '/commcalc/commission-ledger', label: 'Commission Ledger', blurb: 'Commission Ledger: the carrier statement in five buckets', aliases: ['Commission Ledger'] },
  carrier_vs_pay: { href: '/commcalc/carrier-vs-pay', label: 'Carrier Earned vs Employee Paid', blurb: 'Carrier Earned vs Employee Paid: per rep, per month', aliases: ['Carrier Earned vs Employee Paid'] },
  whatif: { href: '/commcalc/whatif', label: 'What-If Analysis', blurb: 'What-If Analysis: carrier income headings under a changed plan', aliases: ['What-If Analysis'] },
  closing_recon: { href: '/closing/recon', label: 'Closing Reconciliation', blurb: 'Closing Reconciliation: register tenders and settlements beside the closing sheet', aliases: ['Closing Reconciliation'] },
  vendor_rebates: { href: '/commcalc/vendor-rebates', label: 'Vendor Rebate History', blurb: 'Vendor Rebate History: earned per line, beside collected', aliases: ['Vendor Rebate History'] },
  activations: { href: '/commcalc/activations', label: 'Activations', blurb: 'Activations: the POS activation-details basis', aliases: ['Activations'] },
  pay_discrepancy: { href: '/commcalc/discrepancy', label: 'Pay Discrepancy', blurb: 'Pay Discrepancy: sold-but-unpaid activations', aliases: ['Pay Discrepancy'] },
  kpi: { href: '/commcalc/kpi', label: 'KPI Metrics', blurb: 'KPI Metrics: the carrier portal\'s rep and store figures', aliases: ['KPI Metrics'] },
  ma_handsets: { href: '/commcalc/ma-handsets', label: 'Marketplace Handset COGS', blurb: 'Marketplace Handset COGS: handset fulfillment orders', aliases: ['Marketplace Handset COGS'] },
  pos_receipts: { href: '/pos/receipts', label: 'POS sales / receipts', blurb: 'POS sales / receipts: the sales rebuilt from the two landed sales reports, printable in the declared POS\'s receipt format', aliases: ['POS sales / receipts', 'Receipt Import'] },
  pos_inventory: { href: '/pos/inventory', label: 'POS Inventory — integrity flags', blurb: 'POS Inventory: units still in stock that the sales lines or the commission report say were sold, duplicates, and the adjust in / out ledger', aliases: ['POS Inventory', 'Integrity flags'] },
  // ── the two ways to calculate employee commission are presented on these two screens; each links the other ──
  commission_structure: { href: '/commcalc/commission-structure', label: 'Employee Commission Structure', blurb: 'Employee Commission Structure: the two ways to calculate employee commission, set up step by step', aliases: ['Employee Commission Structure', 'Commission Structure'] },
  incentive_plans: { href: '/commcalc/commission-plans', label: 'Incentive Plans', blurb: 'Incentive Plans: the plan editor — rules, tiers, assignments, and each plan\'s commission basis', aliases: ['Incentive Plans', 'plan editor'] },
  daily_incentive_rules: { href: '/commcalc/incentive-rules', label: 'Daily Incentive Rules', blurb: 'Daily Incentive Rules: what a day\'s declared categories pay each employee — per unit, a percentage of their own sales, or a pool over a store threshold', aliases: ['daily incentive', 'incentive rules', 'daily payout', 'per unit commission', 'cash pool', 'daily bonus', 'service commission'] },
  daily_incentive_day: { href: '/commcalc/daily-incentive', label: 'What a Day Pays', blurb: 'What a Day Pays: one store-day run through the daily incentive rules — who is owed what, and why every rule paid what it paid, including the ones that paid nothing. Not the carrier accrual (that is Daily Commission)', aliases: ['what a day pays', 'what does the day pay', 'what do we owe for the day', 'who earned what', 'why did this rule pay nothing', 'daily incentive payout', 'pool split'] },
  // ── the franchise royalty report (mig 1022, index §37) — its own module page + its reconciliation ──
  royalty_report: { href: '/accounts/royalty', label: 'Franchise Royalty Report', blurb: 'Franchise Royalty Report: the monthly royalty statement per center, checked against its own totals and the fee rule', aliases: ['Franchise Royalty Report', 'Royalty Report'] },
  royalty_recon: { href: '/accounts/royalty/recon', label: 'Royalty vs Daily Sales', blurb: 'Royalty vs Daily Sales: each royalty sales line against the daily report(s) summed over the month', aliases: ['Royalty vs Daily Sales'] },
  // NOT registered: "Metric Source of Truth". Copy on Cash Recon (Management) names it, but no such
  // page exists anywhere in NAV or under app/ — inventing an href would be worse than the gap. It is
  // reported to the owner as a named destination with nothing behind it.
}

// The NAV href a destination gates against is `rbac.navPath` (the #anchor and the query removed) — ONE
// home, shared with the sidebar's deep-link entries (index §19.40); this file kept its own copy until then.

// ── THE GATE ────────────────────────────────────────────────────────────────────────────────────
/**
 * Can this viewer open `href`? Mirrors the sidebar's gate exactly (`canSeeItem` over that page's own
 * NAV entry). RBAC applies only while login is enforced and a session exists — the open app shows
 * everything, exactly as the sidebar does. An href with no NAV entry is NOT linkable: there is no
 * menu to gate against, so we refuse rather than guess (that gap is a `rbac.ts` fix, not a runtime one).
 */
export function useCanOpen(): (href: string) => boolean {
  const { permissions, session, rbacEnabled } = useAuth()
  const byHref = useMemo(() => {
    const m = new Map<string, NavItem>()
    for (const g of TENANT_NAV) for (const it of g.items) if (!m.has(it.href)) m.set(it.href, it)
    return m
  }, [])
  return useCallback((href: string) => {
    const item = byHref.get(navPath(href))
    if (!item) return false
    if (rbacEnabled === false || !session) return true
    return canSeeItem(permissions, item)
  }, [byHref, permissions, session, rbacEnabled])
}

/** Convenience for a single destination. */
export function useCanOpenScreen(to: ScreenKey): boolean {
  const can = useCanOpen()
  return can(SCREENS[to].href)
}

const LINK_STYLE: CSSProperties = { color: 'inherit', fontWeight: 700, textDecoration: 'underline' }

// ── INLINE LINK ─────────────────────────────────────────────────────────────────────────────────
/**
 * The screen's name, as a link. For a viewer who could not open it, the SAME words render as plain
 * text — the sentence still makes sense, and nobody is pointed at a 403.
 */
export default function ScreenLink(
  { to, children, style }: { to: ScreenKey; children?: ReactNode; style?: CSSProperties },
) {
  const dest = SCREENS[to]
  const allowed = useCanOpenScreen(to)
  const body = children ?? dest.label
  if (!allowed) return <b>{body}</b>
  return (
    <Link href={dest.href} title={dest.blurb} style={{ ...LINK_STYLE, ...style }}>{body}</Link>
  )
}

// ── STANDALONE AFFORDANCE ───────────────────────────────────────────────────────────────────────
/**
 * The button form (what `SalesTaxRateLink` has always been). Renders NOTHING for a viewer who may not
 * open the target — a standalone button is not part of a sentence, so hiding it loses nothing.
 */
export function Signpost(
  { to, label, title, icon, style }:
  { to: ScreenKey; label?: string; title?: string; icon?: string; style?: CSSProperties },
) {
  const dest = SCREENS[to]
  const allowed = useCanOpenScreen(to)
  if (!allowed) return null
  return (
    <Link href={dest.href} className="btn btn-secondary" title={title || dest.blurb}
      style={{ fontSize: 12, padding: '5px 10px', whiteSpace: 'nowrap', ...style }}>
      {icon ? `${icon} ` : ''}{label || dest.label}
    </Link>
  )
}

// ── LINKIFY A STRING ────────────────────────────────────────────────────────────────────────────
// The half that matters for BACKEND-authored prose. A backend note cannot carry JSX, and it should
// not have to: it already names the screen. This scans the sentence for a registered spelling and
// turns that spelling into a (self-gating) link, leaving every other character untouched.
type Alias = { key: ScreenKey; alias: string }
const ALIASES: Alias[] = Object.entries(SCREENS)
  .flatMap(([key, d]) => d.aliases.map(alias => ({ key: key as ScreenKey, alias })))
  // longest first, so "Closing → Tender Config" wins over "Tender Config"
  .sort((a, b) => b.alias.length - a.alias.length)

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// One pass, one regex. `\b` would fail against "→"/"&", so the boundary is done by hand: a match may
// not be preceded or followed by a word character (so "Employees module" inside a longer word is not
// hit, but "…under Cash Setup." is).
const ALIAS_RE = new RegExp(`(?<![A-Za-z0-9])(${ALIASES.map(a => esc(a.alias)).join('|')})(?![A-Za-z0-9])`, 'gi')
const KEY_BY_ALIAS = new Map<string, ScreenKey>(ALIASES.map(a => [a.alias.toLowerCase(), a.key]))

/** Split a string into plain runs and destination hits. Exported for the DB-free harness. */
export function splitScreenMentions(text: string): Array<{ text: string; screen?: ScreenKey }> {
  const src = String(text ?? '')
  if (!src) return []
  const out: Array<{ text: string; screen?: ScreenKey }> = []
  let last = 0
  ALIAS_RE.lastIndex = 0
  for (let m = ALIAS_RE.exec(src); m; m = ALIAS_RE.exec(src)) {
    const key = KEY_BY_ALIAS.get(m[1].toLowerCase())
    if (!key) continue
    if (m.index > last) out.push({ text: src.slice(last, m.index) })
    out.push({ text: m[1], screen: key })
    last = m.index + m[1].length
  }
  if (last < src.length) out.push({ text: src.slice(last) })
  return out
}

/**
 * Render a prose string with every named destination linked. Use this wherever a NOTE/hint/error
 * string produced elsewhere (the backend, a shared constant) is printed verbatim.
 */
export function LinkedText({ text, style }: { text?: string | null; style?: CSSProperties }) {
  const parts = useMemo(() => splitScreenMentions(text || ''), [text])
  return (
    <>
      {parts.map((p, i) => p.screen
        ? <ScreenLink key={i} to={p.screen} style={style}>{p.text}</ScreenLink>
        : <Fragment key={i}>{p.text}</Fragment>)}
    </>
  )
}
