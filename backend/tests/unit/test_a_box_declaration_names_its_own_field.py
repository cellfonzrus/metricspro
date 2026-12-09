"""Unit: WHICH SALE-LINE FIELD a company's box declaration is matched on is part of the
declaration, and the fit of that declaration is MEASURED (index §COMMCALC-113).

Measured live 2026-12-09, which is why this exists. "Is this line a phone" matched a company's
declared values against ONE HARD-WIRED FIELD, the POS `department` column. For a company whose feed
is a carrier price sheet rather than a POS till export that is simply the wrong column: all 57,153
of its rows carry the single department value `Activations (Price Sheet)` and its devices are named
in a `>>`-delimited CATEGORY PATH. Its declaration — a verbatim copy of another company's three POS
labels — matched ZERO rows, so **3,805 real phone lines worth $3,854,265.89 read as "no phone sold"**
with nothing red anywhere.

AND THE CLASS, which is why the existing declared-vs-inherited fix could not catch it: that company
HAD a declaration, so `basis == DECLARED` passed and every surface trusted it. **A declaration nobody
measures against the feed is not a declaration.** Presence of a mapping is not evidence it works,
and zero is a plausible-looking answer.

The department strings below are FIXTURE DATA about real feeds — the permitted kind (CLAUDE.md) —
never a vocabulary this code matches on.
"""
import pytest

from app.modules.commcalc import device_vocabulary as dv
from app.modules.commcalc.installment_category import effective_rules

# ── the four live feed shapes, measured from production 2026-12-09 ──────────────────────────────
HOUSE = ["Android - XP", "IPHONE - XP", "TABLET - XP"]
LUXE = HOUSE + ["BrandedHandset", "Handset"]
PRICE_SHEET_DEPT = "Activations (Price Sheet)"
UPS_DEPTS = ["Packaging Material", "Store Packing", "Mailers", "Boxes over 20 inches"]

RULES = effective_rules([])          # built-in tail only; no company has to teach it anything


def line(dept="", cat="", pd="", serial=""):
    return {"department": dept, "category": cat, "product_desc": pd, "serial_1": serial}


# ══ the primitive refuses to answer without being told which field ══════════════════════════════
def test_the_field_and_operator_cannot_be_omitted():
    """A caller that has not asked the company which field carries its devices must not be able to
    answer. This is the signature that stops the field quietly reverting to one feed's shape — the
    same discipline the VALUES have carried since the 2026-10-30 owner directive."""
    with pytest.raises(TypeError):
        dv.is_box_line(line(dept="Android - XP"), HOUSE)            # no field, no op


def test_nothing_declared_identifies_nothing_on_every_field():
    """Nothing declared means nothing identified — never a fall back to another company's words."""
    for field in dv.GATE_FIELDS:
        for op in dv.GATE_OPS:
            assert dv.is_box_line(line(dept="Android - XP", cat="x", pd="y"), [],
                                  field=field, op=op) is False


@pytest.mark.parametrize("field,op", [("made_up", "equals"), ("department", "regex")])
def test_an_undeclarable_gate_is_refused_with_a_reason(field, op):
    """A typo'd field would SILENTLY MATCH NOTHING, which is the same fake zero wearing a hat. It is
    refused instead, and the refusal says what to choose."""
    good, why = dv.gate_is_declarable(field, op)
    assert good is False
    assert why.strip()


# ══ the regression: the price-sheet company ═════════════════════════════════════════════════════
PRICE_SHEET_ROWS = [
    (">> … >> Cellular Equipment >> SmartPhones >> Apple >> Apple Smartphones",
     "APPLE IPHONE 16 PRO MAX 512GB", "356864562124148", "phone"),
    (">> … >> Cellular Equipment >> SmartPhones >> Android >> Samsung Smartphones",
     "SAMSUNG GALAXY S25 ULTRA 256 GB", "354474490063822", "phone"),
    (">> … >> Cellular Equipment >> Basic Phones >> Other Basic",
     "TAKUMI ETALK", "354834103286542", "phone"),
    (">> … >> Cellular Equipment >> Pull Through >> Tablets >> Apple Tablets",
     "APPLE IPAD A16 11.0 128GB SILVER", "357879857610576", "tablet"),
    (">> … >> Verizon Wireless >> Rate Plans", "New Activation Rate Plan", "", None),
    (">> … >> Integration SKUs >> Installment Offset",
     "Device Payment Agreement Financed Amount", "", None),
]


def _ps_rows():
    return [line(PRICE_SHEET_DEPT, c, p, s) for c, p, s, _ in PRICE_SHEET_ROWS]


def test_the_old_shape_still_reads_zero_which_is_the_reported_defect():
    """The defect, reproduced: house labels on `department` match NONE of this company's lines."""
    assert [r for r in _ps_rows()
            if dv.is_box_line(r, HOUSE, field="department", op="equals")] == []


def test_declaring_the_right_field_finds_the_devices_and_only_the_devices():
    """And the fix: the device subtree on the category path gates in the four equipment lines and
    leaves the rate plans and financing rows out, which are the majority of this feed."""
    gated = [w for (c, p, s, w) in PRICE_SHEET_ROWS
             if dv.is_box_line(line(PRICE_SHEET_DEPT, c, p, s),
                               ["SmartPhones", "Basic Phones", "Tablets"],
                               field="category", op="contains")]
    assert gated == ["phone", "phone", "phone", "tablet"]


def test_the_gated_lines_are_named_by_the_one_classifier_not_a_second_one():
    """`box_class_of` is a DEREFERENCE of `installment_category`, so a company that has taught the
    platform what its products are has taught it once."""
    got = {p: dv.box_class_of(line(PRICE_SHEET_DEPT, c, p, s),
                              ["SmartPhones", "Basic Phones", "Tablets"], RULES,
                              field="category", op="contains")
           for (c, p, s, _) in PRICE_SHEET_ROWS}
    assert got["APPLE IPHONE 16 PRO MAX 512GB"] == "phone"
    assert got["APPLE IPAD A16 11.0 128GB SILVER"] == "tablet"
    # outside the gate it is the EMPTY STRING, so an `in` rule can never match it by accident
    assert got["New Activation Rate Plan"] == dv.NOT_A_BOX_DEPARTMENT


# ══ cross-tenant: every shape gives its own answer and none leaks ═══════════════════════════════
def test_each_company_shape_answers_for_itself_and_leaks_into_no_other():
    """The 2026-10-30 rule's cross-tenant assertion, both directions."""
    assert dv.is_box_line(line(dept="Android - XP"), HOUSE, field="department", op="equals")
    assert dv.is_box_line(line(dept="BrandedHandset"), LUXE, field="department", op="equals")
    # …and the second company's own words are NOT a box on the house declaration
    assert not dv.is_box_line(line(dept="BrandedHandset"), HOUSE, field="department", op="equals")
    # …nor the house's words on a feed that does not use them
    assert not dv.is_box_line(line(dept=PRICE_SHEET_DEPT), HOUSE, field="department", op="equals")


def test_a_shipping_carton_is_not_a_device_box():
    """A logistics company's departments include the WORD box. Zero devices is the right answer for
    it, and must be reached by its own (absent) declaration rather than by a keyword."""
    for d in UPS_DEPTS:
        assert not dv.is_box_line(line(dept=d), [], field="department", op="contains")


def test_the_house_case_is_byte_identical_to_the_predicate_it_generalises():
    """`is_box_department` is now ONE CASE of `is_box_line`. Every existing box count depends on it
    not having moved."""
    for d in HOUSE + LUXE + UPS_DEPTS + [PRICE_SHEET_DEPT, "", "  android - xp  "]:
        for vocab in (HOUSE, LUXE, []):
            assert dv.is_box_department(d, vocab) == dv.is_box_line(
                line(dept=d), vocab, field="department", op="equals")


# ══ the fit is measured, which is the class ═════════════════════════════════════════════════════
def test_a_declaration_that_fits_nothing_says_so_rather_than_returning_a_bare_zero():
    fit = dv.measure_fit(_ps_rows(), HOUSE, field="department", op="equals")
    assert fit["matched"] == 0 and fit["rows"] == len(_ps_rows())
    assert fit["message"].strip()
    # and it offers the values actually in the feed, so the operator can see what to declare
    assert fit["unmatched_examples"] and fit["unmatched_examples"][0]["value"] == PRICE_SHEET_DEPT


def test_a_dead_entry_inside_a_working_list_is_visible_rather_than_hidden():
    """The exact way the live defect was able to hide: one value carrying the count while another
    matched nothing. `by_value` makes each entry answer for itself."""
    fit = dv.measure_fit(_ps_rows(), ["SmartPhones", "Android - XP"],
                         field="category", op="contains")
    assert fit["by_value"]["SmartPhones"] == 2
    assert fit["by_value"]["Android - XP"] == 0
    assert "Android - XP" in fit["message"]


def test_no_rows_is_unmeasurable_and_not_a_failing_fit():
    """Conflating "nothing to measure" with "matches nothing" is the fake-zero class in miniature,
    so `matched` is None and the message says which."""
    fit = dv.measure_fit([], HOUSE, field="department", op="equals")
    assert fit["matched"] is None
    assert "unknown" in fit["message"].lower() or "no sale lines" in fit["message"].lower()


def test_an_undeclared_company_gets_the_declaration_message_not_a_fit_of_zero():
    fit = dv.measure_fit(_ps_rows(), [], field="department", op="equals")
    assert fit["matched"] == 0
    assert dv.NOT_DECLARED_MESSAGE.split(".")[0] in fit["message"]
