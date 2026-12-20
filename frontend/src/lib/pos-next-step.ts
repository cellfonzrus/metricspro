/**
 * WHAT DOES THIS REGISTER WANT ME TO DO NEXT? — index §POS-28.
 *
 * Owner 2026-12-20: *"for the pos , as soon as you search for a product it shoudl promt for the next
 * step which is shwoing the cart with the item and option to choose a customer , right now it
 * silently adds to the cart and the user does not know what to do"*.
 *
 * ★ THE CLASS, not the instance. "Where does a line that just joined the cart put the rep" was not a
 * question anybody asked. `addToCart` closed the product picker and did nothing else, in EVERY one of
 * its four callers — the Quick Sale scan box, the 🔍 picker, the IMEI/serial scan (§POS-26) and the
 * create-this-product form. The cart lives in the `sale` view and those first three are reached from
 * `home`, so the item landed in a cart the rep was not looking at and the screen did not change. It
 * is not a bug in the scan box; it is the absence of an answer, and the answer belongs in the one
 * place a line joins the cart rather than at each of the four doors. ★
 *
 * ★ WHETHER A SALE NEEDS A CUSTOMER IS THE ORG'S OWN DECLARATION, NEVER THIS MODULE'S GUESS.
 * `customerRequired` is a REQUIRED argument with no default: it comes from the per-org POS setting
 * `require_customer`, and a caller that has not asked the org must not be able to answer (owner
 * directive 2026-10-30). Omitting it raises, and so does passing null — there are two ways not to
 * have asked. The prompt and `getCheckoutBlockers` BOTH read `needsCustomer`, so the guidance and
 * the refusal can never drift into disagreeing about the same store's rule. ★
 *
 * ★ IT NEVER CONGRATULATES. The prompt knows what the cart holds; it does not know whether the rep
 * is finished. A step that reads "Done!" over an unsold cart is the confident-but-wrong statement
 * this codebase refuses everywhere else, so the headline always names the next action (the same rule
 * `WorkflowNext` keeps, index §23x). ★
 *
 * PURE: no imports, no storage, no React, no fetch — so the harness and the unit tests execute the
 * real rules rather than a copy of them.
 */

/** The views the register can be showing. `sale` is the one with the cart in it. */
export type RegisterView = 'home' | 'sale' | 'salelog'

/** Every step this module can name. A caller rendering a step it does not know about is a defect. */
export const STEP_KEYS = ['scan', 'customer', 'pay'] as const
export type StepKey = (typeof STEP_KEYS)[number]

export type NextStep = {
  key: StepKey
  /** One line, in the rep's words, naming the action — never a claim that the sale is finished. */
  headline: string
  /** Why this step is being offered, or what it is waiting on. */
  hint: string
  /** The label for the button that performs it. */
  actionLabel: string
  /** The org declared this step mandatory for every sale. */
  required: boolean
  /** The rep may walk past it. Exactly `!required` — stated so a caller need not re-derive it. */
  canSkip: boolean
}

const ASK_THE_ORG =
  'whether this store requires a customer on every sale is required — ask the org, never assume'

/**
 * DOES THIS SALE STILL NEED A CUSTOMER ATTACHED? The one answer, read by the next-step prompt and by
 * the checkout refusal alike.
 */
export function needsCustomer(
  input: { hasCustomer: boolean; customerRequired: boolean },
): boolean {
  if (input == null || input.customerRequired == null) throw new Error(ASK_THE_ORG)
  return input.customerRequired && !input.hasCustomer
}

/** "1 item" / "3 items" — a count a person reads, never a bare field. */
function itemWords(n: number): string {
  return n === 1 ? '1 item' : `${n} items`
}

/**
 * WHAT TO DO NEXT, given what the cart holds and what the org declared. One step at a time: a rep
 * handed three things to do at once does none of them.
 */
export function nextStep(
  input: { cartCount: number; hasCustomer: boolean; customerRequired: boolean },
): NextStep {
  if (input == null || input.customerRequired == null) throw new Error(ASK_THE_ORG)
  const { cartCount, hasCustomer, customerRequired } = input

  if (cartCount <= 0) {
    return {
      key: 'scan',
      headline: 'Scan or search for the first item',
      hint: 'Scan a barcode, an IMEI or a SIM number, or search the catalogue by name or number.',
      actionLabel: 'Search the catalogue',
      required: true,
      canSkip: false,
    }
  }

  if (!hasCustomer) {
    // The org's rule decides whether this is a gate or an offer. It is the SAME read the checkout
    // refusal makes, so the two cannot disagree about the same store.
    const required = needsCustomer({ hasCustomer, customerRequired })
    return {
      key: 'customer',
      headline: `${itemWords(cartCount)} in the cart — choose a customer`,
      hint: required
        ? 'This store requires a customer on every sale.'
        : 'Optional here: attach one to keep the sale in their name, or go straight to payment.',
      actionLabel: 'Choose a customer',
      required,
      canSkip: !required,
    }
  }

  return {
    key: 'pay',
    headline: `${itemWords(cartCount)} in the cart — take the payment`,
    hint: 'Add more items, or complete the sale when the cart is right.',
    actionLabel: 'Complete sale',
    required: false,
    canSkip: true,
  }
}

/**
 * SHOULD A LINE THAT JUST JOINED THE CART BRING THE REP TO THE CART? Yes from anywhere else, because
 * otherwise the item disappears into a screen they are not looking at. No when they are already
 * there: re-asserting the view mid-sale would move the screen under a cashier's hands.
 */
export function landsOnTheCart(view: RegisterView): boolean {
  return view !== 'sale'
}
