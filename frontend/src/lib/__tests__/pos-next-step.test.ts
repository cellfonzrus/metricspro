/**
 * §POS-28 — the register says what to do next.
 *
 * Owner 2026-12-20: *"for the pos , as soon as you search for a product it shoudl promt for the next
 * step which is shwoing the cart with the item and option to choose a customer , right now it
 * silently adds to the cart and the user does not know what to do"*.
 *
 * Written RED first, against a module that did not exist.
 */
import { describe, it, expect } from 'vitest'
import { nextStep, needsCustomer, landsOnTheCart, STEP_KEYS } from '@/lib/pos-next-step'

describe('needsCustomer — the ONE answer, and it is the org that answers it', () => {
  it('says yes when the org requires one and none is attached', () => {
    expect(needsCustomer({ hasCustomer: false, customerRequired: true })).toBe(true)
  })

  it('says no once one is attached, however the org declared it', () => {
    expect(needsCustomer({ hasCustomer: true, customerRequired: true })).toBe(false)
    expect(needsCustomer({ hasCustomer: true, customerRequired: false })).toBe(false)
  })

  it('says no when the org does not require one — a prompt is not a rule', () => {
    expect(needsCustomer({ hasCustomer: false, customerRequired: false })).toBe(false)
  })

  // The org's declaration is a config row, not a house guess: a caller that has not asked the org
  // must not be able to answer. Omitting it is one way not to have asked; passing null is the other.
  it('refuses to answer when nobody asked the org', () => {
    // @ts-expect-error — the point of the test is the missing argument
    expect(() => needsCustomer({ hasCustomer: false })).toThrow(/required/i)
    expect(() => needsCustomer({ hasCustomer: false, customerRequired: null as unknown as boolean }))
      .toThrow(/required/i)
  })
})

describe('nextStep — one step at a time, named in the rep’s own words', () => {
  const base = { cartCount: 0, hasCustomer: false, customerRequired: false }

  it('an empty cart asks for the first item', () => {
    const s = nextStep(base)
    expect(s.key).toBe('scan')
    expect(s.headline).toMatch(/scan/i)
    expect(s.actionLabel).toBeTruthy()
  })

  it('a cart with an item, where the org requires a customer, asks for the customer', () => {
    const s = nextStep({ ...base, cartCount: 1, customerRequired: true })
    expect(s.key).toBe('customer')
    expect(s.required).toBe(true)
    expect(s.actionLabel).toMatch(/customer/i)
  })

  it('a cart with an item, where the org does not require one, OFFERS the customer step', () => {
    const s = nextStep({ ...base, cartCount: 1, customerRequired: false })
    expect(s.key).toBe('customer')
    expect(s.required).toBe(false)
    // ★ The owner asked for "option to choose a customer" — an option, not a gate. The step is
    //   offered and the rep can walk past it to payment.
    expect(s.canSkip).toBe(true)
  })

  it('a required customer step can NEVER be skipped', () => {
    expect(nextStep({ ...base, cartCount: 1, customerRequired: true }).canSkip).toBe(false)
  })

  it('once a customer is attached the next step is payment', () => {
    const s = nextStep({ cartCount: 2, hasCustomer: true, customerRequired: true })
    expect(s.key).toBe('pay')
    expect(s.headline).toMatch(/2 items/)
  })

  it('names one item in the singular — a count a person reads, not a field', () => {
    expect(nextStep({ cartCount: 1, hasCustomer: true, customerRequired: false }).headline)
      .toMatch(/1 item\b/)
  })

  it('never congratulates: no step claims the sale is finished', () => {
    for (const cartCount of [0, 1, 5]) {
      for (const hasCustomer of [true, false]) {
        for (const customerRequired of [true, false]) {
          const s = nextStep({ cartCount, hasCustomer, customerRequired })
          expect(s.headline).not.toMatch(/done|complete|finished|✓/i)
          expect(STEP_KEYS).toContain(s.key)
        }
      }
    }
  })

  it('asks the org through the same one home, so the two can never disagree', () => {
    // A cart with an item and no customer: whether the step is REQUIRED is exactly needsCustomer.
    for (const customerRequired of [true, false]) {
      const s = nextStep({ cartCount: 1, hasCustomer: false, customerRequired })
      expect(s.required).toBe(needsCustomer({ hasCustomer: false, customerRequired }))
    }
  })

  it('refuses to answer when nobody asked the org', () => {
    expect(() => nextStep({ cartCount: 1, hasCustomer: false,
      customerRequired: null as unknown as boolean })).toThrow(/required/i)
  })
})

describe('landsOnTheCart — where a line that just joined the cart puts the rep', () => {
  it('takes a rep who is NOT looking at the cart to it', () => {
    expect(landsOnTheCart('home')).toBe(true)
    expect(landsOnTheCart('salelog')).toBe(true)
  })

  it('leaves a rep already at the cart exactly where they are', () => {
    // Re-asserting the view mid-sale would scroll the screen under a cashier's hands.
    expect(landsOnTheCart('sale')).toBe(false)
  })
})
