"""Unit: "is the camera-event push endpoint configured" has ONE answer (index §49.6).

THE DEFECT THESE REPRODUCE (2026-11-30). The question had two answers that disagreed:

  · `router._verify_pubsub` refused a push unless BOTH `VISION_PUBSUB_SA_EMAIL` and
    `VISION_PUBSUB_AUDIENCE` were set — correctly, since verifying Google's OIDC token needs both;
  · the setup wizard's readiness lamp was `bool(SA_EMAIL or AUDIENCE)`.

Set one of the two and the setup screen reported the push endpoint ready while every camera event
was refused. A refused push is silent on purpose (Google retries into the void; no console marks
anything red), so the only symptom was a busy-hours chart that stayed empty — and the wizard's own
prose made that the DOCUMENTED path, because it described the audience as optional.

So these tests assert the two things that make it one answer: the pure judgement itself, and that
the wizard's prose cannot go back to calling the audience optional.
"""
import pytest

from app.modules.vision import onboarding as O

SA = "vision-push@metrics-pro-506103.iam.gserviceaccount.com"
AUD = "https://api.metricspro.tech/api/v1/vision/google/events"


def test_both_set_is_the_only_configured_state():
    assert O.push_config_problem(SA, AUD) is None


@pytest.mark.parametrize("sa,aud,missing", [
    ("", "", (O.PUSH_SA_VAR, O.PUSH_AUDIENCE_VAR)),
    (SA, "", (O.PUSH_AUDIENCE_VAR,)),
    ("", AUD, (O.PUSH_SA_VAR,)),
    ("   ", "   ", (O.PUSH_SA_VAR, O.PUSH_AUDIENCE_VAR)),
])
def test_one_variable_is_not_configured_and_the_message_names_the_missing_one(sa, aud, missing):
    """THE REGRESSION. `SA or AUDIENCE` called every one of these ready."""
    problem = O.push_config_problem(sa, aud)
    assert problem, (sa, aud)
    for name in missing:
        assert name in problem
    # Naming the variable that IS set would send an administrator to re-check the wrong one.
    for name in (O.PUSH_SA_VAR, O.PUSH_AUDIENCE_VAR):
        if name not in missing:
            assert name not in problem


def test_a_refusal_says_both_are_required():
    """Half-configured is the trap; "not configured" alone invites setting one and waiting."""
    assert "BOTH" in O.push_config_problem("", "")


def test_the_value_pasted_into_the_wrong_box_is_named_rather_than_accepted():
    """The two values are both long strings, pasted minutes apart, and swapping them is quiet."""
    problem = O.push_config_problem(AUD, AUD)
    assert problem and O.PUSH_SA_VAR in problem
    assert O.GCP_SERVICE_ACCOUNTS in problem   # where to go and get the right one


def test_an_audience_that_cannot_match_byte_for_byte_is_refused():
    assert O.push_config_problem(SA, "two words") is not None
    assert O.push_config_problem(SA + " ", "  " + AUD) is None   # surrounding space is not a value


def test_no_refusal_echoes_a_configured_value_back():
    assert SA not in (O.push_config_problem(SA, "") or "")


def test_the_judgement_is_pure_so_a_caller_cannot_answer_from_one_variable():
    """It takes both values as REQUIRED arguments. A function that read the environment itself could
    be called from a caller that only knows about one of the two, which is how this started."""
    with pytest.raises(TypeError):
        O.push_config_problem(SA)        # type: ignore[call-arg]


class TestTheWizardStepThatSetsThem:
    """The step an administrator follows. Its content is what makes the setup finishable at all."""

    def setup_method(self):
        self.ctx = O.context(api_base="https://api.metricspro.tech", sa_email=SA)
        self.kit = O.field_kit("server_setting", self.ctx)

    def test_the_step_exists_and_is_observed_rather_than_acknowledged(self):
        assert self.kit, O.STEP_KEYS
        # An administrator's tick is not a deployed variable. The step reads the running server.
        assert self.kit["verify"] == "probe"

    def test_it_names_both_variables_and_both_consoles(self):
        text = " ".join([self.kit["title"], self.kit["why"], self.kit["gotcha"]]
                        + list(self.kit["body"])
                        + [c["label"] for c in self.kit["copy"]]
                        + [c["value"] for c in self.kit["copy"]])
        assert O.PUSH_SA_VAR in text and O.PUSH_AUDIENCE_VAR in text
        assert O.RAILWAY_DASHBOARD in text          # where they are set
        assert O.GCP_SERVICE_ACCOUNTS in text       # where the service-account email is found
        assert "eploy" in text                      # the step people skip

    def test_it_hands_over_the_endpoint_url_as_the_audience(self):
        """Google signs the token for the push endpoint when the Audience box is left blank, so the
        wizard hands over one string instead of asking the operator to keep two in step."""
        assert any(c["value"].endswith(O.PUSH_PATH) for c in self.kit["copy"]), self.kit["copy"]

    def test_it_comes_after_the_subscription_and_before_the_walk_test(self):
        assert (O.STEP_KEYS.index("push_subscription")
                < O.STEP_KEYS.index("server_setting")
                < O.STEP_KEYS.index("walk_test"))

    def test_the_subscription_step_no_longer_calls_the_audience_optional(self):
        """The prose that produced the half-configured state."""
        body = " ".join(O._BY_KEY["push_subscription"]["body"])
        assert "unless you have a reason not to" not in body
        assert "server_setting" in body   # it hands the administrator's work to the step that owns it
