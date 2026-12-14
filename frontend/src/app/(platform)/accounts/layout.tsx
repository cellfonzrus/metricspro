'use client'
// ONE GATE FOR THE WHOLE ACCOUNTS MODULE — the client mirror of the backend's one gate
// (`account/router.require_finance_access`, index §CORE-80).
//
// OWNER DIRECTIVE 2026-12-13: *"The access to finance should be limited to the people who are
// allowed for the role access. Nobody else can see that. Also, this is only limited to the admin
// right now for all companies. If there is anybody else, get them out of it right away."*
//
// WHY A LAYOUT AND NOT A GATE PER PAGE. There are 17 pages under /accounts and the question they
// each ask is the same one. A layout is this group's single home for it, so a page added later
// inherits the gate instead of having to remember it — the same reason the royalty router declares
// its gate on the `APIRouter` rather than in 21 endpoints. The lock
// (`harness_finance_read_needs_a_grant.py`) fails the build if this file stops asking.
//
// MIRROR ONLY. The backend decides and answers 403; this exists so an ungranted caller sees a lock
// note naming the permission instead of a page of failed requests. It is deliberately LENIENT while
// permissions load and errs toward SHOWING (see `hasDataGrant`) — an optimistic pass is corrected by
// the server, while an optimistic refusal would hide finance from the people who own it.
//
// ANY ONE KEY OPENS ITS OWN PAGE. A role granted only `residual_per_sub` reaches that report without
// being handed the books, which is exactly what the backend's `keys` argument does.
//
// IT GATES ON THE FINANCE KEYS, NOT ON EVERY CLOSED KEY. The closed-key set is now derived
// from the whole DATA_GRANTS registry (index §CORE-83), and gating here on that set would let a role
// granted `customer_360` open the books. `FINANCE_GRANTS` is this module's own set.
import { hasAnyDataGrant, FINANCE_GRANTS } from "@/lib/rbac"
import { useAuth } from '@/lib/auth-context'
import { RestrictedReport } from './_components/ReportGate'

export default function AccountsLayout({ children }: { children: React.ReactNode }) {
  const { permissions, loading } = useAuth()
  if (loading) return <>{children}</>
  if (hasAnyDataGrant(permissions, FINANCE_GRANTS)) return <>{children}</>
  return (
    <RestrictedReport
      title="Finance"
      grantKey="finance_statements"
      subtitle="The P&L, balance sheet, cash flow, journal, royalty and the cost/profit centres."
    />
  )
}
