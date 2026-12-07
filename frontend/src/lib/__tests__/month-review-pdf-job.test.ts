/** MONTH REVIEW — the document that is built OFF the request (§COMMCALC-103.8).
 *
 *  Owner's choice, 2026-12-07, from three options offered: **"Build it in the background"** —
 *  *"You press Download, it is prepared and then delivered. Nothing is held up, but it is a bigger
 *  build and arrives a few minutes later."*
 *
 *  WHY the button cannot simply fetch the file. `profit_by_store` costs about two seconds a store,
 *  so a COMPLETE four-month pack is 267 seconds on a 30-store tenant, and `backend/Dockerfile` runs
 *  gunicorn with `--timeout 120`: the worker is killed, and a killed worker cannot say why — the
 *  screen falls through to its own empty-state copy and reads as missing data.
 *
 *  WHAT IS PINNED HERE. What the screen does next, and what the person is told, are derived from
 *  the SERVER'S own state (`month_review_build.view`), so there is no second copy of "where is my
 *  document up to" to drift from it. Four decisions, each of which would be a live defect:
 *   · a queue that is not switched on yet must NOT be waited for — the live, partly-filled document
 *     is still a document, and is what the button served before this existed;
 *   · `none` and `failed` are "press it again", never "ready" and never an endless wait;
 *   · a wait has a CEILING: past the point where the server itself would hand the job to another
 *     process, a screen still promising a document is promising nothing;
 *   · `ready` is the only state that fetches bytes.
 */
import { describe, expect, it } from 'vitest'
import { PDF_WAIT_CEILING_S, pdfButtonLabel, pdfStep, type PdfJobView } from '@/lib/month-review'

describe('what the screen does next', () => {
  it('fetches the bytes only when the server says the document is ready', () => {
    expect(pdfStep({ state: 'ready', ready: true, available: true })).toBe('download')
  })

  it('waits while it is queued or being built', () => {
    for (const state of ['queued', 'building'] as const) {
      expect(pdfStep({ state, ready: false, available: true, waited_s: 30 })).toBe('wait')
    }
  })

  it('falls through to the live document when the background build is not switched on', () => {
    // Migration 1152 is applied by hand, so the merge lands first. A screen that waited here would
    // wait for a build nobody is making, and would be WORSE than the partial document it had.
    expect(pdfStep({ state: 'none', available: false })).toBe('live')
    expect(pdfStep({ state: 'unavailable', available: false })).toBe('live')
  })

  it('falls through to the live document when the server could not be asked at all', () => {
    expect(pdfStep(null)).toBe('live')
    expect(pdfStep(undefined)).toBe('live')
  })

  it('offers another press when a build failed, rather than waiting on it', () => {
    expect(pdfStep({ state: 'failed', ready: false, available: true })).toBe('retry')
  })

  it('offers another press when nobody has asked, which is not a failure and not a wait', () => {
    expect(pdfStep({ state: 'none', ready: false, available: true })).toBe('retry')
  })

  it('stops waiting once the server itself would treat the build as dead', () => {
    const row: PdfJobView = { state: 'building', ready: false, available: true }
    expect(pdfStep({ ...row, waited_s: PDF_WAIT_CEILING_S - 1 })).toBe('wait')
    expect(pdfStep({ ...row, waited_s: PDF_WAIT_CEILING_S + 1 })).toBe('retry')
  })

  it('never reads a state it does not know as ready', () => {
    expect(pdfStep({ state: 'whatever' as PdfJobView['state'], available: true })).toBe('retry')
  })

  it('believes `ready` only from the server, never from the absence of a state', () => {
    expect(pdfStep({ available: true })).toBe('retry')
  })
})

describe('what the button says', () => {
  it('invites the press when nothing is under way', () => {
    expect(pdfButtonLabel(null, false)).toContain('Download')
    expect(pdfButtonLabel({ state: 'building', available: true }, false)).toContain('Download')
  })

  it('says it is preparing, and how long for once there is a minute to report', () => {
    expect(pdfButtonLabel({ state: 'queued', available: true, waited_s: 5 }, true))
      .toBe('Preparing…')
    expect(pdfButtonLabel({ state: 'building', available: true, waited_s: 130 }, true))
      .toBe('Preparing… 2m')
  })

  it('says something while a document is being fetched, with no job to report', () => {
    expect(pdfButtonLabel(null, true).length).toBeGreaterThan(3)
  })
})
