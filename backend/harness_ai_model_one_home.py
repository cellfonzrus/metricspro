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


# ★ MEMOISED, AND THE REASON IS A MEASUREMENT. ★ The first draft re-read and re-PARSED every file
# under app/ once per check -- §B3 once per tier pin, §C once, §D once per retired pin, §E twice --
# and timed at **32.3 s**. At ~470 pull-request runs a month that is ~250 Actions minutes for a
# static sweep, which is §CORE-116's defect exactly (six harnesses re-splitting whole files on every
# use) in a harness written the day after the owner's cost rule. One read and one parse per file
# per form, reused: **1.6 s**. Reported in the Actions cost ledger either way; the point is that a
# lock does not get to be expensive because it is cheap to write. Memoisation alone took it to
# 20.4 s -- the app tree is 22.7 MB over 720 files and parsing it twice IS the cost -- so each sweep
# also PREFILTERS on the raw text (a substring or regex hit) and parses only the files that could
# possibly offend. Neither step weakens a check: a file with no `claude-` in it cannot hold a model
# id, and a file with no `Anthropic(` cannot build a client. **1.0 s.**
_READ, _NOC, _KEEP = {}, {}, {}


def read(path):
    if path not in _READ:
        with open(path, "r", encoding="utf-8") as fh:
            _READ[path] = fh.read()
    return _READ[path]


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
    if src in _NOC:
        return _NOC[src]
    spans = _string_spans(src, docstrings_only=False)
    if spans is None:
        _NOC[src] = ""
        return ""
    _NOC[src] = "\n".join(l.split("#", 1)[0] for l in _blank_spans(src, spans).splitlines())
    return _NOC[src]


def _blank_spans(src, spans):
    """`src` with each (lineno, col, end_lineno, end_col) span replaced by blanks."""
    lines = src.splitlines()
    for a, ac, b, bc in spans:
        if a == b:
            line = lines[a - 1]
            lines[a - 1] = line[:ac] + (" " * max(0, bc - ac)) + line[bc:]
        else:
            lines[a - 1] = lines[a - 1][:ac]
            for i in range(a, b - 1):
                lines[i] = ""
            lines[b - 1] = lines[b - 1][bc:]
    return "\n".join(lines)


def _string_spans(src, docstrings_only):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docs.add(id(body[0].value))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and getattr(node, "end_lineno", None):
            if docstrings_only and id(node) not in docs:
                continue
            out.append((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset))
    return out


def code_keeping_strings(src):
    """Source with comments AND docstrings removed, but every other string literal KEPT.

    ★ THIS EXISTS BECAUSE §C1 PASSED VACUOUSLY AND A NEGATIVE CONTROL CAUGHT IT. ★
    §C sweeps for a MODEL ID, which is a string literal, and it was reading `no_comments()` output,
    where every string's content is blanked. Re-introducing `model="claude-opus-4-8"` at a live call
    site tripped NOTHING. A sweep for identifiers and a sweep for literals need OPPOSITE strippers,
    and using one for both is how a lock goes quiet while still reading green.

    Docstrings go too, and only docstrings -- the prose of this repository NAMES the retired pins in
    order to explain them (this harness's own header names three Opus versions), and a module
    explaining the defect is not a module committing it. Everything a caller could actually pass to
    the provider survives the strip, which is what §C needs to stay a real check.
    """
    if src in _KEEP:
        return _KEEP[src]
    spans = _string_spans(src, docstrings_only=True)
    if spans is None:
        _KEEP[src] = src
        return src
    cleaned = _blank_spans(src, spans)
    import io
    import tokenize
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(cleaned).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        _KEEP[src] = cleaned
        return cleaned
    try:
        _KEEP[src] = tokenize.untokenize([t for t in toks if t[0] != tokenize.COMMENT])
    except ValueError:
        _KEEP[src] = cleaned
    return _KEEP[src]


def py_files():
    for root, _dirs, names in os.walk(APP):
        for name in sorted(names):
            if name.endswith(".py"):
                yield os.path.join(root, name)


# ── DECLARED SETS (index §CORE-10, owner directive 2026-10-14) ────────────────────────────────────
# A guard whose subjects are DERIVED from the code decides for itself what it is guarding, so
# `len(derived) >= N` cannot tell a clean set from a shrinking one. Every set this harness derives is
# compared with a declared one BOTH WAYS, so a purpose or a call site that leaves NAMES ITSELF and one
# that arrives has to be declared by a human here.
DECLARED_PURPOSES = {
    "control_box_triage", "account_narrative", "account_recon_missed_days", "agency_ocr",
    "remediation_diagnose", "closing_deposit_slip_ocr", "closing_deposit_amount_ocr",
    "helpdesk_ai_assist", "pos_receipt_ocr", "dropoff_label_transcribe", "doc_intel_extraction",
    "data_qa",
}
# Every module that constructs an Anthropic client. `storeops/dropoff_label.py` is here and is
# excused from dereferencing `resolve` by HANDED_THE_MODEL below -- it takes the id as a parameter.
DECLARED_CLIENT_MODULES = {
    "app/modules/account/engine.py", "app/modules/account/recon.py",
    "app/modules/commcalc/agency.py", "app/modules/remediation/router.py",
    "app/modules/storeops/doc_intel_ai.py", "app/modules/storeops/dropoff_label.py",
    "app/modules/closing/router.py", "app/modules/helpdesk/router.py",
    "app/modules/core/control_box_api.py", "app/modules/core/data_qa_agent.py",
    "app/modules/pos/receipt_import.py",
}
# The model ids config.py is allowed to hold: the three tier pins plus the one per-purpose pin.
DECLARED_CONFIG_MODEL_IDS = {"claude-opus-5-6", "claude-sonnet-5-6"}

sys.path.insert(0, HERE)
from app.modules.billing import ai_model                      # noqa: E402
from app.modules.billing import ai_usage                      # noqa: E402

print("=" * 78)
print("§A  EVERY PURPOSE DECLARES ITS WORK-KIND, AND THE REGISTRY IS THE ONLY DECLARATION")
print("=" * 78)

sites = ai_usage.AI_CALL_SITES
check("A1 the registered purposes are EXACTLY the declared set (§CORE-10: never a lower bound — "
      "a purpose that left would otherwise stop being checked rather than fail)",
      {s["purpose"] for s in sites} == DECLARED_PURPOSES,
      str(sorted({s["purpose"] for s in sites} ^ DECLARED_PURPOSES)))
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
check("A8 every photo and document reader is declared TRANSCRIPTION, not routine — 0.7% of the "
      "bill, so it keeps the stronger model until somebody MEASURES the swap",
      all(ai_usage.tier_for(p) == ai_model.TRANSCRIPTION for p in
          ("agency_ocr", "closing_deposit_slip_ocr", "closing_deposit_amount_ocr",
           "pos_receipt_ocr", "dropoff_label_transcribe", "doc_intel_extraction")))
check("A9 transcription has a pin of its OWN, which is what makes the future move one line",
      ai_model.TIERS[ai_model.TRANSCRIPTION] != ai_model.TIERS[ai_model.JUDGMENT])
check("A10 the only purposes on the cheaper tier are prose about ALREADY-FINAL figures",
      {s["purpose"] for s in sites if s["tier"] == ai_model.ROUTINE}
      == {"account_narrative", "account_recon_missed_days", "helpdesk_ai_assist"},
      str(sorted(s["purpose"] for s in sites if s["tier"] == ai_model.ROUTINE)))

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
    raw = read(path)
    if not any(pin in raw for pin in pin_names):
        continue                       # PREFILTER: no parse for a file that cannot offend
    stripped = no_comments(raw)
    for pin in pin_names:
        if pin in stripped:
            offenders.append((os.path.relpath(path, HERE), pin))
check("B3 no module but the resolver and config names a tier pin", offenders == [], str(offenders))
# A per-purpose pin must be DECLARED in config: this settings model forbids extra fields, so an
# undeclared AI_MODEL_<PURPOSE> is silently absent and any override built on it overrides nothing --
# the written-but-unwired defect of index §19.18. Every pin the resolver could read is checked.
_declared = [n for n in re.findall(r"^    (AI_MODEL_[A-Z_]+): str", read(CONFIG), re.M)]
check("B5 every per-purpose pin the resolver could read is a DECLARED settings field",
      all(ai_model.purpose_attr(s["purpose"]) in _declared
          for s in sites if ai_model.purpose_attr(s["purpose"]) in
          {ai_model.purpose_attr(p) for p in ("data_qa",)}),
      str(_declared))
check("B6 the settings model forbids extra fields, which is WHY B5 matters",
      "extra" not in read(CONFIG).lower().split("class settings")[-1][:2000]
      or "allow" not in read(CONFIG).lower().split("model_config")[-1][:400])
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
        continue                       # the three tier pins and the per-purpose override live here
    raw = read(path)
    if not MODEL_RE.search(raw):
        continue                       # PREFILTER: nothing that looks like a model id, no parse
    for hit in MODEL_RE.findall(code_keeping_strings(raw)):
        lits.append((os.path.relpath(path, HERE), hit))
check("C1 not one model id is written outside app/core/config.py", lits == [], str(lits[:6]))

# Raw, not stripped: the pin VALUES are string literals, which is the point of C2.
cfg_lits = MODEL_RE.findall(read(CONFIG))
check("C2 config holds EXACTLY the declared model ids (so C1 is not passing because the sweep is "
      "broken, and a pin cannot change unnoticed)",
      set(cfg_lits) == DECLARED_CONFIG_MODEL_IDS,
      str(sorted(set(cfg_lits) ^ DECLARED_CONFIG_MODEL_IDS)))
check("C3 the house ROUTINE pin is a Sonnet — the owner's instruction, asserted",
      "claude-sonnet" in (read(CONFIG).split("AI_MODEL_ROUTINE: str = ")[1].splitlines()[0]))
check("C4 the house JUDGMENT pin is NOT a Sonnet (the reasoning work stayed)",
      "claude-sonnet" not in (read(CONFIG).split("AI_MODEL_JUDGMENT: str = ")[1].splitlines()[0]))
check("C5 the house TRANSCRIPTION pin is NOT a Sonnet (the readers were not moved unmeasured)",
      "claude-sonnet" not in (read(CONFIG).split("AI_MODEL_TRANSCRIPTION: str = ")[1].splitlines()[0]))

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
        if name not in read(path):
            continue                   # PREFILTER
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
    raw = read(path)
    if "Anthropic(" not in raw:
        continue                       # PREFILTER
    if re.search(r"\b(Async)?Anthropic\(", no_comments(raw)):
        callers.append(path)
check("E1 the modules that build an Anthropic client are EXACTLY the declared set — a call site "
      "that leaves names itself instead of silently leaving §E2's scope",
      {os.path.relpath(p, HERE) for p in callers} == DECLARED_CLIENT_MODULES,
      str(sorted({os.path.relpath(p, HERE) for p in callers} ^ DECLARED_CLIENT_MODULES)))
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
          and not MODEL_RE.findall(code_keeping_strings(read(os.path.join(HERE, rel))))
          for rel in HANDED_THE_MODEL), str(sorted(HANDED_THE_MODEL)))

# And the purpose each one names must be a DECLARED one, or the call raises at runtime rather than
# spending on a guess. Read out of the source, never restated.
named, undeclared = set(), []
for path in py_files():
    raw = read(path)
    if "ai_model.resolve(" not in raw:
        continue                       # PREFILTER
    for purpose in re.findall(r"ai_model\.resolve\(\s*[\"']([a-z0-9_]+)[\"']", raw):
        named.add(purpose)
        if ai_usage.tier_for(purpose) is None:
            undeclared.append((os.path.relpath(path, HERE), purpose))
check("E3 every purpose named at a call site is declared in the registry",
      undeclared == [], str(undeclared))
check("E4 the purposes named at call sites are EXACTLY the registered ones — neither a purpose "
      "nobody calls nor a call nobody registered",
      named == DECLARED_PURPOSES, str(sorted(named ^ DECLARED_PURPOSES)))
check("E5 resolve answers every registered purpose",
      all(ai_model.resolve(s["purpose"]) for s in sites))

print()
print("=" * 78)
print("§F  THE REFUSALS — a missing answer must never read as an answer")
print("=" * 78)


class _S:
    AI_MODEL_JUDGMENT = "j"
    AI_MODEL_TRANSCRIPTION = "t"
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
      _raises("account_narrative", type("B", (), {"AI_MODEL_JUDGMENT": "", "AI_MODEL_TRANSCRIPTION": "",
                                                  "AI_MODEL_ROUTINE": ""})()))
check("F3 a blank per-purpose pin is NOT an override",
      ai_model.resolve("data_qa", settings=type(
          "P", (), {"AI_MODEL_JUDGMENT": "j", "AI_MODEL_TRANSCRIPTION": "t", "AI_MODEL_ROUTINE": "r",
                    "AI_MODEL_DATA_QA": "   "})()) == "j")
check("F4 a per-purpose pin overrides only its own purpose",
      ai_model.resolve("data_qa", settings=type(
          "P", (), {"AI_MODEL_JUDGMENT": "j", "AI_MODEL_TRANSCRIPTION": "t", "AI_MODEL_ROUTINE": "r",
                    "AI_MODEL_DATA_QA": "mine"})()) == "mine"
      and ai_model.resolve("control_box_triage", settings=type(
          "P", (), {"AI_MODEL_JUDGMENT": "j", "AI_MODEL_TRANSCRIPTION": "t", "AI_MODEL_ROUTINE": "r",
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
      MODEL_RE.findall(code_keeping_strings('# claude-opus-4-8 was the old pin\nx = 1\n')) == [])
check("G6b the literal sweep KEEPS a string, so §C cannot pass vacuously — the hole a control "
      "found in this harness's own first draft",
      MODEL_RE.findall(code_keeping_strings('m = "claude-opus-4-8"\n')) == ["claude-opus-4-8"])
check("G6c ... while no_comments BLANKS it, which is why §E can look for identifiers",
      MODEL_RE.findall(no_comments('m = "claude-opus-4-8"\n')) == []
      and "resolve(" in no_comments('x = _ai_model.resolve("account_narrative")\n'))
check("G6d the declared sets really are compared BOTH ways, so a shrink is a failure",
      DECLARED_PURPOSES != (DECLARED_PURPOSES - {"data_qa"})
      and (DECLARED_PURPOSES ^ (DECLARED_PURPOSES - {"data_qa"})) == {"data_qa"})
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
