"""§COMMCALC-133 — a saved session is judged on a page the PULL needs, not on the front door.

MEASURED ON PRODUCTION 2026-12-16 17:00 UTC, on the trade-in login
(`29cf4659-cbb4-485b-b7b1-482fbdd22417`, `boost.assurantlogistics.com`):

  · `_unattended_relogin` signed in headlessly and stamped
    `auth_status = authenticated`, "Signed in unattended (2FA code read from the mailbox). Session
    saved." — so `vidapay_sweep._classify(page)` returned **authenticated** on the page the portal
    lands on after login, at 17:00:33.
  · the sweep then retried the pull with that very session (`relogin["row"]` carries the fresh
    `storage_state`), `run_cold_sweep` navigated to `src_row["portal_url"]` — the BARE DOMAIN — and
    `_classify` did NOT return authenticated, so it raised *"The saved portal session is no longer
    accepted"*. `last_status` records it with the outer handler's `error: ` prefix, which is how we
    know the RETRY raised and not the first attempt.

ONE SESSION, TWO VERDICTS, SECONDS APART. The difference is the URL, and nothing else. A
single-page app serves a signed-out shell at its root and only renders the signed-in view on an
in-app route, so "load the front door and look for the word logout" asks a question the front door
cannot answer. The declared reports each carry a real in-app address; the root is not one.

THE CLASS: a liveness check must probe what the work needs, not the cheapest URL to hand. This is
not about one portal — every connector whose reports declare a `report_url` was judged this way.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import pytest                                                               # noqa: E402

from app.modules.commcalc import portal_report_pull as prp                  # noqa: E402

BASE = "https://portal.example.com"
R1 = "https://portal.example.com/app/main/dashboard/unifiedreport"
R2 = "https://portal.example.com/app/main/returnManagement/returns"


def _row(reports, calibration, url=BASE):
    return {"processor": "trade_in_return", "portal_url": url,
            "portal_reports": reports, "portal_calibration": calibration}


def test_the_check_uses_the_first_declared_reports_own_address():
    row = _row([{"key": "unified_report", "label": "Unified Report"}],
               {"unified_report": {"report_url": R1}})
    assert prp.session_check_url(row, BASE) == R1


def test_with_no_report_address_it_falls_back_to_the_portal():
    row = _row([{"key": "unified_report", "label": "Unified Report"}], {})
    assert prp.session_check_url(row, BASE) == BASE


def test_with_nothing_declared_it_falls_back_to_the_portal():
    assert prp.session_check_url(_row([], {}), BASE) == BASE


def test_a_report_the_tenant_switched_off_is_not_probed():
    """The probe must be a page the pull will REALLY visit. A report with `pull: false` is never
    navigated to, so proving the session on it proves nothing about the run."""
    row = _row([{"key": "unified_report", "label": "Unified Report", "pull": False},
                {"key": "returns_page", "label": "Returns"}],
               {"unified_report": {"report_url": R1}, "returns_page": {"report_url": R2}})
    assert prp.session_check_url(row, BASE) == R2


def test_every_report_switched_off_falls_back_to_the_portal():
    row = _row([{"key": "unified_report", "label": "Unified Report", "pull": False}],
               {"unified_report": {"report_url": R1}})
    assert prp.session_check_url(row, BASE) == BASE


@pytest.mark.parametrize("bad", [
    "http://169.254.169.254/latest/meta-data/",
    "file:///etc/passwd",
    "http://localhost:8000/admin",
    "http://127.0.0.1/",
])
def test_an_unsafe_declared_address_is_never_probed(bad):
    """NOT "not a url at all": `url_guard` deliberately NORMALISES a bare word into
    `https://notaurlatall`, a public hostname that simply will not resolve, and that is a wrong
    address rather than an unsafe one. Measured against the real guard before asserting it.

    `portal_calibration.report_url` is operator-writable through
    `PUT /data-sources/{sid}/reports`, which until now reached `page.goto` with no URL guard at all.
    The probe refuses it and falls back rather than fetching it."""
    row = _row([{"key": "unified_report", "label": "Unified Report"}],
               {"unified_report": {"report_url": bad}})
    assert prp.session_check_url(row, BASE) == BASE


def test_it_is_pure_and_takes_no_page():
    """No browser, no database, no clock: the choice of probe page is provable on its own."""
    import inspect
    sig = inspect.signature(prp.session_check_url)
    assert list(sig.parameters) == ["src_row", "base_url"], list(sig.parameters)


def test_the_cold_sweep_dereferences_it_and_spells_no_url_of_its_own():
    """A second answer to "which page do we check" is the duplicate defect this fix exists to end."""
    import inspect
    src = inspect.getsource(prp.run_cold_sweep)
    assert "session_check_url(" in src, "the cold sweep must ask the one home"
    # It must no longer navigate straight to the normalised portal address.
    assert "page.goto(url," not in src, src
