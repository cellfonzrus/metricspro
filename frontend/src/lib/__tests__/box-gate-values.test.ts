// THE ONE HOME for which values a box-gate field offers (index §CORE-110).
//
// The regression this file exists for: the Sales Report read these lists off a null-initialised
// state inside a top-level `useMemo`, so the page threw on its FIRST render — before any fetch — on
// every company. `sales-report.renders-before-its-data-arrives.test.tsx` proves the page; this file
// proves the rule the page now dereferences.
import { describe, expect, it } from 'vitest'
import { BOX_GATE_VALUE_FIELDS, boxGateValueOptions } from '../box-gate-values'

const FIELDS = {
  departments: ['Phones', 'Accessories'],
  categories: ['Handsets >> Prepaid', 'Cases'],
  products: ['iPhone 17', 'Screen protector'],
  tenders: ['Cash'],
  contract_types: ['New'],
}

describe('boxGateValueOptions', () => {
  it('answers an empty list when the lists have not been fetched yet', () => {
    // THE DEFECT, stated as a test: this is the first-render state of every page that shows this
    // picker, and it must be an ANSWER, not a throw.
    expect(boxGateValueOptions('department', null)).toEqual([])
    expect(boxGateValueOptions('category', undefined)).toEqual([])
    expect(boxGateValueOptions('product_desc', null)).toEqual([])
  })

  it('reads each gate field from its own list', () => {
    expect(boxGateValueOptions('department', FIELDS)).toEqual(['Phones', 'Accessories'])
    expect(boxGateValueOptions('category', FIELDS)).toEqual(['Handsets >> Prepaid', 'Cases'])
    expect(boxGateValueOptions('product_desc', FIELDS)).toEqual(['iPhone 17', 'Screen protector'])
  })

  it('never offers another field\'s words for a field it has no list for', () => {
    // `catalog_category` and `sku` are both in the platform's own GATE_FIELDS allowlist, and the
    // replaced code FELL THROUGH to the department list for both — handing the operator values that
    // cannot match the field being matched on. Nothing to offer is the honest answer.
    expect(boxGateValueOptions('catalog_category', FIELDS)).toEqual([])
    expect(boxGateValueOptions('sku', FIELDS)).toEqual([])
    expect(boxGateValueOptions('', FIELDS)).toEqual([])
    expect(boxGateValueOptions('departments', FIELDS)).toEqual([])
  })

  it('answers an empty list for a list the payload carries in another shape', () => {
    // A tenant whose payload is mid-migration, or a pre-migration backend, must not crash a picker.
    expect(boxGateValueOptions('department', {})).toEqual([])
    expect(boxGateValueOptions('department', { departments: null })).toEqual([])
    expect(boxGateValueOptions('department', { departments: 'Phones' })).toEqual([])
    expect(boxGateValueOptions('category', { categories: [1, 2] })).toEqual([])
    expect(boxGateValueOptions('category', { categories: ['Cases', '', 'Audio'] })).toEqual(['Cases', 'Audio'])
  })

  it('names the fields it can serve, so a picker cannot drift from the map', () => {
    expect([...BOX_GATE_VALUE_FIELDS].sort()).toEqual(['category', 'department', 'product_desc'])
  })
})
