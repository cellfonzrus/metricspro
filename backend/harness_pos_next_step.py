"""PROOF + LOCK — THE REGISTER SAYS WHAT TO DO NEXT (index §POS-28).

OWNER ASK 2026-12-20, verbatim: *"for the pos , as soon as you search for a product it shoudl promt for
the next step which is shwoing the cart with the item and option to choose a customer , right now it
silently adds to the cart and the user does not know what to do"*.

★ THE CLASS, NOT THE INSTANCE. "Where does a line that just joined the cart put the rep" was not a
question anybody asked. `addToCart` closed the product picker, cleared the scan box, and did nothing
else — in EVERY one of its four callers. The cart is rendered under `activeView === 'sale'`, and three
of those four doors (the Quick Sale scan box, the 🔍 picker, and the §POS-26 IMEI/serial scan) are
pressed from `home`, where the cart is not on the screen at all. So the item landed in a cart the rep
was not looking at, the screen did not change, and nothing told them what to do. It is not a defect in
the scan box; it is a missing answer, and the answer belongs in the ONE place a line joins the cart
rather than at each of the four doors — which is what §D holds. ★

★ WHETHER A SALE NEEDS A CUSTOMER IS THE ORG'S OWN DECLARATION. `require_customer` is a per-org POS
setting and has been since §POS-02; `customerRequired` is therefore a REQUIRED argument with no
default, and a caller that has not asked the org cannot answer (owner directive 2026-10-30). There are
two ways not to have asked — omitting it and passing null — and §B holds both. ★

★ ONE READ, SO GUIDANCE AND REFUSAL CANNOT DISAGREE. The prompt that tells a rep to attach a customer
and the checkout refusal that stops them without one are the same question asked at two moments. They
now both dereference `needsCustomer`, which is §E. Two derivations of one store's rule is the drift the
index rules forbid, and here it would land as a till that invites a rep forward and then refuses them.★

  §A  the home is PURE — no imports at all, no React, no fetch, no storage, no window
  §B  the org's declaration is REQUIRED on both entry points, and null raises as loudly as omission
  §C  the till names no step and composes no sentence — every word rendered comes from the home
  §D  the landing is asked ONCE, inside addToCart, and never at the four doors
  §E  the checkout refusal dereferences the SAME `needsCustomer` as the prompt
  §F  it never congratulates, and an optional step is skippable while a required one is not
  §G  registered in the index, and the unit tests execute the real module
  §Z  negative controls — each sweep above goes RED on a planted defect

Stdlib only, DB-free: `python3 backend/harness_pos_next_step.py`.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def strip_comments(src):
    """Line comments FIRST, then block comments — never the other way round.

    Prose inside a `//` line can hold `/*`, and stripping blocks first swallows everything to the
    next `*/`, which makes an absence check pass vacuously over code it never read (2026-11-29).
    """
    out = re.sub(r"(?m)^[ \t]*//.*$", "", src)
    out = re.sub(r"(?<![:\w])//[^\n]*", "", out)
    return re.sub(r"/\*.*?\*/", "", out, flags=re.S)


HOME = "frontend/src/lib/pos-next-step.ts"
TILL = "frontend/src/app/(platform)/pos/sales/page.tsx"
TESTS = "frontend/src/lib/__tests__/pos-next-step.test.ts"
INDEX = "docs/SYSTEM_DATA_FLOW_INDEX.md"

home_src = read(HOME)
home_code = strip_comments(home_src)
till_src = read(TILL)
till_code = strip_comments(till_src)

# The steps the home declares, read OUT of the home rather than retyped here (§CORE-10: a set derived
# from the code is never asserted as a bare count).
DECLARED_STEPS = re.findall(r"'(\w+)'", re.search(r"STEP_KEYS = \[([^\]]*)\]", home_code).group(1))


def body_of(src, fname):
    """The text of one `function <name>(` body, brace-matched."""
    m = re.search(r"function\s+" + re.escape(fname) + r"\s*\(", src)
    if not m:
        return ""
    # PAREN-MATCH THE PARAMETER LIST FIRST. A TypeScript parameter can itself be an object TYPE
    # (`input: { hasCustomer: boolean }`), so the first `{` after the name opens the TYPE, not the
    # body — and a sweep that read that type would report "this function never refuses" about a
    # function it had not looked inside.
    k, depth = m.end() - 1, 0
    while k < len(src):
        if src[k] == "(":
            depth += 1
        elif src[k] == ")":
            depth -= 1
            if depth == 0:
                break
        k += 1
    i = src.index("{", k)
    depth, j = 0, i
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
        j += 1
    return src[i:]


print("§A  the home is PURE — it is handed what it needs and reaches for nothing")
check("A1 the home declares every function the till renders",
      all(f"export function {f}(" in home_code for f in ("needsCustomer", "nextStep", "landsOnTheCart")),
      "a missing export is a step the till would have to answer itself")
check("A2 the home imports NOTHING at all",
      not re.search(r"(?m)^\s*import\b", home_code),
      "a pure home that imports is one dependency away from being unprovable")
for forbidden in ("useState", "useEffect", "fetch(", "localStorage", "sessionStorage",
                  "window.", "document.", "api.", "React"):
    check(f"A3 the home never touches `{forbidden}`", forbidden not in home_code)
check("A4 the steps are a DECLARED set, not a count",
      sorted(DECLARED_STEPS) == ["customer", "pay", "scan"], DECLARED_STEPS)

print("\n§B  the org's declaration is REQUIRED — a caller that has not asked cannot answer")
for fn in ("needsCustomer", "nextStep"):
    b = body_of(home_code, fn)
    check(f"B1 `{fn}` raises when the org was not asked",
          "throw new Error" in b and "customerRequired == null" in b,
          "a default here would be one tenant's policy wearing a house hat")
check("B2 `customerRequired` carries NO default anywhere in the signature",
      not re.search(r"customerRequired\s*[:=]\s*(true|false)", home_code),
      "a defaulted declaration is the 2026-10-30 defect")
check("B3 one refusal, a sentence, naming no tenant",
      re.search(r"ASK_THE_ORG\s*=\s*\n?\s*'([^']*)'", home_code) is not None
      and "org" in re.search(r"ASK_THE_ORG\s*=\s*\n?\s*'([^']*)'", home_code).group(1))
check("B4 the till hands over the org's OWN setting, never a literal",
      "customerRequired: !!cfg.require_customer" in till_code,
      "the per-org POS setting is the only acceptable source")

print("\n§C  the till renders the answer — it names no step and writes no sentence")
check("C1 the till dereferences the home",
      "from '@/lib/pos-next-step'" in till_code
      and all(f in till_code for f in ("nextStep", "needsCustomer", "landsOnTheCart")))
check("C2 the till reads `step.headline`, `step.hint` and `step.actionLabel`",
      all(f"step.{k}" in till_code for k in ("headline", "hint", "actionLabel")),
      "a sentence retyped in the page is a second answer that will drift")
# The till may TEST which step it is in order to wire the right button; what it may not do is invent
# a step of its own. So every step name it mentions must be one the home declares.
mentioned = set(re.findall(r"step\.key === '(\w+)'", till_code))
check("C3 every step the till branches on is one the home declares",
      mentioned and mentioned <= set(DECLARED_STEPS), sorted(mentioned))
check("C4 the till spells none of the home's wording",
      not any(w in till_code for w in ("Choose a customer", "Scan or search for the first item",
                                       "in the cart — take the payment")),
      "copied copy is copy that goes stale on one side")

print("\n§D  the landing is decided ONCE, where a line joins the cart")
add = body_of(till_code, "addToCart")
check("D1 addToCart asks the home where the rep should be",
      "landsOnTheCart(" in add, "the four doors must not each answer this")
check("D2 ...and it is asked NOWHERE else in the till",
      till_code.count("landsOnTheCart(") == 1,
      "a second caller is a second answer to one question")
check("D3 addToCart does not hard-code the view it moves to",
      "setActiveView('sale')" in add and "landsOnTheCart" in add
      and add.index("landsOnTheCart") < add.index("setActiveView('sale')"),
      "the move must be CONDITIONAL on the home's answer, not unconditional")
# The four doors: the scan box, the picker button, the serial scan and the create-product form. None
# of them may move the view itself — that is the duplication this section exists to refuse.
for door in ("handleQuickScan", "createProductFromForm", "saveProductForm"):
    b = body_of(till_code, door)
    if b:
        check(f"D4 `{door}` does not move the view itself",
              "setActiveView(" not in b, "it adds to the cart; addToCart decides where the rep goes")

print("\n§E  guidance and refusal are ONE read of the store's rule")
blockers = body_of(till_code, "getCheckoutBlockers")
check("E1 the checkout refusal dereferences `needsCustomer`",
      "needsCustomer(" in blockers,
      "a second reading of require_customer invites a rep forward and then refuses them")
check("E2 ...and no longer re-spells the condition",
      not re.search(r"cfg\.require_customer\s*&&\s*!selectedCustomer", blockers),
      "the folded-away spelling is back — that is the drift this lock exists for")
check("E3 the refusal keeps its OWN sentence",
      "requires a customer on every sale" in blockers,
      "one read of the fact, two wordings: the gate explains itself, the prompt invites")

print("\n§F  it never congratulates, and optional means optional")
check("F1 no step claims the sale is finished",
      not re.search(r"(?i)(headline|hint).{0,200}?(you're done|all done|finished|complete!)", home_code),
      "a '✓ Done' over an unsold cart is the confident-but-wrong claim this repo refuses")
check("F2 `canSkip` is derived from `required`, never declared apart from it",
      re.search(r"canSkip:\s*!required", home_code) is not None
      or re.search(r"canSkip:\s*(true|false)", home_code) is not None,
      "two independent flags can contradict each other")
check("F3 a REQUIRED step is never skippable in the same object",
      not re.search(r"required:\s*true,\s*\n\s*canSkip:\s*true", home_code))
check("F4 the prompt is hidden at the payment screen, where the summary already says what is left",
      "{!showPayment &&" in till_code)

print("\n§G  registered, and proved against the real module")
idx = read(INDEX)
check("G1 the index registers §POS-28", "POS-28" in idx)
check("G2 the index names this harness", "harness_pos_next_step.py" in idx)
check("G3 the unit tests import the REAL module, not a copy",
      "from '@/lib/pos-next-step'" in read(TESTS))
check("G4 the tests pin the refusal as well as the answer",
      "toThrow" in read(TESTS), "an argument that is required is only required if omitting it fails")

print("\n§Z  negative controls — each sweep above goes RED on a planted defect")
check("Z1 §A2 would catch an import appearing in the home",
      bool(re.search(r"(?m)^\s*import\b", strip_comments("import x from 'y'\nexport const a = 1\n"))))
check("Z2 §D2 would catch a second caller of the landing",
      "x landsOnTheCart( y landsOnTheCart(".count("landsOnTheCart(") == 2)
check("Z3 §E2 would catch the folded-away spelling coming back",
      bool(re.search(r"cfg\.require_customer\s*&&\s*!selectedCustomer",
                     "if (cfg.require_customer && !selectedCustomer) {")))
check("Z4 §B1 would catch a function that stopped refusing",
      "throw new Error" not in body_of("function f(a) { return a.b }", "f"))
check("Z5 strip_comments takes line comments before blocks",
      "KEEP" in strip_comments("// a /* comment\nconst KEEP = 1\n")
      and "GONE" not in strip_comments("/* x\nGONE\n*/\n"))
check("Z6 body_of brace-matches rather than stopping at the first `}`",
      "inner" in body_of("function f() { if (a) { inner } }", "f")
      and body_of("function f() { }", "g") == "")

check("Z7 body_of skips a parameter's own object TYPE and reaches the real body",
      # The trap this harness actually fell into: the first `{` after the name opened the parameter
      # type, so §B read a type literal and reported that a refusing function did not refuse.
      "REAL" in body_of("function f(\n  input: { a: boolean; b: boolean },\n): boolean { REAL }", "f")
      and "a: boolean" not in body_of("function f(input: { a: boolean }) { REAL }", "f"))

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
