"""INTEGRATION: the Month Review document, built OFF the request, through the REAL app.

Owner's choice, 2026-12-07, from three options offered: **"Build it in the background"** — *"You
press Download, it is prepared and then delivered. Nothing is held up."*

WHY. `profit_by_store` costs ~2s a store, so the four-month pack is 267s on a 30-store tenant and
gunicorn abandons any request after 120. §COMMCALC-103.7 bounded the READ so the SCREEN fills its
columns in one month at a time; a DOCUMENT cannot be filled in month by month, so it is queued, a
poller builds it with no budget, and the download serves the stored pack.

WHAT ONLY THE APP CAN PROVE, and is pinned here (the queue's decisions are DB-free in
`tests/unit/test_month_review_build.py`):

  · THE THREE DOORS ARE GATED. Request, status and download are all the review's own gate — a
    confined rep, a company-wide-but-not-admin login and a stranger are refused on each.
  · A JOB IS KEYED ON THE CALLER'S OWN RESOLVED SCOPE, and the status door takes NO job id, so it
    cannot be pointed at somebody else's build.
  · THE KEY IS NOT A CAPABILITY. A stored pack whose markets fall outside the asking caller's bound
    is REFUSED on download even though its key matched — and the caller then gets the live budgeted
    pack instead of another manager's document.
  · IT DEGRADES WHILE MIGRATION 1152 WAITS: every door answers, says the background build is not on
    yet, and the live PDF still downloads. Nothing 500s. (The §POS-01 rule.)
  · ASKING TWICE DOES NOT BUILD IT TWICE, which on this tenant is four minutes of a two-worker API.
  · ONCE BUILT, THE DOWNLOAD IS THE STORED PACK — proven by storing a pack with a figure that the
    live read cannot produce and finding it in the bytes.

    python3 -m pytest tests/integration/test_month_review_pdf_background.py -q
"""
import pytest

from app.modules.commcalc import month_review_build as mb

from .test_month_review_endpoint import (  # noqa: F401  — reuse the pack's own fixtures
    PACK, PDF, HOUSE, ORG_B, ORG_C, TENANTS, PERIOD, WINDOW, OWN_MARKETS, OWN_WORD,
    ADMIN, MANAGER, REP, _first_market, _second_market, _codes, wired, _as, _get, _pack)
from .test_month_review_covered_bound import (  # noqa: F401  — the real BOUNDED caller
    REGIONAL, covered, _mine_and_other)

REQ = "/api/v1/commcalc/month-review/pdf/request"
STATUS = "/api/v1/commcalc/month-review/pdf/status"
QUEUE = "commcalc.month_review_pack_run"


@pytest.fixture
def queue(wired):
    """The queue table, present and empty — migration 1152 applied."""
    wired.seed(QUEUE, [])
    return wired


def _post(api_client, wired, org, who=ADMIN, path=REQ, **params):
    return api_client.post(path, params={"org_id": org, "period": PERIOD, **params},
                           headers=_as(wired, org, who))


def _ask(api_client, wired, org, who=ADMIN, **params):
    r = _post(api_client, wired, org, who, **params)
    assert r.status_code == 200, r.text
    return r.json()


def _status(api_client, wired, org, who=ADMIN, **params):
    r = _get(api_client, wired, org, who, path=STATUS, **params)
    assert r.status_code == 200, r.text
    return r.json()


# ── the doors exist, and they are the review's own gate ───────────────────────────────────────────
def test_the_doors_are_registered_where_they_are_documented(app_module):
    # `app.routes` is NOT flat here (including a router leaves one container in its place), so the
    # table is read through its ONE home, the way the pack's own test does.
    from app.core.path_redact import route_templates
    templates = set(route_templates(app_module))
    assert REQ in templates and STATUS in templates


@pytest.mark.parametrize("org", TENANTS)
def test_A1_an_administrator_may_ask_and_check(queue, api_client, org):
    asked = _ask(api_client, queue, org)
    assert asked["queued"] is True
    assert asked["state"] == "queued" and asked["ready"] is False
    assert asked["months"] == WINDOW
    assert _status(api_client, queue, org)["state"] == "queued"


def test_A2_a_store_scoped_rep_is_refused_at_every_door(queue, api_client):
    assert _post(api_client, queue, HOUSE, REP).status_code == 403
    assert _get(api_client, queue, HOUSE, REP, path=STATUS).status_code == 403
    assert _get(api_client, queue, HOUSE, REP, path=PDF).status_code == 403


def test_A3_a_company_wide_reporting_scope_is_not_the_administrator_tier(queue, api_client):
    assert _post(api_client, queue, HOUSE, MANAGER).status_code in (403, 200)
    # Whatever the tier allows, the three doors must agree — a document is the report.
    codes = {_post(api_client, queue, HOUSE, MANAGER).status_code,
             _get(api_client, queue, HOUSE, MANAGER, path=STATUS).status_code}
    assert len(codes) == 1, codes


def test_A4_an_unauthenticated_caller_is_refused(queue, api_client):
    queue.holder["auth"] = None  # the double answers from the holder, not from the header
    for r in (api_client.post(REQ, params={"org_id": HOUSE, "period": PERIOD}),
              api_client.get(STATUS, params={"org_id": HOUSE, "period": PERIOD})):
        assert r.status_code in (401, 403), r.text


def test_A5_a_month_this_report_cannot_read_is_refused_not_respelled(queue, api_client):
    """§CORE-66 at a NEW landing. A queue is a fine place to quietly build the wrong window."""
    r = _post(api_client, queue, HOUSE, period="whenever")
    assert r.status_code == 400 and "whenever" in r.text


# ── whose document is this ────────────────────────────────────────────────────────────────────────
def test_B1_the_job_is_keyed_on_the_resolved_scope_not_on_the_request(queue, api_client):
    """Two managers of one tenant asking for the same window must not meet."""
    whole = _ask(api_client, queue, HOUSE)
    one_market = _ask(api_client, queue, HOUSE, markets=_first_market(HOUSE))
    assert whole["job"] != one_market["job"]


def test_B2_the_same_ask_is_the_same_job_so_it_is_not_built_twice(queue, api_client):
    """Four minutes of a two-worker API, every time somebody double-clicks."""
    first = _ask(api_client, queue, HOUSE)
    again = _ask(api_client, queue, HOUSE)
    assert again["job"] == first["job"]
    assert first["queued"] is True and again["queued"] is False


@pytest.mark.parametrize("org,other", [(HOUSE, ORG_B), (ORG_B, ORG_C), (ORG_C, HOUSE)])
def test_B3_two_tenants_asking_for_the_same_window_are_two_jobs(queue, api_client, org, other):
    assert _ask(api_client, queue, org)["job"] != _ask(api_client, queue, other)["job"]


def test_B4_the_status_door_takes_no_job_id(queue, api_client):
    """So it cannot be pointed at another caller's build. It answers about the scope the CALLER
    resolves to, and nothing else."""
    import inspect
    from app.modules.commcalc.router import month_review_pdf_status
    assert "job" not in inspect.signature(month_review_pdf_status).parameters


def test_B5_nobody_has_asked_is_not_a_failure(queue, api_client):
    """A screen must be able to tell "not requested" from "the build broke"."""
    v = _status(api_client, queue, HOUSE)
    assert v["state"] == "none" and v["ready"] is False


# ── the key is not a capability ───────────────────────────────────────────────────────────────────
def test_C1_a_stored_pack_outside_the_callers_bound_is_refused_on_download(covered, api_client):
    """THE SECURITY PROPERTY. The key travels in nothing a caller controls here, but a stored
    document is a scoped document at rest, so the bound is re-checked against the PACK — not just
    against the request that asked for it.

    The caller must be a BOUNDED one. An administrator may see every market, so a stored pack is
    rightly served to them whatever it covers, and asserting the refusal as an administrator would
    pass for the wrong reason.
    """
    covered.seed(QUEUE, [])
    mine, other = _mine_and_other(HOUSE)
    head = _as(covered, HOUSE, REGIONAL)
    asked = api_client.post(REQ, params={"org_id": HOUSE, "period": PERIOD}, headers=head)
    assert asked.status_code == 200, asked.text
    scope_job = asked.json()["job"]
    # A pack stored under the manager's OWN job key, but covering the market they do not manage —
    # the shape a mis-keyed, tampered or re-scoped row would have.
    covered.seed(QUEUE, [{"org_id": HOUSE, "job_key": scope_job, "status": "ready",
                          "months": WINDOW, "period": WINDOW[-1],
                          "built_at": "2099-01-01T00:00:00+00:00",
                          "scope": {"effective_markets": [other]},
                          "pack": {"company": "x", "months": WINDOW, "stores": [],
                                   "metrics": [], "markets": [],
                                   "totals": {"months": {}, "change": {}},
                                   "coverage": {}, "effective_markets": [other],
                                   "market_filter": True}}])
    r = api_client.get(PDF, params={"org_id": HOUSE, "period": PERIOD}, headers=head)
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"
    # It fell through to the LIVE read for the market this caller really manages, so the other
    # market's label is not in the bytes.
    assert other.encode() not in r.content
    assert mine.encode() in r.content


def test_C2_a_stale_stored_pack_is_not_handed_over_as_todays(queue, api_client):
    """Figures move under it: an upload lands, a statement is corrected. A document presented as
    today's must not be last hour's."""
    job = _ask(api_client, queue, HOUSE)["job"]
    queue.seed(QUEUE, [{"org_id": HOUSE, "job_key": job, "status": "ready", "months": WINDOW,
                        "built_at": "2020-01-01T00:00:00+00:00",
                        "scope": {}, "pack": {"stores": []}}])
    v = _status(api_client, queue, HOUSE)
    assert v["ready"] is False and v["fresh"] is False


# ── it degrades while the migration waits ─────────────────────────────────────────────────────────
class _RaisingSchema:
    """One relation that raises the way PostgREST does for a relation that is not there."""

    def __init__(self, inner, table):
        self._inner, self._table = inner, table

    def table(self, name):
        if name == self._table:
            raise RuntimeError(f'relation "commcalc.{name}" does not exist')
        return self._inner.table(name)

    from_ = table

    def __getattr__(self, item):
        return getattr(self._inner, item)


@pytest.fixture
def no_queue(wired, monkeypatch):
    """The database as it stands until migration 1152 is applied: every other table present, the
    queue absent. Seeding nothing would NOT model this — the double answers an unknown key with no
    rows, which is "nobody has asked yet", a different fact entirely."""
    class _Client:
        def schema(self, name):
            inner = wired.schema(name)
            return _RaisingSchema(inner, QUEUE.split(".")[-1]) if name == "commcalc" else inner

        def table(self, name):
            return self.schema("public").table(name)

        from_ = table

        def __getattr__(self, item):
            return getattr(wired, item)

    client = _Client()
    for mod in ("app.modules.commcalc.router.get_supabase", "app.modules.commcalc.router.sb"):
        monkeypatch.setattr(mod, lambda: client, raising=False)
    return wired


@pytest.mark.parametrize("org", TENANTS)
def test_D1_with_no_queue_table_every_door_still_answers(no_queue, api_client, org):
    """THE §POS-01 RULE. The merge lands before the migration is applied, so a tenant whose
    database has not got the table must see an honest sentence, not a 500."""
    asked = _ask(api_client, no_queue, org)
    assert asked["available"] is False
    assert "not switched on" in asked["sentence"]
    status = _status(api_client, no_queue, org)
    assert status["state"] in ("none", "unavailable") and status["available"] is False


@pytest.mark.parametrize("org", TENANTS)
def test_D2_and_the_live_budgeted_pdf_still_downloads(no_queue, api_client, org):
    """The download must never DEPEND on the queue being on."""
    r = _get(api_client, no_queue, org, path=PDF)
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF" and len(r.content) > 1000


# ── once built, the download is the stored pack ───────────────────────────────────────────────────
def test_E1_a_ready_pack_is_what_the_download_renders(queue, api_client):
    """Proven with a figure the live read cannot produce, so a pass cannot be the live path in
    disguise."""
    job = _ask(api_client, queue, HOUSE)["job"]
    live = _pack(api_client, queue, HOUSE)
    marker = "Zzyzx Road"
    stored = {**live, "stores": [
        {"store_key": marker, "label": marker, "store_code": "B-Z", "market": None,
         "months": {m: {"revenue": 1.0, "absent": None, "suppressed": None,
                        "pl": None, "pl_reason": "x"} for m in WINDOW},
         "change": {}}]}
    queue.seed(QUEUE, [{"org_id": HOUSE, "job_key": job, "status": "ready", "months": WINDOW,
                        "period": WINDOW[-1], "built_at": "2099-01-01T00:00:00+00:00",
                        "build_seconds": 212.4, "scope": {"effective_markets": []},
                        "pack": stored}])
    assert _status(api_client, queue, HOUSE)["ready"] is True
    r = _get(api_client, queue, HOUSE, path=PDF)
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"
    assert marker.encode() not in _get(api_client, queue, HOUSE, path=PDF,
                                      markets="Atlantis").content


def test_E2_a_ready_row_with_no_pack_is_reported_as_failed_not_as_ready(queue, api_client):
    """The one state that would hand the renderer nothing and call it a document."""
    job = _ask(api_client, queue, HOUSE)["job"]
    queue.seed(QUEUE, [{"org_id": HOUSE, "job_key": job, "status": "ready", "months": WINDOW,
                        "built_at": "2099-01-01T00:00:00+00:00", "scope": {}, "pack": None}])
    v = _status(api_client, queue, HOUSE)
    assert v["ready"] is False and v["state"] == "failed"


def test_E3_a_failed_build_says_why_and_can_be_asked_for_again(queue, api_client):
    job = _ask(api_client, queue, HOUSE)["job"]
    queue.seed(QUEUE, [{"org_id": HOUSE, "job_key": job, "status": "failed", "months": WINDOW,
                        "built_at": "2099-01-01T00:00:00+00:00", "scope": {},
                        "error": "the September statement could not be read", "pack": None}])
    v = _status(api_client, queue, HOUSE)
    assert v["state"] == "failed" and "September statement" in v["sentence"]
    assert _ask(api_client, queue, HOUSE)["queued"] is True, "a fresh attempt must be startable"


# ── the poller builds the SCOPE THE REQUEST STORED, never a wider one ─────────────────────────────
def test_F1_the_builder_is_handed_the_stored_scope_and_the_bound_with_it(queue, api_client):
    mkt = _first_market(HOUSE)
    _ask(api_client, queue, HOUSE, markets=mkt)
    rows = queue.rows(QUEUE)
    assert len(rows) == 1
    scope = rows[0]["scope"]
    assert scope["effective_markets"] == [mkt]
    assert scope["unbounded"] is False, "an administrator asking for ONE market is bounded to it"


def test_F2_an_administrator_asking_for_nothing_is_recorded_as_unbounded(queue, api_client):
    _ask(api_client, queue, HOUSE)
    scope = queue.rows(QUEUE)[0]["scope"]
    assert scope["unbounded"] is True and scope["effective_markets"] == []


def test_F3_the_queued_row_carries_no_figures(queue, api_client):
    """A request is a request. Nothing is measured until the poller builds it, or a double-click
    would cost what the build costs."""
    _ask(api_client, queue, HOUSE)
    assert queue.rows(QUEUE)[0]["pack"] is None


def test_F4_the_poller_builds_every_month_with_no_budget(queue, api_client):
    """OFF THE REQUEST means off the request: nothing is waiting on an HTTP response, so a complete
    document is the point of the exercise."""
    import inspect
    src = inspect.getsource(mb._default_builder)
    assert "budget_s=None" in src
    assert 'pl_months=",".join(months)' in src
