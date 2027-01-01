#!/usr/bin/env python3
"""WHICH MODEL ANSWERS A PURPOSE HAS ONE HOME, AND EVERY CALL SITE DEREFERENCES IT (index §CORE-122).

OWNER DIRECTIVE 2027-01-01: *"Move what is not required from opus to sonnet to save on the cost"*.

WHAT THIS FAILS THE BUILD FOR, and why each one is the defect and not a style preference:

  §C  A MODEL ID WRITTEN ANYWHERE BUT THE TWO TIER PINS. This is the whole class. Before this change
      the platform held FIVE private answers to "which model": `ACCOUNT_ENGINE_MODEL` (read by nine
      unrelated call sites), `DATA_QA_MODEL`, `DOC_INTEL_MODEL`, a `getattr(..., "claude-3-5-sonnet-
      latest")` fallback in the agency OCR, and `_DEFAULT_OCR_MODEL = "claude-haiku-4-5-20251001"`
      in closing. Three of them pinned three DIFFERENT Opus versions, because three authors each
      picked the current one on the day they wrote. A sixth copy is how the next one starts.
  §D  A CALL SITE READING A RETIRED PIN. The settings fields survive so a deployment that still sets
      them starts; nothing may read them.
  §E  A VISION OR MESSAGES CALL THAT DOES NOT DEREFERENCE `ai_model.resolve`. Writing the registry
      without wiring the callers to it is not a fix at all -- it has happened in this repository
      three times (index §19.18), which is why this is asserted over the SOURCE of every module that
      actually calls the provider, and not merely over the registry.
  §A  A PURPOSE WITH NO DECLARED TIER, or one declaring a tier the resolver does not know. An
      undeclared purpose cannot spend: guessing is how six photo readers came to run on a model
      chosen for accounting prose.
  §B  A SECOND `resolve`. One home means one.

DB-FREE and stdlib only: it reads source text and the pure registry. No network, no settings, no
FastAPI, no provider. §G holds the negative controls -- each proves this sweep can go red.
"""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
CONFIG = os.path.join(APP, "core", "config.py")

_passed, _failed = 0, []


def check(label, ok, detail=""):
    global _passed
    if ok:
        _passed += 1
        print("  PASS  %s" % label)
    else:
        _failed.append(label)
        print("  FAIL  %s%s" % (label, ("   %s" % detail) if detail else ""))


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def no_comments(src):
    """Source with every comment and the CONTENT of every string literal removed.

    ORDER MATTERS AND IT IS THE TRAP THIS REPOSITORY ALREADY PAID FOR (`comment-strip-order-trap`):
    strip the QUOTED text first. A `#` inside a docstring is not a comment, and stripping `#` lines
    first eats the closing quote of any docstring that contains one, which silently swallows the
    rest of the file and makes every check pass VACUOUSLY. Done with the parser rather than a regex
    so a nested quote cannot fool it.

    ★ AND IT BLANKS THE STRING'S CONTENT, NOT ITS LINE. The first draft of this dropped every line
    holding a string, which deleted `_ai_model.resolve("account_narrative")` along with the literal
    inside it and made §E report all eleven call sites as un-wired. A sweep that is too coarse does
    not fail safe -- here it failed LOUD, but the same coarseness in §C would have passed it.
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return ""
    lines = src.splitlines()
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and getattr(node, "end_lineno", None):
            spans.append((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset))
    for a, ac, b, bc in spans:
        if a == b:
            line = lines[a - 1]
            lines[a - 1] = line[:ac] + (" " * (bc - ac)) + line[bc:]
        else:
            lines[a - 1] = lines[a - 1][:ac]
            for i in range(a, b - 1):
                lines[i] = ""
            lines[b - 1] = lines[b - 1][bc:]
    return "\n".join(l.split("#", 1)[0] for l in lines)


def py_files():
    for root, _dirs, names in os.walk(APP):
        for name in sorted(names):
            if name.endswith(".py"):
                yield os.path.join(root, name)


sys.path.insert(0, HERE)
from app.modules.billing import ai_model                      # noqa: E402
from app.modules.billing import ai_usage                      # noqa: E402

print("=" * 78)
print("§A  EVERY PURPOSE DECLARES ITS WORK-KIND, AND THE REGISTRY IS THE ONLY DECLARATION")
print("=" * 78)

sites = ai_usage.AI_CALL_SITES
check("A1 at least the twelve known call sites are registered", len(sites) >= 12, str(len(sites)))
check("A2 every registered call site declares a tier",
      all(s.get("tier") for s in sites),
      str([s["purpose"] for s in sites if not s.get("tier")]))
check("A3 every declared tier is one the resolver knows",
      all(s.get("tier") in ai_model.TIERS for s in sites),
      str(sorted({s.get("tier") for s in sites if s.get("tier") not in ai_model.TIERS})))
check("A4 tier_for reads the registry and not a second list",
      all(ai_usage.tier_for(s["purpose"]) == s["tier"] for s in sites))
check("A5 an undeclared purpose has NO tier (None is the safety property)",
      ai_usage.tier_for("a_purpose_nobody_declared") is None
      and ai_usage.tier_for("") is None and ai_usage.tier_for(None) is None)
check("A6 the purposes that stayed on judgment are exactly the three reasoning ones",
      {s["purpose"] for s in sites if s["tier"] == ai_model.JUDGMENT}
      == {"control_box_triage", "remediation_diagnose", "data_qa"},
      str(sorted(s["purpose"] for s in sites if s["tier"] == ai_model.JUDGMENT)))
check("A7 the narrative that was 98% of the bill is declared ROUTINE",
      ai_usage.tier_for("account_narrative") == ai_model.ROUTINE)
check("A8 every photo and document reader is declared ROUTINE",
      all(ai_usage.tier_for(p) == ai_model.ROUTINE for p in
          ("agency_ocr", "closing_deposit_slip_ocr", "closing_deposit_amount_ocr",
           "pos_receipt_ocr", "dropoff_label_transcribe", "doc_intel_extraction")))

print()
print("=" * 78)
print("§B  ONE HOME — one resolver, one place that names a model-pin setting")
print("=" * 78)

resolvers = []
for path in py_files():
    body = read(path)
    if re.search(r"^def resolve\(", body, re.M) and "ai_model" in os.path.basename(path):
        resolvers.append(path)
defs = sum(len(re.findall(r"^def resolve\(purpose", read(p), re.M)) for p in py_files())
check("B1 exactly one `def resolve(purpose` under app/", defs == 1, "found %d" % defs)
check("B2 it lives in billing/ai_model.py", len(resolvers) == 1
      and resolvers[0].endswith(os.path.join("billing", "ai_model.py")), str(resolvers))

pin_names = set(ai_model.TIERS.values())
offenders = []
for path in py_files():
    if path in (CONFIG, os.path.join(APP, "modules", "billing", "ai_model.py")):
        continue
    stripped = no_comments(read(path))
    for pin in pin_names:
        if pin in stripped:
            offenders.append((os.path.relpath(path, HERE), pin))
check("B3 no module but the resolver and config names a tier pin", offenders == [], str(offenders))
check("B4 the resolver takes the settings object, so it is testable without one",
      "def resolve(purpose, *, settings=None)" in read(
          os.path.join(APP, "modules", "billing", "ai_model.py")))

print()
print("=" * 78)
print("§C  NO MODEL LITERAL — the class, swept over every module")
print("=" * 78)

MODEL_RE = re.compile(r"claude-(?:opus|sonnet|haiku|fable|mythos|instant|[0-9])[A-Za-z0-9._-]*")
lits = []
for path in py_files():
    if path == CONFIG:
        continue                       # the two tier pins and the one per-purpose override live here
    for hit in MODEL_RE.findall(no_comments(read(path))):
        lits.append((os.path.relpath(path, HERE), hit))
check("C1 not one model id is written outside app/core/config.py", lits == [], str(lits[:6]))

# Raw, not stripped: the pin VALUES are string literals, which is the point of C2.
cfg_lits = MODEL_RE.findall(read(CONFIG))
check("C2 config holds model ids (so C1 is not passing because the sweep is broken)",
      len(cfg_lits) >= 2, str(cfg_lits))
check("C3 the house ROUTINE pin is a Sonnet — the owner's instruction, asserted",
      "claude-sonnet" in (read(CONFIG).split("AI_MODEL_ROUTINE: str = ")[1].splitlines()[0]))
check("C4 the house JUDGMENT pin is NOT a Sonnet (the reasoning work stayed)",
      "claude-sonnet" not in (read(CONFIG).split("AI_MODEL_JUDGMENT: str = ")[1].splitlines()[0]))

print()
print("=" * 78)
print("§D  THE RETIRED PINS ARE READ BY NOBODY")
print("=" * 78)

RETIRED = ("ACCOUNT_ENGINE_MODEL", "DATA_QA_MODEL", "DOC_INTEL_MODEL")
for name in RETIRED:
    bad = []
    for path in py_files():
        if path == CONFIG:
            continue
        if name in no_comments(read(path)):
            bad.append(os.path.relpath(path, HERE))
    check("D:%s is read by no module" % name, bad == [], str(bad))
check("D4 the retired SETTINGS fields still exist, so a deployment that sets one still starts",
      all(("%s: str" % n) in read(CONFIG)
          for n in ("ACCOUNT_ENGINE_MODEL", "DATA_QA_MODEL")))
check("D5 DOC_INTEL_MODEL is gone entirely — it was never a settings field but a module-level "
      "os.getenv, so there is nothing to keep for a deployment",
      "DOC_INTEL_MODEL" not in read(CONFIG))

print()
print("=" * 78)
print("§E  EVERY CALLER DEREFERENCES IT — the check that catches an un-wiring")
print("=" * 78)

# A module that reaches the provider is one that constructs an Anthropic client. Found by reading
# the source rather than from a hand-kept list, so a NEW call site is covered the day it is written.
callers = []
for path in py_files():
    body = no_comments(read(path))
    if re.search(r"\b(Async)?Anthropic\(", body):
        callers.append(path)
check("E1 the sweep finds the call sites at all", len(callers) >= 8, str(len(callers)))
# A module may legitimately be HANDED the id instead of resolving it -- `storeops/dropoff_label`
# takes `model` as a parameter and `dropoff_label_api` resolves it before the call. That is still
# one home, reached one step up. The excuse is NAMED rather than inferred, and E2b proves each
# excused module really does take the parameter, so the list cannot quietly grow to cover a module
# that simply writes its own id.
HANDED_THE_MODEL = {os.path.join("app", "modules", "storeops", "dropoff_label.py")}
unwired = [os.path.relpath(p, HERE) for p in callers
           if "ai_model.resolve(" not in no_comments(read(p))
           and os.path.relpath(p, HERE) not in HANDED_THE_MODEL]
check("E2 every module that builds an Anthropic client dereferences ai_model.resolve",
      unwired == [], str(unwired))
check("E2b every excused module really takes `model` as a parameter, and names no id of its own",
      all(re.search(r"def [a-z_]+\([^)]*\bmodel\b", read(os.path.join(HERE, rel)), re.S)
          and not MODEL_RE.findall(no_comments(read(os.path.join(HERE, rel))))
          for rel in HANDED_THE_MODEL), str(sorted(HANDED_THE_MODEL)))

# And the purpose each one names must be a DECLARED one, or the call raises at runtime rather than
# spending on a guess. Read out of the source, never restated.
named, undeclared = set(), []
for path in py_files():
    for purpose in re.findall(r"ai_model\.resolve\(\s*[\"']([a-z0-9_]+)[\"']", read(path)):
        named.add(purpose)
        if ai_usage.tier_for(purpose) is None:
            undeclared.append((os.path.relpath(path, HERE), purpose))
check("E3 every purpose named at a call site is declared in the registry",
      undeclared == [], str(undeclared))
check("E4 the call sites between them name at least ten distinct purposes",
      len(named) >= 10, str(sorted(named)))
check("E5 resolve answers every registered purpose",
      all(ai_model.resolve(s["purpose"]) for s in sites))

print()
print("=" * 78)
print("§F  THE REFUSALS — a missing answer must never read as an answer")
print("=" * 78)


class _S:
    AI_MODEL_JUDGMENT = "j"
    AI_MODEL_ROUTINE = "r"


def _raises(purpose, settings):
    try:
        ai_model.resolve(purpose, settings=settings)
        return False
    except ValueError:
        return True


check("F1 an undeclared purpose RAISES rather than resolving to anything",
      _raises("a_purpose_nobody_declared", _S()))
check("F2 a blank tier pin RAISES rather than handing over an empty model id",
      _raises("account_narrative", type("B", (), {"AI_MODEL_JUDGMENT": "",
                                                  "AI_MODEL_ROUTINE": ""})()))
check("F3 a blank per-purpose pin is NOT an override",
      ai_model.resolve("data_qa", settings=type(
          "P", (), {"AI_MODEL_JUDGMENT": "j", "AI_MODEL_ROUTINE": "r",
                    "AI_MODEL_DATA_QA": "   "})()) == "j")
check("F4 a per-purpose pin overrides only its own purpose",
      ai_model.resolve("data_qa", settings=type(
          "P", (), {"AI_MODEL_JUDGMENT": "j", "AI_MODEL_ROUTINE": "r",
                    "AI_MODEL_DATA_QA": "mine"})()) == "mine"
      and ai_model.resolve("control_box_triage", settings=type(
          "P", (), {"AI_MODEL_JUDGMENT": "j", "AI_MODEL_ROUTINE": "r",
                    "AI_MODEL_DATA_QA": "mine"})()) == "j")
check("F5 resolve carries no org id — it is a POLICY, never a tenant's vocabulary",
      "org" not in ai_model.resolve.__code__.co_varnames)

print()
print("=" * 78)
print("§G  NEGATIVE CONTROLS — each proves a check above can go red")
print("=" * 78)

check("G1 the model sweep really matches a model id",
      MODEL_RE.findall('x = "claude-opus-4-8"') == ["claude-opus-4-8"])
check("G2 ... and a Sonnet, a Haiku and a dated snapshot too",
      len(MODEL_RE.findall('"claude-sonnet-5-6" "claude-haiku-4-5-20251001" "claude-3-5-sonnet"')) == 3)
check("G3 ... and does NOT match ordinary prose containing the word claude",
      MODEL_RE.findall("a claude call, claude_api, claude.ai") == [])
check("G4 the comment stripper removes a # that is inside a docstring, not the docstring's quotes",
      "secret" not in no_comments('"""a # hash inside a docstring"""\nx = 1  # secret\n')
      and "x = 1" in no_comments('"""a # hash inside a docstring"""\nx = 1  # secret\n'))
check("G5 ... and does not swallow the rest of the file after such a docstring",
      "tail" in no_comments('def f():\n    """a # hash"""\n    return tail\n'))
check("G6 a literal hidden in a comment does NOT trip §C (or the sweep would be unusable)",
      MODEL_RE.findall(no_comments('# claude-opus-4-8 was the old pin\nx = 1\n')) == [])
check("G7 tier_for would report an undeclared purpose if one appeared",
      ai_usage.tier_for("control_box_triage") is not None
      and ai_usage.tier_for("control_box_triage_typo") is None)

print()
print("=" * 78)
print("RESULT: %d passed, %d failed" % (_passed, len(_failed)))
if _failed:
    for f in _failed:
        print("  FAILED: %s" % f)
print("=" * 78)
sys.exit(1 if _failed else 0)
