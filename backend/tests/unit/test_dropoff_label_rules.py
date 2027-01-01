"""Unit: the rules behind rescuing a drop-off package (index §STOREOPS-12).

Pure functions only — no app, no database, no network. The exhaustive proof lives in
`backend/harness_dropoff_label.py`; what is pinned HERE is the handful of properties a future
change is most likely to break quietly, written as the project's test standard asks (2026-10-28).

THE ONE THAT MATTERS MOST is the tenant rule (owner 2026-10-30): an organisation that has declared
no label types must be TOLD so, and one tenant's declaration must never recognise another tenant's
reference. Zero looks like an answer, which is exactly why that defect class hides.
"""
import pytest

from app.modules.storeops import dropoff_label as L

AMAZON = [{"id": "a1", "label_name": "Amazon return (RED)",
           "reference_pattern": r"D[A-Za-z0-9]{7}RRMA"}]
PARTNER = [{"id": "b1", "label_name": "Returns partner bag",
            "reference_pattern": r"HR-\d{10}"}]

AMAZON_LABEL = "RMA: DTHdkRH1RRMA\nTrack No: 1ZXJ29269035544760\nRED  Fri 11/13"
PARTNER_LABEL = "Returns bag\nHR-0192837465"


def test_an_org_that_declared_nothing_is_told_so():
    out = L.read_reference(AMAZON_LABEL, [])
    assert out["identified"] is False
    assert out["reason"] == "no_label_types_declared"
    assert out["candidates"] == []


def test_declarations_cannot_be_omitted_by_a_caller():
    with pytest.raises(TypeError):
        L.read_reference(AMAZON_LABEL, None)


@pytest.mark.parametrize("text,profiles,expected", [
    (AMAZON_LABEL, AMAZON, "DTHdkRH1RRMA"),
    (PARTNER_LABEL, PARTNER, "HR-0192837465"),      # a hyphen inside a reference must survive
])
def test_each_tenant_reads_its_own_label(text, profiles, expected):
    assert L.read_reference(text, profiles)["candidates"][0]["reference"] == expected


@pytest.mark.parametrize("text,profiles", [
    (AMAZON_LABEL, PARTNER),
    (PARTNER_LABEL, AMAZON),
])
def test_one_tenants_declaration_never_recognises_anothers_reference(text, profiles):
    assert L.read_reference(text, profiles)["identified"] is False


def test_the_tracking_number_is_not_mistaken_for_the_reference():
    found = [c["reference"] for c in L.read_reference(AMAZON_LABEL, AMAZON)["candidates"]]
    assert found == ["DTHdkRH1RRMA"]


def test_a_pattern_matches_a_whole_reference_or_nothing():
    assert L.matches_any("DTHdkRH1RRMAX", AMAZON) is None
    assert L.read_reference("ZZDTHdkRH1RRMAZZ", AMAZON)["identified"] is False


def test_a_declaration_that_cannot_compile_is_named():
    with pytest.raises(L.ProfileError):
        L._compiled({"label_name": "broken", "reference_pattern": "D[("})


def test_a_decoded_barcode_still_rescues_a_tenant_that_declared_nothing():
    """CHANGED 2026-11-29 (index §STOREOPS-12.4), deliberately and not a relaxation.

    The decode is still returned — an org that has declared no label types still rescues the
    package, which is the capability this test was written to protect. What changed is that it is
    handed over for a person to LOOK at: with no declaration the platform cannot tell a return
    reference from a barcode belonging to the paper itself, which is what a real drop-off receipt
    turned out to carry.
    """
    r = L.resolve_reading(barcode={"best": "DTHdkRH1RRMA"}, text=AMAZON_LABEL, profiles=[])
    assert (r["source"], r["reference"]) == ("barcode", "DTHdkRH1RRMA")
    assert r["matched_declaration"] is False
    assert r["confirm_required"] is True
    assert r["reason"] == "no_label_types_declared"


def test_a_decoded_barcode_in_the_declared_shape_needs_no_confirmation():
    """The strong case is untouched: bars that check out AND match a declaration print unasked."""
    r = L.resolve_reading(barcode={"best": "DTHdkRH1RRMA"}, text=AMAZON_LABEL, profiles=AMAZON)
    assert (r["source"], r["reference"], r["confirm_required"]) == (
        "barcode", "DTHdkRH1RRMA", False)
    assert r["matched_declaration"] is True


def test_the_pages_own_barcode_does_not_win_over_the_declared_printed_reference():
    """A UPS Store drop-off receipt carries the return reference as TEXT and an iShip id in BARS."""
    receipt = ("Drop-Off Package Receipt\nTRACKING/REFERENCE  D2N\u00d8RfHYRRMA\n"
               "EEB53D0B28464DF98B378A3D7DE37CE8\nPowered by iShip(r)")
    r = L.resolve_reading(barcode={"best": "EEB53D0B28464DF98B378A3D7DE37CE8"},
                          text=receipt, profiles=AMAZON)
    assert (r["source"], r["reference"]) == ("text", "D2N0RfHYRRMA")
    assert r["confirm_required"] is True
    assert r["other_codes"] == ["EEB53D0B28464DF98B378A3D7DE37CE8"]


def test_a_text_read_is_always_confirmed_and_names_its_lookalikes():
    r = L.resolve_reading(barcode={"best": None}, text=AMAZON_LABEL, profiles=AMAZON)
    assert r["source"] == "text"
    assert r["confirm_required"] is True
    assert [a["char"] for a in r["ambiguous"]] == ["1"]
    assert r["reference"] == "DTHdkRH1RRMA"      # reported, never auto-corrected


def test_a_correction_by_a_person_is_recorded_as_one():
    reading = L.resolve_reading(barcode={"best": None}, text=AMAZON_LABEL, profiles=AMAZON)
    row = L.scan_row(org_id="org-a", store_code="7710", reading=reading,
                     confirmed_reference="DTHdkRHlRRMA", source_photo_name=None, read_by="rep@x")
    assert row["corrected"] is True
    assert (row["read_reference"], row["confirmed_reference"]) == ("DTHdkRH1RRMA", "DTHdkRHlRRMA")


# ── A READ THAT WAS ATTEMPTED AND FAILED IS NOT A PHOTO WITH NOTHING ON IT (2027-01-01) ──────────
# THE LIVE DEFECT. Between 28 and 31 December 2026 every drop-off photo read came back
# `BadRequestError: 400 You have reached your specified API usage limits` — the platform's own AI
# account, nothing to do with the photograph — and the store person was told "Nothing readable on
# this photo — check it shows the barcode or the reference line", so a rep re-took photos of labels
# that were never going to be read. 24 reads failed that way over four days.
#
# THE CLASS, which is §STOREOPS-12's own and was fixed for the OTHER half in 2026-11-28:
# `transcribe_label` has TWO failure shapes — `skipped` for everything refused BEFORE the call, and
# `error` for a call that ran and raised — and `unread_reason` read only the first. The `error`
# family fell through the `if not skipped` branch whose comment reads "Nothing was wrong with the
# photo", and was then reported as exactly that. A fault dressed as a bad photograph is the same
# defect as a fault dressed as a setting; both send somebody to fix a thing that is not broken.
from app.modules.storeops.dropoff_label_api import unread_reason as WHY     # noqa: E402

TENANT = [{"label_name": "Amazon", "reference_pattern": r"^D[0-9A-Za-z]{7}RRMA$"}]


def test_a_provider_failure_is_not_reported_as_an_unreadable_photograph():
    """THE REGRESSION. The exact meta `transcribe_label` returns when the call raises."""
    meta = {"error": "BadRequestError: 400 You have reached your specified API usage limits. "
                     "You will regain access on 2027-01-01 at 00:00 UTC"}
    assert WHY(profiles=TENANT, ai_meta=meta, text="") == "text_read_did_not_run"


def test_any_provider_error_reads_the_same_way_never_the_vendors_words():
    """The branch is on the PRESENCE of an error, never on parsing the vendor's sentence — a
    message we matched on today is a message that changes under us tomorrow."""
    for err in ("APITimeoutError: request timed out",
                "InternalServerError: 500 overloaded",
                "AuthenticationError: 401 invalid x-api-key",
                "RateLimitError: 429 too many requests"):
        assert WHY(profiles=TENANT, ai_meta={"error": err}, text="") == "text_read_did_not_run"


def test_a_failed_read_still_yields_to_a_tenant_that_declared_nothing():
    """Order is kept: with no label types there is nothing to match against, and that is the more
    useful thing to say, whatever happened to the text read."""
    assert WHY(profiles=[], ai_meta={"error": "InternalServerError: 500"}, text="") == \
        "no_label_types_declared"


def test_a_read_that_FAILED_but_still_returned_text_is_judged_on_the_text():
    """Text in hand means the read worked; the photo really did yield nothing that matched."""
    assert WHY(profiles=TENANT, ai_meta={"error": "x"}, text="RED Fri 11/13") == "nothing_readable"


def test_an_empty_ai_record_is_still_an_honest_unreadable_photo():
    """CONTROL — the bars were tried and found nothing, and nothing failed. Unchanged by this fix."""
    assert WHY(profiles=TENANT, ai_meta={}, text="") == "nothing_readable"
    assert WHY(profiles=TENANT, ai_meta={"skipped": "not_attempted"}, text="") == "nothing_readable"
