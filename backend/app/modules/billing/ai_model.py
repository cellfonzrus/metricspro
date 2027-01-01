"""THE ONE HOME for "WHICH MODEL ANSWERS THIS PURPOSE" (index §CORE-122).

OWNER DIRECTIVE 2027-01-01: *"Move what is not required from opus to sonnet to save on the cost"*.

★ THE CLASS, NAMED BEFORE THE FIX. ★
The instance is "the P&L write-up runs on Opus and does not need to". The CLASS is that **which
model answers a purpose had no home at all**. `settings.ACCOUNT_ENGINE_MODEL` — a name that says
"the account engine" — was read verbatim by NINE unrelated call sites: the P&L narrative, the
credit-memo recon note, the agency transfer OCR, both deposit readers, the POS receipt reader, the
drop-off label reader, the helpdesk assistant and the remediation triage. Two further call sites had
grown their OWN answer to the same question (`DATA_QA_MODEL`, `DOC_INTEL_MODEL`), each with its own
Opus pin and its own paragraph of justification. **Three copies of one fact**, which is the duplicate
defect the index rules forbid, and the reason a photo reader silently inherited a model chosen for
accounting prose.

Editing the shared literal to a Sonnet would have moved all nine at once, the remediation triage
included. Editing one call site would have been the per-tenant-style patchwork the owner banned in
the 2026-09-20 directive. So the fact is DECLARED, once, beside the call-site registry that already
names every purpose (`ai_usage.AI_CALL_SITES[*]["tier"]`), and every caller DEREFERENCES it through
`resolve()`. The saving is then a consequence of a declaration rather than of an edit, and moving a
purpose between tiers is a one-word change in one file that the lock can see.

★ WHY A TIER AND NOT A MODEL PER PURPOSE. ★
A model id goes stale — `claude-opus-4-8`, `claude-opus-5`, `claude-opus-5-5` were all pinned in
this repository at once, in three files, because three authors each picked the current one on the
day they wrote. A purpose does not change when a model ships; its KIND of work does not change
either. So a purpose declares the kind of work it is and the house pins one model per kind:

  JUDGMENT  open-ended reasoning whose wrong answer costs a decision — a tool-using assistant that
            picks which report to read, a triage that says what broke in production.
  ROUTINE   transcription, extraction and short summary of figures that are ALREADY FINAL — the
            model is writing down what it sees, not deciding anything. Every photo and document
            reader, and the P&L write-up that was 98% of the bill (§CORE-121).

This is RULE TWO's house default doing exactly what it is for: a POLICY (which model, a rate, a
window, a switch) is a house default with a per-org/per-purpose override. It is NOT the banned kind
of default — the 2026-10-30 directive bans a default that is really one tenant's VOCABULARY, and a
model id is nobody's vocabulary. No tenant declares it and no tenant's words reach it.

★ PRECEDENCE, AND WHY A BLANK IS NOT AN OVERRIDE. ★
`AI_MODEL_<PURPOSE>` (env-settable, per purpose) wins over the tier pin. A blank, whitespace or
absent value is NOT an override — an unset environment variable reads as `""` through pydantic
settings, and letting `""` win would point a call site at no model at all and fail at the provider
rather than here. Same shape as `ai_cache.reusable_answer` refusing an absent key (§CORE-121): a
missing answer must never read as an answer.

An undeclared purpose RAISES. A caller that has not declared its purpose must not be able to spend;
guessing a tier for it is how the OCR readers ended up on an accounting model in the first place.

PURE-ADJACENT: stdlib only plus the registry. The only thing it knows about settings is the NAME of
an attribute, so it takes the settings object as an argument and the tests hand it a double.
"""
from app.modules.billing import ai_usage

JUDGMENT = "judgment"
ROUTINE = "routine"

# Tier -> the settings attribute that pins its model. The ONLY place in the platform that names a
# model-pin setting; a call site names its PURPOSE and nothing else.
TIERS = {
    JUDGMENT: "AI_MODEL_JUDGMENT",
    ROUTINE: "AI_MODEL_ROUTINE",
}


def _pin(settings, attr):
    """A pin is a non-blank string or it is not a pin."""
    value = getattr(settings, attr, None)
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def purpose_attr(purpose):
    """The per-purpose override attribute for `purpose`: AI_MODEL_ACCOUNT_NARRATIVE, etc."""
    return "AI_MODEL_" + str(purpose or "").strip().upper()


def resolve(purpose, *, settings=None):
    """The model id that answers `purpose`. Raises for an undeclared purpose or an unpinned tier."""
    if settings is None:                      # the real settings, imported late so this module
        from app.core.config import settings as settings  # noqa: F811  stays importable DB-free
    tier = ai_usage.tier_for(purpose)
    if not tier:
        raise ValueError(
            "no model tier is declared for AI purpose %r — declare it in "
            "billing/ai_usage.AI_CALL_SITES before spending on it" % (purpose,))
    attr = TIERS.get(tier)
    if not attr:
        raise ValueError("AI purpose %r declares unknown tier %r" % (purpose, tier))
    own = _pin(settings, purpose_attr(purpose))
    if own:
        return own
    pinned = _pin(settings, attr)
    if not pinned:
        raise ValueError(
            "AI tier %r has no model pinned (settings.%s is blank) — a call site must never be "
            "handed an empty model id" % (tier, attr))
    return pinned
