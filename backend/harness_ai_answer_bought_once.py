#!/usr/bin/env python3
"""LOCK — an AI answer is bought once: every narrating call site keys on its prompt and reuses.

DB-free, stdlib only, static on purpose: a call site that stops asking "have we already paid for
this?" still imports, still type-checks, still ships, and still produces a correct paragraph. It
simply buys it again, 24 times a day, and nothing says so. That is precisely how the defect this
locks lasted long enough to become 98% of the platform's AI bill.

WHY THIS EXISTS (owner directive 2027-01-01, *"need to see where are the 70 summaries and other
usages are coming from so we can limit them"*). Measured on `core.ai_call_audit` the same day:
`account_narrative` was 1,190 calls and 6,266,932 input tokens since 1 December, against 42 calls
for the drop-off label reader. The hourly shape is what made it waste rather than volume — the
input token counts REPEAT exactly, hour after hour, for one tenant:

    00:15 7,884 | 00:16 8,777 | 00:17 7,324
    01:15 7,884 | 01:15 8,777 | 01:17 7,324   … every hour, every day

The figures had not moved. The `account-run-due` cron fires every 15 minutes and every rebuild of a
period it judged stale bought a fresh write-up of byte-identical numbers. That spend exhausted the
platform's monthly AI cap on 28 December, which is what made the drop-off label reader fail for four
days for want of $1.25 of capacity (index §STOREOPS-12.6).

CLAUDE.md, "one fact, one home, dereferenced — never copied": "have we already paid for this exact
question" lives in `billing/ai_cache`, beside `billing/ai_meter` which is the one place a call site
records that it DID spend. Both compute paths dereference it. This harness fails the build if either
stops, if a second digest implementation appears, or if a failed attempt stops reaching the meter.

    python3 backend/harness_ai_answer_bought_once.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from app.modules.billing import ai_cache                      # noqa: E402

P = F = 0


def check(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  ok  %s" % name)
    else:
        F += 1
        print("  FAIL %s   %s" % (name, detail))


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as fh:
        return fh.read()


def no_comments(src):
    """Strip `#` line comments so prose quoting a banned shape is not a finding.

    Python has no block comments, but a docstring can hold one, so triple-quoted strings go too —
    and the ORDER matters (index: `comment-strip-order-trap`): line comments first would swallow a
    `#` inside a docstring and take the closing quotes with it.
    """
    src = re.sub(r'"""[\s\S]*?"""', '""', src)
    src = re.sub(r"'''[\s\S]*?'''", "''", src)
    return re.sub(r"(?m)#.*$", "", src)


ENGINE = "app/modules/account/engine.py"
STMT = "app/modules/account/statement_engine.py"
CACHE = "app/modules/billing/ai_cache.py"

engine_src = no_comments(read(ENGINE))
stmt_src = no_comments(read(STMT))

print("\nA. the one home answers, and answers narrowly")
check("A1 `digest` is a 64-char hex of the prompt", len(ai_cache.digest("x") or "") == 64)
check("A2 one changed character changes the key",
      ai_cache.digest("revenue 100") != ai_cache.digest("revenue 101"))
check("A3 the same prompt is the same key across calls",
      ai_cache.digest("a b c") == ai_cache.digest("a b c"))
check("A4 an unkeyable prompt yields None, never a match-anything key",
      ai_cache.digest("") is None and ai_cache.digest("   ") is None
      and ai_cache.digest(None) is None and ai_cache.digest(7) is None)
check("A5 the key does not carry the figures in readable form",
      "1234567" not in (ai_cache.digest("revenue 1234567") or ""))

print("\nB. the reuse decision refuses everything it must")
_ok = {"digest": "d", "answer": "text", "model": "claude-opus-4-8"}
check("B1 an identical key reuses the answer AND the model that wrote it",
      ai_cache.reusable_answer(dict(_ok), "d") == ("text", "claude-opus-4-8"))
check("B2 a different key does not reuse", ai_cache.reusable_answer(dict(_ok), "x") is None)
check("B3 two ABSENT keys are not a match (an absence is never an answer)",
      ai_cache.reusable_answer({**_ok, "digest": None}, None) is None
      and ai_cache.reusable_answer({**_ok, "digest": ""}, "") is None)
check("B4 a `deterministic` answer is never re-served as a bought one",
      ai_cache.reusable_answer({**_ok, "model": ai_cache.DETERMINISTIC}, "d") is None)
check("B5 an empty or blank answer is not an answer",
      ai_cache.reusable_answer({**_ok, "answer": ""}, "d") is None
      and ai_cache.reusable_answer({**_ok, "answer": "  "}, "d") is None)
check("B6 junk never raises — a miss is always the safe answer",
      all(ai_cache.reusable_answer(j, "d") is None for j in ("x", 7, [], None, True)))
check("B7 the decision takes NO org id — it is a cache, never an authorization",
      "org" not in ai_cache.reusable_answer.__code__.co_varnames)

print("\nC. both compute paths dereference it — neither re-derives")
check("C1 `_narrate` accepts the previously paid-for answer",
      "previous" in ai_cache.reusable_answer.__code__.co_varnames
      and re.search(r"def _narrate\([^)]*previous", engine_src) is not None)
check("C2 `_narrate` asks the one home and nothing else",
      "_ai_cache.reusable_answer(" in engine_src and "_ai_cache.digest(" in engine_src)
check("C3 engine.compute_and_store passes the previous answer",
      re.search(r"_narrate\([^)]*previous=_prev_narrative", engine_src) is not None)
check("C4 statement_engine.compute_and_store passes it too (the sibling, in the same change)",
      re.search(r"_narrate\([^)]*previous=_prev_narrative", stmt_src) is not None)
for label, src, call in (("engine", engine_src, "previous_narrative(client, org_id, period)"),
                         ("statement_engine", stmt_src,
                          "engine.previous_narrative(client, org_id, period)")):
    i_read, i_purge = src.find(call), src.find('table("account_statements").delete()')
    check("C5 %s reads the stored answer BEFORE the purge that deletes it" % label,
          0 < i_read < i_purge, "read at %d, purge at %d" % (i_read, i_purge))
check("C6 the read is ORG-scoped — the whole cross-tenant guarantee",
      re.search(r"def previous_narrative[\s\S]{0,900}?eq\(\"org_id\", org_id\)", engine_src)
      is not None)
check("C7 the digest is stored with the figures by BOTH paths",
      "NARRATIVE_DIGEST_KEY] = _nd" in engine_src
      and "NARRATIVE_DIGEST_KEY] = _nd" in stmt_src)

print("\nD. no second copy of the fact")
for label, src in (("engine", engine_src), ("statement_engine", stmt_src)):
    check("D1 %s hashes nothing itself" % label,
          "hashlib" not in src and "sha256" not in src and "md5" not in src)
check("D2 only `billing/ai_cache` defines the reuse decision",
      sum(1 for root, _d, files in os.walk(os.path.join(HERE, "app"))
          for f in files if f.endswith(".py")
          and "def reusable_answer" in read(os.path.relpath(os.path.join(root, f), HERE))) == 1)

print("\nE. a failed attempt still reaches the meter (the 15-day hole)")
_exc = engine_src[engine_src.find("except Exception as e:", engine_src.find("def _narrate")):]
_exc = _exc[:_exc.find("def ", 10) if _exc.find("def ", 10) > 0 else len(_exc)]
check("E1 the narrative's failure path records the attempt",
      'record("account_narrative"' in _exc and "error=" in _exc)
check("E2 and returns NO digest, so a refusal is never keyed",
      re.search(r"Narrative unavailable[\s\S]{0,80}?None\)", _exc) is not None)
check("E3 a reuse records NOTHING — nothing was spent",
      re.search(r"reusable_answer\([\s\S]{0,700}?return \(already\[0\]", engine_src) is not None
      and "record(" not in engine_src[
          engine_src.find("already = _ai_cache.reusable_answer("):
          engine_src.find("msg = client.messages.create(")])

print("\nF. the prompt is not padded with whitespace nobody reads")
check("F1 the statement JSON is compact and key-stable",
      "indent=2" not in engine_src and "sort_keys=True" in engine_src)

print("\nG. negative controls — the sweep can go red")
check("G1 control: a `_narrate` without `previous` IS matched as missing",
      re.search(r"def _narrate\([^)]*previous", "def _narrate(pl, bs, scope_label, period):")
      is None)
check("G2 control: a call site that drops `previous=` IS matched as missing",
      re.search(r"_narrate\([^)]*previous=_prev_narrative",
                "narrative, model = _narrate(pl, bs, scope_label, period)") is None)
check("G3 control: a read placed AFTER the purge IS caught",
      not (0 < 'x.delete() ... previous_narrative('.find("previous_narrative(")
           < 'x.delete() ... previous_narrative('.find(".delete()")))
check("G4 control: a private sha256 in a compute path IS matched",
      "sha256" in no_comments("import hashlib\nk = hashlib.sha256(p).hexdigest()"))
check("G5 control: a comment naming sha256 is NOT a finding",
      "sha256" not in no_comments("# we used to sha256 the prompt here\nx = 1"))
check("G6 control: a docstring naming sha256 is NOT a finding",
      "sha256" not in no_comments('"""we sha256 the prompt"""\nx = 1'))
check("G7 control: the reuse decision really can refuse — it is not a constant True",
      ai_cache.reusable_answer(dict(_ok), "d") is not None
      and ai_cache.reusable_answer(dict(_ok), "other") is None)

print("\n%d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
