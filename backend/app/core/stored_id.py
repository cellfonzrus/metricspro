"""§CORE-71 — THE ONE HOME for "could this value name a row stored under this key at all".

WHY THIS EXISTS. A gate that refuses by asking the store ("is this caller a member of this channel")
can only answer when the store can be asked. Hand the store an identifier its column cannot hold and
the question never gets put: PostgREST refuses the filter, the client raises, and
`HardeningMiddleware` masks the lot as `500 A system error occurred`. The caller is not let in — it
fails closed — but the GATE DID NOT ANSWER, and a gate whose refusal depends on the store being
reachable is a different gate from the one the in-process harnesses prove.

Measured on production 2026-12-06 by the access probe's blast-radius sweep (§CORE-42): of 186
id-keyed GET operations, 172 answered a confined employee `403` and SIX answered a masked `500`,
in three modules (chat, helpdesk, hr). The discriminator was Postgres' own cast — a uuid-shaped
value got the gate's honest refusal, anything else got the crash.

THE RULE: refuse the identifier's SHAPE before the store is asked, with the SAME refusal an unknown
identifier gets. Same answer on purpose — "malformed" and "not yours" must stay indistinguishable,
or the error code becomes an existence oracle.

Callers ask; nobody re-implements the cast. `harness_stored_id_shape.py` fails the build if a second
copy appears or a caller stops dereferencing this module.
"""
import uuid

#: The key shapes this module can speak for. A caller whose column is TEXT must not ask `uuid`:
#: a text column holds "general" perfectly well, and refusing it here would invent a refusal the
#: store never asked for. Declare the kind, so mis-asking is visible rather than silent.
KINDS = ("uuid",)


def _is_uuid(value) -> bool:
    """Does Postgres' `uuid` type accept this text? Mirrors its parser, minus the `urn:` form that
    `uuid.UUID` takes and Postgres does not."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or ":" in text:
        return False
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]          # Postgres accepts the braced form
    try:
        uuid.UUID(text)
    except Exception:
        return False
    return True


def can_name_a_stored_row(value, kind: str = "uuid") -> bool:
    """True when `value` could name a row stored under a `kind` key — never that such a row EXISTS.

    Total and silent by construction: ANY input, of any type, gets True or False and nothing raises,
    because a gate that throws while deciding whether to refuse is the defect this module closes.
    An unknown `kind` answers False: a shape nobody has declared cannot be vouched for.
    """
    try:
        if kind not in KINDS:
            return False
        return _is_uuid(value)
    except Exception:
        return False


def refuse_if_unstorable(value, detail, *, kind: str = "uuid", status: int = 404) -> None:
    """THE one raiser. Refuse `value` with the SAME answer an unknown identifier gets on this route.

    WHY A SECOND FUNCTION AND NOT TEN PRIVATE ONES. Every module wired before 2026-12-20 invented
    its own raiser — `_stored_or_404`, `_claim_or_404`, `_channel_row` — so wiring the next module
    meant writing the refusal again, and a module was only ever wired on the day an access-probe run
    happened to land on it. Run 355 swept the whole platform from the ADMIN direction and found
    ELEVEN record-keyed reads still crashing in six modules, three weeks after the one home existed.
    A predicate nobody can reach in one line is a predicate the next module will not ask.

    `detail` is the ROUTE'S OWN wording, never a house sentence: the refusal must stay
    indistinguishable from "that id names nothing here", or the message becomes an existence oracle.
    `status` likewise — a route that answers an unknown id 403 must answer this 403.

    Raises `HTTPException(status, detail)`; returns None when the value could name a stored row.
    `can_name_a_stored_row` stays the total, silent predicate for callers that must not raise.
    """
    if not can_name_a_stored_row(value, kind):
        from fastapi import HTTPException       # local: the predicate above must stay import-free
        raise HTTPException(status, detail)
