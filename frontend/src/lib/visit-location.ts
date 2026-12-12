/**
 * THE one home for the browser half of "a store visit may not happen without a location".
 *
 * OWNER DIRECTIVE 2026-12-12: *"Add in the dm visit module what time their visit started and what
 * time it ended capturing the physical location at both times and make it mandatory to share the
 * location"*.
 *
 * THE SERVER IS THE AUTHORITY. `POST /storevisit/visits` and `POST /storevisit/visits/{id}/end`
 * refuse a locationless visit whatever the browser sends (backend `core/store_geofence.fix_refusal`).
 * This module exists for the half the server cannot do: tell the DM, BEFORE the request, which of
 * the things that can go wrong went wrong, in one wording, from one place. A screen that phrased its
 * own sentence would be a second mandate with a second meaning — and the browser's own error text
 * ("User denied Geolocation") tells a DM standing in a shop nothing they can act on.
 *
 * WHAT IS *NOT* DECIDED HERE: whether the DM is close enough to the store. The mandate is about
 * SHARING. A coarse fix, or one far from the store, is sent and then judged by the one geofence
 * decision on the server, which flags it for management and never refuses it.
 *
 * SINGLE-SHOT, like the server's posture (index §23.5): one position when the visit starts, one when
 * it ends, nothing in between. No `watchPosition`, no path, no dwell time — those are the primitives
 * of tracking and nothing in this platform needs them. Do not add one here.
 */

export type VisitFix = { lat: number; lng: number; accuracy: number }

/** Why a position could not be used. One code per thing a DM can actually do something about. */
export type FixDenialReason = 'denied' | 'unavailable' | 'timeout' | 'unsupported' | 'unusable'

export type VisitFixResult =
  | { fix: VisitFix; reason?: undefined; message?: undefined }
  | { fix: null; reason: FixDenialReason; message: string }

export const LOCATION_REQUIRED_TITLE = 'Location sharing is needed to start and end a visit'

/** The DM-facing sentence per reason. The only place any of them is written. */
const DENIAL_MESSAGES: Record<FixDenialReason, string> = {
  denied:
    'This device is blocking location access. Allow location for this site (tap the padlock or ⓘ in '
    + 'the address bar, or Settings → Privacy → Location), then press the button again.',
  unavailable:
    'The device could not work out where it is. Step near a window or doorway, make sure location is '
    + 'switched on for the whole device, and try again.',
  timeout:
    'Getting a location took too long. That is usually a weak signal indoors — wait a moment and '
    + 'press the button again.',
  unsupported:
    'This browser cannot share a location at all. Open the visit on the phone app, or on a browser '
    + 'with location support, to start or end a visit.',
  unusable:
    'The location this device reported is not a real place on the map, so it cannot be recorded. '
    + 'Switch location off and on again, then press the button again.',
}

export function fixDenialMessage(reason: FixDenialReason): string {
  return DENIAL_MESSAGES[reason] || DENIAL_MESSAGES.unavailable
}

/**
 * Is this a position on the Earth? Mirrors the server's `core.geo.parse_lat/parse_lng` deliberately:
 * a latitude of 999 or a NaN must not satisfy a mandatory location, or the requirement defeats
 * itself while looking satisfied.
 */
export function isUsableFix(fix: VisitFix | null | undefined): boolean {
  if (!fix) return false
  const { lat, lng } = fix
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return false
  return Math.abs(lat) <= 90 && Math.abs(lng) <= 180
}

/** The browser's error `code` values, named. 1 = PERMISSION_DENIED, 2 = POSITION_UNAVAILABLE, 3 = TIMEOUT. */
function reasonForError(code: number | undefined): FixDenialReason {
  if (code === 1) return 'denied'
  if (code === 3) return 'timeout'
  return 'unavailable'
}

/**
 * Ask the device for ONE position. Never throws, never resolves to a half-fix.
 *
 * `geolocation` is injected so the rule is provable without a browser
 * (`src/lib/__tests__/visit-location.test.ts`); callers pass
 * `typeof navigator !== 'undefined' ? navigator.geolocation : undefined`.
 */
export function captureVisitFix(
  geolocation: Geolocation | undefined,
  options: PositionOptions = { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
): Promise<VisitFixResult> {
  if (!geolocation || typeof geolocation.getCurrentPosition !== 'function') {
    return Promise.resolve({ fix: null, reason: 'unsupported', message: fixDenialMessage('unsupported') })
  }
  return new Promise<VisitFixResult>(resolve => {
    let settled = false
    const done = (result: VisitFixResult) => {
      if (settled) return
      settled = true
      resolve(result)
    }
    try {
      geolocation.getCurrentPosition(
        pos => {
          const fix = {
            lat: pos?.coords?.latitude as number,
            lng: pos?.coords?.longitude as number,
            accuracy: Number(pos?.coords?.accuracy ?? 0),
          }
          if (!isUsableFix(fix)) {
            done({ fix: null, reason: 'unusable', message: fixDenialMessage('unusable') })
            return
          }
          done({ fix })
        },
        err => {
          const reason = reasonForError(err?.code)
          done({ fix: null, reason, message: fixDenialMessage(reason) })
        },
        options,
      )
    } catch {
      // A browser that throws synchronously (a sandboxed iframe, a disabled API) is the same
      // situation as one that has no geolocation: the DM cannot share a location here.
      done({ fix: null, reason: 'unsupported', message: fixDenialMessage('unsupported') })
    }
  })
}
