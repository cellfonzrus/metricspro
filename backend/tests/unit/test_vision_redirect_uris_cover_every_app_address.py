"""Unit: the OAuth redirect URIs cover EVERY address this app is served at (index §49.7).

THE DEFECT THESE REPRODUCE (2026-11-30). Connecting the cameras from the app's customer-facing host
was refused by Google:

    You can't sign in to this app because it doesn't comply with Google's OAuth 2.0 policy.
    If you're the app developer, register the redirect URI in the Google Cloud Console.
    Request details: redirect_uri=https://app.metricspro.tech/vision/settings

Nothing was broken. The OAuth client had been created while the setup wizard was open on the other
address the app is served at, so it carried that host's two URIs — and the wizard built the list it
hands over from the browser's CURRENT origin alone. That is right for whoever creates the client and
wrong for everybody who arrives later on the other host, and Google's message names neither.

The fix is a dereference, not a second list: `redirect_uris` takes the declared app origins as a
REQUIRED argument, and the one declaration is `core.cors_policy.APP_SITE_ORIGINS`.
"""
import inspect

import pytest

from app.core import cors_policy
from app.modules.vision import onboarding as O

HERE = "https://app.metricspro.tech"
OTHER = "https://metricspro-five.vercel.app"


def test_both_declared_addresses_get_both_uris():
    uris = O.redirect_uris(HERE, cors_policy.APP_SITE_ORIGINS)
    for origin in cors_policy.APP_SITE_ORIGINS:
        for path in (O.WIZARD_PATH, O.SETTINGS_PATH):
            assert origin + path in uris, uris
    assert HERE + O.SETTINGS_PATH in uris   # ★ the exact URI Google refused


def test_the_operators_own_origin_comes_first():
    """It is the one they can check against their address bar."""
    assert O.redirect_uris(HERE, [OTHER])[0] == HERE + O.WIZARD_PATH


def test_an_origin_named_twice_is_offered_once():
    uris = O.redirect_uris(HERE, [HERE, OTHER, HERE + "/"])
    assert len(uris) == len(set(uris)) == 4


def test_a_trailing_slash_cannot_produce_a_different_address():
    """'…app//vision/settings' is a different address to Google and refused the same way."""
    for uri in O.redirect_uris("https://a.example/", ["https://b.example/"]):
        assert "//vision" not in uri


def test_nothing_declared_invents_nothing():
    assert O.redirect_uris("", []) == []
    assert O.redirect_uris(None, None) == []


def test_the_declared_origins_are_a_required_argument():
    """NOT a default with hosts behind it. A caller that has not asked where this app is served must
    not be able to answer, because the plausible-looking answer — "just this origin" — is the bug."""
    params = inspect.signature(O.redirect_uris).parameters
    assert [p.name for p in params.values()] == ["app_base", "app_origins"]
    assert all(p.default is inspect.Parameter.empty for p in params.values())


def test_the_marketing_hosts_are_not_offered():
    """The apex and www serve the marketing site: no app page, no OAuth redirect."""
    uris = O.redirect_uris(HERE, cors_policy.APP_SITE_ORIGINS)
    assert not [u for u in uris if "www.metricspro.tech" in u or u.startswith("https://metricspro.tech")]


def test_localhost_is_not_an_address_this_app_is_served_at():
    """It is in the CORS defaults because a developer's machine calls the API; it is not a host the
    product is served from, and an operator pasting it into Google would be pasting noise."""
    assert not [o for o in cors_policy.APP_SITE_ORIGINS if "localhost" in o or "127.0.0.1" in o]
    assert set(cors_policy.APP_SITE_ORIGINS) <= set(cors_policy.DEFAULT_ORIGINS)


class TestWhatTheOperatorSees:
    def test_the_step_lists_one_entry_per_uri_and_counts_them_honestly(self):
        ctx = O.context(app_base=HERE, app_origins=cors_policy.APP_SITE_ORIGINS)
        copy = O.field_kit("oauth_client", ctx)["copy"]
        assert len(copy) == 4
        # "1 of 2" could not grow a third address, and the day the app gained a second host that is
        # exactly what went wrong.
        assert all("of 4)" in c["label"] for c in copy), [c["label"] for c in copy]

    def test_it_tells_the_operator_to_paste_every_one(self):
        body = " ".join(O._BY_KEY["oauth_client"]["body"])
        assert "EVERY address" in body

    def test_the_trap_quotes_what_google_actually_says(self):
        """An operator searching for the words on their screen has to land on this step."""
        assert "OAuth 2.0 policy" in O._BY_KEY["oauth_client"]["gotcha"]

    def test_a_half_filled_wizard_still_shows_the_shape(self):
        copy = O.field_kit("oauth_client", O.context())["copy"]
        assert len(copy) == 2
        assert all(c["value"].strip() for c in copy)   # a placeholder, never a blank

    @pytest.mark.parametrize("path", [O.WIZARD_PATH, O.SETTINGS_PATH])
    def test_both_app_pages_that_google_returns_to_are_covered(self, path):
        uris = O.redirect_uris(HERE, cors_policy.APP_SITE_ORIGINS)
        assert [u for u in uris if u.endswith(path)]
