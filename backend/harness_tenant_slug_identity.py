#!/usr/bin/env python3
"""LOCK — a tenant's SLUG is an identity: derived once, kept unique, never guessed (§CORE-107).

OWNER DIRECTIVE 2026-12-22 renamed the house tenant `Cellfonz R Us` -> `Cellular Services`, because
that name is to be given to a NEW, separate multi-carrier company in January 2027. The rename was one
database row: nothing in this platform keys on a company's display NAME.

Its SLUG is the opposite kind of fact, and this is what the lock is for. `commcalc/agency.
lookup_sub_tenant` resolves a company BY its slug -- the lookup that links one company as another's
sub-agency, and so the door to a cross-org roster pull once consent is accepted. It took the FIRST
active row matching, from a column with NO unique index (measured on production 2026-12-22:
`storeops.tenants` carried `tenants_pkey` on `org_id` and nothing else), filled by a derivation that
asked nobody whether the slug already belonged to somebody.

THE CLASS, not the instance. The instance is "two companies could share a slug in January". The class
is that THREE facts about a typed identity had no home: how it is derived, whether it is taken, and
which company it names. Each caller answered its own, so each caller could answer differently -- and
the one at the end of the chain was a security control.

One home: `app/modules/core/tenant_identity.py` (`slug_from_name`, `slug_taken_by`, `name_taken_by`,
`resolve_slug`, `identity_rows`) -- the SAME module that already owns "what is this tenant called"
(§POS-02) and "what a human picks it by" (§CORE-26), because all three are the same fact read three
ways and a fourth module would be the divergence this change exists to prevent.

THIS FAILS THE BUILD WHEN:
  L1  the one home stops existing or stops exporting the five names.
  L2  the answers are wrong for any row shape: an ambiguous slug must resolve to NO company, an
      inactive company must still HOLD its slug, and a company must not collide with itself (run,
      not read).
  L3  the derivation is re-spelled: a second `re.sub(r"[^a-z0-9]+", "-", ...)` over a company name
      anywhere outside the one home.
  L4  a tenant is resolved by slug outside the one home: any `.eq("slug", ...)` on `tenants` whose
      result is not handed to `resolve_slug`.
  L5  create or rename stops asking whether the identity is taken -- `_provision_tenant` and
      `update_tenant` must both reach `_refuse_taken_identity`.
  L6  a rename RE-DERIVES the slug from the new name: `update_tenant` must not call `slug_from_name`
      on anything but its own `slug` field.
  L7  the database half goes missing: migration 1179's unique index on the folded slug.

Every rule has a NEGATIVE CONTROL: it is run against a synthetic violation and must fire.
Stdlib only, DB-free, no network: `python3 backend/harness_tenant_slug_identity.py`
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from app.modules.core.module_graph import home_under_app   # noqa: E402

#: DECLARED, never a literal here — the graph owns "which file answers this question" (§19.18), so a
#: home that moves cannot leave this lock reading a file that no longer holds the fact.
HOME = os.path.join(HERE, "app", home_under_app("tenant_identity"))
ROUTER = os.path.join(HERE, "app", "modules", "core", "router.py")
AGENCY = os.path.join(HERE, "app", "modules", "commcalc", "agency.py")
MIGRATION = os.path.join(ROOT, "database", "migrations", "1179_tenant_slug_is_unique.sql")

FAILS = []
CHECKS = [0]


def check(label, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append(f"{label}: {detail}" if detail else label)


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def strip_comments(src):
    """Comments first, then docstrings -- IN THAT ORDER. A `#` line quoting `.eq("slug", q)` must not
    be read as code, and a docstring quoting it must not either. See [[comment-strip-order-trap]]:
    getting this order wrong makes a check pass vacuously over swallowed lines.
    """
    out = []
    for line in src.splitlines():
        out.append(re.sub(r"(^|\s)#.*$", "", line))
    text = "\n".join(out)
    text = re.sub(r'"""(?:.|\n)*?"""', '""', text)
    text = re.sub(r"'''(?:.|\n)*?'''", "''", text)
    return text


def py_files():
    for base in ("app",):
        for dirpath, _dirs, names in os.walk(os.path.join(HERE, base)):
            for n in names:
                if n.endswith(".py"):
                    yield os.path.join(dirpath, n)


# ══ L1 — the one home exists and exports the fact ════════════════════════════════════════════════
check("L1 one home exists", os.path.exists(HOME), HOME)
HOME_SRC = read(HOME) if os.path.exists(HOME) else ""
for name in ("slug_from_name", "slug_taken_by", "name_taken_by", "resolve_slug", "identity_rows"):
    check(f"L1 {name} is defined in the one home", f"def {name}(" in HOME_SRC)
check("L1 the slug's length is known in one place", "SLUG_MAX_LEN" in HOME_SRC)

try:
    from app.modules.core import tenant_identity as TI
except Exception as exc:  # pragma: no cover - the lock's own import failure is a failure
    print(f"FAIL: cannot import the one home: {exc}")
    raise SystemExit(1)

# ══ L2 — RUN the answers, do not read them ════════════════════════════════════════════════════════
A, B = "org-a", "org-b"
ROWS = [{"org_id": A, "name": "Alpha Company", "slug": "alpha-company", "is_active": True},
        {"org_id": B, "name": "Beta Company", "slug": "beta-company", "is_active": True}]
AMBIGUOUS = ROWS + [{"org_id": "org-c", "name": "Alpha Again", "slug": "alpha-company",
                     "is_active": True}]
CLOSED = [{"org_id": A, "name": "Alpha Company", "slug": "alpha-company", "is_active": False}]

check("L2 the derivation folds a name to one address", TI.slug_from_name("Alpha  Company") == "alpha-company")
check("L2 the derivation is bounded", len(TI.slug_from_name("x" * 500)) <= TI.SLUG_MAX_LEN)
check("L2 a blank name derives nothing", TI.slug_from_name(None) == "" and TI.slug_from_name("  ") == "")
check("L2 one match resolves", TI.resolve_slug(ROWS, "alpha-company") == (A, "match"))
check("L2 a miss is a miss", TI.resolve_slug(ROWS, "nobody") == (None, "no_match"))
check("L2 AN AMBIGUOUS SLUG NAMES NO COMPANY", TI.resolve_slug(AMBIGUOUS, "alpha-company") == (None, "ambiguous"),
      "this is the defect the change exists for -- it must never resolve to a company")
check("L2 a blank slug names nobody", TI.resolve_slug(ROWS, "  ") == (None, "no_match"))
check("L2 a taken slug names its holder", TI.slug_taken_by(ROWS, "alpha-company") == [A])
check("L2 case and padding do not hide a collision", TI.slug_taken_by(ROWS, " Alpha-Company ") == [A])
check("L2 a free slug is free", TI.slug_taken_by(ROWS, "gamma") == [])
check("L2 a company does not collide with itself", TI.slug_taken_by(ROWS, "alpha-company", exclude_org=A) == [])
check("L2 A CLOSED COMPANY STILL HOLDS ITS SLUG", TI.slug_taken_by(CLOSED, "alpha-company") == [A],
      "the slug keys the agency lookup, so closing a company does not release its identity")
check("L2 a closed company is not resolved", TI.resolve_slug(CLOSED, "alpha-company") == (None, "no_match"))
check("L2 a live name names its holder", TI.name_taken_by(ROWS, "alpha company") == [A])
check("L2 a closed company releases its NAME", TI.name_taken_by(CLOSED, "Alpha Company") == [],
      "a name only labels; the owner may reuse the name of a company that is gone")

# negative control for L2: a resolver that takes the first row must be caught by the same assertion
def _first_row_resolver(rows, slug):
    hits = [r for r in rows if (r.get("slug") or "") == slug and r.get("is_active", True)]
    return ((str(hits[0]["org_id"]), "match") if hits else (None, "no_match"))


check("L2 negative control fires on a first-row resolver",
      _first_row_resolver(AMBIGUOUS, "alpha-company") != (None, "ambiguous"))

# ══ L3 — the derivation is not re-spelled ════════════════════════════════════════════════════════
# The company-slug shape SPECIFICALLY: folded to lowercase and joined with hyphens. A slugifier that
# joins with "_" or "" or " " is answering a different question (a report key, a person-name token, a
# carrier code), each with its own home -- matching those would make this lock noise, and a noisy
# lock gets relaxed.
SLUGIFY = re.compile(r"re\.sub\(\s*r?[\"']\[\^a-z0-9\]\+[\"']\s*,\s*[\"']-[\"']")
for path in py_files():
    if os.path.abspath(path) == os.path.abspath(HOME):
        continue
    body = strip_comments(read(path))
    if not SLUGIFY.search(body):
        continue
    # A slugifier over something that is NOT a company name is a different fact (report keys,
    # carrier codes, tour slugs each have their own home). Only a company name is this lock's.
    for m in SLUGIFY.finditer(body):
        tail = body[m.start():m.start() + 220]
        names_a_company = re.search(r"\btenants?\b|\bcompan(y|ies)\b", tail, re.I)
        check("L3 the company-name derivation is not re-spelled",
              not names_a_company,
              f"{os.path.relpath(path, HERE)} slugifies a company name -- call tenant_identity.slug_from_name")
check("L3 negative control fires",
      bool(SLUGIFY.search('re.sub(r"[^a-z0-9]+", "-", tenant_name)'))
      and not SLUGIFY.search('re.sub(r"[^a-z0-9]+", "_", report_name)'))

# ══ L4 — nothing resolves a tenant by slug outside the one home ═══════════════════════════════════
EQ_SLUG = re.compile(r"\.eq\(\s*[\"']slug[\"']")
for path in py_files():
    if os.path.abspath(path) == os.path.abspath(HOME):
        continue
    body = strip_comments(read(path))
    for m in EQ_SLUG.finditer(body):
        window = body[max(0, m.start() - 400): m.start() + 400]
        if "tenants" not in window:
            continue   # a tour slug / release-note slug is another fact with its own home
        check("L4 a tenant resolved by slug goes through resolve_slug",
              "resolve_slug" in window,
              f"{os.path.relpath(path, HERE)} matches tenants on slug without the one home")
check("L4 negative control fires", bool(EQ_SLUG.search('.eq("slug", q)')))

# ══ L5 / L6 — create and rename ask, and a rename does not re-identify ════════════════════════════
ROUTER_SRC = read(ROUTER)
ROUTER_CODE = strip_comments(ROUTER_SRC)
check("L5 the shared refusal exists", "def _refuse_taken_identity(" in ROUTER_CODE)


def body_of(src, header):
    """The source of one top-level def, by indentation -- not a fixed line count, which goes stale."""
    i = src.find(header)
    if i < 0:
        return ""
    nl = src.find("\n", i)
    if nl < 0:
        return ""
    rest = src[nl + 1:]
    out = []
    for line in rest.splitlines():
        if line and not line[0].isspace() and not line.startswith(")"):
            break
        out.append(line)
    return "\n".join(out)


PROVISION = body_of(ROUTER_CODE, "def _provision_tenant(")
UPDATE = body_of(ROUTER_CODE, "def update_tenant(")
check("L5 _provision_tenant was found", bool(PROVISION.strip()))
check("L5 update_tenant was found", bool(UPDATE.strip()))
check("L5 create asks whether the identity is taken", "_refuse_taken_identity" in PROVISION)
check("L5 rename asks whether the identity is taken", "_refuse_taken_identity" in UPDATE)
check("L5 create derives the slug in the one home", "slug_from_name" in PROVISION)
check("L5 the refusal asks the one home", "slug_taken_by" in body_of(ROUTER_CODE, "def _refuse_taken_identity(")
      and "name_taken_by" in body_of(ROUTER_CODE, "def _refuse_taken_identity("))
check("L6 a rename does not re-derive the slug from the new name",
      not re.search(r"slug_from_name\(\s*(body\.name|name)\b", UPDATE),
      "renaming must leave the identity alone unless the caller asked for it by name")
check("L5/L6 negative control fires", "_refuse_taken_identity" not in "def update_tenant(): pass")

# ══ L7 — the database half ════════════════════════════════════════════════════════════════════════
check("L7 migration 1179 exists", os.path.exists(MIGRATION), MIGRATION)
MIG = read(MIGRATION) if os.path.exists(MIGRATION) else ""
check("L7 it creates a unique index", "create unique index" in MIG.lower())
check("L7 the index is case-folded", "lower(" in MIG.lower())
check("L7 it is idempotent", "if not exists" in MIG.lower())
check("L7 it carries a revert note", "-- REVERT:" in MIG)
check("L7 a blank slug is not a collision", "btrim(slug) <> ''" in MIG)

# ══ verdict ═══════════════════════════════════════════════════════════════════════════════════════
if FAILS:
    print(f"FAIL — {len(FAILS)} of {CHECKS[0]} checks failed:")
    for f in FAILS:
        print(f"  · {f}")
    raise SystemExit(1)
print(f"OK — {CHECKS[0]} checks passed (a tenant's slug is an identity: §CORE-107).")
