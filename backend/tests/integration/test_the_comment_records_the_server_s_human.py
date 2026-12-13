"""Integration: the row a write leaves behind names the SERVER's human, not the browser's word.

§CORE-80, found by the adversarial access probe (§CORE-42) on 2026-12-13. §CORE-79 had already
fixed this for HR's `actor` field and locked it — against a seven-name list of field spellings. The
day after it merged, 27 live sites were still handing a request value to a "who did this" column
under other spellings. The unit test proves the LOCK sees them; this proves the HANDLERS no longer
do it, by running the real handler over the database double and reading the row it inserted.

`helpdesk.add_comment` is the clearest instance: the server resolves the commenter two lines above
(`_who.identity`), and the row then recorded `author = body.author`, `author_name =
body.author_name`, and a `ticket_events` audit row whose `actor` was `body.author_name` — three
columns, all attacker-typed, printed back on the ticket as who said it. A confined NY LOGISTICS rep
reaches this route in production (measured 2026-12-13: `GET` on it answers 405, so the router
matched and the POST is theirs to send).
"""
import pytest

from app.core import acting_actor
from app.modules.helpdesk import router as hd


REAL = "11111111-1111-4111-8111-111111111111"
TYPED = "Somebody Else"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """The real handler, the real one home, over the double — with the gates satisfied so the test
    is about WHAT IS RECORDED and not about whether the caller may be here."""
    fake_supabase.seed("public.tickets", [{"id": "T1", "org_id": "ORG", "subject": "s"}])
    fake_supabase.seed("public.ticket_comments", [])
    fake_supabase.seed("public.ticket_events", [])
    monkeypatch.setattr(hd, "db", lambda name: fake_supabase.table(name), raising=False)
    monkeypatch.setattr(hd, "get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(hd, "_require_module", lambda org_id: None, raising=False)
    monkeypatch.setattr(hd, "_rows_by_id",
                        lambda t, org, i: [{"id": "T1", "org_id": "ORG"}], raising=False)
    monkeypatch.setattr(hd._who, "identity",
                        lambda *a, **k: {"is_agent": True, "employee_id": "E1"}, raising=False)
    monkeypatch.setattr(hd._who, "may_reach", lambda *a, **k: True, raising=False)
    # The verified real login, as the middleware publishes it on every authenticated path.
    monkeypatch.setattr(acting_actor, "_published_uid", lambda: REAL, raising=False)
    monkeypatch.setattr("app.core.tenant_middleware.caller_app_user",
                        lambda uid, cols: {"email": "real.person@example.com"}, raising=False)
    return fake_supabase


def _post(fake, **claims):
    body = hd.AddCommentIn(body="hello", **claims)
    hd.add_comment("T1", body, org_id="ORG", agent=True, authorization="Bearer t")
    return fake.rows("public.ticket_comments"), fake.rows("public.ticket_events")


def test_the_comment_author_is_the_server_s_answer(wired):
    comments, _events = _post(wired, author=TYPED, author_name=TYPED)
    assert comments, "the comment was not written at all"
    row = comments[-1]
    assert row["author"] != TYPED, "the browser's word was recorded as the author"
    assert row["author_name"] != TYPED
    assert row["author"] == "real.person@example.com"


def test_the_audit_event_names_the_same_human(wired):
    _comments, events = _post(wired, author=TYPED, author_name=TYPED)
    assert events, "no audit event was written"
    assert events[-1]["actor"] == "real.person@example.com"
    assert events[-1]["actor"] != TYPED


def test_no_human_resolves_leaves_the_route_s_own_label(monkeypatch, wired):
    """★ NO LOCKOUT ★ — the column is never emptied. When nobody resolves (a token-less in-process
    caller), the ROUTE's word stands, chosen in code, never the caller's."""
    monkeypatch.setattr(acting_actor, "_published_uid", lambda: None, raising=False)
    monkeypatch.setattr("app.modules.core.router._real_uid_from_token",
                        lambda a: None, raising=False)
    comments, events = _post(wired, author=TYPED, author_name=TYPED)
    assert comments[-1]["author"] == "employee"
    assert events[-1]["actor"] == "employee"
