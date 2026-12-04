#!/usr/bin/env python3
"""DB-free proof for §COMMCALC-99 — the metric-definition warning carries its own fix.

Owner, 2026-12-04, of the Executive-MTD coverage banner: *"show a way to fix them along with this
message otherwise it does not mean anything, show the entire workflow and process to get these
fixed"*.

Stdlib only, no DB, no fastapi. Run: python3 backend/harness_metric_gap_fixable.py

THE CLASS under proof (exec_metric_defs.coverage_with_fixes' own docstring states it): a warning that
names a stored setting as the fix must reach that setting, with EVERY answer the fix can take —
(a) the words are wrong, (b) this tenant has no such line. Answer (b) is `applicable=false` (mig 963),
which until this change had no writer and no UI, so the only reachable answer was the one that could
not help the tenant that reported it.

Sections:
  A  the verdict is one home: the kinds, and nothing counts a list to learn one
  B  (a) words were measured → a proposal, its preview, and the values it was read from
  C  (b) no candidate word anywhere → declare_absent, never a token box that cannot help
  D  the disagreement guard: two readings of "matched" must not produce a button
  E  degraded inputs are truthful, never fatal
  F  the measured tenant shapes, side by side — one tenant's words never answer another's question
  G  the locks: the writer accepts `applicable`, the banner carries both answers, no second derivation
     (RULE TWO over this module is harness_exec_metric_defs.py §E's job, not re-checked here)
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from app.modules.commcalc import exec_metric_defs as emd  # noqa: E402
from app.modules.commcalc import line_class as lc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
HOUSE = emd.HOUSE_ORG
_P = _F = 0


def ok(cond, label):
    global _P, _F
    if cond:
        _P += 1
        print(f"  ✓ {label}")
    else:
        _F += 1
        print(f"  ✗ {label}")


def eq(got, want, label):
    ok(got == want, f"{label}  (got {got!r}, want {want!r})")


def row(dept="", cat="", pdesc=""):
    return {"department": dept, "category": cat, "product_desc": pdesc, "ext_price": 1.0}


def resolved(rows, org=HOUSE, carriers=None):
    return emd.resolve(rows, org, carriers or [])


def gap_of(cov, bucket):
    return next((g for g in cov["gaps"] if g["bucket"] == bucket), None)


def cov_fix(sale_rows, cfg_rows, org=HOUSE, carriers=None):
    """The whole pipeline as the report runs it: resolve → detect → measure → fold. ONE set of rows
    and no skip on either reading, which is precisely what section D proves must hold."""
    res = resolved(cfg_rows, org, carriers)
    cov = emd.bucket_coverage(sale_rows, res)
    sug = lc.suggest_metric_rules(sale_rows, res)
    return emd.coverage_with_fixes(cov, sug), res, sug


# ── the two measured tenant shapes, from live reads on 2026-12-04 ────────────────────────────────
# A RETAIL export: bill payments present, spelled with this tenant's own words rather than the
# built-in default's ('rtr' / 'other carr. payments').
RETAIL = ([row("bill payments", "boost rtr", "monthly refill 25")] * 6
          + [row("bill payments", "xfinity refill", "xfinity bill pay")] * 3
          + [row("iphone - xp", "apple", "iphone 15 128gb")] * 4
          + [row("accessory", "accessories", "otterbox case")] * 5
          + [row("dev. charges or fees", "device setup charge", "device set up fee")] * 2)
# A CARRIER PRICE-SHEET export, the shape that reported this (57,153 lines, 23 months, ONE department
# and not one bill-payment or activation-fee word anywhere). Nothing here can be matched by any token.
PRICE_SHEET = ([row("activations (price sheet)",
                    ">> activations (price sheet) >> verizon wireless >> rate plans", "unlimited plus")] * 8
               + [row("activations (price sheet)",
                      ">> activations (price sheet) >> verizon wireless >> vz kickers", "vz kicker")] * 5
               + [row("activations (price sheet)",
                      ">> activations (price sheet) >> verizon wireless >> cellular equipment "
                      ">> smartphones >> apple >> apple smartphones", "iphone 16 pro")] * 4)


print("\nA  the verdict is ONE HOME, and no caller counts a list to learn it")
ok({emd.FIX_TOKENS, emd.FIX_DECLARE_ABSENT, emd.FIX_DISAGREEMENT} == {"tokens", "declare_absent", "disagreement"},
   "the three kinds a gap can admit of are named constants, not strings spelled at each caller")
_c, _res, _ = cov_fix(RETAIL, [])
ok(all("fix" in g and "kind" in g["fix"] for g in _c["gaps"]),
   "every gap carries its own fix verdict — a gap with no verdict is the silent zero again")
ok("fixable" in _c and "absent" in _c,
   "the payload names the fixable and the absent buckets, so a surface never derives a verdict from len()")
eq(sorted(_c["fixable"] + _c["absent"]), sorted(g["bucket"] for g in _c["gaps"]),
   "every gap lands in exactly one of the two lists")
ok(_c["fix_note"], "and a sentence saying which, for a reader who sees no buttons")


print("\nB  (a) THE WORDS ARE WRONG — measured from the tenant's OWN values")
cov, res, sug = cov_fix(RETAIL, [])
bp = gap_of(cov, "bill_payment")
ok(bp is not None, "the built-in default's tokens match none of this retail tenant's bill-payment lines")
eq(bp["source"], "default", "and the banner can say the words are the built-in default, not a choice")
eq(bp["fix"]["kind"], emd.FIX_TOKENS, "so the fix offered is: apply the words that were measured")
ok(bp["fix"]["candidates"], "candidate words came back")
ok(all(c["lines"] > 0 for c in bp["fix"]["candidates"]),
   "each candidate carries the LINE COUNT it would catch — a word with no count is a guess")
ok(all(c["samples"] for c in bp["fix"]["candidates"]),
   "…and the tenant's own values it was read out of, so nobody types a word from memory")
ok(isinstance(bp["fix"]["proposal"], dict) and bp["fix"]["proposal"],
   "a whole proposal, not loose words — the thing an Apply button writes")
ok((bp["fix"]["preview"] or 0) > 0,
   "with a preview of how many lines it would count, measured before anything is saved")
ok(set(res["bill_payment"]["rules"]).issubset(set(bp["fix"]["proposal"])),
   "the proposal MERGES onto the rule in force — applying it can never drop a word the tenant set")
_applied = dict(res)
_applied["bill_payment"] = {**res["bill_payment"], "rules": bp["fix"]["proposal"]}
eq(emd.bucket_coverage(RETAIL, _applied)["matched"]["bill_payment"], bp["fix"]["preview"],
   "and the preview is the figure the report then shows — the same predicate, not a second estimate")
ok(gap_of(emd.coverage_with_fixes(emd.bucket_coverage(RETAIL, _applied),
                                  lc.suggest_metric_rules(RETAIL, _applied)), "bill_payment") is None,
   "applying it closes the gap, which is the whole point of the button")


print("\nC  (b) NO CANDIDATE WORD ANYWHERE — the answer that was unreachable")
cov, res, sug = cov_fix(PRICE_SHEET, [])
for bucket in ("bill_payment", "activation_fee"):
    g = gap_of(cov, bucket)
    ok(g is not None, f"{bucket} is reported as a gap on a price-sheet export")
    eq(g["fix"]["kind"], emd.FIX_DECLARE_ABSENT,
       f"{bucket}: no word occurs in this tenant's own values, so no token can be right")
    eq(g["fix"]["candidates"], [], f"{bucket}: and none is invented to fill the button")
    eq(g["fix"]["proposal"], None, f"{bucket}: nothing is proposed that would count nothing")
    eq(g["fix"]["preview"], None, f"{bucket}: and no preview pretends a figure")
ok({"activation_fee", "bill_payment"}.issubset(set(cov["absent"])),
   "both are named as absent, which is what points the reader at the two honest answers")
ok("bill_payment" not in cov["fixable"] and "activation_fee" not in cov["fixable"],
   "neither is offered as word-fixable, because for these two nothing is")
# …and the SAME payload is allowed to be word-fixable for a DIFFERENT bucket on the SAME rows: the
# verdict is per bucket, measured, never a property of the tenant. A price-sheet export does carry
# handset lines, spelled as a category PATH the built-in default cannot match by exact membership.
eq(gap_of(cov, "phones")["fix"]["kind"], emd.FIX_TOKENS,
   "phones on the very same rows IS word-fixable — one tenant is not simply 'unfixable'")
ok(any("smartphone" in (c["token"] or "") for c in gap_of(cov, "phones")["fix"]["candidates"]),
   "…and the word offered is read out of the tenant's own category path, not from a carrier list")
ok("not applicable" in (cov["fix_note"] or "") and "uploaded" in (cov["fix_note"] or ""),
   "the sentence offers BOTH honest answers — mark it absent, or upload the feed that carries it")

# and the answer, once given, silences the banner without hiding a line that does arrive
NA = {**res, "bill_payment": {**res["bill_payment"], "applicable": False}}
eq(gap_of(emd.bucket_coverage(PRICE_SHEET, NA), "bill_payment"), None,
   "marked not applicable, the bucket stops being flagged every month")
eq(emd.bucket_coverage(PRICE_SHEET, NA)["not_applicable"], ["bill_payment"],
   "…and is reported as a declared absence instead of a correct 0 nobody can explain")
ok("applicable" not in emd.strip_sources(NA)["bill_payment"],
   "the flag never reaches the aggregation, so a line that DOES arrive is still counted (mig 963)")


print("\nD  THE DISAGREEMENT GUARD — two readings of 'matched' may not produce a button")
cov = emd.coverage_with_fixes(
    emd.bucket_coverage(RETAIL, resolved([])),
    {"buckets": {"bill_payment": {"bucket": "bill_payment", "matched": 4, "candidates": [
        {"field": "department", "token": "bill pay", "lines": 9, "samples": ["bill payments"]}],
        "proposal": {"department_contains": ["bill pay"]}, "preview": 9}}})
g = gap_of(cov, "bill_payment")
eq(g["fix"]["kind"], emd.FIX_DISAGREEMENT,
   "the detector says 0 and the suggester says 4 — the gap says so rather than offering a fix")
eq(g["fix"]["candidates"], [], "no words are offered from a measurement of a different slice")
eq(g["fix"]["proposal"], None, "and nothing can be applied")
ok("bill_payment" not in cov["fixable"] and "bill_payment" not in cov["absent"],
   "a disagreement is neither fixable nor absent — it is a defect in us, not in the tenant's data")


print("\nE  degraded inputs stay truthful, never fatal")
eq(emd.coverage_with_fixes(None), {"gaps": [], "fixable": [], "absent": []},
   "no coverage at all folds to an empty, well-shaped payload")
_no_sug = emd.coverage_with_fixes(emd.bucket_coverage(RETAIL, resolved([])), None)
ok(all(g["fix"]["kind"] == emd.FIX_DECLARE_ABSENT for g in _no_sug["gaps"]),
   "a suggestion that could not be measured proposes NOTHING — it never guesses a word")
ok(_no_sug["gaps"], "…and the gaps themselves are still reported, because the warning still stands")
eq(emd.coverage_with_fixes(emd.bucket_coverage([], resolved([])))["gaps"], [],
   "an empty period reports no gap and therefore no fix (an empty month is not a broken definition)")
ok(emd.coverage_with_fixes(emd.bucket_coverage(RETAIL, resolved([])), {"buckets": "nonsense"})["gaps"],
   "a malformed suggestion payload degrades instead of raising")
eq(emd.coverage_with_fixes({"gaps": [None]})["gaps"][0]["fix"]["kind"], emd.FIX_DECLARE_ABSENT,
   "a None gap is folded, not fatal")


print("\nF  CROSS-TENANT — one tenant's words never answer another tenant's question")
ret_cov, _, _ = cov_fix(RETAIL, [])
ps_cov, _, _ = cov_fix(PRICE_SHEET, [])
ok(gap_of(ret_cov, "bill_payment")["fix"]["kind"] == emd.FIX_TOKENS
   and gap_of(ps_cov, "bill_payment")["fix"]["kind"] == emd.FIX_DECLARE_ABSENT,
   "the SAME bucket, the same built-in default: one shape is word-fixable, the other is not")
_ret_words = {c["token"] for c in gap_of(ret_cov, "bill_payment")["fix"]["candidates"]}
_ps_words = {c["token"] for c in gap_of(ps_cov, "bill_payment")["fix"]["candidates"]}
eq(_ps_words, set(), "the price-sheet tenant is offered NOT ONE of the retail tenant's words")
ok(_ret_words, "while the retail tenant is offered its own")
# a tenant that declared its own words keeps them, and a preset tenant is told the words are inherited
OWN = [{"org_id": "ORG-X", "bucket": "bill_payment", "carrier": None,
        "rules": {"department_contains": ["bill pay"]}, "basis": "count", "applicable": True}]
eq(resolved(OWN, "ORG-X")["bill_payment"]["source"], "tenant",
   "a tenant's own row is reported as its own choice")
PRESET = [{"org_id": HOUSE, "bucket": "bill_payment", "carrier": "boost",
           "rules": {"department": ["bill payments"]}, "basis": "count", "applicable": True}]
eq(resolved(PRESET, "ORG-X", [{"code": "boost", "is_default": True}])["bill_payment"]["source"],
   "carrier_preset", "an inherited preset is never shown as a choice the tenant made")
eq(emd.bucket_coverage(PRICE_SHEET, resolved(PRESET, "ORG-X", [{"code": "other", "is_default": True}]))
   ["gaps"] and gap_of(emd.coverage_with_fixes(
       emd.bucket_coverage(PRICE_SHEET, resolved(PRESET, "ORG-X", [{"code": "other", "is_default": True}])),
       lc.suggest_metric_rules(PRICE_SHEET, resolved(PRESET, "ORG-X", [{"code": "other", "is_default": True}]))),
       "bill_payment")["source"], "default",
   "a carrier with no preset falls through to the built-in default and SAYS SO")


print("\nG  THE LOCKS — so this cannot quietly un-wire")
SRC = {n: open(os.path.join(HERE, "app", "modules", "commcalc", n + ".py")).read()
       for n in ("exec_metric_defs", "line_class", "router")}
FE = open(os.path.join(HERE, "..", "frontend", "src", "app", "(platform)", "commcalc", "exec", "mtd",
                       "page.tsx")).read()


def strip_comments(ts):
    """`//` lines BEFORE `/* */` blocks — prose like '/commcalc/* page' inside a line comment
    otherwise swallows the rest of the file and makes every check below pass vacuously."""
    ts = re.sub(r"(?m)^\s*//.*$", "", ts)
    return re.sub(r"/\*.*?\*/", "", ts, flags=re.S)


FE_CODE = strip_comments(FE)
ok(len(FE_CODE) > 0.4 * len(FE), "the comment strip left the page's code behind (not a vacuous pass)")

# G1 — the WRITER can express answer (b). This is the thing that was missing: mig 963 added the column
# and nothing could write it, so the only reachable answer was the one that could not help.
ok(re.search(r"class PutExecMetricConfigIn\(LaxModel\):(?:[^\n]*\n){1,8}?\s*applicable:", SRC["router"]),
   "G1 PUT /exec-metric-config accepts `applicable` — answer (b) is reachable from the app")
ok(re.search(r"applicable", SRC["router"][SRC["router"].index("def put_exec_metric_config"):][:2600]),
   "G1b …and the handler writes it, rather than accepting a field it drops")

# G2 — the READ carries provenance and the flag, or the banner cannot say 'built-in default' and the
# panel cannot show a bucket already declared absent.
_get = SRC["router"][SRC["router"].index("def get_exec_metric_config"):][:900]
ok("with_sources=True" in _get,
   "G2 GET /exec-metric-config serves provenance + `applicable` (the panel's own two facts)")

# G3 — the report attaches the measurement to the warning, through the ONE suggester.
ok("coverage_with_fixes" in SRC["router"], "G3 the exec-MTD payload folds the fix onto the coverage")
ok("suggest_metric_rules" in SRC["router"],
   "G3b …using the suggester that already existed, not a second scan of the rows")

# G4 — ONE derivation of 'what should these tokens be'. A second one is the duplicate defect.
ok(SRC["line_class"].count("def suggest_metric_rules(") == 1,
   "G4 'what should these tokens be' is defined exactly once")
ok(SRC["exec_metric_defs"].count("def coverage_with_fixes(") == 1,
   "G4b and 'what can be done about this gap' exactly once")
ok("def _candidates(" not in SRC["router"] and "def candidate_words(" not in SRC["router"],
   "G4c the router never grows its own candidate scan")

# G5 — the BANNER carries both answers. A warning that only links elsewhere is the defect reopened.
ok("fix.kind" in FE_CODE or "g.fix?.kind" in FE_CODE or "fix?.kind" in FE_CODE,
   "G5 the banner DEREFERENCES the shared verdict rather than re-deriving it")
ok(not re.search(r"candidates(?:\s*\|\|\s*\[\])?\s*\)?\.length\s*[><=]", FE_CODE),
   "G5b …and never decides the verdict by counting the candidate list itself")
ok("exec-metric-config" in FE_CODE,
   "G5c the banner can write the setting it names, from where the warning is")
for kind in ("tokens", "declare_absent"):
    ok(f"'{kind}'" in FE_CODE or f'"{kind}"' in FE_CODE,
       f"G5d the banner handles the '{kind}' answer")
ok("applicable" in FE_CODE,
   "G5e the 'this tenant has no such line' answer exists on the surface, not only in the column")

# RULE TWO for this module is NOT re-checked here: harness_exec_metric_defs.py §E already strips its
# docstrings and comments and refuses a carrier or tenant name in the executable body, over this very
# file. A second copy of that check is the duplicate the house rules forbid.

print(f"\n{'─' * 70}\n{_P} passed, {_F} failed")
sys.exit(1 if _F else 0)
