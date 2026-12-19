// §POS-25 — the BROWSER side of "may this line be sold with this serial".
//
// These tests cover the PURE half of `lib/pos-serial`: which lines the pre-flight is asked about,
// when it is worth asking at all, and how a refusal is read — whether it arrived from the courtesy
// pre-flight or from the checkout the money actually went through. The wording itself is NOT tested
// here and is NOT composed here: the backend's one home (`pos/serial_sale.sentence`) writes it and
// the browser prints what it was handed, so there is exactly one sentence per refusal.
import { describe, it, expect } from 'vitest'
import {
  askSerialCheck, serialLines, receiveFirst, offeredProductId, serialCheckFromError, NO_SERIAL_BLOCK,
} from '../pos-serial'
import type { SerialCheck } from '../pos-serial'

const line = (product_id: string, serial_number = '') => ({ product_id, serial_number })

const blocked = (verdict: string, extra: Record<string, unknown> = {}): SerialCheck => ({
  lines: [], blocked: true, suspend: verdict === 'receive_first', tracks_serials: true,
  message: 'nope',
  reasons: [{ verdict, serial: '355', product_id: 'p1', message: 'nope', ...extra }],
})

describe('which lines the pre-flight is asked about', () => {
  it('sends only the product and the scanned value', () => {
    expect(serialLines([{ product_id: 'p1', serial_number: '355', qty: 2, unit_price: 9 }]))
      .toEqual([{ product_id: 'p1', serial_number: '355' }])
  })

  it('keeps a line that carries no serial — an unscanned tracked item is the refusal', () => {
    expect(serialLines([line('p1'), line('p2', '355')]))
      .toEqual([{ product_id: 'p1', serial_number: '' }, { product_id: 'p2', serial_number: '355' }])
  })

  it('drops nothing on an empty cart', () => {
    expect(serialLines([])).toEqual([])
  })
})

describe('when it is worth asking', () => {
  it('asks when the company tracks', () => {
    expect(askSerialCheck([line('p1')], true)).toBe(true)
  })

  it('asks when a serial was scanned even though the company does not track', () => {
    // A scan naming ANOTHER item is refused whatever the company declared — that refusal protects
    // the customer from walking out with the wrong box, not the inventory.
    expect(askSerialCheck([line('p1', '355')], false)).toBe(true)
  })

  it('does not ask when nothing is tracked and nothing was scanned', () => {
    expect(askSerialCheck([line('p1'), line('p2')], false)).toBe(false)
  })

  it('does not ask about an empty cart', () => {
    expect(askSerialCheck([], true)).toBe(false)
  })
})

describe('reading a refusal', () => {
  it('names the line to receive first', () => {
    const c = blocked('receive_first', { receive: { product_id: 'p1', serial_number: '355' } })
    expect(receiveFirst(c)).toEqual({ product_id: 'p1', serial_number: '355' })
    expect(c.suspend).toBe(true)
  })

  it('has nothing to receive when the refusal is a wrong product', () => {
    expect(receiveFirst(blocked('wrong_product', { offer_product_id: 'p9' }))).toBeNull()
  })

  it('names the item the scan really is', () => {
    expect(offeredProductId(blocked('wrong_product', { offer_product_id: 'p9' }))).toBe('p9')
  })

  it('offers nothing when the refusal names no other item', () => {
    expect(offeredProductId(blocked('serial_required'))).toBeNull()
  })

  it('reads nothing out of an allowed cart', () => {
    expect(receiveFirst(NO_SERIAL_BLOCK)).toBeNull()
    expect(offeredProductId(NO_SERIAL_BLOCK)).toBeNull()
    expect(NO_SERIAL_BLOCK.blocked).toBe(false)
  })
})

describe('a refusal that arrived from checkout reads as one that arrived from the pre-flight', () => {
  it('lifts the structured detail into the same shape', () => {
    const err = Object.assign(new Error('blocked'), {
      detail: {
        code: 'serial_blocked', message: 'IMEI 355 is not in inventory.', suspend: true,
        reasons: [{ verdict: 'receive_first', serial: '355', product_id: 'p1',
                    message: 'IMEI 355 is not in inventory.',
                    receive: { product_id: 'p1', serial_number: '355' } }],
      },
    })
    const c = serialCheckFromError(err)
    expect(c).not.toBeNull()
    expect(c!.blocked).toBe(true)
    expect(c!.suspend).toBe(true)
    expect(c!.message).toBe('IMEI 355 is not in inventory.')
    expect(receiveFirst(c!)).toEqual({ product_id: 'p1', serial_number: '355' })
  })

  it('is null for any other failure, so an ordinary error stays an ordinary error', () => {
    expect(serialCheckFromError(new Error('network down'))).toBeNull()
    expect(serialCheckFromError(Object.assign(new Error('x'), { detail: 'out of stock' }))).toBeNull()
    expect(serialCheckFromError(Object.assign(new Error('x'), { detail: { code: 'no_w9' } }))).toBeNull()
    expect(serialCheckFromError(null)).toBeNull()
  })
})
