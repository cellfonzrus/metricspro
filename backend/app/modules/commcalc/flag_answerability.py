"""CAN THIS COMPANY'S OWN RECORDS ANSWER THIS CHECK AT ALL — one home, dereferenced, never copied.

OWNER DIRECTIVE 2026-10-30, the sentence this module exists to make unavoidable: *"Nothing declared
means nothing identified, and the surface says so"* — never a silent fall back to another tenant's
words, and never a zero where the honest answer is "this company's records cannot answer".

THE CLASS, NAMED RATHER THAN THE INSTANCE
─────────────────────────────────────────
`residual_gap` (§COMMCALC-131) was the first detector to carry this property: it declared, per feed
family, whether a trailing residual can be attributed to ONE phone line, answered False for an
unknown family (the §66 allowlist posture), and published a SENTENCE a manager reads instead of a
zero. The general fact is not "which residual feeds answer"; it is **a detector that cannot answer
for a company must say so in words, and whether it can answer is a property of that company's own
DECLARATIONS, not of the code**. The second detector in this family (§COMMCALC-134, the bill payment
a store remitted that the settlement report never carried) asks a completely different question of
completely different records and needs the identical property. Writing it twice is the copied fact
this house forbids — and the copy would drift exactly where drift is invisible, because both copies
produce a plausible-looking zero when they rot.

So the mechanism lives HERE, once, and both detectors dereference it:

  `declare(shapes)`     validates and returns a shape table. Every entry states `answers` (bool) and
                        a `label`; an entry that CANNOT answer must also carry a `reason` written for
                        a manager — no table or column names (index §19.38). A missing reason is a
                        ValueError at import time, because a shape that cannot answer and cannot say
                        why is the silent zero wearing a declaration's clothes.
  `answers(shapes, k)`  can this shape answer? An UNKNOWN shape answers False — a shape this version
                        has never heard of must not be treated as able to answer, because the cost of
                        being wrong is a whole company told it has no findings.
  `note(shapes, k)`     the sentence a surface prints. Never empty for a shape that cannot answer,
                        empty for one that can, and `UNKNOWN_NOTE` for a shape nobody declared.

LOCKED. `harness_billpay_settlement_gap.py` §L fails the build if a detector declares a shape table
of its own instead of dereferencing `declare`, if either detector re-implements the `answers` /
`note` ladder privately, or if a detector that declares shapes is not wired into the area-note
providers — which is the "wrote the registry without wiring the callers" non-fix CLAUDE.md records as
having happened three times here.

RULE TWO. No carrier, tenant, product or store name appears in this file, and none may appear in a
shape table: a shape is a property of a FEED FAMILY or of a DECLARATION, never of a company.

💰 MOVES NO MONEY. Pure, stdlib only, no DB, no clock, no framework import.

Registered in docs/SYSTEM_DATA_FLOW_INDEX.md §COMMCALC-134.
"""
from __future__ import annotations

#: What a surface prints for a shape no version of this code declared. It is deliberately NOT an
#: empty string: an unrecognised shape is an UNANSWERED question, and a clean-looking screen is the
#: one outcome that must be impossible here.
UNKNOWN_NOTE = ("This company's records are in a shape this check does not recognise, so no finding "
                "is raised. That is not a clean result — it is an unanswered question.")

#: The keys every shape entry must carry, and the one it must carry when it cannot answer.
REQUIRED_KEYS = ("answers", "label")
REQUIRED_WHEN_UNANSWERABLE = "reason"


def declare(shapes) -> dict:
    """PURE. Validate and return a shape table. Raises ValueError at import time on a bad entry.

    A detector calls this ONCE, at module scope, so a shape table that cannot say why it cannot
    answer fails the import rather than shipping a silent zero.
    """
    out: dict = {}
    for key, meta in dict(shapes or {}).items():
        k = str(key or "").strip()
        if not k:
            raise ValueError("a shape key may not be blank")
        if not isinstance(meta, dict):
            raise ValueError(f"shape {k!r} must be a mapping")
        for req in REQUIRED_KEYS:
            if req not in meta:
                raise ValueError(f"shape {k!r} must state {req!r}")
        if not str(meta.get("label") or "").strip():
            raise ValueError(f"shape {k!r} must carry a label a manager can read")
        if not meta.get("answers"):
            if not str(meta.get(REQUIRED_WHEN_UNANSWERABLE) or "").strip():
                raise ValueError(
                    f"shape {k!r} cannot answer and must say why in words — a shape that cannot "
                    "answer and cannot explain itself is a silent zero")
        out[k] = dict(meta)
    if not out:
        raise ValueError("a shape table may not be empty")
    return out


def answers(shapes, key) -> bool:
    """PURE. Can this shape answer the detector's question at all? Unknown ⇒ False (allowlist)."""
    return bool(((shapes or {}).get(str(key or "").strip()) or {}).get("answers"))


def note(shapes, key) -> str:
    """PURE. The sentence a surface prints, or '' when the shape can answer."""
    meta = (shapes or {}).get(str(key or "").strip())
    if meta is None:
        return UNKNOWN_NOTE
    if meta.get("answers"):
        return ""
    return str(meta.get(REQUIRED_WHEN_UNANSWERABLE) or "")


def label(shapes, key) -> str:
    """PURE. What this shape IS, in a manager's words. '' for a shape nobody declared."""
    return str(((shapes or {}).get(str(key or "").strip()) or {}).get("label") or "")
