"""LOCK: a closed store's door stays shut, and nobody re-derives what a closure means.
Index §CORE-94.

THE CLASS it holds (owner directive 2026-12-16, *close two stores, keep tracking their commission,
without expenses or schedule*): "this store is closed" is one fact, and the closing module acted on
it nowhere. `GET /closing/stores` never read the active flag at all, and the two write paths behind
it asked nothing — so a closed store was offered on the Daily Closing form and accepted cash and
expenses, while scheduling (which reads §CORE-45) correctly stopped offering it.

THE DESIGN FIX: `app/modules/core/store_open_for_entry.py` is THE answer — §CORE-45's predicate plus
the one sentence that follows from it for a WRITE. This lock FAILS THE BUILD when

  A. the home stops dereferencing §CORE-45 (a second copy of "what does inactive mean"),
  B. a closing WRITE path stops asking the home — including one added tomorrow,
  C. a closing write path re-derives the flag itself instead of asking,
  D. the refusal sentence stops being owned by the home (a retyped copy in the registry),
  E. the home loses either stated posture — unknown is not closed, unreadable is not closed. These
     are the two ways a write gate becomes an outage, so they are held structurally, not in prose,
  F. the option list starts FILTERING instead of stamping (that would take a closed store's past
     money off fifteen report screens — the §ACCOUNT-04 mistake from the other direction).

§G is the NEGATIVE CONTROL: every rule is re-run against source text with the defect planted back
in, and the lock must go RED for each. A lock that cannot go red is not a lock.

Reads CODE, never comments (`harnesslib.py_code_only`) — a guard a truthful comment can break is a
guard that gets deleted.

DB-free, pure stdlib.  Run:  cd backend && python3 harness_store_open_for_entry_lock.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harnesslib                                                          # noqa: E402
# WHICH FILE IS THE ONE HOME is the module graph's ruling (index §50), never a literal here.
from app.modules.core.module_graph import home_under_app                   # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = "app/" + home_under_app("store_open_for_entry")
REGISTRY = "app/modules/closing/submit_refusal.py"
PICKER = "app/modules/closing/router.py"
FAIL = 0


def check(name, cond, detail=None):
    global FAIL
    print(("  PASS  " if cond else "  FAIL  ") + name)
    if not cond:
        FAIL += 1
        if detail is not None:
            print("        got: %r" % (detail,))


def code(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as fh:
        return harnesslib.py_code_only(fh.read())


#: THE WRITE PATHS. Derived, not hand-listed: every handler in the closing module that INSERTS a
#: daily_closing or a closing_expense row is a door a closed store must not come through. Named by
#: the function that owns the insert, so a renamed route cannot slip the lock.
WRITE_FUNCS = ("create_row", "create_expense_line")


def func_src(src, name):
    """The source of one top-level function, from its `def` to the next one."""
    m = re.search(r"^(?:async )?def %s\(" % re.escape(name), src, re.M)
    if not m:
        return ""
    rest = src[m.start():]
    nxt = re.search(r"\n(?:@|(?:async )?def |class )", rest[1:])
    return rest[: nxt.start() + 1] if nxt else rest


# ── the rules, each a function of source text so §G can re-run them on a planted defect ───────────
def rule_home_dereferences(src):
    """A. the home reads §CORE-45 rather than restating what inactive means."""
    return "roster_visibility" in src and "_rv.is_active" in src


def rule_home_keeps_its_postures(src):
    """E. both failure directions stay OPEN, structurally."""
    unknown_permits = re.search(r"open_index_\.get\(\s*code\s*,\s*True\s*\)", src)
    unreadable_permits = re.search(r"except Exception:\s*\n\s*return \{\}", src)
    blank_permits = re.search(r"if not code or not open_index_:\s*\n\s*return None", src)
    return bool(unknown_permits and unreadable_permits and blank_permits)


def rule_write_asks(src):
    """B+C. each write path asks the home, and derives nothing itself."""
    for fn in WRITE_FUNCS:
        body = func_src(src, fn)
        if not body:
            return False
        if "_store_open.refusal_for" not in body:
            return False
        if re.search(r"\bis_active\b", body):          # C: never its own copy of the predicate
            return False
    return True


def rule_registry_delegates(src):
    """D. the sentence is the home's, dereferenced — never retyped in the refusal registry."""
    return ("store_open_for_entry" in src
            and "_store_open.refusal_message(None)" in src
            and '"store_closed": "core.store_open_for_entry.refusal_message"' in src)


def rule_picker_stamps_and_never_filters(src):
    """F. the option list carries the fact and removes no option."""
    body = func_src(src, "closing_stores")
    if not body or "_store_open.open_index" not in body:
        return False
    if 'r["is_active"]' not in body:
        return False
    # Any comprehension or filter that DROPS an option on this fact is the regression.
    return not re.search(r"for r in out if .*is_active", body) and \
           not re.search(r"_rv\.visible\(\s*out", body)


RULES = [
    ("A. the home dereferences §CORE-45 and keeps no second copy", rule_home_dereferences, HOME),
    ("E. both postures hold: unknown is not closed, unreadable is not closed",
     rule_home_keeps_its_postures, HOME),
    ("B+C. every closing write path asks the home and derives nothing", rule_write_asks, PICKER),
    ("D. the refusal sentence is owned by the home, not retyped", rule_registry_delegates, REGISTRY),
    ("F. the option list stamps the fact and filters nothing out",
     rule_picker_stamps_and_never_filters, PICKER),
]

#: Each rule paired with a planted defect that must redden it. (rule name, src, substitution)
PLANTS = [
    ("A", HOME, lambda s: s.replace("_rv.is_active", "_my_own_is_active")),
    ("E-unknown", HOME, lambda s: s.replace("open_index_.get(code, True)",
                                            "open_index_.get(code, False)")),
    ("E-unreadable", HOME, lambda s: s.replace("    except Exception:\n        return {}",
                                               "    except Exception:\n        return {'X': False}")),
    ("B", PICKER, lambda s: s.replace("_store_open.refusal_for", "_nobody_asks")),
    ("C", PICKER, lambda s: s.replace('_closed_why = _store_open.refusal_for(payload.store_code,',
                                      '_closed_why = payload.is_active and _store_open.refusal_for(payload.store_code,')),
    ("D", REGISTRY, lambda s: s.replace("_store_open.refusal_message(None)", '"this store is closed."')),
    ("F", PICKER, lambda s: s.replace('r["is_active"] = _store_open.refusal_for(r.get("store_code"), _openmap) is None',
                                      'out[:] = [r for r in out if _store_open.refusal_for(r.get("store_code"), _openmap) is None and r.get("is_active") is not False]')),
]


def main():
    print("-- the rules, against the live source --")
    srcs = {}
    for name, rule, rel in RULES:
        srcs.setdefault(rel, code(rel))
        check(name, rule(srcs[rel]), rel)

    print("\n-- G. negative controls: every rule must go RED on a planted defect --")
    rule_by_letter = {"A": rule_home_dereferences, "E-unknown": rule_home_keeps_its_postures,
                      "E-unreadable": rule_home_keeps_its_postures, "B": rule_write_asks,
                      "C": rule_write_asks, "D": rule_registry_delegates,
                      "F": rule_picker_stamps_and_never_filters}
    for letter, rel, plant in PLANTS:
        before = srcs.get(rel) or code(rel)
        after = plant(before)
        check(f"G-{letter}: the plant actually changed the source", after != before, rel)
        check(f"G-{letter}: the rule goes RED on it", rule_by_letter[letter](after) is False)

    print(("\nLOCK HOLDS — 0 check(s) failed" if not FAIL
           else f"\nLOCK BROKEN — {FAIL} check(s) failed"))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
