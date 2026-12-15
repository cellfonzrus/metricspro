"""WHICH DEPARTMENTS THIS ORG CALLS A DEVICE — the ONE place a caller asks (index §COMMCALC-49).

WHY THIS FILE EXISTS (owner-reported defect 2026-10-30). `demand_projection.is_device_line` used to
default its department vocabulary to one tenant's POS labels. Three features asked it and none passed
a vocabulary, so for a tenant filing handsets under a different department name the Accessory Order
Plan, the device order forecast and the PO recommendations each reported no device sales at all —
1,034 handsets in one month, read as zero, silently. Owner: *"it should be universal add on of a
feture ... all features should be for all tenanats"*.

**THE DECLARATION ALREADY EXISTED.** `commcalc.accessory_config.box_departments` (mig 218) is the
org's own admin-editable list of which POS departments are a "box" — a device unit. The box count,
the product mix, the GP report (`gp_report.device_department_test`) and the multi-handset flag
(`multi_handset_day.handset_rows`) all read it. The duplicate check missed it because it searched for
copies of the velocity ARITHMETIC and of `_is_device_line`, not for the question those answer. So this
module adds NO new fact and NO new table: it is the one DEREFERENCE of a declaration already in place.

ONE READ, THROUGH THE EXISTING READER. The config read is `router._accessory_config`, which is cached
per org and already applies the house fallback (`router._BOX_DEPTS`) for an org that has declared
nothing. Asking it here rather than re-reading `accessory_config` is the difference between a
dereference and a second copy — and the house fallback keeps its single home in the router, so this
module holds no department literal of its own (`harness_demand_projection.py` §B1 fails the build if
one appears).

THE IMPORT IS LAZY, and that is the point of the file. `demand_projection` is PURE — it imports
nothing, which is what lets `/payables/forecast` and `/asset/po/recommendations` dereference it from
any load order (the import-cycle worry that once justified a second copy of the arithmetic). Reading
config is not pure, so it lives HERE instead, with the `commcalc.router` import inside the function:
`asset.purchase_orders` and `payables.router` can call it without either of them importing the
commcalc router at module scope.
"""


def declared_device_departments(client, org_id):
    """The org's OWN device/box departments as a tuple, or `()` when nothing can be read.

    `()` is an honest answer and not an error: the caller passes it to `is_device_line`, which then
    identifies nothing, and the surface reports that it found no device sales. That is a condition a
    human fixes in the admin screen. It is NOT backfilled with another tenant's vocabulary, which is
    the defect this module exists to close."""
    try:
        from app.modules.commcalc.router import _accessory_config
        cfg = _accessory_config(client, org_id) or {}
    except Exception:
        return ()
    return tuple(sorted({str(d).strip() for d in (cfg.get("box_departments") or ()) if str(d).strip()}))


#: `basis` values `declared_device_departments_with_basis` can answer with. An ALLOWLIST: a caller
#: asks `basis == DECLARED` before trusting the vocabulary, so a basis added later cannot silently
#: start standing in for a declaration.
DECLARED = "declared"
NOT_DECLARED = "not_declared"

NOT_DECLARED_MESSAGE = (
    "This company has not declared which point-of-sale departments count as a box, so no sale line "
    "can be identified as one. Declare them under Accessory settings → Box departments.")


def declared_device_departments_with_basis(client, org_id):
    """`(departments, basis)` — the org's OWN box departments, and whether it DECLARED them.

    WHY THIS EXISTS BESIDE THE FUNCTION ABOVE, AND WHY THE MONEY PATH NEEDS IT. `_accessory_config`
    applies the house fallback `router._BOX_DEPTS` for an org that declared nothing, which is right
    for the DISPLAY readers it was built for — the box count, the targets conversion — because it
    keeps the house tenant's own numbers byte-identical. On a PAY path it is the §COMMCALC-49.10
    defect itself: one tenant's POS labels answering for a tenant that never declared any, and zero
    is a plausible-looking answer. So this asks the SAME reader (one read, one home, the fallback
    still living in the router) for the declaration it holds BEFORE that fallback, and reports
    `NOT_DECLARED` instead of handing back words nobody here chose.

    `basis` is `DECLARED` or `NOT_DECLARED`. On `NOT_DECLARED` the departments are `()` — nothing
    declared means nothing identified, and the surface says so.
    """
    try:
        from app.modules.commcalc.router import _accessory_config
        cfg = _accessory_config(client, org_id) or {}
    except Exception:
        return (), NOT_DECLARED
    declared = {str(d).strip() for d in (cfg.get("box_departments_declared") or ()) if str(d).strip()}
    if not declared:
        return (), NOT_DECLARED
    return tuple(sorted(declared)), DECLARED


# ── WHICH FIELD THE GATE READS — the second half of the declaration (index §COMMCALC-115) ────────
# MEASURED LIVE 2026-12-09, and the reason this exists. `is_box_department` below asks the POS
# `department` column, hard-wired. That is a house assumption about every tenant's FEED SHAPE, and
# it is false for a tenant whose feed is a carrier price sheet rather than a POS till export:
# 57,153 rows all carrying the single department value `Activations (Price Sheet)`, with the phone
# identity living in a `>>`-delimited CATEGORY PATH. Its declaration — a verbatim copy of another
# tenant's three POS labels — matched ZERO lines, so 3,805 real phone lines worth $3,854,265.89 read
# as "no phone sold". The ONE DEVICE CLASSIFIER already named every one of them correctly; only the
# department gate threw the answer away before the classifier ever ran.
#
# AND THE CLASS BEHIND THE INSTANCE, which is why `box_departments_declared` could not catch it:
# that tenant HAD a declaration, so `basis == DECLARED` passed and every surface trusted it. **A
# declaration nobody measures against the feed is not a declaration.** Presence of a mapping is not
# evidence that it works, and zero is a plausible-looking answer. Hence `measure_fit` below.
#
# WHAT IS AND IS NOT A HOUSE DEFAULT HERE — the line the 2026-10-30 owner directive draws:
#   · the declared VALUES are the TENANT'S OWN WORDS → required, no default, nothing declared means
#     nothing identified (unchanged; that is `is_box_department`'s whole signature).
#   · the FIELD and the OPERATOR are the PLATFORM'S OWN closed vocabulary — row field NAMES this
#     repo defines, not any tenant's words — so an allowlist with a house resolution is the
#     PERMITTED kind. It is resolved in `router._accessory_config` (one read, beside the values) and
#     passed in; the predicates here REQUIRE it, so a caller that has not asked the org cannot
#     answer, which is what stops the field quietly reverting to one feed's shape.

#: The row fields a tenant may gate on. An ALLOWLIST over `installment_category._field_value`'s own
#: field vocabulary — the same fields that module's rules already match on, so the gate and the
#: classifier can never disagree about what a field name means. A field outside this set is REFUSED
#: rather than silently matching nothing, which is the failure mode this whole section exists for.
GATE_FIELDS = ("department", "category", "product_desc", "catalog_category", "sku")

#: The operators a tenant may gate with, dereferenced from the one matcher's own set.
#: `equals` is the house resolution: it is what every tenant's declaration means today, so no
#: existing box count moves. `contains` is what a path-shaped field needs.
GATE_OPS = ("equals", "contains", "word", "in")

#: The house resolution for the gate, applied in `router._accessory_config` for a tenant that has
#: declared no field. Platform field names only — see the note above on why this default is the
#: permitted kind while a VALUE default would not be. Keeps every tenant gating on `department`
#: byte-identically to before this change.
HOUSE_GATE_FIELD = "department"
HOUSE_GATE_OP = "equals"


def gate_is_declarable(field, op):
    """`(ok, reason)` — may a tenant gate on this (field, op)? PURE.

    Refusing an unknown field is the point: a typo'd field name that silently matched nothing would
    reproduce the exact defect this module documents, with a declaration sitting in the table
    looking healthy.
    """
    f = str(field or "").strip().lower()
    o = str(op or "").strip().lower()
    if f not in GATE_FIELDS:
        return False, (f"'{field}' is not a sale-line field this platform can match on. "
                       f"Choose one of: {', '.join(GATE_FIELDS)}.")
    if o not in GATE_OPS:
        return False, (f"'{op}' is not a way of matching. "
                       f"Choose one of: {', '.join(GATE_OPS)}.")
    return True, ""


def is_box_line(row, values, *, field, op, catalog_cat=""):
    """Is this sale LINE inside the set of lines this org calls a box? PURE.

    THE GENERAL FORM of `is_box_department`, which is now one case of it (`field='department'`,
    `op='equals'`). `field` and `op` are KEYWORD-ONLY AND REQUIRED for the same reason `values` has
    no default: a caller that has not asked the org which field carries its device signal must not
    be able to answer, because the answer it would invent is one feed's shape standing in for
    another's and zero looks like a real number.

    `values` empty identifies NOTHING, whatever the field — nothing declared means nothing
    identified, never a fall back to another tenant's words.

    DEREFERENCES THE ONE MATCHER (`installment_category.line_matches`) rather than reading the row
    itself, so the gate and the classifier share one field vocabulary and one definition of each
    operator. A second matcher here is the duplicate defect the index rules forbid.
    """
    vals = [str(v).strip() for v in (values or ()) if str(v).strip()]
    if not vals:
        return False
    from app.modules.commcalc.installment_category import line_matches
    return any(line_matches(row, field, op, v, catalog_cat) for v in vals)


def measure_fit(rows, values, *, field, op, catalog_cat_of=None, examples=8):
    """WHAT THIS DECLARATION ACTUALLY MATCHES on this org's own rows. PURE.

    THE POINT OF THE WHOLE SECTION. A declaration's PRESENCE was treated as evidence that it worked,
    and for one tenant it was a copy of another's words matching nothing — which no surface noticed
    because every surface asked "is there a declaration?" and none asked "does it fit?". This is the
    answer to the second question, and the mapping screen renders it as the operator types, so a
    mapping that fits nothing cannot be SAVED in silence.

    Returns `{rows, matched, by_value, unmatched_examples, message}`.

    `matched is None` means UNMEASURABLE — there were no rows to measure against — which is NOT the
    same as a declaration that fits nothing, and the message says which. Conflating the two is the
    fake-zero class in miniature.
    """
    rows = list(rows or [])
    vals = [str(v).strip() for v in (values or ()) if str(v).strip()]
    ok_decl, why = gate_is_declarable(field, op)

    if not rows:
        return {"rows": 0, "matched": None, "by_value": {v: None for v in vals},
                "unmatched_examples": [],
                "message": ("There are no sale lines in this window to check this against, so the "
                            "fit of this mapping is unknown — not zero.")}
    if not ok_decl:
        return {"rows": len(rows), "matched": 0, "by_value": {v: 0 for v in vals},
                "unmatched_examples": [], "message": why}
    if not vals:
        return {"rows": len(rows), "matched": 0, "by_value": {}, "unmatched_examples": [],
                "message": (f"{NOT_DECLARED_MESSAGE} Nothing is declared, so none of these "
                            f"{len(rows):,} sale lines can be identified as a box.")}

    from app.modules.commcalc.installment_category import line_matches
    cat_of = catalog_cat_of or (lambda _r: "")
    by_value = {v: 0 for v in vals}
    matched, unmatched = 0, {}
    for r in rows:
        cc = cat_of(r)
        hit = False
        for v in vals:
            if line_matches(r, field, op, v, cc):
                by_value[v] += 1
                hit = True
        if hit:
            matched += 1
        else:
            # what the operator would have to declare instead, in their own feed's words
            seen = str((r or {}).get(field) or "").strip()
            if seen:
                unmatched[seen] = unmatched.get(seen, 0) + 1

    top = sorted(unmatched.items(), key=lambda kv: -kv[1])[:max(0, int(examples or 0))]
    dead = [v for v, n in by_value.items() if n == 0]
    if matched == 0:
        msg = (f"This mapping matches NONE of the {len(rows):,} sale lines checked, so every box "
               f"count on this company reads zero. The '{field}' values actually in the feed are "
               f"shown below — declare from those.")
    elif dead:
        msg = (f"Matched {matched:,} of {len(rows):,} sale lines. These declared values matched "
               f"nothing and may be another company's wording: {', '.join(dead)}.")
    else:
        msg = f"Matched {matched:,} of {len(rows):,} sale lines; every declared value is in use."
    return {"rows": len(rows), "matched": matched, "by_value": by_value,
            "unmatched_examples": [{"value": v, "lines": n} for v, n in top], "message": msg}


def declared_box_gate(client, org_id):
    """`{values, basis, field, op, refused}` — the WHOLE box declaration for this org.

    Both halves of one fact from ONE read: the values the org declared (`basis` DECLARED or
    NOT_DECLARED, as `declared_device_departments_with_basis` reports them, with NO house fallback)
    AND the sale-line field they are matched on. A caller that takes only the values is the defect
    §COMMCALC-115 closed, so a pay path asks for this and passes `field` / `op` straight through to
    `box_class_of`.

    `refused` is non-empty when the org's STORED gate was not declarable — the house gate is used so
    nothing breaks, and the surface can say so rather than silently behaving as though the house gate
    had been chosen.
    """
    values, basis = declared_device_departments_with_basis(client, org_id)
    field, op, refused = HOUSE_GATE_FIELD, HOUSE_GATE_OP, ""
    try:
        from app.modules.commcalc.router import _accessory_config
        cfg = _accessory_config(client, org_id) or {}
        field = str(cfg.get("box_gate_field") or HOUSE_GATE_FIELD).strip().lower()
        op = str(cfg.get("box_gate_op") or HOUSE_GATE_OP).strip().lower()
        refused = str(cfg.get("box_gate_refused") or "")
    except Exception:
        pass
    good, why = gate_is_declarable(field, op)
    if not good:
        field, op, refused = HOUSE_GATE_FIELD, HOUSE_GATE_OP, (refused or why)
    return {"values": values, "basis": basis, "field": field, "op": op, "refused": refused}


def box_line_test(values, *, field, op):
    """THE BOX GATE AS A REUSABLE PREDICATE, for a pass over many lines. PURE.

    Returns `test(row, catalog_cat="")`, which IS `is_box_line` with the declaration bound — the
    values normalised once instead of once per row, and the (field, op) validated once. A caller
    tallying a feed therefore asks the one gate per line without paying to re-read the declaration,
    and WITHOUT the temptation that produced the defect §COMMCALC-126 closed: the shared sales cell
    pass (`router._sales_cell_agg`, the one every box count on the platform is rolled up from) kept
    its own `department in <values>` membership test, which is a second, narrower field extractor.
    A company whose devices are named in a `>>` category path read ZERO boxes through it, in silence,
    on every surface at once.

    `field` and `op` are KEYWORD-ONLY AND REQUIRED for the same reason they are on `is_box_line`: a
    caller that has not asked the company which field carries its device signal must not be able to
    answer. An UNDECLARABLE pair falls back to the house gate exactly as `declared_box_gate` does,
    so the two entry points to one declaration cannot behave differently; a surface that needs to
    SAY so reads `refused` from `declared_box_gate`.

    An EMPTY vocabulary identifies NOTHING, as everywhere else in this module.
    """
    vals = tuple(str(v).strip() for v in (values or ()) if str(v).strip())
    f = str(field or "").strip().lower()
    o = str(op or "").strip().lower()
    if not gate_is_declarable(f, o)[0]:
        f, o = HOUSE_GATE_FIELD, HOUSE_GATE_OP

    def _test(row, catalog_cat=""):
        return is_box_line(row, vals, field=f, op=o, catalog_cat=catalog_cat)

    return _test


def is_box_department(department, departments):
    """Is this sale line's POS department one the org calls a box? PURE.

    ONE CASE of `is_box_line` above (`field='department'`, `op='equals'`), which it dereferences —
    kept as its own name because it is what every department-shaped tenant means and what a dozen
    existing proofs assert. It is NOT the general question: see the note above `GATE_FIELDS`.

    `departments` is POSITIONAL AND REQUIRED (owner directive 2026-10-30): a caller that has not
    asked the org must not be able to answer. An EMPTY vocabulary identifies NOTHING — it is never
    backfilled with the house labels, which is the whole defect this signature exists to prevent.

    Matched case-insensitively on the trimmed string, which is how the declaration screen writes a
    department and how `gp_report.device_department_test` and `multi_handset_day.handset_rows` read
    one. The GP category map is deliberately NOT consulted here: that ladder (§4a.4) resolves a
    DISPLAY question and may say "declared a box, but book it as an accessory", and a plan rule's
    rate must follow the org's pay declaration rather than its books' presentation.
    """
    return is_box_line({"department": department}, departments,
                       field=HOUSE_GATE_FIELD, op=HOUSE_GATE_OP)


# ── THE SECOND HALF OF THE SAME DECLARATION: which KIND of box a line is ──────────────────────────
# OWNER RULING 2026-11-30 (verbatim): *"Home internet routers count as a line."* A router is
# therefore NOT a device box, and must not take the box rate.
#
# WHY A DEPARTMENT EXCLUSION CANNOT EXPRESS THAT — measured on LuxeLink's live October feed, which is
# the whole reason this function exists rather than a department list: **160 Home Internet Router
# lines sit in department `BrandedHandset`, category `KittedBranded` — byte-identical to the 1,062
# real handsets beside them.** There is no department to exclude and no category either; the only
# thing that separates a router from a phone in this feed is the PRODUCT DESCRIPTION. A product-name
# pattern written in code is exactly what RULE TWO forbids, so this asks the platform's existing
# per-org classifier instead.
#
# ★ IT IS A DEREFERENCE, NOT A NEW CLASSIFIER ★ — `commcalc/installment_category` has been THE ONE
# DEVICE CLASSIFIER since 2026-09-28 (index §6n). It already resolves a line to exactly the
# vocabulary the owner used — `phone`, `tablet`, `home_internet`, `sim`, `accessory` — from each
# org's OWN `commcalc.installment_category_rule` rows with a built-in tail, priority-ordered so that
# "home internet" (priority 10) beats the handset DEPARTMENT rule (priority 32). Adding a sixth
# accessory/device classifier here would be the duplicate defect the index rules forbid.
#
# THE TWO VOCABULARIES ARE DIFFERENT IN KIND, and the owner directive of 2026-10-30 applies to
# exactly one of them:
#   · WHICH DEPARTMENTS ARE A BOX is the TENANT'S OWN WORDS — a required argument, no default, and an
#     org that declared none identifies nothing (`is_box_department` above).
#   · WHICH CLASSES COUNT AS A BOX is a POLICY over the PLATFORM'S OWN closed category vocabulary
#     (`installment_category.CATEGORY_KEYS`), so a house default is right here and is not one
#     tenant's words standing in for another's.

#: The house POLICY for which of the one classifier's categories is a device box. A plan may override
#: it (`commission_plan.box_classes`); nothing here is a tenant's vocabulary, so this default is the
#: permitted kind. Deliberately NOT `sim` / `accessory` / `home_internet` / `unknown`: a SIM kit is
#: not a box (25 October lines worth $9.00 in total), and an unclassifiable line must not silently
#: take the box rate.
DEFAULT_BOX_CLASSES = ("phone", "tablet")

#: What `box_class_of` answers when the line's department is not one this org declared a box
#: department. The EMPTY STRING, so a `match_op='in'` rule can never match it by accident — an `in`
#: list is built from non-empty comma fields, and `equals ''` is the one way to ask for it on purpose.
NOT_A_BOX_DEPARTMENT = ""

#: What it answers for a line that IS in a declared box department but which the one classifier could
#: not name. Its own word, never folded into a box class: an unclassified line is a mapping a human
#: fixes, and paying it the box rate would hide that.
UNCLASSIFIED = "unclassified"


#: THE SIGNALS THE DEPARTMENT GATE HAS ALREADY CONSUMED, and which therefore must not be re-consulted
#: when naming the line. Measured, not guessed: the one classifier's built-in `phone` rules include
#: *department contains 'handset'* at priority 32/34, which are STRONGER than its SIM rules at 40/44.
#: Those priorities are right for the question that classifier was built for — resolving a whole
#: ACTIVATION, where "a phone sold with a SIM kit is a PHONE" — and wrong for one LINE, where they let
#: the container out-vote the product's own name: LuxeLink's 25 `Handset`/`SimMarketplace` SIM kits
#: and its 6 misfiled earphones both read as `phone`, i.e. as $8.00 boxes.
#:
#: Blanking them is not a special case; it is removing a TAUTOLOGY. By the time this runs the gate has
#: already established that the line's department is one this org calls a box, so a rule that fires on
#: that department can only restate what we know. What is left is the product's OWN identity — its
#: description, its SKU, its catalog category and its serial's shape — which is the question being
#: asked. A tenant that wants a class of its own inside a box department declares it on one of those
#: fields; `harness_plan_ratio_tiers_lock.py` fails the build if this tuple grows silently.
GATE_CONSUMED_FIELDS = ("department", "category")


def box_class_of(row, departments, rules, *, catalog_cat="", resolve=None,
                 field=HOUSE_GATE_FIELD, op=HOUSE_GATE_OP):
    """WHAT KIND OF BOX this sale line is, among the lines the org calls a box. PURE.

    `departments` and `rules` are both POSITIONAL AND REQUIRED, for the two different reasons set out
    above: the first is the tenant's own vocabulary (§COMMCALC-49.10) and the second is the one
    classifier's rule set, which a caller must load per org rather than assume.

    `field` / `op` say WHICH SALE-LINE FIELD the org's values are matched on (index §COMMCALC-115).
    They resolve to the house gate — the `department` column, matched exactly — which is what every
    department-shaped tenant means and keeps every existing box count byte-identical. Unlike the
    VALUES they are the platform's own field names rather than any tenant's words, which is why a
    house resolution is permitted here (see the note above `GATE_FIELDS`); the discipline that a
    caller must ASK THE ORG is enforced on the primitive `is_box_line`, which has no defaults, and
    on the production caller by `harness_box_gate.py` §f7 — a caller reading this convenience
    without passing the org's declared field is exactly how a price-sheet tenant read zero.

    Returns, in order:
      · `NOT_A_BOX_DEPARTMENT` ('') — the department is not one this org declared. This is also the
        answer for EVERY line of an org that declared nothing, which is the honest one: nothing
        declared means nothing identified.
      · the one classifier's category — `phone`, `tablet`, `home_internet`, `sim`, `accessory`, or
        whatever key that org's own rules name.
      · `UNCLASSIFIED` — in a box department, named by nothing.

    `resolve` is injected only so the proof harness can prove the dereference happens; the default is
    the one classifier itself.
    """
    if not is_box_line(row if hasattr(row, "get") else {}, departments,
                       field=field, op=op, catalog_cat=catalog_cat):
        return NOT_A_BOX_DEPARTMENT
    if resolve is None:
        from app.modules.commcalc.installment_category import resolve_line_category as resolve
    named = dict(row)
    for f in GATE_CONSUMED_FIELDS:
        named[f] = ""
    key, _rule = resolve(named, rules or (), catalog_cat)
    key = str(key or "").strip().lower()
    return key or UNCLASSIFIED


def box_classes_for_plan(plan, *, house=DEFAULT_BOX_CLASSES):
    """Which `box_class` values THIS plan counts as a device box, as a tuple. PURE.

    Read from `commission_plan.box_classes` (mig 1142) — a comma list, because that is the shape
    every other matcher field on this table already uses and an operator types it in the same box.
    Blank or absent inherits the house POLICY, so every plan today counts exactly `phone` + `tablet`
    and no plan's figure moves on apply.

    A plan may legitimately declare something the house does not: a tenant paying a box rate on home
    internet writes `phone,tablet,home_internet` here, and the ratio counts those boxes too — so the
    PRODUCTIVITY ratio and the PAY rules can never disagree about what a box is for that plan.
    """
    raw = str((plan or {}).get("box_classes") or "").strip()
    if not raw:
        return tuple(house)
    out, seen = [], set()
    for part in raw.split(","):
        k = part.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return tuple(out) or tuple(house)
