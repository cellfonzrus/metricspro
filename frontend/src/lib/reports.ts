import { Permissions, Scope, canSeeItem } from '@/lib/rbac'

// Canonical catalog of REPORTS across every module — the single source for the unified Reports hub
// (/reports) and the employee portal surfacing. Curated (not every nav item is a report); keep in
// sync when a new report page ships.
export type ReportDef = { href: string; label: string; module: string; scopes?: Scope[]; desc?: string }
export type PortalCfg = Record<string, { enabled: boolean; roles: string[]; label?: string; category?: string }>

export const REPORT_CATEGORIES: { category: string; reports: ReportDef[] }[] = [
  { category: 'Commissions', reports: [
    { href: '/commcalc', label: 'Commissions Dashboard', module: 'commissions' },
    { href: '/commcalc/exec', label: 'Owner Overview', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/activations', label: 'Activations', module: 'commissions', scopes: ['all', 'market'], desc: 'POS Activation Details basis of truth — distinct devices by market/store, Upgrade toggle, and automatic reconciliation against the sales feed' },
    { href: '/commcalc/schematic', label: 'System Schematic', module: 'commissions', scopes: ['all'], desc: 'Data-lineage map: how ingested data and metrics feed each other, with code references and plain-English effects' },
    { href: '/commcalc/reports-index', label: 'Reports Index', module: 'commissions', scopes: ['all', 'market'], desc: 'A searchable directory of every report on the platform — what each shows, who can see it, and whether it is live for you and what data feeds it' },
    { href: '/commcalc/onboarding', label: 'Setup Wizard', module: 'commissions', scopes: ['all'], desc: 'Guided onboarding: every data feed & config the platform needs, whether it is set up for you, and where to complete each one' },
    { href: '/commcalc/integrations', label: 'Integrations', module: 'commissions', scopes: ['all'], desc: 'One page for every data connection & import — plain-English purpose, live connected/not-set-up status, and a 2-step setup wizard for each' },
    { href: '/commcalc/gp', label: 'Gross Profit', module: 'commissions' },
    { href: '/commcalc/kpi', label: 'KPI Metrics', module: 'commissions' },
    { href: '/commcalc/kpi-failing', label: 'Failing KPIs', module: 'commissions', scopes: ['all', 'market'], desc: 'High-level overview of every KPI below target — org, market and store grain with rep drill-down' },
    { href: '/commcalc/zero-sales', label: 'Zero Sales', module: 'commissions', scopes: ['all', 'market'], desc: "Store-days — and the rep-days underneath them — with no activation and no upgrade, over any date range. A day counts as zero only when the feed DID carry that store and none of its transactions was an activation or upgrade; a day nothing landed for reads 'not reported', never 0, and is never counted towards a run of consecutive zero days. Managers are emailed after N consecutive zero trading days (config, house default 2)." },
    { href: '/commcalc/coaching', label: 'Rep Coaching', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/sales-analyzer', label: 'Retention Analysis', module: 'commissions', scopes: ['all', 'market', 'store'], desc: '3-month retention by rep/store — cohort retained vs churned, driven by whether the month-3 residual was paid' },
    { href: '/commcalc/sales-comparison', label: 'Sales Comparison', module: 'commissions', desc: 'Month-over-month / year-over-year change per item sold (phones, BYOD, accessories, tablets, financing) across all stores — in units AND dollars, with each store\u2019s store expenses on the same two months beside them' },
    { href: '/commcalc/peer-comparison', label: 'Peer Sales Comparison', module: 'commissions', scopes: ['all', 'market'], desc: 'Stores grouped by bill-payment volume — the measure of people through the door — then compared on total boxes (with the new / port / BYOD / upgrade / swap / tablet split), add-a-line, family plan %, accessory $ and accessory $ per box. Within a band the footfall is the same, so a gap is sell-through rather than location; each store is scored against its own band median and best.' },
    { href: '/commcalc/targets/report-cards', label: 'Manager Report Cards', module: 'commissions', scopes: ['all', 'market'], desc: 'Every item assigned to a district manager for each of their stores — the four target categories, conversion, and keeping up with stores of the same footfall — each one checked off by the system as met, missed, or no target set, and scored over the items that actually had a target. The card below it rolls the same check-off up to the manager above, a row per district manager, so accountability does not stop at the district. A store the org tree cannot place is listed separately with the reason, never dropped and never given a guessed owner.' },
    { href: '/commcalc/spiff-impact', label: 'Spiff Impact', module: 'commissions', scopes: ['all', 'market'], desc: 'Pick one carrier pay type and see, per store, what it is worth to the commission payout revenue (its share of the P&L line it actually books to), by how much it raises net profit (profit with it against profit without it, from the stored per-store P&L), and which stores are not earning it on the boxes they sell — ranked inside each store’s own bill-payment traffic band, so the gap is sell-through and not footfall.' },
    { href: '/commcalc/weekly-review', label: 'Weekly Performance Review', module: 'admin', desc: 'The Monday review pack, one report per market and one consolidated for the company: profit by store, sales and lines growth against the week before, the accessory gap against each store\u2019s own saved target, commission by rep, the reps the action plan says are behind, inventory aging per carrier against THAT carrier\u2019s own declared selling window, and payroll. Every figure is read from the report that already owns it, and an item nobody measured says so in words and carries no figure \u2014 never a 0. The week is always the one that closed before the meeting; it is generated on demand and, when the standing run is on, at the end of each week. An administrator sees every market\u2019s pack; a manager at market level or wider sees the consolidated company pack plus one pack per market they are ASSIGNED to manage (explicit manager assignments only, never where somebody is placed), and never another manager\u2019s market. The report\u2019s settings and the stored weekly pack stay administrators-only. Enforced on the server, not by hiding the tile.' },
    { href: '/commcalc/month-focus', label: 'This Month’s Focus', module: 'commissions', scopes: ['all', 'market'], desc: 'What this month is about, declared at the start of it by a market manager or above: the focus in their own words, which carrier pay type is driving the month’s spiffs, the temporary spiffs on the table with their rate and window, and a note on targets. The page also says what the month still owes — the weekly check-in, the stores with no saved target, and any declared spiff the pay config does not actually carry, or any spiff being paid that the month never named. Each suggestion in the plays panel is a rule over a measured number and shows the figure behind it.' },
    { href: '/commcalc/accessory-target-plan', label: 'Accessory Target Allocation', module: 'commissions', scopes: ['all', 'market'], desc: 'Set one company accessory sales goal — a fixed total, or a % up or down from a named basis — and the report works out the target each store should carry, weighted by its own accessories-per-box over the last two months against the boxes it is projected to sell. Shows each of the last two months in its own column, month to date, the projected month-end, the target in force and the extension needed to meet the goal, then assigns the result to every store or just the ones picked from the multi-select. A store that sold boxes and attached nothing is weighted at the company rate and flagged, never given a $0 target.' },
    { href: '/commcalc/product-mix', label: 'Product Mix & Ports', module: 'commissions', scopes: ['all', 'market'], desc: 'What each store and each rep actually sold — which handset, and what the customer paid for it, banded free / budget / mid / premium — set against accessory $ per box and the share of their boxes that ported in. A rep is flagged only when BOTH are below the median of the reps in view, because the two signals correlate only weakly and a blended score would hide the rep who ports well and attaches nothing. Shows the carrier\u2019s own port-in rate per store beside ours, measures the relationship between the cheap-device share and both outcomes every run rather than assuming it, and hands the lagging stores to the Peer Sales Comparison\u2019s own band, median and coaching sentence so this screen and the action plan name the same stores.' },
    { href: '/commcalc/accessory-order-plan', label: 'Accessory Order Plan', module: 'commissions', scopes: ['all', 'market'], desc: 'What accessories to buy for the next few months, worked out from the device models the stores actually sold over the last few. Ranks every model best seller first with its month-by-month units, its own monthly average and its share of demand, then asks you to mark each one Current or End of life \u2014 and projects ONLY the models you have ruled on, so an un-ruled model is reported as waiting rather than quietly treated as retired or as still selling. The order is one case, one screen protector, one USB-C to USB-C cable and one charging cube per projected device by default, with the case quantity split across a declared colour mix (house default: blacks and blues 70%, pinks and reds 30%) by a largest-remainder pass so the colour column always foots to the case total. Store and market filters, and both the look-back and the planning window, are yours to set. A model that launched mid-window is averaged over the months it was actually selling, not the whole look-back.' },
    { href: '/commcalc/cash-calendar', label: 'Cash Calendar', module: 'assets', scopes: ['all', 'market'], desc: 'Expected money IN and money OWED out on the same days, with the net and a running position carried forward \u2014 what is left after offsetting. The owed side is the Daily Owed figure itself, read through the one shared source, so the two reports can never disagree. The expected side is each tenant\u2019s OWN declared inbound feed placed on the days that carrier\u2019s DECLARED payout cycle pays \u2014 weekly on a day, twice a month, monthly, a net-days lag, or the statement\u2019s own date. A carrier whose cycle nobody has declared reads NOT MEASURED and the net is withheld, never $0.00: a zero there would promise cash nobody ever promised.' },
    { href: '/commcalc/comp-trend', label: 'Total Compensation', module: 'commissions', scopes: ['all', 'market'] },
    // DM GATE — mirrors the rbac.ts NAV row 1:1 (owner directive 2026-08-07). This catalog is the
    // SECOND door to the same page (Report Center /reports + the employee portal), and clearedFor()
    // gates it with canSeeItem() on THIS object — so without the same `scopes` a store-scoped user
    // would still be shown a Flags link here that the layout Guard (canAccessPath, which reads NAV)
    // then bounces: the "the tab is there but clicking it does nothing" class. Chargebacks already
    // carries the pair; Flags now matches it on both surfaces.
    { href: '/commcalc/flags', label: 'Flags', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/chargebacks', label: 'Chargebacks & Fraud', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/accessory-flags', label: 'Accessory Flags', module: 'commissions', scopes: ['all', 'market'] },
    // DM GATE mirrored 1:1 from the rbac.ts NAV row: this catalog is the SECOND door to the same
    // page and clearedFor() gates it with canSeeItem() on THIS object, so without the same `scopes`
    // a store-scoped user would be shown a link the layout Guard then bounces.
    { href: '/commcalc/commission-withholding', label: 'Commission Withholding', module: 'commissions', scopes: ['all', 'market'], desc: 'Every activation the carrier took commission back on, with what was taken, whether commission landed against the same activation in a later month and in which months, the processor payment actually made against it shown in parallel and never netted against the clawback, and the appeal state a manager set. An activation that could not be looked up is reported as not known, never as a loss.' },
    { href: '/commcalc/discrepancy', label: 'Pay Discrepancy', module: 'commissions', desc: 'Underpaid / unpaid activations per month — the carrier bounty gap engine, plus POS activations verified against the payment processor\'s commission feeds: sold-but-unpaid rows attributed via uploadable business rules, or flagged "no business rule configured"' },
    { href: '/commcalc/imei-rebates', label: 'IMEI Rebate Reconciliation', module: 'commissions', scopes: ['all', 'market', 'store'] },
    { href: '/commcalc/carrier-vs-pay', label: 'Carrier Earned vs Employee Paid', module: 'commissions', scopes: ['all', 'market'], desc: "Per rep, per month: what the carrier statement (or the processor payment feed) says we earned on that rep's activations, against what we actually paid them. Two different ledgers — dealer revenue and payroll expense — reported side by side and never summed. An un-uploaded feed reads 'not reported', never $0.00 earned, and no margin is published for a rep whose carrier side was not measured." },
    { href: '/commcalc/vendor-rebates', label: 'Vendor Rebate History (earned, per line)', module: 'commissions', scopes: ['all', 'market'], desc: 'Every rebate/commission line the carrier statement says it OWES, landed per component. Earned and Collected are reported separately and never summed — this feed proves no payment and books nothing to the P&L, GP or payout.' },
    { href: '/commcalc/ma-handsets', label: 'Marketplace Handset COGS', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/device-cost-recon', label: 'Device Cost Reconciliation', module: 'commissions', scopes: ['all', 'market'] },
    { href: '/commcalc/sales-recon', label: 'Sales Feed Recon', module: 'commissions', scopes: ['all', 'market'] },
  ] },
  { category: 'Flags & Compliance', reports: [
    // MANAGEMENT WATCHDOG (owner ask 2026-10-05, index §53): "keep these reports in management
    // dashboard under different reports so it is easy for the management to review each area and
    // take appropriate action". The board, then each AREA as its own report so one person can own
    // one area end to end. DM GATE mirrored 1:1 from the rbac.ts NAV rows — this catalog is the
    // SECOND door to the same pages and clearedFor() gates it with canSeeItem() on THESE objects,
    // so without the same `scopes` a store-scoped user would be shown a link the layout Guard then
    // bounces (the "the tab is there but clicking it does nothing" class).
    { href: '/watchdog', label: 'Management Watchdog', module: 'commissions', scopes: ['all', 'market'], desc: 'Every finding the platform raises, grouped by the part of the business you would go and act on — cash and closing, voids and returns, sales against commission, fraud, port-outs, inventory, distributor, and feed integrity. Each area opens its own report. A finding stays until somebody rules on it and clears itself when its cause is fixed; nothing is deleted, so the decision trail survives. An area with nothing open says so in words rather than showing a bare 0, and a finding whose kind is not registered is counted under Unclassified rather than hidden.' },
    { href: '/watchdog/cash', label: 'Watchdog · Cash & Closing', module: 'commissions', scopes: ['all', 'market'], desc: 'Drawer and card variances on store-days that were accepted, waved through on the final try while still mismatched, or submitted and never corrected — plus the same person turning up on repeated variance days. Every figure is the close gate\'s OWN recorded comparison, never recomputed, and a store-day the sales feed never carried shows no variance rather than a fabricated zero.' },
    { href: '/watchdog/voids', label: 'Watchdog · Voids, Returns & Waived Fees', module: 'commissions', scopes: ['all', 'market'], desc: 'Reversed and returned transactions above the allowed share, one device both sold and voided, voided lines carrying nobody\'s name, and activations with no setup fee charged. The classification is the commission path\'s own rule read a second way, so what counts as a void here is what counts as a void for pay.' },
    { href: '/watchdog/void-register', label: 'Void & Return Register', module: 'commissions', scopes: ['all', 'market'], desc: 'Every voided, returned and unnamed sales line for the period, with the rate by person and by store. These lines are already excluded from commission and gross profit — this is the first place they are counted rather than only thrown away. A rate reads "—", never 0%, where there were no lines to measure.' },
    { href: '/watchdog/commission', label: 'Watchdog · Carrier Commission', module: 'commissions', scopes: ['all', 'market'], desc: 'Commission the carrier owes us and has not paid: commission clawed back, a line it paid for at activation and then stopped paying residual on, and a line it paid an activation for and has never paid a residual on.' },
    // ADDED 2026-12-16 (OWNER DIRECTIVE, index §COMMCALC-133.12). The three findings on this page
    // compare the tenant's own daily sales feed against its own month-end sales file and read no
    // carrier commission feed, so they moved off the commission page onto one of their own.
    { href: '/watchdog/sales_record', label: 'Watchdog · Sales Records & Month-End Files', module: 'commissions', scopes: ['all', 'market'], desc: 'Sales the daily feed and the month-end sales file disagree about — a sale in one and not the other, a sale whose totals differ between them, and a closed month whose month-end file never arrived. These are gaps in our own sales record, not money a carrier owes.' },
    // ADDED 2026-12-16 alongside it: this area has existed since 2026-10-09 (index §61) and was
    // never listed here, so its page was unreachable from the report index. Same class of defect as
    // the stale copy above — a page list typed beside the registry instead of derived from it.
    { href: '/watchdog/sales', label: 'Watchdog · Sales & Sell-through', module: 'commissions', scopes: ['all', 'market'], desc: 'Stores and reps whose own sell-through is behind what the same traffic produced elsewhere — numbers not ported in, and accessories not attached to the boxes that were sold.' },
    { href: '/watchdog/fraud', label: 'Watchdog · Fraud & Identity', module: 'commissions', scopes: ['all', 'market'], desc: 'One device used on several lines, and activation patterns that do not look like retail selling.' },
    { href: '/watchdog/churn', label: 'Watchdog · Port-outs & Churn', module: 'commissions', scopes: ['all', 'market'], desc: 'Subscribers that ported out, were transferred to another dealer, or were suspended for non-payment, banded by how soon after the sale.' },
    { href: '/commcalc/device-line-reimbursement', label: 'Reimbursement per Line', module: 'commissions', scopes: ['all', 'market'], desc: 'One row per device the distributor claims a reimbursement for: what it claimed, what the device cost, what the store charged for it, and what the carrier’s own per-line feed actually paid — at this store and at any other. A device the carrier paid a DIFFERENT store for is its own verdict and never counted as unpaid, because the distributor books the claim to the store the device was stocked to while the carrier pays the store it was activated at. A device with nothing paid anywhere in a month whose statement arrived short is reported not measured with the missing days named, never as “never paid”. Reads the carrier side one month either side of the claim, because the distributor settles after the carrier pays as often as before it.' },
    { href: '/commcalc/device-line-reimbursement?view=transferred', label: 'Activated at Another Store', module: 'commissions', scopes: ['all', 'market'], desc: 'Every phone whose cost sits on one store while the carrier paid ANOTHER store for it — who sold it and where, the selling price, the device cost and the reimbursement on one row. The distributor books the rebate to the store the device was stocked to; the carrier pays the store it was activated at, so one store carries the cost and another receives the money. Measured live for September 2026: 112 devices and $35,383.88 across the estate, with a further 23 worth $6,164.95 reported not measured because two store records claim one of the two addresses, so the transfer cannot be told from one store spelled twice. A deep link into Reimbursement per Line, so the two surfaces can never state different numbers.' },
    { href: '/commcalc/mdf-entitlement-coverage', label: 'Subsidy Months Missing', module: 'commissions', scopes: ['all', 'market'], desc: 'A ramp-up subsidy is a fixed number of months PER STORE. One row per store-month inside a store’s own entitlement: received, missing, or not yet owed — with every missing store-month named, store and month. A month in which no payment of this kind reached us for ANY store is kept in its own bucket and never counted as a gap, because that is a month of OUR feed that did not arrive and not the carrier withholding it. A month that has not finished is not owed. And a store whose FIRST entitled month has not been declared is reported NOT MEASURED with that reason named — nothing in the carrier’s feed says when a store’s term began, so a month with no payment cannot be told apart from the entitlement running out, and reporting a whole term of absences against an invented window would be a fabricated accusation. Measured live 2026-10-10: six stores, 44 payments and $287,500.00 from March 2026, of which two stores stopped — one after September and one after July — four store-months named and awaiting each store’s declared start month.' },
    { href: '/watchdog/inventory', label: 'Watchdog · Inventory & Assets', module: 'commissions', scopes: ['all', 'market'], desc: 'Units the ledger and the shelf disagree about, devices reimbursed below the published rate, returns never credited, and devices sold below cost.' },
    { href: '/watchdog/distributor', label: 'Watchdog · Distributor & Payables', module: 'commissions', scopes: ['all', 'market'], desc: 'Invoices due and overdue, credit memos that do not reconcile, and rebates earned but never received.' },
    { href: '/watchdog/feed', label: 'Watchdog · Feed & Data Integrity', module: 'commissions', scopes: ['all', 'market'], desc: 'A store or payment type the platform received data for but cannot place — a gap that makes every other number for that store wrong.' },
    { href: '/compliance', label: 'Flags & Compliance Dashboard', module: 'commissions', scopes: ['all', 'market'], desc: 'Per-queue open counts across every flag, exception and compliance queue on the platform — each count is the same query as the page that owns the queue, and a probe that fails shows "—" rather than a fake 0' },
    // DM GATE mirrored 1:1 from the rbac.ts NAV row above: this catalog is the SECOND door to the
    // same page, and clearedFor() gates it with canSeeItem() on THIS object — without the same
    // `scopes` a store-scoped user would be shown a link the layout Guard then bounces.
    { href: '/commcalc/manager-followup', label: 'Follow Up With Managers', module: 'commissions', scopes: ['all', 'market'], desc: 'Every pending job a manager owns, rolled up per store and queue with the age of the oldest — what has passed the escalation age reaches the manager above the owner too. Open items carrying no store are counted and named rather than dropped, and any queue that cannot yet be assigned per manager is listed with the reason, so the board is never read as "that is everything". A digest goes out daily at the configured time by WhatsApp and email.' },
  ]},
  { category: 'Targets', reports: [
    { href: '/commcalc/targets', label: 'Daily Targets', module: 'targets', scopes: ['all', 'market', 'store'] },
    { href: '/commcalc/targets/action-plan', label: 'Action Plan', module: 'targets', scopes: ['all', 'market', 'store'] },
    { href: '/commcalc/targets/my', label: 'My Targets', module: 'targets' },
  ] },
  { category: 'Team', reports: [
    { href: '/storeops/team', label: 'My Team', module: 'storeops', scopes: ['all', 'market', 'store'] },
  ] },
  { category: 'Asset', reports: [
    // Neutral label (owner 2026-09-04): "Asset Ledger" is Boost-side vocabulary; the page itself is
    // carrier-gated in NAV_CARRIERS, and this catalog label stays carrier-neutral.
    { href: '/commcalc/asset', label: 'Assets', module: 'asset' },
  ] },
  { category: 'Distributor', reports: [
    { href: '/commcalc/vip', label: 'Distributor Invoices', module: 'vip' },
  ] },
  { category: 'Accounts', reports: [
    { href: '/accounts', label: 'Accounts Dashboard', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/pl', label: 'P&L Statement', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/balance-sheet', label: 'Balance Sheet', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/recon', label: 'Reconciliation', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/residual-per-sub', label: 'Residual per Subscriber', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/trends', label: 'Trends (all metrics)', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/analysis', label: 'Financial Analysis (charts · projections · valuation)', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/cash-flow', label: 'Cash Flow Statement', module: 'accounts', scopes: ['all', 'market'] },
    { href: '/accounts/liabilities-due', label: 'Current Monetary Liabilities', module: 'accounts', scopes: ['all', 'market'], desc: 'Owed to distributor, payments due this week, payroll & payroll tax due, rents and recurring expenses due — per store' },
    { href: '/accounts/device-purchases', label: 'Device Purchases', module: 'accounts', scopes: ['all', 'market'], desc: 'Cost of every phone/device the distributor billed us in a period, segregated by company and by store. PURCHASES (what was billed) — deliberately separate from device COGS (what the units we sold cost us)' },
    { href: '/accounts/device-payable', label: 'Device Payable as at a date', module: 'accounts', scopes: ['all', 'market'], desc: 'Of the devices already billed to us on a chosen day, which ones had not yet been paid for — by company and by store. A BACKDATED payable read from each unit\u2019s own payment date, not from a current status; non-device items (chargebacks, fees, SIMs) are reported separately on a billed basis' },
  ] },
  { category: 'StoreOps', reports: [
    { href: '/storeops/reports', label: 'Hours / Payroll Reports', module: 'storeops', scopes: ['all', 'market'] },
    { href: '/storeops/payroll', label: 'Payroll', module: 'storeops', scopes: ['all', 'market'] },
  ] },
  { category: 'Daily Closing', reports: [
    { href: '/closing', label: 'Closing Dashboard', module: 'closing', scopes: ['all', 'market', 'store'] },
    { href: '/closing/recon', label: 'Closing Reconciliation', module: 'closing', scopes: ['all', 'market'] },
  ] },
]

const asNav = (r: ReportDef) => ({ href: r.href, label: r.label, icon: '', module: r.module, scopes: r.scopes })

// Does the report's clearance (module + scope) allow this user? (Roles & Access rules.)
export function clearedFor(perms: Permissions, r: ReportDef): boolean {
  return canSeeItem(perms, asNav(r) as any)
}

// Reports to surface in a user's portal: enabled in config + role allowed + has clearance.
export function myPortalReports(perms: Permissions, roleName: string | null, cfg: PortalCfg) {
  const out: { category: string; reports: ReportDef[] }[] = []
  for (const grp of REPORT_CATEGORIES) {
    const reports = grp.reports.filter(r => {
      const c = cfg[r.href]
      if (!c || !c.enabled) return false
      if (c.roles && c.roles.length && roleName && !c.roles.includes(roleName)) return false
      return clearedFor(perms, r)
    })
    if (reports.length) out.push({ category: grp.category, reports })
  }
  return out
}
