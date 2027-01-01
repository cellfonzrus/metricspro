"""AN AI ANSWER IS BOUGHT ONCE — the one home for "have we already paid for this exact question?"

OWNER DIRECTIVE 2027-01-01: *"need to see where are the 70 summaries and other usages are coming
from so we can limit them and also need to asses where all we are spending extra which can be
avoided"*.

MEASURED THE SAME DAY on `core.ai_call_audit`, which is the whole reason this module exists:

    purpose              calls   input tokens   share of the AI bill
    account_narrative    1,190      6,266,932   98%
    dropoff_label_*         42         45,090   0.7%
    closing_deposit_*       13         62,985   1%

and the hourly shape of those 1,190 calls was the finding:

    00:15 7,884 | 00:16 8,777 | 00:17 7,324
    01:15 7,884 | 01:15 8,777 | 01:17 7,324
    02:15 7,884 | 02:16 8,777 | 02:17 7,324   … for every hour of every day, one tenant

Identical input token counts hour after hour means an IDENTICAL PROMPT: the statement figures had
not moved, only the clock had. The `account-run-due` cron fires every 15 minutes, a recompute that
finds the period stale rebuilds the statements, and each rebuild bought a fresh Claude write-up of
numbers that were byte-identical to the ones already narrated. About $290 a month of the platform's
~$295 was the same three paragraphs, re-bought 24 times a day.

THE CLASS, stated so nobody re-derives it: **an AI answer is a function of its input.** If the bytes
we would send are the bytes we already sent, the answer is already bought and is sitting in the row
we wrote last time. Re-buying it is not caution, it is waste — and it is the waste that exhausted
the platform's monthly spend cap on 28 December and made the drop-off label reader fail for four
days (index §STOREOPS-12.6) for want of $1.25 of capacity.

THIS IS NOT A THROTTLE AND NOT A TTL. Nothing is ever served stale: the key IS the input, so the
moment a single figure moves the digest moves with it and the next answer is bought immediately. A
cap or a schedule would trade freshness for money; this trades nothing.

══ WHY IT LIVES IN `billing/` AND NOT IN THE FINANCE MODULE ══════════════════════════════════════
`billing/ai_meter.record(purpose, model, response)` is already the ONE line every AI call site in the
platform writes when it spends (index §21). "Did we spend?" and "do we need to spend?" are the same
seam asked in the two directions, so they belong in one module, reached the same way, by every call
site — the narrative, the invoice OCR, the deposit-slip reader, the helpdesk assist, the remediation
triage. A copy of this decision inside `account/engine.py` would be exactly the per-feature
patchwork the house rules forbid: the next call site would grow its own.

WHAT THIS MODULE DOES NOT DO. It holds no store. A cache needs somewhere to keep the answer, and the
right place is wherever that call site ALREADY persists its answer — for the narrative that is
`commcalc.account_statements.narrative`, written beside the figures it describes, purged and
rewritten with them, and org-scoped by the read that fetches it. A second store would be a second
home for the same fact. So this module answers the QUESTION and the caller brings its own previous
row.

CROSS-TENANT (owner rule 2026-10-30). The digest is computed over the prompt alone and deliberately
carries no org id, because it is not an authorization: it can only ever be compared against a
`previous` row the CALLER fetched, and every caller fetches that row org-scoped. A tenant's answer
therefore cannot reach another tenant's request, for the same reason its figures cannot. The rule is
asserted from the outside in `tests/integration/test_a_narrative_is_bought_once.py` rather than
assumed here, because "nobody would pass the wrong row" is not a control.
"""
import hashlib

# The sentinel `_narrate` and its siblings store in the model column when no real model answered.
# An answer attributed to it was never bought, so it can never be re-served as one.
DETERMINISTIC = "deterministic"


def digest(prompt):
    """The cache key for ONE outbound prompt: sha256 hex of its exact bytes, or None.

    None for anything with no content to key on — an empty or whitespace-only prompt, or a
    non-string. A caller with no question has no answer waiting, and `reusable_answer` refuses a
    None key, so "I could not compute a key" can never read as "I found a match".

    The prompt's own text is NOT stored anywhere: only this 64-character hex digest travels into the
    snapshot, so a tenant's figures are never persisted a second time in readable form.
    """
    if not isinstance(prompt, str):
        return None
    if not prompt.strip():
        return None
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def reusable_answer(previous, want_digest):
    """`(answer, model)` when the answer we already paid for fits this exact prompt, else None.

    `previous` is the caller's own previously stored row for this subject, as a dict:
        {"digest": <the digest stored with it>, "answer": <text>, "model": <model id>}

    FOUR refusals, each of which has a live reason behind it:

      1. No previous row, or an empty answer — nothing to reuse.
      2. A digest that does not match — the figures moved; buy a fresh answer.
      3. An ABSENT key on either side. A row written before this fix carries no digest, and a prompt
         that could not be keyed carries none either; `None == None` must not become a cache hit.
         This is the class that makes an absence read as an answer (index §STOREOPS-12.6).
      4. An answer the model never gave. On 2026-12-31 the spend cap refused us and the snapshot
         stored `(Narrative unavailable: BadRequestError.)` with model `deterministic`. Reusing THAT
         would freeze one transient refusal into the tenant's books for as long as the figures held
         still — a failure made permanent by the very mechanism meant to save money.

    Never raises: a junk `previous` (a string, a list, None) is a refusal, because this is called
    from inside other people's code and a cache miss must always be the safe answer.
    """
    if not isinstance(previous, dict):
        return None
    if not want_digest or not isinstance(want_digest, str):
        return None
    have = previous.get("digest")
    if not have or not isinstance(have, str) or have != want_digest:
        return None
    answer = previous.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        return None
    model = previous.get("model")
    if not model or str(model) == DETERMINISTIC:
        return None
    return (answer, str(model))
