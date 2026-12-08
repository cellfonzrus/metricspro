"""Integration: a 2FA code box is only offered when a sign-in is actually in progress
(index §COMMCALC-109, owner report 2026-12-08 03:33 UTC).

Owner: *"keeps asking for 2fa and whne i enter the authenticator code it does not tkae or move
ahead"*. Read off production `core.access_log`: **six** `POST …/login/verify`, every one **400**,
against a row whose `pending_state` was NULL — so the endpoint's own answer was *"No login in
progress — click Log in again to request a new code."* His authenticator code was never wrong. The
page had opened a code box for a login attempt that did not exist, three times.

THE CLASS, for the third time in two days (§COMMCALC-101, §COMMCALC-106): ONE VALUE, TWO FACTS.
`auth_status = 'needs_2fa'` means *"a human must sign in"*. It does NOT mean *"a code box will work
here"* — that needs a PENDING attempt on the blind path, and a PULL that discovers a dead session
starts none. The surface read the first as the second and offered the door that cannot open, while
the pull's own stored message said, correctly, to re-link on the live login.

AND WHY THE PAGE COULD NOT TELL: `pending_state` is a `router._SOURCE_SECRETS` member and is popped
before a row reaches the browser — correctly, it is a session blob. The fact was unreachable, so the
surface guessed.

What only the wiring can prove, and a unit test over the predicate cannot:

  · ★ the LIST endpoint the page renders from carries the answer per row, and carries it even though
    the fact it is derived from is STRIPPED from that very payload — the ordering inside
    `_strip_source_pw` is the fix, and a unit test cannot see it;
  · ★ the row shape the owner actually had (needs_2fa, no pending attempt) is refused the box and
    pointed at the live login — the regression that reproduces the report;
  · a row with a live attempt still gets the box, so the fix is not "never show it";
  · ★ the secret itself never reaches the payload — the derived answer must not become a leak;
  · ★ cross-tenant: each tenant's rows are answered from their own state (the 2026-10-30 rule).
"""
import datetime as dt

import pytest

from app.modules.commcalc import connector_registry as CR

#: The house org.
ORG_HOUSE = "00000000-0000-0000-0000-000000000001"
#: NY LOGISTICS — the reporting tenant.
ORG_NYLOG = "ba084e25-adcf-4d4d-9cc5-d3728775513f"

LIST_PATH = "/api/v1/commcalc/data-sources"
TABLE = "commcalc.data_source"


def _login(org, sid, **over):
    row = {"id": sid, "org_id": org, "label": "Team Portal %s" % sid, "processor": "pos_report",
           "portal_url": "https://portal.example.com/Reports.aspx", "username": "operator",
           "password": "enc:v1:x", "enabled": True}
    row.update(over)
    return row


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _iso(minutes_ago):
    return (_now() - dt.timedelta(minutes=minutes_ago)).isoformat()


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    monkeypatch.setattr("app.modules.commcalc.router._require_import_admin", lambda *_a, **_k: None)
    fake_supabase.seed(TABLE, [
        # ★ THE OWNER'S ROW, as production held it at 03:31: a pull found the session dead, so the
        # row says needs_2fa — and there is NO pending attempt, because a pull never starts one.
        _login(ORG_NYLOG, "nylog-pulled-out", auth_status="needs_2fa", pending_state=None,
               auth_message="The saved portal session is no longer accepted — re-link this source "
                            "on the live login (the portal will ask for its second factor once)."),
        # a blind login genuinely in flight: the box must still be offered here
        _login(ORG_NYLOG, "nylog-in-flight", auth_status="needs_2fa",
               pending_state="opaque-session-blob", pending_started_at=_iso(2)),
        # an attempt that has aged out of the window
        _login(ORG_NYLOG, "nylog-stale", auth_status="needs_2fa",
               pending_state="opaque-session-blob", pending_started_at=_iso(999)),
        # the house org's own in-flight attempt, to prove the answers are per row
        _login(ORG_HOUSE, "house-in-flight", processor="b2bsoft", auth_status="needs_2fa",
               pending_state="opaque-session-blob", pending_started_at=_iso(1)),
    ])
    return fake_supabase


def _rows(api_client, org):
    res = api_client.get(LIST_PATH, params={"org_id": org})
    assert res.status_code == 200, res.text
    return {r["id"]: r for r in (res.json().get("sources") or [])}


# ── 1. the page's own payload carries the answer ──────────────────────────────────────────────────
def test_the_list_endpoint_answers_per_row_instead_of_leaving_it_to_the_page(api_client, wired):
    rows = _rows(api_client, ORG_NYLOG)
    assert rows, "the list returned no rows at all"
    for sid, row in rows.items():
        assert isinstance(row.get("login_code"), dict), "%s carries no login_code answer" % sid
        assert isinstance(row["login_code"].get("offered"), bool)
        assert str(row["login_code"].get("why") or "").strip(), "%s answers in silence" % sid


# ── 2. ★ THE REGRESSION — the owner's row, at the moment he typed his code ────────────────────────
def test_a_row_that_needs_a_sign_in_with_no_attempt_in_flight_is_refused_the_code_box(
        api_client, wired):
    """★ Reproduces the 2026-12-08 report. needs_2fa and no pending attempt: the verify endpoint
    would answer 400 'No login in progress', so the box must not be offered at all."""
    row = _rows(api_client, ORG_NYLOG)["nylog-pulled-out"]
    assert row["auth_status"] == "needs_2fa", "the premise of this regression is gone"
    assert row["login_code"]["offered"] is False
    assert "live login" in row["login_code"]["why"], (
        "a refusal that does not name the door that CAN open leaves the operator where he was: %r"
        % row["login_code"]["why"])


def test_needs_2fa_alone_never_decides_it(api_client, wired):
    """The two facts must come apart on the SAME auth_status — that is the whole defect."""
    rows = _rows(api_client, ORG_NYLOG)
    same = {sid: r for sid, r in rows.items() if r.get("auth_status") == "needs_2fa"}
    assert len(same) >= 2, "this test needs two rows sharing the status"
    assert len({r["login_code"]["offered"] for r in same.values()}) == 2, (
        "every needs_2fa row got the same answer, so the status is still deciding it")


# ── 3. it is not "never show the box" ─────────────────────────────────────────────────────────────
def test_an_attempt_in_flight_still_gets_its_code_box(api_client, wired):
    row = _rows(api_client, ORG_NYLOG)["nylog-in-flight"]
    assert row["login_code"]["offered"] is True


def test_an_attempt_past_its_window_is_refused_and_says_to_start_a_new_one(api_client, wired):
    row = _rows(api_client, ORG_NYLOG)["nylog-stale"]
    assert row["login_code"]["offered"] is False
    assert "expired" in row["login_code"]["why"]


# ── 4. ★ the derived answer must not become a leak ────────────────────────────────────────────────
def test_the_pending_session_itself_never_reaches_the_payload(api_client, wired):
    """★ The answer is derived ABOVE the secret pop, which is the only placement that works — so
    this asserts the pop still happens. A fix that worked by keeping the secret would be worse than
    the defect."""
    for org in (ORG_NYLOG, ORG_HOUSE):
        for sid, row in _rows(api_client, org).items():
            for secret in ("pending_state", "password", "session_state"):
                assert secret not in row, "%s leaked %s to the browser" % (sid, secret)
            assert "opaque-session-blob" not in str(row), "%s leaked the session blob" % sid


# ── 5. ★ cross-tenant (the 2026-10-30 rule) ───────────────────────────────────────────────────────
def test_each_tenant_is_answered_from_its_own_rows(api_client, wired):
    house = _rows(api_client, ORG_HOUSE)
    nylog = _rows(api_client, ORG_NYLOG)
    assert set(house) == {"house-in-flight"}, "a tenant's list reached another tenant's logins"
    assert set(nylog) == {"nylog-pulled-out", "nylog-in-flight", "nylog-stale"}
    assert house["house-in-flight"]["login_code"]["offered"] is True
    # ★ the house tenant having an attempt in flight must not offer NY LOGISTICS' row a box
    assert nylog["nylog-pulled-out"]["login_code"]["offered"] is False


# ── 6. the predicate agrees with the endpoint that actually refuses ───────────────────────────────
def test_the_predicate_matches_the_verify_endpoint_s_own_two_refusals():
    """Two answers to one question is the duplicate defect. The endpoint refuses on a missing
    `pending_state` and on an attempt older than `PENDING_TTL_MINUTES`; the predicate must refuse on
    exactly those, reading the SAME window rather than a copy of it."""
    from app.modules.commcalc import vidapay_sweep as vp
    now = _now()
    assert CR.login_code_offered({}, now=now, ttl_minutes=vp.PENDING_TTL_MINUTES)["offered"] is False
    assert CR.login_code_offered(
        {"pending_state": "b", "pending_started_at": (
            now - dt.timedelta(minutes=vp.PENDING_TTL_MINUTES + 1)).isoformat()},
        now=now, ttl_minutes=vp.PENDING_TTL_MINUTES)["offered"] is False
    assert CR.login_code_offered(
        {"pending_state": "b", "pending_started_at": (
            now - dt.timedelta(minutes=max(0, vp.PENDING_TTL_MINUTES - 1))).isoformat()},
        now=now, ttl_minutes=vp.PENDING_TTL_MINUTES)["offered"] is True
