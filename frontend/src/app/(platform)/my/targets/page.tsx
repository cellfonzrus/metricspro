'use client'
// MY TARGETS — what tier I am on, and how many more boxes reach the next one (index §COMMCALC-88).
//
// OWNER (the owner, 2026-12-02): *"in teh system what the targets wil be based on tier 1 2 and 3 to
// make it easy for the reps to understand."*
//
// ★ NOT ONE THRESHOLD IS WRITTEN IN THIS FILE ★ Every band, rate, multiplier and box target comes
// from `GET /commcalc/rep-tier-targets/{period}`, which derives them from the commission plan's OWN
// `commission_tier` rows through the same module the PAY path reads them through. A "your target is
// 20 boxes" panel with its own copy of 20 is a lie waiting for the next config edit, and this repo
// has shipped that defect three times (index §19.18). So this page renders what it is given and
// computes nothing — including the box asks, which the server already translated into whole boxes.
//
// A TENANT WHOSE PLAN HAS NO BANDS gets the server's own message, never a borrowed ladder (owner
// directive 2026-10-30, §COMMCALC-49.10). A REP WHOSE HOURS COULD NOT BE MEASURED is told exactly
// that, with no fabricated target — 12 of LuxeLink's 35 October reps join to no shift row, and a
// made-up "you need 7 more boxes" against hours nobody recorded would be worse than silence.
//
// THE WORDING MIRRORS the two documents the reps are handed:
// `LuxeLink_Rep_Targets_2026-12.pdf` and `LuxeLink_Employee_Commission_Structure_2026-12.pdf`.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import { SortableTh, useTableSort } from '@/components/SortableTh'

type Band = {
  tier: number; kind: string; min_ratio: number | null
  multiplier: number | null; tier_pct: number | null; label: string | null
}
type Standing = {
  basis: string; value: number | null; tier: number | null
  current: Band | null; next: Band | null; to_next_ratio: number | null; message: string
  // ★ THE TOP BAND AND THE DISTANCE TO IT (owner 2026-12-09, §COMMCALC-115) ★ All four are SERVED:
  // `to_top_pct` is the bar's own width, so a progress bar is never computed twice and never ends up
  // disagreeing with itself. `at_top` is null for a rep the ladder could not measure — not false,
  // which would assert something nobody knows.
  of?: number
  top?: Band | null; at_top?: boolean | null
  to_top_ratio?: number | null; to_top_pct?: number | null
}
type RuleStanding = {
  rule_id: string; rule: string | null; metric_key: string | null
  standing: Standing; target_for_next: number | null; more_needed: number | null
}
type RepRow = {
  rep: string; store: string | null; market: string | null
  plan_id: string; plan_name: string | null
  quantities: {
    boxes: number | null; accessory_dollars: number | null
    scheduled_hours: number | null; hours_basis: string | null; box_classes?: string[] | null
  }
  standing: Standing
  boxes_for_next_tier: number | null
  more_boxes_needed: number | null
  boxes_for_top_tier?: number | null
  more_boxes_to_top?: number | null
  rule_standings: RuleStanding[]
}
type Ladder = {
  plan_id: string; plan_name: string | null
  productivity: { metric_key: string | null; metric: { label?: string; scale?: number } | null; bands: Band[] }
  rule_ladders: { rule_id: string; rule: string | null; metric_key: string | null; bands: Band[] }[]
  message: string | null
  targets_table: { denominator: number; bands: { tier: number; min_ratio: number | null; units: number | null }[] }[]
  targets_table_basis: string
}
type Unmeasured = {
  reps: { rep: string; store: string | null; basis: string; reason: string; boxes: number | null }[]
  count: number; measured: number; total: number; message: string | null
}
type Body = {
  period: string; reps: RepRow[]; ladders: Ladder[]; unmeasured: Unmeasured
  label_disagreements: { label: string; min_ratio: number | null; reason: string; plan_name?: string }[]
  hours_basis?: string | null
  // WHOSE FIGURES THESE ARE, decided by the handler (§CORE-33.5). `scope: 'self'` means a confined
  // employee, whose rows are their own regardless of what the request asked for; `own_rep` is the
  // roster's own spelling of them, which is how this page finds their row without guessing.
  viewer?: { scope: 'self' | 'span'; own_rep: string | null; setup_hint: string | null }
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December']

function thisPeriod() {
  const d = new Date()
  return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`
}

const box: React.CSSProperties = {
  border: '1px solid var(--border)', borderRadius: 14, background: 'var(--surface)',
  padding: '16px 18px', marginBottom: 16,
}
const th: React.CSSProperties = {
  textAlign: 'left', padding: '8px 10px', borderBottom: '1px solid var(--border)',
  fontSize: 12, textTransform: 'uppercase', letterSpacing: 0.4, opacity: 0.7,
}
const td: React.CSSProperties = { padding: '8px 10px', borderBottom: '1px solid var(--border)' }

function money(v: number | null | undefined) {
  return v === null || v === undefined ? '—'
    : `$${Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 })}`
}
function ratio(v: number | null | undefined) {
  return v === null || v === undefined ? '—' : Number(v).toFixed(1)
}
/** A band's own payout, in the column its KIND pays with — read, never guessed. */
function pays(b: Band) {
  if (b.kind === 'rule_scoped') {
    return b.tier_pct === null ? '—' : `${(b.tier_pct * 100).toFixed(0)}%`
  }
  return b.multiplier === null ? '—' : `× ${b.multiplier.toFixed(2)}`
}
/** The band's range, from the thresholds the plan itself carries. */
function range(bands: Band[], i: number, unit: (n: number) => string) {
  const lo = bands[i]?.min_ratio
  const hi = bands[i + 1]?.min_ratio
  if (lo === null || lo === undefined) return '—'
  if (hi === null || hi === undefined) return `${unit(lo)} and above`
  if (i === 0) return `Under ${unit(hi)}`
  return `${unit(lo)} to ${unit(hi)}`
}

// ── THE TABLES, SORTED THROUGH THE ONE SHARED MECHANISM ──────────────────────────────────────────
// OWNER DIRECTIVE 2026-08-10: *"sort function by clicking on the header for all reports"*, re-reported
// 2026-09-26 because the mechanism existed and 218 tables were never wired to it — §19.18, a registry
// written and its callers left unwired. `harness_table_sort_lock.py` is the ratchet that stops a NEW
// unsorted table shipping, and it caught this page. The backlog is SHRINK-ONLY, so the answer is to
// use `useTableSort` + `SortableTh`, never to register this page as pending debt.
//
// EACH TABLE IS ITS OWN COMPONENT because the accessory ladder renders inside a `.map` over the
// plan's rule ladders, and a hook cannot be called there. Every one seeds `initial = null`, which
// `useTableSort` documents as "the order the report already produced" — so the tier ladder still
// opens in TIER order and the hours table in HOURS order, and a sort is something the reader asks
// for rather than something this page imposes.

/** The tier ladder, and the accessory ladder, which are the same shape. */
function BandsTable({ bands, firstHeader, unit, highlight }: {
  bands: Band[]; firstHeader: string; unit: (n: number) => string; highlight?: number | null
}) {
  const get = useCallback((b: Band, f: string) => {
    if (f === 'tier') return b.tier
    if (f === 'from') return b.min_ratio
    if (f === 'pays') return b.multiplier ?? b.tier_pct
    return b.label || ''
  }, [])
  const { sorted, sort, toggle } = useTableSort(bands, get)
  // THE RANGE IS READ OFF THE DECLARED ORDER, never off the sorted view: a band's range is "from its
  // own threshold to the NEXT band's", which is a fact about the ladder and not about what the reader
  // has just clicked. Sorting by pay and reading neighbours off that order would invent ranges.
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
      <thead><tr>
        <SortableTh field="tier" sort={sort} onSort={toggle} style={th}>Tier</SortableTh>
        <SortableTh field="from" sort={sort} onSort={toggle} style={th}>{firstHeader}</SortableTh>
        <SortableTh field="pays" sort={sort} onSort={toggle} style={th}>You are paid</SortableTh>
        <SortableTh field="label" sort={sort} onSort={toggle} style={th}>
          As your plan describes it</SortableTh>
      </tr></thead>
      <tbody>
        {sorted.map(b => (
          <tr key={b.tier} style={highlight === b.tier
            ? { background: 'var(--surface2)' } : undefined}>
            <td style={td}><strong>Tier {b.tier}</strong></td>
            <td style={td}>{range(bands, bands.findIndex(x => x.tier === b.tier), unit)}</td>
            <td style={td}>{pays(b)}</td>
            <td style={{ ...td, opacity: 0.75 }}>{b.label || '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** "Read across from the hours you are scheduled" — one row per hours figure, one column per tier. */
function TargetsTable({ rows, bands }: { rows: Ladder['targets_table']; bands: Band[] }) {
  const get = useCallback((r: Ladder['targets_table'][number], f: string) => (
    f === 'hours' ? r.denominator : (r.bands.find(c => String(c.tier) === f)?.units ?? null)
  ), [])
  const { sorted, sort, toggle } = useTableSort(rows, get)
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
      <thead><tr>
        <SortableTh field="hours" sort={sort} onSort={toggle} style={th}>
          Scheduled hours</SortableTh>
        {rows[0].bands.map(c => (
          <SortableTh key={c.tier} field={String(c.tier)} sort={sort} onSort={toggle} style={th}>
            Tier {c.tier} — reach {pays(bands.find(b => b.tier === c.tier) as Band)}</SortableTh>
        ))}
      </tr></thead>
      <tbody>
        {sorted.map(r => (
          <tr key={r.denominator}>
            <td style={td}>{r.denominator} hours</td>
            {r.bands.map(c => <td key={c.tier} style={td}>{c.units ?? '—'} boxes</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** THE MANAGER'S ROSTER — the table a sort is actually for: twelve names, and the question is which
 *  of them sold boxes while nobody recorded their hours. */
function UnmeasuredTable({ reps }: { reps: Unmeasured['reps'] }) {
  const get = useCallback((r: Unmeasured['reps'][number], f: string) => (
    f === 'rep' ? r.rep : f === 'store' ? r.store : f === 'boxes' ? r.boxes : r.reason
  ), [])
  const { sorted, sort, toggle } = useTableSort(reps, get)
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
      <thead><tr>
        <SortableTh field="rep" sort={sort} onSort={toggle} style={th}>Rep</SortableTh>
        <SortableTh field="store" sort={sort} onSort={toggle} style={th}>Store</SortableTh>
        <SortableTh field="boxes" sort={sort} onSort={toggle} style={th}>Boxes</SortableTh>
        <SortableTh field="reason" sort={sort} onSort={toggle} style={th}>Why</SortableTh>
      </tr></thead>
      <tbody>
        {sorted.map((r, i) => (
          <tr key={i}>
            <td style={td}>{r.rep}</td>
            <td style={td}>{r.store || '—'}</td>
            <td style={td}>{r.boxes ?? '—'}</td>
            <td style={{ ...td, fontSize: 12, opacity: 0.8 }}>{r.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function MyTargetsPage() {
  const [period, setPeriod] = useState(thisPeriod())
  const [showAll, setShowAll] = useState(false)
  // ONE PIECE OF STATE, AND IT CARRIES THE PERIOD IT ANSWERS FOR. `loading` and `err` used to be
  // their own state set SYNCHRONOUSLY at the top of the effect, which costs a second render pass on
  // every period change (eslint `react-hooks/set-state-in-effect`) and, worse, let a slow answer for
  // last month land after a fast one for this month and render under the wrong heading. Here the
  // only `setState` is in the async callbacks, and what the page shows is DERIVED during render from
  // whether the answer in hand is the answer to the question on screen.
  const [res, setRes] = useState<{ period: string; body: Body | null; err: string } | null>(null)

  useEffect(() => {
    let live = true
    api(`/api/v1/commcalc/rep-tier-targets/${encodeURIComponent(period)}`)
      .then((b: unknown) => { if (live) setRes({ period, body: b as Body, err: '' }) })
      .catch((e: unknown) => {
        if (live) setRes({ period, body: null, err: e instanceof Error ? e.message : String(e) })
      })
    return () => { live = false }
  }, [period])

  const fresh = res?.period === period ? res : null
  const body = fresh?.body ?? null
  const err = fresh?.err ?? ''
  const loading = fresh === null

  // WHICH ROW IS MINE — THE SERVER SAYS SO, this page does not work it out. It used to match the
  // signed-in name against the rows it was handed, which is a second derivation of "who is this
  // caller" in the one place that cannot be the authority on it (§CORE-33.5). The handler now pins a
  // self-scoped caller to their OWN roster name and returns it as `viewer.own_rep`.
  const mine = useMemo(() => {
    const rows = body?.reps || []
    const me = String(body?.viewer?.own_rep || '').trim()
    if (!me) return rows.length === 1 ? rows[0] : null
    return rows.find(r => String(r.rep || '').trim() === me) || null
  }, [body])

  const ladder = useMemo(() => {
    if (!body?.ladders?.length) return null
    return body.ladders.find(l => l.plan_id === mine?.plan_id) || body.ladders[0]
  }, [body, mine])

  const noBands = !!ladder && !ladder.productivity.bands.length && !ladder.rule_ladders.length

  return (
    <div style={{ maxWidth: 980, margin: '0 auto' }}>
      <h1 style={{ margin: '0 0 4px', fontSize: 24 }}>My Monthly Targets</h1>
      <p style={{ margin: '0 0 16px', opacity: 0.75 }}>
        What tier 1, 2 and 3 mean in boxes — for {period}.
      </p>

      <label style={{ display: 'inline-flex', gap: 8, alignItems: 'center', marginBottom: 16 }}>
        <span style={{ fontSize: 13, opacity: 0.8 }}>Month</span>
        <input value={period} onChange={e => setPeriod(e.target.value)}
               style={{ padding: '6px 10px', borderRadius: 8, border: '1px solid var(--border)' }} />
      </label>

      {loading && <div style={box}>Loading your figures…</div>}
      {err && <div style={{ ...box, borderColor: 'var(--red)' }}>Could not load your targets: {err}</div>}

      {/* A LABEL THAT LIES ABOUT ITS OWN THRESHOLD is shown to the reader rather than rendered as a
          target. Measured live 2026-12-02: the thresholds were raised to 20/30 and the labels still
          read "under 15", so this panel is what stops a rep acting on the wrong number. */}
      {!!body?.label_disagreements?.length && (
        <div style={{ ...box, borderColor: 'var(--amber)' }}>
          <strong>These band descriptions do not match the numbers they are paid on.</strong>
          <p style={{ margin: '6px 0 0', fontSize: 13 }}>
            Treat the numbers in the table below as correct and ask your manager to re-word the
            descriptions. Your payout is not affected.
          </p>
          <ul style={{ margin: '8px 0 0', fontSize: 13 }}>
            {body.label_disagreements.map((d, i) => (
              <li key={i}>“{d.label}” sits on a threshold of {ratio(d.min_ratio)}</li>
            ))}
          </ul>
        </div>
      )}

      {noBands && (
        <div style={box}>
          <strong>No tier targets are set on your commission plan.</strong>
          <p style={{ margin: '6px 0 0', fontSize: 13 }}>{ladder?.message}</p>
        </div>
      )}

      {/* ── WHERE I STAND ─────────────────────────────────────────────────────────────────── */}
      {!!mine && !noBands && (
        <div style={box}>
          <h2 style={{ margin: '0 0 10px', fontSize: 18 }}>Where you stand</h2>
          {mine.standing.basis === 'measured' ? (
            <>
              <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap' }}>
                <div>
                  <div style={{ fontSize: 28, fontWeight: 600 }}>{ratio(mine.standing.value)}</div>
                  <div style={{ fontSize: 12, opacity: 0.7 }}>boxes per 100 scheduled hours</div>
                </div>
                <div>
                  <div style={{ fontSize: 28, fontWeight: 600 }}>Tier {mine.standing.tier}</div>
                  <div style={{ fontSize: 12, opacity: 0.7 }}>
                    you are paid {mine.standing.current ? pays(mine.standing.current) : '—'}
                  </div>
                </div>
                <div>
                  <div style={{ fontSize: 28, fontWeight: 600 }}>{mine.quantities.boxes ?? '—'}</div>
                  <div style={{ fontSize: 12, opacity: 0.7 }}>
                    boxes on {ratio(mine.quantities.scheduled_hours)} scheduled hours
                  </div>
                </div>
              </div>
              {mine.standing.next ? (
                <p style={{ margin: '14px 0 0', fontSize: 15 }}>
                  <strong>{mine.more_boxes_needed} more {mine.more_boxes_needed === 1 ? 'box' : 'boxes'}</strong>
                  {' '}reaches tier {mine.standing.next.tier} ({pays(mine.standing.next)}) — that is{' '}
                  {mine.boxes_for_next_tier} boxes in total on your scheduled hours this month.
                </p>
              ) : (
                <p style={{ margin: '14px 0 0', fontSize: 15 }}>
                  You are on the top tier. Everything you earn this month goes up by{' '}
                  {mine.standing.current ? pays(mine.standing.current) : '—'}.
                </p>
              )}
              {/* ★ HOW FAR TO THE **TOP** TIER (owner 2026-12-09, §COMMCALC-115) ★ The panel above
                  has always named the NEXT band; nothing could name the LAST one, so a rep three
                  bands down could not see what they were climbing towards. The band, the distance,
                  the box target and the bar's width are all served by
                  `plan_tier_targets.standing` — this page compares no threshold of its own. */}
              {!!mine.standing.top && mine.standing.at_top === false && (
                <div style={{ marginTop: 14 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, marginBottom: 5 }}>
                    <span>
                      Top tier is <strong>tier {mine.standing.top.tier} of {mine.standing.of ?? '—'}</strong>
                      {' '}({pays(mine.standing.top)})
                    </span>
                    <span style={{ color: 'var(--text2)' }}>
                      {mine.more_boxes_to_top != null
                        ? `${mine.more_boxes_to_top} more ${mine.more_boxes_to_top === 1 ? 'box' : 'boxes'}`
                        : `${mine.standing.to_top_ratio} to go`}
                    </span>
                  </div>
                  <div style={{ background: 'var(--surface2)', borderRadius: 4, height: 10, overflow: 'hidden' }}>
                    <div style={{
                      background: 'var(--accent)', height: '100%', borderRadius: 4,
                      width: `${Math.round((mine.standing.to_top_pct ?? 0) * 1000) / 10}%`,
                      transition: 'width 0.5s',
                    }} />
                  </div>
                  {mine.boxes_for_top_tier != null && (
                    <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 4 }}>
                      That is {mine.boxes_for_top_tier} boxes in total on your scheduled hours this month.
                    </div>
                  )}
                </div>
              )}
            </>
          ) : (
            /* THE REFUSAL, SHOWN. Never a ratio of zero and never a fabricated box target. */
            <>
              <strong>Your figure for this month could not be measured.</strong>
              <p style={{ margin: '6px 0 0', fontSize: 13 }}>{mine.standing.message}</p>
              <p style={{ margin: '6px 0 0', fontSize: 13, opacity: 0.8 }}>
                You have {mine.quantities.boxes ?? 0} boxes recorded. Your pay was not scaled up or
                down. Ask your manager to check that your shifts are published under your name.
              </p>
            </>
          )}
        </div>
      )}

      {/* THE SERVER'S OWN WORDS when it could not place this login on the roster at all. It is a
          different fact from "you have no sales this month", and it has a different fix, so the
          handler says which and this page does not paraphrase it. */}
      {!!body?.viewer?.setup_hint && <div style={box}>{body.viewer.setup_hint}</div>}

      {!!body && !mine && !loading && !err && !body.viewer?.setup_hint && (
        <div style={box}>
          We could not match your sign-in to a selling name in this month’s figures, so your own
          standing is not shown. The plan’s tiers are below.
        </div>
      )}

      {/* ── THE THREE TIERS, FROM THE PLAN'S OWN ROWS ─────────────────────────────────────── */}
      {!!ladder?.productivity.bands.length && (
        <div style={box}>
          <h2 style={{ margin: '0 0 4px', fontSize: 18 }}>The tiers</h2>
          <p style={{ margin: '0 0 10px', fontSize: 13, opacity: 0.8 }}>
            Your tier is set by how many boxes you write for every 100 hours you are scheduled. It
            multiplies everything you earned that month — devices, BYOD and accessories. Work more
            boxes in the same hours and you move up a tier.
          </p>
          <BandsTable bands={ladder.productivity.bands}
                      firstHeader="Boxes per 100 scheduled hours"
                      unit={n => String(n)} highlight={mine?.standing.tier ?? null} />
        </div>
      )}

      {/* ── THE BOX TARGET AT EACH HOURS FIGURE ───────────────────────────────────────────── */}
      {!!ladder?.targets_table?.length && (
        <div style={box}>
          <h2 style={{ margin: '0 0 4px', fontSize: 18 }}>Your target in boxes</h2>
          <p style={{ margin: '0 0 10px', fontSize: 13, opacity: 0.8 }}>
            Read across from the hours you are scheduled this month. These are the boxes you need to
            reach each tier. ({ladder.targets_table_basis}.)
          </p>
          <TargetsTable rows={ladder.targets_table} bands={ladder.productivity.bands} />
        </div>
      )}

      {/* ── THE ACCESSORY LADDER, IN DOLLARS PER BOX ──────────────────────────────────────── */}
      {(ladder?.rule_ladders || []).map(rl => {
        const my = mine?.rule_standings?.find(s => s.rule_id === rl.rule_id)
        return (
          <div style={box} key={rl.rule_id}>
            <h2 style={{ margin: '0 0 4px', fontSize: 18 }}>Your accessory tier</h2>
            <p style={{ margin: '0 0 10px', fontSize: 13, opacity: 0.8 }}>
              Separately, the percentage you earn on accessories is set by your accessory dollars per
              box — your own accessory sales divided by your own boxes. Sell more accessories on the
              same boxes and the rate goes up.
            </p>
            <BandsTable bands={rl.bands} firstHeader="Accessory dollars per box"
                        unit={n => money(n)} highlight={my?.standing.tier ?? null} />
            {!!my && my.standing.basis === 'measured' && (
              <p style={{ margin: '12px 0 0', fontSize: 15 }}>
                You are at <strong>{money(my.standing.value)} a box</strong>
                {my.standing.current ? ` — the ${pays(my.standing.current)} tier` : ''}.
                {my.standing.next
                  ? ` ${money(my.more_needed)} more of accessories this month reaches ${pays(my.standing.next)}`
                    + ` (${money(my.target_for_next)} in total).`
                  : ' That is the top accessory tier.'}
              </p>
            )}
            {!!my && my.standing.basis !== 'measured' && (
              <p style={{ margin: '12px 0 0', fontSize: 13 }}>{my.standing.message}</p>
            )}
          </div>
        )
      })}

      {/* ── THE MANAGER'S HALF (owner, 2026-12-02) ────────────────────────────────────────────
          12 of 35 reps silently drawing the middle multiplier is a management problem before it is a
          pay problem, so the unmeasured are NAMED here and not merely counted.
          A CONFINED EMPLOYEE NEVER SEES THIS LIST, and THIS GATE IS NOT WHAT STOPS THEM. The
          handler narrows a self-scoped caller to their own roster name before the engine is asked,
          so `unmeasured` is derived from a one-row set and cannot contain anybody else — the leak is
          structurally impossible on the server. This condition is belt-and-braces: it keeps a rep
          from reading a heading written for their manager. Do not move it believing the browser is
          the control (§CORE-33.5; the server-side proof is
          test_my_targets_is_the_viewers_own.py). */}
      {body?.viewer?.scope !== 'self' && !!body?.unmeasured?.count && (
        <div style={{ ...box, borderColor: 'var(--amber)' }}>
          <h2 style={{ margin: '0 0 4px', fontSize: 18 }}>Reps whose hours could not be measured</h2>
          <p style={{ margin: '0 0 10px', fontSize: 13 }}>{body.unmeasured.message}</p>
          <UnmeasuredTable reps={showAll ? body.unmeasured.reps
                                         : body.unmeasured.reps.slice(0, 8)} />
          {body.unmeasured.reps.length > 8 && (
            <button onClick={() => setShowAll(v => !v)}
                    style={{ marginTop: 10, padding: '6px 12px', borderRadius: 8,
                             border: '1px solid var(--border)', background: 'transparent',
                             color: 'inherit', cursor: 'pointer' }}>
              {showAll ? 'Show fewer' : `Show all ${body.unmeasured.reps.length}`}
            </button>
          )}
        </div>
      )}

      <p style={{ fontSize: 12, opacity: 0.65, marginTop: 20 }}>
        Boxes, accessory dollars and scheduled hours all come from the sales feed and the published
        schedule, measured the same way your payout is. Questions about your own payout go to your
        district manager.
      </p>
    </div>
  )
}
