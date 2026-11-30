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


def is_box_department(department, departments):
    """Is this sale line's POS department one the org calls a box? PURE.

    `departments` is POSITIONAL AND REQUIRED (owner directive 2026-10-30): a caller that has not
    asked the org must not be able to answer. An EMPTY vocabulary identifies NOTHING — it is never
    backfilled with the house labels, which is the whole defect this signature exists to prevent.

    Matched case-insensitively on the trimmed string, which is how the declaration screen writes a
    department and how `gp_report.device_department_test` and `multi_handset_day.handset_rows` read
    one. The GP category map is deliberately NOT consulted here: that ladder (§4a.4) resolves a
    DISPLAY question and may say "declared a box, but book it as an accessory", and a plan rule's
    rate must follow the org's pay declaration rather than its books' presentation.
    """
    d = str(department or "").strip().lower()
    if not d:
        return False
    return d in {str(x).strip().lower() for x in (departments or ()) if str(x).strip()}


# ── THE SECOND HALF OF THE SAME DECLARATION: which KIND of box a line is ──────────────────────────
# OWNER RULING 2026-11-30 (Sanjot, verbatim): *"Home internet routers count as a line."* A router is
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


def box_class_of(row, departments, rules, *, catalog_cat="", resolve=None):
    """WHAT KIND OF BOX this sale line is, among the departments the org calls a box. PURE.

    `departments` and `rules` are both POSITIONAL AND REQUIRED, for the two different reasons set out
    above: the first is the tenant's own vocabulary (§COMMCALC-49.10) and the second is the one
    classifier's rule set, which a caller must load per org rather than assume.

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
    if not is_box_department(row.get("department") if hasattr(row, "get") else None, departments):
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
