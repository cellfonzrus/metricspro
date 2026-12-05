'use client'

/**
 * WHO A KPI SURFACE LEFT OUT — one component, every page (index §COMMCALC-100).
 *
 * Owner ruling 2026-12-05: *"Non selling manager is not assessed on kpi"*, reports only, pay
 * unchanged. Every endpoint that judges a person's KPI performance now returns the same
 * `assessment` block, so the words a page prints about it live HERE rather than once per page — a
 * second copy of this sentence is the divergence this house keeps paying for.
 *
 * THREE FACTS, NEVER CONFLATED:
 *   · who was left out (names, so a count that shrank is never a mystery);
 *   · a declaration that reached nobody in view — on a filtered report that often just means the
 *     person is out of view, so the wording says *not in view*, never *wrong*;
 *   · the setting could not be READ at all, which is not the same as nobody being exempt.
 */

export interface KpiAssessment {
  not_assessed?: string[]
  not_assessed_count?: number
  declared_unmatched?: string[]
  unavailable?: boolean
  basis?: string
}

export default function KpiAssessmentNote({ assessment, what = 'this report' }:
  { assessment?: KpiAssessment | null, what?: string }) {
  const a = assessment || {}
  const left = a.not_assessed || []
  const unmatched = a.declared_unmatched || []
  if (!left.length && !unmatched.length && !a.unavailable) return null
  return (
    <div className="card" style={{ padding: 12, marginBottom: 12, fontSize: 13, color: 'var(--text2)' }}>
      {left.length > 0 && (
        <div>
          <strong>{left.length} {left.length === 1 ? 'person is' : 'people are'} not assessed on KPIs</strong>
          {' '}and left out of {what} and its totals: {left.join(', ')}. Their pay is unaffected.
          {' '}Change this on the employee record (Employees → KPI).
        </div>
      )}
      {unmatched.length > 0 && (
        <div style={{ marginTop: left.length ? 6 : 0 }}>
          Declared not assessed but not in view here: {unmatched.join(', ')}. If they should be, their
          roster spelling does not match the name their sales arrive under — link the two under Rep names.
        </div>
      )}
      {a.unavailable && (
        <div style={{ marginTop: (left.length || unmatched.length) ? 6 : 0 }}>
          The KPI-assessment setting could not be read, so {what} may be showing someone who should
          be left out.
        </div>
      )}
    </div>
  )
}
