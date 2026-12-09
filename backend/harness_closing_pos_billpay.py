"""Proof harness + LOCK — the POS bill-pay cash reading has ONE home and the rep stops retyping it.

OWNER REPORT 2026-12-09, from a cash reconciliation at store 559 for 2026-11-09: the rep declared
$422.00 of bill-pay cash and the POS screen said $342.37, and the pickup and deposit gaps downstream
were unreadable because of it.

THE CLASS, named rather than the instance. A closing asks the rep for two different KINDS of fact
and the form treats them identically:

  · `t_cash` is a COUNT — only a human can make it, by counting the envelope;
  · `epay_on_cash` is a READING of how much of that cash was rung as a bill payment — only the POS
    can make it, and a human typing it is copying a screen or guessing.

So the fix is not a cleverer way to collect the typed number; it is to stop asking for a reading.
The reading's ONE HOME already existed and is the tenant's OWN declaration, which is why no new POS
vocabulary may be written anywhere: `commcalc.router._billpay_sales_by_store_day`
(exec_metric_config bill_payment rules + accessory_config.billpay_products + the declared tender
tokens), read through the shared `closing.router._sales_billpay_for_days` and folded by
`commcalc.metric_recon.pos_billpay_cash`, which adds the customer service-fee cash leg.

Proves, stdlib-only and DB-free:
  J. `pos_billpay_cash` is still the fold these callers rely on, including ABSENCE IS NOT ZERO.
  K. the three callers DEREFERENCE it — the derived-closing sweep, the rep-facing prefill endpoint,
     and `derive_row`'s bill-pay legs, which may never be a literal zero again.
  L. the rep-facing prefill answers the READING and nothing else: no tender figure, no day total, no
     expected-cash amount, no variance. The close gate's "direction only, never the amount" rule
     protects a COUNT, and this lock is what keeps the prefill from quietly widening into it.
  M. NO SECOND VOCABULARY: nothing added by this work spells a POS bill-pay word of its own.
  N. negative controls — each lock above is shown to go RED when its subject is removed.

Run: python3 backend/harness_closing_pos_billpay.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "app"))
sys.path.insert(0, HERE)

from app.modules.commcalc import metric_recon as mr        # noqa: E402
from app.modules.closing import closing_source as cs       # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _src(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as fh:
        return fh.read()


def _code_only(text):
    """The SOURCE with comments and docstrings removed.

    A lock that reads prose is not a lock (this repo has been burned by it): every assertion below
    is made against what the module EXECUTES, so a comment naming the one home can never satisfy a
    check that the one home is called, and prose quoting a forbidden literal can never trip one.
    """
    out = []
    for line in text.splitlines():
        stripped = re.sub(r'#.*$', '', line)
        out.append(stripped)
    body = "\n".join(out)
    # Docstrings last, so a `#` inside one cannot shift the boundaries above.
    body = re.sub(r'""".*?"""', '""', body, flags=re.S)
    body = re.sub(r"'''.*?'''", "''", body, flags=re.S)
    return body


def _func(code, name):
    """The executable body of one top-level `def`, by indentation."""
    m = re.search(rf'^def {re.escape(name)}\(', code, flags=re.M)
    if not m:
        return ""
    rest = code[m.start():]
    lines = rest.splitlines()
    body = [lines[0]]
    for line in lines[1:]:
        if line and not line[0].isspace() and not line.startswith(")"):
            break
        body.append(line)
    return "\n".join(body)


ROUTER = _src("app/modules/closing/router.py")
ROUTER_CODE = _code_only(ROUTER)
SOURCE_CODE = _code_only(_src("app/modules/closing/closing_source.py"))

# ── J. the fold itself ────────────────────────────────────────────────────────────────────────────
print("J. pos_billpay_cash — the one fold, and absence is not zero")
check("the bill lines' cash leg and the service-fee cash are ADDED, to the cent",
      mr.pos_billpay_cash({"cash": 300.0, "fee_cash": 42.37}) == 342.37)
check("a store-day the declared home has NOTHING for answers None, never 0.0",
      mr.pos_billpay_cash(None) is None)
check("a store-day that answered with no bill-pay cash answers 0.0, honestly",
      mr.pos_billpay_cash({"cash": 0.0, "fee_cash": 0.0}) == 0.0)
check("a slot with no fee leg contributes 0.0 for the fee rather than refusing",
      mr.pos_billpay_cash({"cash": 100.0}) == 100.0)

# ── K. the callers dereference it ─────────────────────────────────────────────────────────────────
print("\nK. the three callers dereference the one home")
_sweep = _func(ROUTER_CODE, "_derive_closing_day")
check("the derived-closing sweep reads the SHARED bill-pay reader",
      "_sales_billpay_for_days(" in _sweep)
check("the derived-closing sweep folds it through pos_billpay_cash",
      "pos_billpay_cash(" in _sweep)
check("the derived-closing sweep hands the figure to derive_row",
      "billpay_cash=" in _sweep)
_prefill = _func(ROUTER_CODE, "closing_pos_billpay")
check("the rep-facing prefill exists and is a GET",
      '@router.get("/pos-billpay")' in ROUTER)
check("the rep-facing prefill reads the SHARED bill-pay reader",
      "_sales_billpay_for_days(" in _prefill)
check("the rep-facing prefill folds it through pos_billpay_cash",
      "pos_billpay_cash(" in _prefill)
check("the rep-facing prefill is store-span scoped like every other store-scoped read here",
      "scope_keyset(" in _prefill and "in_keyset(" in _prefill)

_derive = _func(SOURCE_CODE, "derive_row")
check("derive_row TAKES the figure instead of deciding it",
      "billpay_cash" in _derive)
check("derive_row no longer writes a literal zero for the bill-pay cash leg",
      not re.search(r'"epay_on_cash":\s*0\.0', _derive),
      "a fabricated $0.00 is the defect this work removes")
check("derive_row writes NULL when the declared home has not answered",
      "billpay_cash is None" in _derive)
check("the legs with no home stay absent rather than being invented",
      '"epay_on_credit": None' in _derive and '"epay_on_acima": None' in _derive)
check("changed_fields can see a stored zero become a true absence",
      "(old is None) != (v is None)" in _code_only(_src("app/modules/closing/closing_source.py")))

# ── L. the prefill answers the READING and nothing else ───────────────────────────────────────────
print("\nL. the prefill never widens into the count the close gate protects")
_FORBIDDEN = ("t_cash", "t_credit", "store_cash", "variance", "expected", "pos_cash", "pos_card",
              "acc_sale", "by_store", "has_data")
_leaked = [tok for tok in _FORBIDDEN if tok in _prefill]
check("no tender, total, expected-cash or variance figure can reach the rep through the prefill",
      not _leaked, f"leaked: {_leaked}")
check("the prefill calls neither the day aggregate nor the gate's variance",
      "_b2b_day(" not in _prefill and "unfinished_day" not in _prefill)
check("the prefill reports WHICH side answered, so a NULL says why",
      '"basis"' in _prefill and '"source"' in _prefill)

# ── M. no second POS vocabulary ───────────────────────────────────────────────────────────────────
print("\nM. no second bill-pay vocabulary was created")
_vocab_words = ("bill payments", "bill payment", "epay", "refill", "recharge", "wallet funding")
#: The platform's OWN column names, which carry the legacy `epay_` spelling of this leg and are not
#: a POS vocabulary at all. Stripped before the sweep below, or the check would read a column name as
#: a product word and the lock would be impossible to satisfy rather than merely strict.
_OUR_COLUMNS = ("epay_on_cash", "epay_on_credit", "epay_on_acima", "epay_cash", "epay_credit",
                "epay_acima", "epay_cc", "epay_on_")


def _without_our_columns(text):
    out = text.lower()
    for col in _OUR_COLUMNS:
        out = out.replace(col, "<leg>")
    return out


for _fn_name, _fn in (("closing_pos_billpay", _prefill), ("_derive_closing_day", _sweep),
                      ("derive_row", _derive)):
    _hits = [w for w in _vocab_words if w in _without_our_columns(_fn)]
    check(f"{_fn_name} spells no POS product or category word of its own",
          not _hits, f"found: {_hits}")

# ── N. negative controls ──────────────────────────────────────────────────────────────────────────
print("\nN. negative controls — every lock above can go red")
check("NEG a sweep that stopped folding through the one home would be caught",
      "pos_billpay_cash(" not in _sweep.replace("pos_billpay_cash(", "XX("))
check("NEG a prefill that leaked a tender figure would be caught",
      any(tok in (_prefill + '"t_cash": 1') for tok in _FORBIDDEN))
check("NEG derive_row writing a literal zero again would be caught",
      bool(re.search(r'"epay_on_cash":\s*0\.0', '        "epay_on_cash": 0.0,')))
check("NEG a POS category word reappearing in one of these functions would be caught",
      any(w in _without_our_columns(_prefill + ' "bill payments" ') for w in _vocab_words))
check("NEG and the column-name strip does NOT hide a real product word",
      "refill" in _without_our_columns('epay_on_cash = row["refill"]'))
check("NEG an absence read as a zero would be caught",
      mr.pos_billpay_cash(None) != 0.0 and mr.pos_billpay_cash(None) is None)
check("NEG derive_row losing its argument would be caught",
      "billpay_cash" not in _func(SOURCE_CODE, "plan_day"))

print()
if FAILS:
    print(f"❌ {len(FAILS)} failure(s): {FAILS}")
    sys.exit(1)
print("✅ harness_closing_pos_billpay: ALL PASS")
