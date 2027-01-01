"""THE ONE HOME for "WHICH MODEL ANSWERS THIS PURPOSE" (index §CORE-123).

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

★ WHY THREE TIERS AND NOT TWO, WHEN TWO OF THEM POINT AT ONE MODEL TODAY. ★
Because the saving and the risk are not distributed the same way. `account_narrative` alone was 98%
of the bill; the six photo and document readers together were 0.7%. Folding the readers in with the
write-up would have bought a dollar a month in exchange for an unmeasured change to how a bank
deposit amount and a package reference are read — and the owner asked to move what is NOT REQUIRED
to be on the stronger model, which is a question about each job, not a blanket discount. So the
readers get a pin of their own, set to where they already were, and it moves when somebody measures
it rather than when somebody edits six files.

★ WHY A TIER AND NOT A MODEL PER PURPOSE. ★
A model id goes stale — `claude-opus-4-8`, `claude-opus-5`, `claude-opus-5-5` were all pinned in
this repository at once, in three files, because three authors each picked the current one on the
day they wrote. A purpose does not change when a model ships; its KIND of work does not change
either. So a purpose declares the kind of work it is and the house pins one model per kind:

  JUDGMENT  open-ended reasoning whose wrong answer costs a decision — a tool-using assistant that
            picks which report to read, a triage that says what broke in production.
  TRANSCRIPTION
            reading a FIGURE OR AN IDENTIFIER off a photograph or a document, where a misread is a
            wrong bank amount or a lost package rather than a clumsy sentence. Every photo and
            document reader. It is pinned to the SAME model as judgment today, and that is the
            point of giving it a pin of its own: these six call sites are 0.7% of the AI bill
            (measured, §CORE-121), so moving them saves about a dollar a month and cannot justify
            an UNMEASURED change. The tier exists so that the day somebody compares the two models
            on real slips, labels and invoices, the move is one pin and not six edits.
  ROUTINE   short summary and prose about figures that are ALREADY FINAL — the model is describing
            arithmetic somebody else did, and a human reads the result. The P&L write-up that was
            98% of the bill (§CORE-121), the credit-memo note and the helpdesk reply.

This is RULE TWO's house default doing exactly what it is for: a POLICY (which model, a rate, a
window, a switch) is a house default with a per-org/per-purpose override. It is NOT the banned kind
of default — the 2026-10-30 directive bans a default that is really one tenant's VOCABULARY, and a
model id is nobody's vocabulary. No tenant declares it and no tenant's words reach it.

★ PRECEDENCE, AND WHY A BLANK IS NOT AN OVERRIDE. ★
`AI_MODEL_<PURPOSE>` wins over the tier pin, for a purpose that genuinely needs its own model
(today: `AI_MODEL_DATA_QA`). It must be DECLARED as a settings field — this settings model forbids
extra fields, so an undeclared `AI_MODEL_SOMETHING` is silently absent and an override that "works
by setting an environment variable" would have worked for nothing. A written-but-unwired mechanism
is the defect index §19.18 names three times over, so the override is a typed, declared field and
adding one is a visible line rather than an invisible convention. A blank, whitespace or absent
value is NOT an override — an unset environment variable reads as `""` through pydantic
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
TRANSCRIPTION = "transcription"
ROUTINE = "routine"

# Tier -> the settings attribute that pins its model. The ONLY place in the platform that names a
# model-pin setting; a call site names its PURPOSE and nothing else.
TIERS = {
    JUDGMENT: "AI_MODEL_JUDGMENT",
    TRANSCRIPTION: "AI_MODEL_TRANSCRIPTION",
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
