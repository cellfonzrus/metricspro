import { describe, expect, it } from 'vitest'

import { codeDigits, codeMatches, productMatches, scanMatch } from './product-match'

// Shaped like the live rows that caused the report: a SIM card prints its ICCID inside its name, so
// the digits of a catalog number hit the SIM and never the product that bears the number.
const SIM = { product_code: 7863, short_name: 'BM ATT DOP SIM - SIM Card # 890141073346627121 40',
              upc: null }
const BUNDLE = { product_code: 1212, short_name: 'Phone bundle', upc: null }
const UPC_ONLY = { product_code: 4001, short_name: 'Case', upc: '812345678901' }

describe('what counts as a typed code', () => {
  it('reads a plain number as a code', () => expect(codeDigits('1212')).toBe('1212'))
  it('ignores surrounding space', () => expect(codeDigits('  1212 ')).toBe('1212'))
  it('refuses words', () => expect(codeDigits('Phone bundle')).toBe(''))
  it('refuses a number inside words', () => expect(codeDigits('SIM 1212')).toBe(''))
  it('refuses a leading zero, because no row stores one', () => expect(codeDigits('0121')).toBe(''))
  it('refuses a barcode-length number', () =>
    expect(codeDigits('89014107334662712140')).toBe(''))
  it('refuses nothing at all', () => {
    expect(codeDigits('')).toBe('')
    expect(codeDigits(null)).toBe('')
    expect(codeDigits(undefined)).toBe('')
  })
})

describe('matching a product', () => {
  it('finds the product whose code is the typed number', () =>
    expect(codeMatches(BUNDLE, '1212')).toBe(true))

  it('finds it from a partial number — the reported search', () =>
    expect(codeMatches(BUNDLE, '121')).toBe(true))

  it('does not call a SIM card a code match for the digits inside its name', () =>
    expect(codeMatches(SIM, '121')).toBe(false))

  it('still finds the SIM card by the digits in its name', () =>
    expect(productMatches(SIM, '121')).toBe(true))

  it('still matches a UPC', () => expect(productMatches(UPC_ONLY, '812345678901')).toBe(true))

  it('matches everything when nothing is typed', () => {
    expect(productMatches(SIM, '')).toBe(true)
    expect(productMatches(SIM, '   ')).toBe(true)
  })

  it('matches nothing it should not', () => expect(productMatches(BUNDLE, 'tablet')).toBe(false))
})

describe('a scan or an Enter in the quick box', () => {
  const rows = [SIM, BUNDLE, UPC_ONLY]

  it('prefers an exact UPC', () =>
    expect(scanMatch(rows, '812345678901')?.short_name).toBe('Case'))

  it('then an exact product code — the step that was missing', () =>
    expect(scanMatch(rows, '1212')?.short_name).toBe('Phone bundle'))

  it('then falls back to the same match the picker uses', () =>
    expect(scanMatch(rows, 'Phone bun')?.short_name).toBe('Phone bundle'))

  it('finds nothing for nothing', () => {
    expect(scanMatch(rows, '')).toBeNull()
    expect(scanMatch(rows, 'no such product')).toBeNull()
  })

  it('never answers with a product the typed number does not name', () =>
    expect(scanMatch(rows, '9999')).toBeNull())
})
