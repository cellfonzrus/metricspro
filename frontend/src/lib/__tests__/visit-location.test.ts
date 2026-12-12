/**
 * The browser half of the owner's 2026-12-12 mandate: a DM cannot start or end a store visit
 * without sharing a location, and when the device refuses, the screen SAYS WHY in words the DM can
 * act on ("allow location for this site") rather than repeating the browser's own error.
 *
 * The server is the authority — it refuses a locationless visit whatever the browser does (see
 * backend/tests/integration/test_visit_location_both_ends.py §A2/§B2). This module exists so the DM
 * is told before the request, in one wording, from one place.
 */
import { describe, it, expect } from 'vitest'
import {
  captureVisitFix, fixDenialMessage, isUsableFix, LOCATION_REQUIRED_TITLE,
  type FixDenialReason,
} from '../visit-location'

type OnPosition = PositionCallback
type OnError = PositionErrorCallback

/** A geolocation that answers however the test says, with no browser anywhere near it. */
function geo(getCurrentPosition: (ok: OnPosition, err: OnError) => void): Geolocation {
  return { getCurrentPosition, watchPosition: () => 0, clearWatch: () => {} } as unknown as Geolocation
}

const ERR = (code: number): GeolocationPositionError =>
  ({ code, message: 'x', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 } as GeolocationPositionError)

const POS = (lat: number, lng: number, accuracy = 12) =>
  ({ coords: { latitude: lat, longitude: lng, accuracy }, timestamp: Date.now() } as GeolocationPosition)

describe('a visit fix is mandatory, and a refusal is explained', () => {
  it('returns the fix when the device shares one', async () => {
    const res = await captureVisitFix(geo(ok => ok(POS(40.65, -73.95))))
    expect(res.fix).toEqual({ lat: 40.65, lng: -73.95, accuracy: 12 })
    expect(res.reason).toBeUndefined()
  })

  it('names a DENIED permission as the reason, not as a generic failure', async () => {
    const res = await captureVisitFix(geo((_ok, err) => err(ERR(1))))
    expect(res.fix).toBeNull()
    expect(res.reason).toBe('denied')
    expect(res.message).toBe(fixDenialMessage('denied'))
    expect((res.message || '').toLowerCase()).toContain('allow')
  })

  it('distinguishes a position it could not get from one it was not allowed to get', async () => {
    const codes: Array<[number, string]> = [[2, 'unavailable'], [3, 'timeout']]
    for (const [code, reason] of codes) {
      const res = await captureVisitFix(geo((_ok, err) => err(ERR(code))))
      expect(res.reason).toBe(reason)
      expect(res.message || '').toBe(fixDenialMessage(reason as FixDenialReason))
    }
  })

  it('says so when the device has no geolocation at all', async () => {
    const res = await captureVisitFix(undefined)
    expect(res.fix).toBeNull()
    expect(res.reason).toBe('unsupported')
  })

  it('treats a coordinate that is not on the Earth as no fix at all', async () => {
    // Mirrors the server's parsers: a junk latitude must not satisfy a mandatory location.
    for (const [lat, lng] of [[999, -73.95], [40.65, 999], [NaN, -73.95], [Infinity, 0]]) {
      const res = await captureVisitFix(geo(ok => ok(POS(lat, lng))))
      expect(res.fix).toBeNull()
      expect(res.reason).toBe('unusable')
    }
  })

  it('accepts a coarse fix — the mandate is about SHARING, not about being close enough', async () => {
    const res = await captureVisitFix(geo(ok => ok(POS(40.65, -73.95, 4000))))
    expect(res.fix?.accuracy).toBe(4000)
  })

  it('has one sentence per reason, and every one tells the DM what to do', () => {
    const reasons = ['denied', 'unavailable', 'timeout', 'unsupported', 'unusable'] as const
    const seen = new Set<string>()
    for (const reason of reasons) {
      const msg = fixDenialMessage(reason)
      expect(msg.length).toBeGreaterThan(30)
      expect(seen.has(msg)).toBe(false)
      seen.add(msg)
    }
    expect(LOCATION_REQUIRED_TITLE.length).toBeGreaterThan(10)
  })

  it('judges a usable fix the same way everywhere', () => {
    expect(isUsableFix({ lat: 0, lng: 0, accuracy: 10 })).toBe(true)
    expect(isUsableFix({ lat: 91, lng: 0, accuracy: 10 })).toBe(false)
    expect(isUsableFix({ lat: 0, lng: 181, accuracy: 10 })).toBe(false)
    expect(isUsableFix(null)).toBe(false)
  })
})
