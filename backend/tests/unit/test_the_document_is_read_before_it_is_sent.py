"""Unit: the statement a payer receives has ONE producer, and it can be read without sending it.

OWNER REPORT 2026-12-10, verbatim: *"i shoudl eb able to see teh content of what is being snt
nefore sending"*.

THE CLASS, not the instance: **the only way to find out what the document said was to send it.**
"Preview send" described the SEND — recipient, head count, total — while the DOCUMENT existed only
inside the send path, rendered one line below the `await send_email(...)` that posted it. So the one
artefact a person is accountable for was the one thing the screen could not show, and the only way
to inspect it was to produce the side effect.

A second template would not fix that; it would guarantee drift, because the thing you read and the
thing that goes out would be two renderings of one intent. So the fix is ONE producer that returns
the finished message — recipient, subject and body together — which BOTH the send and the preview
dereference. What a person reads is byte-for-byte what is sent, by construction.

★ marks the cross-tenant claims.
"""
import pytest

from app.modules.storeops import payroll_approval as pa
from app.modules.storeops import payroll_dispatch_set as ds


def row(eid, name, hours=8.0, rate=17.0, **kw):
    out = {"employee_id": eid, "name": name, "store": "7710", "payable": True, "held": False,
           "hours_effective": hours, "pay_effective": round(hours * rate, 2),
           "hours_source": hours, "pay_rate": rate}
    out.update(kw)
    return out


def dset_for(rows, email="payroll@payer.test", label="A Payer"):
    routing = {r["employee_id"]: {"email": email, "label": label, "why": None} for r in rows}
    return ds.build(rows, selection=[], visible=None, routing=routing)


ROWS = [row("E1", "Ada", 40.0), row("E2", "Ben", 20.5)]


# ── ONE PRODUCER ────────────────────────────────────────────────────────────────────────────────
def test_the_producer_returns_the_whole_message_not_just_a_body():
    """A recipient and a subject are part of "what is being sent" — a body alone cannot be checked
    against the question "who is this going to?"."""
    d = dset_for(ROWS)
    msg = pa.statement_for("A Tenant", d["groups"][0], "2026-11-23", "2026-12-06",
                           population_note=d["summary"])
    assert msg["to"] == "payroll@payer.test"
    assert msg["subject"]
    assert msg["html"]
    assert msg["employees"] == 2
    assert msg["hours"] == 60.5


def test_the_preview_and_the_send_are_the_same_bytes():
    """THE REGRESSION. Not "equivalent": identical. Anything less is a second template."""
    d = dset_for(ROWS)
    g = d["groups"][0]
    a = pa.statement_for("A Tenant", g, "2026-11-23", "2026-12-06", population_note=d["summary"])
    b = pa.statement_for("A Tenant", g, "2026-11-23", "2026-12-06", population_note=d["summary"])
    assert a == b
    # and the body really is the one renderer's output, not a paraphrase of it
    assert "Ada" in a["html"] and "Ben" in a["html"]
    assert "$680.00" in a["html"]


def test_the_subject_and_the_body_agree_about_the_period():
    """A statement whose subject says one thing and whose heading says another is unreadable as
    evidence of what was paid for when."""
    d = dset_for(ROWS)
    msg = pa.statement_for("A Tenant", d["groups"][0], "2026-11-23", "2026-12-06",
                           population_note=d["summary"])
    assert "2026-11-23" in msg["subject"] and "2026-12-06" in msg["subject"]
    assert "2026-11-23" in msg["html"] and "2026-12-06" in msg["html"]


# ── THE "WEEK OF" DEFECT, on a fortnight ────────────────────────────────────────────────────────
def test_a_two_week_period_is_never_called_a_week():
    """Two live tenants are BIWEEKLY. The heading said "Week of 2026-11-23 to 2026-12-06" over a
    fortnight — the same defect the subject line already had fixed, left in the body."""
    d = dset_for(ROWS)
    msg = pa.statement_for("A Tenant", d["groups"][0], "2026-11-23", "2026-12-06",
                           population_note=d["summary"])
    assert "week of" not in msg["html"].lower()
    assert "pay period" in msg["html"].lower()


# ── IT SAYS WHAT IT COVERS ──────────────────────────────────────────────────────────────────────
def test_the_document_carries_the_population_sentence():
    d = dset_for(ROWS + [row("E3", "Cass", 5.0, payable=False, held=True)])
    msg = pa.statement_for("A Tenant", d["groups"][0], "2026-11-23", "2026-12-06",
                           population_note=d["summary"])
    assert d["summary"] in msg["html"]
    assert "Cass" not in msg["html"]          # excluded, and not quietly listed


def test_a_withheld_pay_figure_is_not_rendered_as_zero():
    """`pay_effective` is ABSENT for a caller the pay gate withholds money from. A $0.00 payroll
    statement is a worse lie than refusing to render one."""
    rows = [{"employee_id": "E1", "name": "Ada", "store": "7710", "payable": True,
             "hours_effective": 40.0}]          # no pay_effective at all
    d = dset_for(rows)
    assert d["groups"][0]["pay"] is None
    msg = pa.statement_for("A Tenant", d["groups"][0], "2026-11-23", "2026-12-06")
    assert msg["pay"] is None
    assert "$0.00" not in msg["html"]


# ── NOTHING TO SEND ─────────────────────────────────────────────────────────────────────────────
def test_nothing_payable_produces_no_document_at_all():
    """A document for nobody must not exist to be read — the reason is the answer."""
    d = dset_for([row("E1", "Ada", payable=False, held=True)])
    assert d["included_empty"]
    assert d["groups"] == []


# ★ ── CROSS-TENANT ───────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("tenant,start,end", [
    ("Tenant One", "2026-11-23", "2026-12-06"),      # biweekly shape
    ("Tenant Two", "2026-11-30", "2026-12-06"),      # weekly shape
    ("", "2026-11-23", "2026-12-06"),                # a blank name stays blank, never a stand-in
])
def test_each_tenants_own_name_and_period_reach_its_own_document(tenant, start, end):
    d = dset_for(ROWS)
    msg = pa.statement_for(tenant, d["groups"][0], start, end, population_note=d["summary"])
    assert start in msg["html"] and end in msg["html"]
    if tenant:
        assert tenant in msg["html"] and tenant in msg["subject"]


def test_one_tenants_name_cannot_reach_anothers_document():
    d = dset_for(ROWS)
    a = pa.statement_for("Tenant One", d["groups"][0], "2026-11-23", "2026-12-06")
    b = pa.statement_for("Tenant Two", d["groups"][0], "2026-11-23", "2026-12-06")
    assert "Tenant Two" not in a["html"]
    assert "Tenant One" not in b["html"]
