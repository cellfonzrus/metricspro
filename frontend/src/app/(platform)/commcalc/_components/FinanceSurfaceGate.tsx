'use client'
// THE CLIENT MIRROR for the commcalc surfaces that read FINANCE money — index §CORE-89.
//
// OWNER DECISION 2026-12-15, answering a card put to him by access-probe run 350: the finance
// permission he ruled on for the books on 2026-12-13 (§CORE-80) also covers VENDOR PAYABLES. The
// backend now gates all 21 payables operations on its APIRouter, so without this an ungranted
// caller would open Vendor Payables or the Cash Calendar and see a page of failed requests instead
// of a sentence naming the permission to ask for.
//
// ★ WHICH KEYS OPEN FINANCE IS NOT COPIED HERE ★ — `FINANCE_GRANTS` and `hasAnyDataGrant` come from
// the SHARED `@/lib/rbac` (READ, never edited — AGENT_CONTRACT §1), the same one home the accounts
// layout dereferences, so a key added to finance opens these pages without an edit here. A second
// list of finance keys is exactly the divergence the house rules forbid.
//
// The LOCK NOTE itself is the accounts group's `RestrictedReport`, imported rather than re-drawn:
// one restricted page should look like every other restricted page.
//
// MIRROR ONLY, and deliberately LENIENT while permissions load (see `hasDataGrant`): the server
// decides and answers 403. An optimistic PASS is corrected by the backend; an optimistic REFUSAL
// would hide a screen from the people who own it, and ★ NO LOCKOUT ★ is a defect of equal weight.
import { hasAnyDataGrant, FINANCE_GRANTS } from '@/lib/rbac'
import { useAuth } from '@/lib/auth-context'
import { RestrictedReport } from '../../accounts/_components/ReportGate'

/** Wraps a commcalc surface whose figures are the company's money. */
export function FinanceSurfaceGate({ title, subtitle, children }:
  { title: string; subtitle?: string; children: React.ReactNode }) {
  const { permissions, loading } = useAuth()
  if (loading) return <>{children}</>
  if (hasAnyDataGrant(permissions, FINANCE_GRANTS)) return <>{children}</>
  return <RestrictedReport title={title} grantKey="finance_statements" subtitle={subtitle} />
}
