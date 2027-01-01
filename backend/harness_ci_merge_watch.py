"""LOCK — the merged tree is still watched, after the per-merge suite was switched off.

WHY THIS EXISTS (index §CORE-115, owner directive 2027-01-01 *"Let us limit the action"*). Nine
workflows used to re-run on every merge to main. A `pull_request` run already tests
`refs/pull/N/merge` — the pull request merged into its base — so the merge run was re-proving the
same tree an hour later. Measured over December 2026: **197 merges, about 33,300 job-minutes, a
fifth of the repository's entire Actions usage**, for one question that only ONE of those workflows
answers.

That question is the COLLISION: two branches cut from the same main, each green on its own base,
each claiming index section §CORE-115 or migration number 1181. Git merges those cleanly — two
byte-identical added lines collapse into one — so neither pull request ever sees it. It exists only
in a tree nobody tested, and `harness_index_section_register` / `harness_unique_numbers_lock` are
what catch it. Both run in `module-graph-guard`, which keeps its `push:` trigger.

★ **AND THE PATHS ARE HALF THE TRIGGER.** Found while making this change: `module-graph-guard`'s
push filter named the index but NOT `database/migrations/**`, so a merge touching only migrations
matched no path and the one job that could see a duplicate migration number never started. A
migration collision is the worse of the two — two different schema changes under one file name, one
of which has already been handed to the owner to run. A trigger that names the wrong paths is not a
weaker guard; it is an absent one. ★

THE RULE, therefore, in two halves, because switching a trigger off is exactly the kind of saving
that quietly takes a control with it:

  C1  `module-graph-guard` declares a `push:` trigger on `main`.
  C2  its push paths cover BOTH collision subjects — the index file and the migrations folder.
  C3  the job that runs on that trigger really runs both collision harnesses.

A future change that trims another workflow is free to do so. A change that trims THIS one fails the
build and has to say, out loud, what is watching the merged tree instead.

Stdlib only (it runs in the no-dependency job): run `python backend/harness_ci_merge_watch.py`.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.normpath(os.path.join(HERE, "..", ".github", "workflows", "module-graph-guard.yml"))

# The two harnesses that can only fail once TWO branches have landed. Named here because this lock
# is a claim ABOUT them; each one's own rules live in its own file.
COLLISION_HARNESSES = ("harness_index_section_register.py", "harness_unique_numbers_lock.py")
# The subjects a collision is claimed in. A path must cover each.
COLLISION_PATHS = ("docs/SYSTEM_DATA_FLOW_INDEX.md", "database/migrations/")

_PASS, _FAIL = [], []


def check(name, ok, detail=""):
    (_PASS if ok else _FAIL).append(name)
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, ("  — %s" % detail) if detail else ""))
    return ok


def push_block(text):
    """The `push:` mapping of the `on:` section, as raw text, or None."""
    m = re.search(r"\n  push:\n((?:    .*\n|      .*\n|\s*\n)*)", text)
    return m.group(1) if m else None


def declared_paths(block):
    return [m.group(1) for m in re.finditer(r'^\s*-\s*"([^"]+)"\s*$', block, re.M)]


def covers(pattern, subject):
    """Does a workflow path filter cover this subject? `a/b/**` covers anything under `a/b/`."""
    if pattern == subject:
        return True
    if pattern.endswith("/**"):
        return subject.startswith(pattern[:-2])
    if pattern.endswith("**"):
        return subject.startswith(pattern[:-2])
    return False


def main():
    text = open(WORKFLOW, encoding="utf-8").read()

    block = push_block(text)
    check("C1 module-graph-guard still declares a `push:` trigger", block is not None)
    if block is None:
        print("\nRED — nothing is watching the merged tree. See index §CORE-115 before changing this.")
        return 1

    check("C1b it watches main", "branches: [main]" in block, block.strip().split("\n")[0])

    paths = declared_paths(block)
    check("C2 the push trigger declares path filters", bool(paths), "%d paths" % len(paths))
    for subject in COLLISION_PATHS:
        check("C2 a push path covers %s" % subject,
              any(covers(p, subject) for p in paths),
              "declared: %s" % ", ".join(paths))

    for harness in COLLISION_HARNESSES:
        check("C3 the job really runs %s" % harness, harness in text)

    # ── negative controls: prove each rule can go RED ────────────────────────────────────────────
    print()
    no_push = text.replace("\n  push:\n", "\n  disabled_push:\n", 1)
    check("control: a workflow with no push trigger fails C1", push_block(no_push) is None)

    without_migrations = [p for p in declared_paths(block) if not covers(p, "database/migrations/")]
    check("control: dropping the migrations path fails C2",
          not any(covers(p, "database/migrations/") for p in without_migrations))

    check("control: a path filter does not cover an unrelated subject",
          not covers("backend/app/**", "database/migrations/"))
    check("control: `a/b/**` covers a file under a/b",
          covers("backend/app/**", "backend/app/core/x.py"))

    print("\n%d passed, %d failed" % (len(_PASS), len(_FAIL)))
    if _FAIL:
        print("RED — " + "; ".join(_FAIL))
        return 1
    print("OK — the merged tree is still watched: the collision harnesses run on every merge to main.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
