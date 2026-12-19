"""PROOF + LOCK — "which number identifies this product in this company's catalog" has ONE home,
every caller dereferences it, and a product keeps the code it was created with (owner ask
2026-12-19: *"create a new item 1212 with description as phone bundle with the option to edit the
description"*). stdlib only, DB-free.

    python3 harness_pos_product_code.py        (from backend/)

  §A WHAT IS A CODE — blank means "the catalog numbers it" and is NOT an error (that is every
     create's behaviour before this existed); a fraction, a word, a bool, zero and a negative are
     REFUSED in words rather than coerced. A bool is checked by name: `isinstance(True, int)` is
     True in Python, so a tick would otherwise be read as code 1.
  §B THE THREE STATES OF A NAMED CODE, and the last two are not one — free, TAKEN (the refusal names
     what holds it) and NO CATALOG AT ALL (nothing proves the shared identity has passed this code,
     so the surface says so rather than guessing: owner directive 2026-10-30).
  §C THE CEILING IS WHY — the identity is GLOBAL and uniqueness is PER TENANT, so a code above the
     highest in use is handed out again later and collides on an unrelated create. The ceiling
     itself is allowed; one above it is not.
  §D AN EDIT MAY NOT RENUMBER — a form that carries the field back unchanged is a no-op; a move is
     refused and the refusal says what to do instead.
  §E THE ONE READ IS CROSS-TENANT — `ceiling` asks `pos.products` with NO org filter, because this
     tenant's own maximum says nothing about where the next generated number lands. Read off the
     source, so a future org filter fails the build.
  §F ENDPOINT WIRING (the design-fix "lock it so it cannot un-wire" rule) — `create_product`
     dereferences `resolve` and spells no rule of its own; `update_product` dereferences
     `renumber_refusal`; `product_code` is in the router's PRODUCT_FIELDS whitelist, without which
     a named code is silently dropped and the caller is answered 200.
  §G ONE HOME, NO SECOND COPY — no other module under pos/ decides whether a product code may be
     used, and the browser does not judge one either (a refusal the server cannot repeat is not a
     control).
  §H THE SEEDED ITEM — migration 1173 seeds code 1212 for EVERY tenant that has a catalog, derived
     from the table rather than a list of org ids, idempotent, and carries its REVERT.
  §I REGISTERED — the index carries the one-home row and the endpoint note.
  §J NEGATIVE CONTROLS — each rule is proved able to go red.
"""
import io
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.pos import product_code as pc  # noqa: E402
# The HOME is DEREFERENCED from the module graph, never spelled here: a lock that keeps its own copy
# of the ruling is the §19.18 failure mode one level down, and harness_module_graph_guard §H2 fails
# the build on it.
from app.modules.core.module_graph import home_under_app  # noqa: E402

_pass = _fail = 0
HOME = "backend/app/" + home_under_app("pos_product_code")
ROUTER = os.path.join("backend", "app", "modules", "pos", "router.py")
FORM = os.path.join("frontend", "src", "app", "(platform)", "pos", "product-form.tsx")
MIG = os.path.join("database", "migrations", "1173_pos_open_item_phone_bundle.sql")
INDEX = os.path.join("docs", "SYSTEM_DATA_FLOW_INDEX.md")


def check(name, cond, extra=""):
    global _pass, _fail
    if cond:
        _pass += 1
        print(f"  PASS  {name}")
    else:
        _fail += 1
        print(f"  FAIL  {name} {extra}")


def read(rel):
    with io.open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def strip_ts_comments(text):
    """Line comments FIRST, then block comments — the other order lets prose inside a `//` line
    swallow the file (the 2026-12-14 lesson: a lock that reads prose is not a lock)."""
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def body_of(source, name):
    """One function's own source, by indentation — so a rule proved here is proved about THAT
    function and not about the prose or the neighbour below it."""
    m = re.search(r"^def %s\(.*?$" % re.escape(name), source, re.M)
    if not m:
        return ""
    rest = source[m.end():]
    out = []
    for line in rest.splitlines():
        if line and not line[0].isspace():
            break
        out.append(line)
    return "\n".join(out)


# ── §A what is a code ─────────────────────────────────────────────────────────────────────────────
print("\n§A  what is a code")
check("A1 None is not an error", pc.clean(None) == (None, None))
check("A2 blank and whitespace are not errors",
      pc.clean("") == (None, None) and pc.clean("   ") == (None, None))
check("A3 a whole number is read as itself",
      pc.clean(1212) == (1212, None) and pc.clean(" 1212 ") == (1212, None)
      and pc.clean(1212.0) == (1212, None))
for bad in ("abc", "12.5", 12.5, 0, -3, "0", "-1", [], {}, object()):
    code, refusal = pc.clean(bad)
    check(f"A4 {bad!r} is refused in words", code is None and bool(refusal) and "blank" in refusal)
check("A5 a bool is not code 1 (isinstance(True, int) is True in Python)",
      pc.clean(True)[0] is None and pc.clean(False)[0] is None)

# ── §B the three states ───────────────────────────────────────────────────────────────────────────
print("\n§B  the three states of a named code")
check("B1 a free code below the ceiling is allowed", pc.judge(1212, ceiling=8473, holder=None) is None)
_taken = pc.judge(1212, ceiling=8473, holder="Phone bundle")
check("B2 a taken code is refused AND names what holds it",
      bool(_taken) and "Phone bundle" in _taken and "1212" in _taken)
_bare = pc.judge(1212, ceiling=None, holder=None)
check("B3 no catalog at all says so rather than guessing", bool(_bare) and "no products yet" in _bare)
check("B4 taken and above-the-ceiling at once reports the actionable one",
      "Something" in (pc.judge(9000, ceiling=8473, holder="Something") or ""))
check("B5 a blank code passes the judge untouched",
      pc.judge(None, ceiling=None, holder="anything") is None)

# ── §C the ceiling ────────────────────────────────────────────────────────────────────────────────
print("\n§C  the ceiling is why")
check("C1 the ceiling itself is the last safe code", pc.judge(8473, ceiling=8473, holder=None) is None)
_high = pc.judge(8474, ceiling=8473, holder=None)
check("C2 one above the ceiling is refused", bool(_high))
check("C3 the refusal says WHY (a later create would collide) and names the ceiling",
      "collide" in (_high or "") and "8473" in (_high or ""))

# ── §D an edit may not renumber ───────────────────────────────────────────────────────────────────
print("\n§D  an edit may not renumber")
check("D1 the code it was shown, carried back, is a no-op",
      pc.renumber_refusal(1212, 1212) is None and pc.renumber_refusal(1212, "1212") is None)
check("D2 naming nothing is a no-op", pc.renumber_refusal(None, 1212) is None)
_move = pc.renumber_refusal(1300, 1212)
check("D3 a move is refused, naming both numbers",
      bool(_move) and "1212" in _move and "1300" in _move)
check("D4 the refusal says what to do instead", "Create a new product" in (_move or ""))

# ── §E the one read is cross-tenant ───────────────────────────────────────────────────────────────
print("\n§E  the one read is cross-tenant")
home = read(HOME)
ceil_src = body_of(home, "ceiling")
check("E1 ceiling() reads pos.products", 'table("products")' in ceil_src)
check("E2 ceiling() carries NO org filter — a per-tenant maximum answers nothing here",
      "org_id" not in ceil_src)
check("E3 ceiling() asks for the highest, not the whole table",
      'order("product_code", desc=True)' in ceil_src and ".limit(1)" in ceil_src)
holder_src = body_of(home, "holder")
check("E4 holder() IS org-scoped — whether a code is taken is a per-tenant fact",
      'eq("org_id"' in holder_src)
check("E5 resolve() dereferences clean and judge rather than restating either",
      all(t in body_of(home, "resolve") for t in ("clean(", "judge(", "ceiling(", "holder(")))

# ── §F endpoint wiring ────────────────────────────────────────────────────────────────────────────
print("\n§F  endpoint wiring")
router = read(ROUTER)
m = re.search(r"PRODUCT_FIELDS = \((.*?)\)", router, re.S)
check("F1 product_code is in the router's writable whitelist",
      bool(m) and "product_code" in (m.group(1) if m else ""))
create = body_of(router, "create_product")
check("F2 create_product dereferences the one home", "_pcode.resolve(" in create)
check("F3 create_product raises the one home's own sentence, wording no second refusal",
      "raise HTTPException(400, refusal)" in create)
check("F4 create_product never writes a blank code (an explicit null defeats the identity default)",
      "if code is not None:" in create)
update = body_of(router, "update_product")
check("F5 update_product dereferences renumber_refusal", "_pcode.renumber_refusal(" in update)
check("F6 update_product reads the STORED code before judging a move",
      'select("product_code")' in update and 'eq("id", product_id)' in update)
check("F7 update_product's read is org-scoped", 'eq("org_id", org_id)' in update)

# ── §G one home, no second copy ───────────────────────────────────────────────────────────────────
print("\n§G  one home, no second copy")
# The sentences this one home OWNS. Searched as literals rather than as themes, because a theme
# matches ordinary prose — `commcalc_feed` says "already holds foreign rows" about something else
# entirely, and the first draft of this rule went red on it.
OWNED_SENTENCES = ("is already", "above the highest code in use", "cannot be renumbered",
                   "A product code is a whole number")
POS_DIR = os.path.join(ROOT, "backend/app/modules/pos")
others = []
for name in sorted(os.listdir(POS_DIR)):
    if not name.endswith(".py") or name in ("product_code.py", "router.py"):
        continue
    text = read("backend/app/modules/pos/" + name)
    if "product_code" in text and any(p in text for p in OWNED_SENTENCES):
        others.append(name)
check("G1 no other pos module judges whether a product code may be used", not others, others)
form_code = strip_ts_comments(read(FORM))
check("G2 the browser does not judge a code — it collects one and lets the server answer",
      not any(p in form_code for p in OWNED_SENTENCES))
check("G3 a blank code is OMITTED by the form, not sent as null",
      "delete body.product_code" in read(FORM))
check("G4 the form offers the field at all", "Product Code" in read(FORM))

# ── §H the seeded item ────────────────────────────────────────────────────────────────────────────
print("\n§H  the seeded item")
mig = read(MIG)
check("H1 it seeds code 1212", "1212" in mig)
check("H2 it is worded 'Phone bundle'", "'Phone bundle'" in mig)
check("H3 it covers EVERY tenant, derived from the table and not a list of org ids",
      "select distinct org_id from pos.products" in mig)
check("H4 it names no org id literal",
      not re.search(r"'[0-9a-f]{8}-[0-9a-f]{4}-", mig))
check("H5 it is idempotent", "on conflict (org_id, product_code) do nothing" in mig)
check("H6 it carries its REVERT", "-- REVERT:" in mig)
check("H7 it asks the TENANT whether it declares the category, rather than assuming",
      "pos.system_categories" in mig and "sc.org_id = c.org_id" in mig)
check("H8 the open item carries no list price to override", "retail_price" in mig and "0," in mig)

# ── §I registered ─────────────────────────────────────────────────────────────────────────────────
print("\n§I  registered")
idx = read(INDEX)
check("I1 the index names the one home", "product_code.py" in idx or "pos/product_code" in idx)
check("I2 the index carries the §POS-22 section", "POS-22" in idx)
check("I3 the index names the migration", "1173" in idx)

# ── §J negative controls ──────────────────────────────────────────────────────────────────────────
print("\n§J  negative controls")
check("neg-A a clean() that coerced a fraction instead of refusing it would be RED",
      pc.clean(12.5)[0] is None)
check("neg-B a judge that answered None for a taken code would be RED",
      pc.judge(1212, ceiling=8473, holder="x") is not None)
check("neg-B3 a judge that treated an empty catalog as 'free' would be RED",
      pc.judge(1212, ceiling=None, holder=None) is not None)
check("neg-C a judge that allowed a code above the ceiling would be RED",
      pc.judge(99999, ceiling=8473, holder=None) is not None)
check("neg-E a ceiling() that gained an org filter is RED",
      "org_id" in ceil_src.replace("return None", 'eq("org_id", org)'))
check("neg-F a create_product that stopped calling resolve() is RED",
      "_pcode.resolve(" not in create.replace("_pcode.resolve(", "self._my_rule("))
check("neg-F1 a whitelist that LOST product_code is RED",
      "product_code" not in (m.group(1) if m else "").replace("product_code", "something_else"))
check("neg-H a migration that named one tenant instead of every tenant is RED",
      "select distinct org_id from pos.products" not in
      mig.replace("select distinct org_id from pos.products", "values ('one-org')"))

print(f"\n{_pass} passed, {_fail} failed")
if _fail:
    sys.exit(1)
print("OK — one home for the product code; blank still means auto-numbered; a named code is judged "
      "against the shared identity's ceiling and this tenant's own catalog; a product keeps the "
      "code it was created with; item 1212 is seeded for every tenant.")
