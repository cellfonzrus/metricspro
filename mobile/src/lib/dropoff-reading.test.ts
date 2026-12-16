// The pure half of barcode rescue on the phone (index §STOREOPS-12, §CORE-96).
//
// Every rule here exists because getting it wrong prints a barcode that scans perfectly into the
// WRONG record, which is worse for the store than the package sitting on the shelf. So: what the
// screen may mark, what it may say about where a reading came from, and what it refuses to print.
import { describe, expect, it } from 'vitest'

import type { Reading } from '@/api/dropoff'
import { ambiguousIndexes, printableRefusal, printHtml, provenanceLine } from './dropoff-reading'

const reading = (over: Partial<Reading> = {}): Reading => ({
  source: 'text',
  reference: 'D1l0PqHgRRMA',
  label_name: 'Amazon return',
  profile_id: 'p1',
  matched_declaration: true,
  confirm_required: true,
  ambiguous: [],
  reason: null,
  ...over,
})

describe('ambiguousIndexes', () => {
  it('marks exactly the characters the server named', () => {
    const r = reading({ ambiguous: [{ index: 2, char: 'l', could_be: ['1', 'I'] }, { index: 3, char: '0', could_be: ['O'] }] })
    expect([...ambiguousIndexes(r)].sort()).toEqual([2, 3])
  })
  it('marks nothing when the server named nothing, and never guesses for itself', () => {
    // The screen must not run its own 0/O/1/l rule: which characters are confusable on THIS label is
    // the server's answer, and a second opinion would mark characters the record says were certain.
    expect(ambiguousIndexes(reading({ ambiguous: [] })).size).toBe(0)
    expect(ambiguousIndexes(reading({ reference: 'DO0l1IRRMA', ambiguous: [] })).size).toBe(0)
  })
  it('survives a reading that is missing or misshapen', () => {
    expect(ambiguousIndexes(null).size).toBe(0)
    expect(ambiguousIndexes({ ...reading(), ambiguous: undefined as never }).size).toBe(0)
    expect(ambiguousIndexes({ ...reading(), ambiguous: [{ index: -1 } as never] }).size).toBe(0)
  })
})

describe('provenanceLine', () => {
  it('calls a decoded barcode a fact, and says it needs no checking by eye', () => {
    const line = provenanceLine(reading({ source: 'barcode', confirm_required: false }))
    expect(line).toMatch(/barcode/i)
    expect(line).not.toMatch(/check it against the label/i)
  })
  it('calls a text read a reading, and asks for it to be checked', () => {
    expect(provenanceLine(reading({ source: 'text', confirm_required: true }))).toMatch(/check it against the label/i)
  })
  it('asks for a check whenever the server asked for one, whatever the source', () => {
    // §STOREOPS-12.4: a decode that matches no declared label type is NOT this package's reference,
    // and the server says so with confirm_required. A screen keyed on `source` alone presented a
    // drop-off receipt's own iShip id with full confidence.
    expect(provenanceLine(reading({ source: 'barcode', confirm_required: true }))).toMatch(/check it against the label/i)
  })
  it('says the platform read nothing, rather than nothing at all', () => {
    const line = provenanceLine(reading({ source: null, reference: null, confirm_required: true }))
    expect(line.length).toBeGreaterThan(0)
    expect(line).toMatch(/type/i)
  })
  it('names the label type when the reading matched one', () => {
    expect(provenanceLine(reading({ source: 'barcode', label_name: 'Amazon return', confirm_required: false })))
      .toContain('Amazon return')
  })
})

describe('printableRefusal', () => {
  it('accepts a reference the server would accept', () => {
    expect(printableRefusal('D1l0PqHgRRMA')).toBeNull()
  })
  it('refuses an empty reference', () => {
    expect(printableRefusal('')).toMatch(/reference/i)
    expect(printableRefusal('   ')).toMatch(/reference/i)
  })
  it('refuses one too long to print as a single barcode — the server’s own 64 limit', () => {
    expect(printableRefusal('A'.repeat(64))).toBeNull()
    expect(printableRefusal('A'.repeat(65))).toMatch(/too long/i)
  })
  it('refuses a reference with a space in it, because the label has none', () => {
    // A space is what a phone keyboard adds after a word, and a reference carrying one scans as a
    // different string. Caught here so the person sees it before the audit row is written.
    expect(printableRefusal('D1l0 PqHgRRMA')).toMatch(/space/i)
  })
})

describe('printHtml', () => {
  it('embeds the server’s own SVG, unchanged', () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="5"><rect/></svg>'
    expect(printHtml('DABCRRMA', svg)).toContain(svg)
  })
  it('prints the reference as text beside the bars, so a human can read it too', () => {
    expect(printHtml('DABCRRMA', '<svg/>')).toContain('DABCRRMA')
  })
  it('escapes a reference rather than letting it become markup', () => {
    const html = printHtml('<script>x</script>', '<svg/>')
    expect(html).not.toContain('<script>x</script>')
    expect(html).toContain('&lt;script&gt;')
  })
})
