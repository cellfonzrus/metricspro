"""Integration: an unattended sign-in gets its second factor from THIS LOGIN'S OWN SOURCE
(index §COMMCALC-112, owner 2026-12-09 "Set it up").

Owner, 2026-12-08, of the Team Portal login that keeps asking him for a code at 10 PM: *"Set it
up"* — meaning the scheduled pull should get past 2FA on its own.

THE CLASS. "Where does an unattended sign-in's second-factor code come from" had ONE answer baked
into the step that needs it — the tenant's IMAP mailbox — and the gate was `oob_enabled`, a flag
that names THAT source. A portal account enrolled in an AUTHENTICATOR APP, with a usable secret
already stored on its own row, was refused an unattended login outright: the secret was reachable
only through `/live-login/submit-totp`, which needs a human to open the live window first. Two
legitimate sources for one fact, and the only one that needs nobody was unreachable from the path
that needs it. Worse, the FIELD to save that secret existed in the API and on no screen at all.

What only the wiring can prove, and a unit test over the predicate cannot:

  · ★ the writer accepts a pasted secret, canonicalises it and SEALS it, and a BLANK on a later
    edit keeps it — a write-only field whose blank overwrites deletes what the operator came to
    keep, and `password` had that rule as a one-off while this column did not;
  · ★ the secret never comes back out of the API — only `has_totp` and a shape verdict;
  · ★ a secret that cannot be read is refused AT THE SAVE with a reason, not at 6 AM in a pull;
  · ★ cross-tenant: one tenant's stored secret never answers another tenant's login, and a tenant
    with no mailbox is told so rather than silently having no unattended login (2026-10-30 rule).

NOT A 2FA BYPASS — portal_totp's module docstring is the scope note. Deriving a code from a secret
the owner gave us is what their own authenticator app does with it; no SMS or e-mail code is ever
read except out of the tenant's own configured mailbox, and no captcha is ever answered.
"""
import pytest

from app.modules.commcalc import connector_registry as CR

#: The house org.
ORG_HOUSE = "00000000-0000-0000-0000-000000000001"
#: NY LOGISTICS — the tenant that reported it.
ORG_NYLOG = "ba084e25-adcf-4d4d-9cc5-d3728775513f"

LIST_PATH = "/api/v1/commcalc/data-sources"
TABLE = "commcalc.data_source"
#: A base32 secret of the shape an authenticator QR carries (RFC 6238's own test vector alphabet).
GOOD_SECRET = "JBSWY3DPEHPK3PXP"


def _login(org, sid, **over):
    row = {"id": sid, "org_id": org, "label": "Team Portal %s" % sid, "processor": "pos_report",
           "portal_url": "https://portal.example.com/Reports.aspx", "username": "operator",
           "password": "enc:v1:x", "enabled": True,
           # Spelled on every seeded row so the double's inferred columns carry it: a column the
           # fake does not know is dropped by `write_shape.missing_columns`, exactly as production
           # drops one whose migration is not applied.
           "totp_secret": None, "oob_enabled": False}
    row.update(over)
    return row


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    monkeypatch.setattr("app.modules.commcalc.router._require_import_admin", lambda *_a, **_k: None)
    fake_supabase.seed(TABLE, [
        # ★ the owner's row as it stands: no secret, no mailbox flag — no unattended sign-in
        _login(ORG_NYLOG, "11777700-0000-4000-8000-000000000a01", auth_status="needs_2fa"),
        # the same login once a secret is saved
        _login(ORG_NYLOG, "11777700-0000-4000-8000-000000000b01", totp_secret=GOOD_SECRET),
        # a login that reads its code out of the mailbox, the path that already existed
        _login(ORG_NYLOG, "11777700-0000-4000-8000-000000000c01", oob_enabled=True),
        # another tenant's login, to prove nothing of NY LOGISTICS' reaches it
        _login(ORG_HOUSE, "house-manual", processor="b2bsoft"),
    ])
    return fake_supabase


def _stored(fake, sid):
    """The row AS STORED — the secret is only visible from this side, which is the point."""
    return [r for r in fake.rows(TABLE) if r.get("id") == sid]


def _rows(api_client, org):
    res = api_client.get(LIST_PATH, params={"org_id": org})
    assert res.status_code == 200, res.text
    return {r["id"]: r for r in (res.json().get("sources") or [])}


# ── 1. ★ the secret can be SAVED, and a blank never wipes it ──────────────────────────────────────
def test_a_pasted_secret_is_stored_canonically_and_sealed(api_client, wired):
    res = api_client.put(LIST_PATH, params={"org_id": ORG_NYLOG},
                         json={"id": "11777700-0000-4000-8000-000000000a01", "totp_secret": "jbsw y3dp ehpk 3pxp"})
    assert res.status_code == 200, res.text
    stored = _stored(wired, "11777700-0000-4000-8000-000000000a01")[0]["totp_secret"]
    assert stored and stored.replace("enc:v1:", "").strip(), "nothing was stored"
    # Sealed by the credential registry (core.portal_secret) exactly as the password is, or stored
    # canonically where no encryption key is configured in this environment.
    assert stored.startswith("enc:v1:") or stored == GOOD_SECRET, stored


def test_a_blank_secret_on_a_later_edit_keeps_the_saved_one(api_client, wired):
    """★ The form cannot show a saved secret, so it posts BLANK. A blank that overwrites deletes the
    thing the operator came to keep — the rule `password` already had, now read off the set."""
    before = _stored(wired, "11777700-0000-4000-8000-000000000b01")[0]["totp_secret"]
    res = api_client.put(LIST_PATH, params={"org_id": ORG_NYLOG},
                         json={"id": "11777700-0000-4000-8000-000000000b01", "totp_secret": "", "label": "renamed"})
    assert res.status_code == 200, res.text
    row = _stored(wired, "11777700-0000-4000-8000-000000000b01")[0]
    assert row["totp_secret"] == before, "the blank field wiped the saved secret"
    assert row["label"] == "renamed", "the rest of the edit did not land"


def test_a_secret_that_cannot_be_read_is_refused_at_the_save_with_a_reason(api_client, wired):
    """★ Refused NOW, in front of the operator, rather than at 6 AM inside a pull."""
    res = api_client.put(LIST_PATH, params={"org_id": ORG_NYLOG},
                         json={"id": "11777700-0000-4000-8000-000000000a01", "totp_secret": "this is not base32 !!!"})
    assert res.status_code == 400, res.text
    assert "authenticator" in res.text.lower()
    assert "not base32" not in res.text, "the refusal quoted the secret back"


# ── 2. ★ the secret never leaves the backend ──────────────────────────────────────────────────────
def test_the_api_never_returns_the_secret_only_whether_one_is_saved(api_client, wired):
    row = _rows(api_client, ORG_NYLOG)["11777700-0000-4000-8000-000000000b01"]
    assert "totp_secret" not in row, "the secret itself reached the browser"
    assert row.get("has_totp") is True
    assert GOOD_SECRET not in str(row), "the secret appeared somewhere in the payload"
    assert row.get("totp_valid") is True, "the page cannot tell a good secret from a bad one"


def test_a_login_with_no_secret_says_so_rather_than_nothing(api_client, wired):
    row = _rows(api_client, ORG_NYLOG)["11777700-0000-4000-8000-000000000a01"]
    assert not row.get("has_totp")


# ── 3. the one home, over the rows this tenant really has ────────────────────────────────────────
def test_the_source_is_the_authenticator_when_a_secret_is_saved(api_client, wired):
    row = _stored(wired, "11777700-0000-4000-8000-000000000b01")[0]
    assert CR.unattended_code_source(row, has_mailbox=False)["source"] == "authenticator"


def test_the_source_is_the_mailbox_only_when_the_tenant_has_one(api_client, wired):
    row = _stored(wired, "11777700-0000-4000-8000-000000000c01")[0]
    assert CR.unattended_code_source(row, has_mailbox=True)["source"] == "mailbox"
    off = CR.unattended_code_source(row, has_mailbox=False)
    assert off["source"] is None and "mailbox" in off["why"].lower(), (
        "a tenant with no ingestion mailbox must be TOLD, not silently left without a sign-in")


def test_the_owners_row_today_has_no_unattended_source_and_names_both_doors(api_client, wired):
    row = _stored(wired, "11777700-0000-4000-8000-000000000a01")[0]
    ans = CR.unattended_code_source(row, has_mailbox=True)
    assert ans["source"] is None
    assert "authenticator" in ans["why"].lower() and "mailbox" in ans["why"].lower()


# ── 4. ★ cross-tenant ────────────────────────────────────────────────────────────────────────────
def test_one_tenants_secret_never_answers_another_tenants_login(api_client, wired):
    house = _stored(wired, "house-manual")[0]
    assert CR.unattended_code_source(house, has_mailbox=False)["source"] is None, (
        "the house login was given an unattended source it has nothing of its own for")
    assert "totp_secret" not in house or not house.get("totp_secret")


def test_the_other_tenants_rows_are_not_in_this_tenants_list(api_client, wired):
    assert "house-manual" not in _rows(api_client, ORG_NYLOG)
    assert "11777700-0000-4000-8000-000000000b01" not in _rows(api_client, ORG_HOUSE)
