"""THE ONE HOME for "which index sections and migration numbers are SPOKEN FOR" (index §CORE-119).

NAMED SO THE SUITE RUNNER DOES NOT COUNT IT. CI and the local sweep run `for f in harness_*.py`;
this is a library, not a proof, so it sits outside that glob — same reason as `harnesslib.py` and
`ci_gates.py`.

THE PROBLEM, stated once so nobody re-derives it. Two branches are cut from one `main`. Each reads
the index, finds §CORE-118 is the highest, and takes §CORE-119. Each adds the line `| CORE-119 |
core |` to the register. **Git merges two byte-identical added lines into ONE**, so neither pull
request ever sees a conflict, and the duplicate exists only in a tree nobody tested. The same
happens to `1181_*.sql`: two different schema changes under one file name, one of which has already
been handed to the owner to run in the SQL editor. It has happened here at least nine times.

★ READING THE INDEX HARDER CANNOT FIX IT, AND THIS IS THE WHOLE POINT. ★
The allocator already existed and already read the index. It cannot help, because the thing it reads
does not yet contain the other branch's intention — a number claimed on an unmerged branch is
INVISIBLE in `main`. **A collision is prevented by WRITING, not by reading**: the claim is a file of
its own, whose CONTENT differs per branch (branch name, PR, date, title), so two branches claiming
one number produce a real git conflict that a human reads, instead of two identical lines collapsing
into one. One write, in the same step as the read, is the "only one trip to the index" the owner
asked for.

★ AND IT REQUIRED RELAXING A RULE, which is why it was not just built. ★
`harness_index_section_register` §G demands the per-module sequence be GAPLESS. With main at
CORE-118 the only legal id is 119, so two concurrent branches are *forced* onto one number — the
gapless rule was itself manufacturing the collision. §G now treats a number as PRESENT if a
registered section OR a live claim exists, so a claimed hole is legal while it is claimed and
illegal once it is abandoned.

WHAT A CLAIM IS. One file per reserved number, `docs/index_claims/<KIND>-<ID>.md`:

    docs/index_claims/section-CORE-119.md
    docs/index_claims/migration-1181.md

It carries `branch:`, `pr:`, `claimed:` (a date) and `title:`. It is DELETED by the pull request
that lands the thing it reserved — a claim whose subject has landed is stale, and a stale claim is
reported, never ignored, because a claim nobody clears eventually blocks a number forever.

HOW A CLAIM CANNOT BE FAKED INTO SILENCE. The harnesses do not trust the file's own words: a claim
is only honoured while its subject is genuinely absent. A claim sitting beside a landed section, or
a claim older than `STALE_DAYS`, is a FINDING in its own right.
"""
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CLAIM_DIR = os.path.join(REPO, "docs", "index_claims")

#: A claim older than this is reported — a branch abandoned mid-flight must not hold a number for
#: ever. Fourteen days is longer than any pull request here has taken to go green, so a claim that
#: reaches it is an abandoned branch rather than a slow one.
STALE_DAYS = 14

_NAME = re.compile(r"^(section|migration)-([A-Za-z0-9-]+)\.md$")
_FIELD = re.compile(r"^([a-z_]+):\s*(.*)$")


def _parse(path):
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            m = _FIELD.match(line.strip())
            if m:
                out[m.group(1)] = m.group(2).strip()
    return out


def claims(kind=None):
    """[(subject, fields, filename)] — every live claim, or only those of one kind.

    `subject` is the thing reserved: an index id such as ``CORE-119`` for kind ``section``, or a
    migration number as a string such as ``1181`` for kind ``migration``.
    """
    out = []
    if not os.path.isdir(CLAIM_DIR):
        return out
    for fn in sorted(os.listdir(CLAIM_DIR)):
        m = _NAME.match(fn)
        if not m:
            continue
        if kind and m.group(1) != kind:
            continue
        out.append((m.group(2), _parse(os.path.join(CLAIM_DIR, fn)), fn))
    return out


def claimed_numbers(prefix):
    """{int} — the section numbers of `prefix` that an unmerged branch has claimed."""
    out = set()
    for subject, _fields, _fn in claims("section"):
        m = re.match(r"^([A-Z][A-Z0-9]{2,11})-([0-9]{2,3})$", subject)
        if m and m.group(1) == prefix:
            out.add(int(m.group(2)))
    return out


def claimed_migrations():
    """{int} — the migration numbers an unmerged branch has claimed."""
    return {int(s) for s, _f, _fn in claims("migration") if s.isdigit()}


def age_days(fields, today=None):
    """How long a claim has been held, or None when it does not say."""
    raw = fields.get("claimed", "")
    try:
        when = datetime.date.fromisoformat(raw)
    except ValueError:
        return None
    return ((today or datetime.date.today()) - when).days


def stale(kind, landed, today=None):
    """[(subject, why)] — claims that must be cleared.

    `landed` is the set of subjects (as strings) that have ALREADY landed on this tree. A claim
    beside a landed subject is stale because the pull request that landed it should have deleted the
    claim; a claim past STALE_DAYS is stale because the branch holding it was abandoned.
    """
    out = []
    for subject, fields, fn in claims(kind):
        if subject in landed:
            out.append((subject, "%s reserves %s, which has LANDED — the pull request that landed "
                                 "it must delete its claim" % (fn, subject)))
            continue
        if not fields.get("branch") or not fields.get("claimed"):
            out.append((subject, "%s must carry `branch:` and `claimed:` — a claim nobody can trace "
                                 "is a number nobody can release" % fn))
            continue
        age = age_days(fields, today)
        if age is None:
            out.append((subject, "%s has an unreadable `claimed:` date (want YYYY-MM-DD)" % fn))
        elif age > STALE_DAYS:
            out.append((subject, "%s has held %s for %d days (over %d) — the branch looks abandoned; "
                                 "land it or delete the claim" % (fn, subject, age, STALE_DAYS)))
    return out


def write(kind, subject, branch, title, pr="", today=None):
    """Reserve `subject`, returning the path written. The WRITE is what makes a collision visible."""
    os.makedirs(CLAIM_DIR, exist_ok=True)
    path = os.path.join(CLAIM_DIR, "%s-%s.md" % (kind, subject))
    when = (today or datetime.date.today()).isoformat()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(
            "# %s %s is claimed\n\n"
            "kind: %s\n"
            "subject: %s\n"
            "branch: %s\n"
            "pr: %s\n"
            "claimed: %s\n"
            "title: %s\n\n"
            "Delete this file in the pull request that lands %s. While it exists, the collision\n"
            "gates treat %s as taken, and another branch claiming it writes a DIFFERENT file at\n"
            "this path, which conflicts in git instead of merging silently.\n"
            % (kind, subject, kind, subject, branch, pr, when, title, subject, subject))
    return path


# ── the allocator: READ and WRITE in one step ─────────────────────────────────────────────────────
def _next_migration(landed, held):
    n = max(list(landed) + list(held) + [0]) + 1
    return n


def main(argv):
    """`python3 number_claims.py section <module> <branch> <title>` — reserve and print the number.

    ONE TRIP: the read that finds the free number and the write that reserves it happen here, in one
    command, because a read that is not followed by a write reserves nothing (index §CORE-119).
    """
    if len(argv) < 4 or argv[0] not in ("section", "migration"):
        print(__doc__.strip().split("\n")[0])
        print("\nusage: python3 number_claims.py <section|migration> <module|-> <branch> <title...>")
        return 2
    kind, module, branch = argv[0], argv[1], argv[2]
    title = " ".join(argv[3:])
    sys.path.insert(0, HERE)
    if kind == "section":
        import harness_index_section_register as reg
        lines = open(reg.INDEX, encoding="utf-8").read().split("\n")
        subject = reg.next_id(reg.parse_register(lines), module)
    else:
        mig = os.path.join(REPO, "database", "migrations")
        landed = set()
        for fn in os.listdir(mig):
            m = re.match(r"^(\d+)[a-z]?_.+\.sql$", fn)
            if m:
                landed.add(int(m.group(1)))
        subject = str(_next_migration(landed, claimed_migrations()))
    path = write(kind, subject, branch, title)
    print(subject)
    print("\nRESERVED. %s is yours while %s exists; commit it in your FIRST commit, so another\n"
          "branch claiming the same number conflicts in git instead of merging silently. Delete it\n"
          "in the pull request that lands the %s."
          % (subject, os.path.relpath(path, REPO), kind))
    return 0


if __name__ == "__main__":
    import sys as _sys
    _sys.exit(main(_sys.argv[1:]))
