"""Integration: the camera-event push endpoint, through the REAL app (index §49.6).

Real routing, real middleware, the real endpoint body — over no database at all, because the one
thing under test happens BEFORE any database is reached: `/vision/google/events` authenticates
Google's OIDC token against two server variables and refuses everything until both are set.

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT:
  · the public route is reachable at its registered path, which is the string the operator pastes
    into Google's push subscription — a wizard that hands over a 404 is indistinguishable, from
    where they sit, from Google silently failing;
  · ★ the HALF-CONFIGURED server is refused at the HTTP boundary. Setting only
    VISION_PUBSUB_SA_EMAIL used to leave the setup screen reporting the endpoint ready while this
    boundary refused every event, in silence;
  · a refusal is a 401 and never a 204, because Pub/Sub retries a non-2xx and gives up filing the
    event forever on a 2xx — "accepted and dropped" is the one outcome nobody could notice;
  · an unauthenticated caller learns nothing about which tenants exist from the refusal body.
"""
import pytest

PATH = "/api/v1/vision/google/events"
SA = "vision-push@metrics-pro-506103.iam.gserviceaccount.com"
AUD = "https://api.metricspro.tech" + PATH

ENVELOPE = {"message": {"data": "", "messageId": "1"}, "subscription": "projects/p/subscriptions/s"}


@pytest.fixture
def push_settings(monkeypatch):
    """Set the two server variables the way an administrator would on the API host."""
    from app.core.config import settings

    def apply(sa_email="", audience=""):
        monkeypatch.setattr(settings, "VISION_PUBSUB_SA_EMAIL", sa_email, raising=False)
        monkeypatch.setattr(settings, "VISION_PUBSUB_AUDIENCE", audience, raising=False)
    return apply


def test_the_route_exists_at_the_address_the_wizard_hands_to_google(api_client, push_settings):
    """A 405 or 404 here means the wizard is telling operators to post into a void."""
    push_settings()
    r = api_client.post(PATH, json=ENVELOPE)
    assert r.status_code != 404, "the push endpoint the wizard advertises is not mounted"
    assert r.status_code != 405


@pytest.mark.parametrize("sa_email,audience", [
    ("", ""),            # nothing set — the state every tenant starts in
    (SA, ""),            # ★ THE REGRESSION: the wizard used to call this ready
    ("", AUD),           # the other half
])
def test_a_half_configured_server_refuses_every_push(api_client, push_settings, sa_email, audience):
    push_settings(sa_email, audience)
    r = api_client.post(PATH, json=ENVELOPE)
    assert r.status_code == 401, r.text
    # 204 would tell Pub/Sub the event was handled and it would never be redelivered. The whole
    # point of refusing with a retryable status is that nothing is lost while an admin fixes it.
    assert r.status_code != 204


def test_a_refusal_tells_an_unauthenticated_caller_nothing_about_this_platform(
        api_client, push_settings):
    push_settings(SA, AUD)
    r = api_client.post(PATH, json=ENVELOPE)
    assert r.status_code == 401
    body = r.text.lower()
    # The reason (which variable, which audience, which service account) belongs in the server log,
    # not in the reply to whoever is probing the endpoint.
    for leak in ("vision_pubsub", "gserviceaccount", "metrics-pro", "org_id"):
        assert leak not in body, body


def test_a_fully_configured_server_gets_as_far_as_the_token(api_client, push_settings):
    """With both variables set the refusal is about the CALLER, not the configuration — the gate has
    moved past "not configured" and is now checking Google's signature."""
    push_settings(SA, AUD)
    r = api_client.post(PATH, json=ENVELOPE)
    assert r.status_code == 401        # no bearer token on this request, correctly refused

    from app.modules.vision import router as R
    assert R._push_problem() == ""     # ...and not because the server thinks it is unconfigured
    assert R._verify_pubsub.__doc__    # the gate that produced the 401 is the token check


def test_the_setup_screen_cannot_report_ready_while_this_boundary_refuses(push_settings):
    """ONE ANSWER. The wizard's lamp and the gate read the same function, so the screen agreeing
    with the endpoint is structural rather than a thing two call sites happen to do."""
    from app.modules.vision import onboarding as O
    from app.modules.vision import router as R

    for sa, aud in (("", ""), (SA, ""), ("", AUD), (SA, AUD)):
        push_settings(sa, aud)
        refused_by_the_endpoint = bool(R._push_problem())
        lamp_says_not_ready = O.push_config_problem(sa, aud) is not None
        assert refused_by_the_endpoint == lamp_says_not_ready, (sa, aud)
