"""A stranded drop-off package → a reference the store can scan again.

THE JOB. A customer brings a return; the store's printer produces a carrier label; the package is
consolidated later by scanning that label's reference barcode. When the barcode will not scan the
package stays in the back room and is never sent back. The reference itself is not lost — it is
printed on the label — so the platform reads it and prints a fresh barcode.

THE DECISION THIS FILE OWNS: what did we read, how sure are we, and what must a person check before
anything is printed. Everything else is somebody else's home:

  • core/code128.py              — what a barcode IS (the symbol table, encode and decode).
  • storeops/dropoff_photo.py    — finding bars in a photograph and measuring them.
  • this file                    — which string on a label is THE REFERENCE, and how much to trust it.

A TENANT'S LABELS ARE A TENANT'S VOCABULARY (owner directive 2026-10-30, CLAUDE.md "Every feature is
for EVERY tenant"). "Amazon prints RED, GREEN and BLUE labels and its reference looks like
D·······RRMA" is one tenant's observation of one vendor's paperwork — not a house fact. So the
profiles are a REQUIRED argument here, never a default with one tenant's words behind them, and an
organisation that has declared nothing is told it has declared nothing:

    read_reference(text, profiles=[])  ->  identified False, reason "no_label_types_declared"

never a silent fall back to the first tenant's patterns. Zero looks like an answer, which is exactly
why that class of defect hides (index §COMMCALC-49.10).

THE ONE THING THAT IS NOT A DECLARATION: decoding the bars. Code 128 is a published symbology with
its own check symbol, so a decoded barcode is self-verifying and tenant-neutral — it is a POLICY,
and a house default is right for a policy.

BUT A DECODE IS A FACT ABOUT THE BARS, NOT ABOUT THE PACKAGE (measured 2026-11-29, index
§STOREOPS-12.4). This file used to read "the bars checked out" as "this is the reference", and a
real customer drop-off disproved it: instead of the carrier label, the package carried **The UPS
Store's own Drop-Off Package Receipt**, which prints the Amazon reference as text
(`TRACKING/REFERENCE  D2N0RfHYRRMA`) and carries a barcode of its OWN — the iShip receipt id
`EEB53D0B28464DF98B378A3D7DE37CE8`. Decoding those bars is correct and tells you nothing about the
return. The old order handed that id back as the reference with `confirm_required: False`, i.e.
printed a fresh barcode, with full confidence, for a string no system is holding the package under.

So the question splits in two, and only the FIRST half is published policy:

  · what do these bars say?      — Code 128 answers it, self-verifying, no declaration needed.
  · is that this package's ref?  — only the tenant's declared label types can answer that.

`decode_carries_the_reference` is the one home for the second half, and the ranking follows from
it: a decode that MATCHES a declaration wins outright (a fact in the right shape); otherwise a
printed reference that matches a declaration is preferred over bars that match nothing; and an
unmatched decode is still returned — never discarded, it may be all there is — but it is handed
over for a person to look at, with the reason named. Nothing is thrown away; what changes is which
reading the screen leads with and whether it asks for eyes.

WHY A TEXT READ IS ALWAYS CONFIRMED BY A HUMAN. These references are mixed case and the characters
that matter most are the ones a camera blurs together: 1/l/I and 0/O and 5/S. Getting one wrong
produces a barcode that scans perfectly into the wrong record, which is worse than the package
sitting on the shelf. So a text read is returned with `confirm_required` true and the ambiguous
positions named, and the screen makes the person look at them.
"""
from __future__ import annotations

from app.core import upload_format as _fmt

import re
from typing import Any, Iterable

# Characters a camera genuinely confuses, with what each might be instead. Used to ASK a person,
# never to silently substitute: an automatic correction here would be the platform guessing at a
# reference number, which is the one thing this feature must not do.
# A GLYPH ALIAS IS NOT A LOOK-ALIKE, and the difference decides whether substituting is honest.
#
#   · A look-alike is TWO DIFFERENT CHARACTERS a camera blurs together (`0` and `O`). Choosing
#     between them is guessing at somebody's reference number, so this file never does it — see
#     LOOKALIKES below, which exists to ASK.
#   · A glyph alias is ONE CHARACTER DRAWN DIFFERENTLY by a font. `Ø` in a receipt printer's
#     typeface is a slashed ZERO, not the Danish letter; `‐ ‑ ‒ – —` are all a hyphen. There is no
#     second candidate to choose between, so normalising is reading the character, not guessing it.
#
# Measured: The UPS Store's drop-off receipt prints its reference `D2NØRfHYRRMA`. Without this the
# reader matched NOTHING on a receipt whose reference was perfectly legible (§STOREOPS-12.4).
# Every normalisation is reported on the candidate so the screen can show what was re-read.
GLYPH_ALIASES: dict[str, str] = {
    "\u00d8": "0", "\u00f8": "0",          # Ø ø  slashed zero — the receipt-printer convention
    "\u2010": "-", "\u2011": "-", "\u2012": "-",   # ‐ ‑ ‒
    "\u2013": "-", "\u2014": "-", "\u2015": "-",   # – — ―
    "\u00a0": " ",                          # a non-breaking space is a space
}


def normalize_glyphs(text: str) -> str:
    """Re-draw a font's glyphs as the characters they ARE. Pure; never chooses between look-alikes."""
    out = text or ""
    for bad, good in GLYPH_ALIASES.items():
        if bad in out:
            out = out.replace(bad, good)
    return out


LOOKALIKES: dict[str, str] = {
    "0": "O", "O": "0", "1": "lI", "l": "1I", "I": "1l", "5": "S", "S": "5",
    "8": "B", "B": "8", "2": "Z", "Z": "2", "6": "G", "G": "6",
}

# How much of a photo's text the reader is allowed to consider. A label carries a tracking number, a
# postcode, a description and an address; every one of them is a string of characters that could
# pass a loose pattern, which is why a profile's pattern is anchored (see `_compiled`).
MAX_TEXT = 8000


class ProfileError(ValueError):
    """A declared label type that cannot be used, named rather than skipped — a tenant whose
    declaration is broken must hear that, not quietly get no reading."""


def _compiled(profile: dict) -> re.Pattern:
    """A declared profile's `reference_pattern` → a compiled, ANCHORED regular expression.

    Anchored at both ends on purpose: an unanchored `D.{7}RRMA` matches inside a longer string, so a
    smudge that turns one character into two would still "match" and hand back a truncated
    reference. A reference either looks exactly like what the tenant declared or it is not one.
    """
    pat = (profile or {}).get("reference_pattern")
    if not isinstance(pat, str) or not pat.strip():
        raise ProfileError(f"label type {profile.get('label_name')!r} declares no reference pattern")
    try:
        return re.compile(rf"\A(?:{pat.strip()})\Z")
    except re.error as e:
        raise ProfileError(
            f"label type {profile.get('label_name')!r} has an unusable reference pattern ({e})")


def ambiguous_positions(reference: str) -> list[dict]:
    """Every character of `reference` a photograph could have got wrong, with the alternatives.

    Returned so the SCREEN can point at them. The platform does not choose between `1` and `l`; the
    person holding the package does, by looking at the label.
    """
    out: list[dict] = []
    for i, ch in enumerate(reference or ""):
        if ch in LOOKALIKES:
            out.append({"index": i, "char": ch, "could_be": list(LOOKALIKES[ch])})
    return out


def matches_any(reference: str, profiles: Iterable[dict]) -> dict | None:
    """The first declared label type whose pattern the reference fits, or None.

    None is a real answer: it means this organisation has not declared a label type that looks like
    this, which is a thing the store should see rather than a reason to accept the string anyway.
    """
    for p in profiles or []:
        if _compiled(p).match(reference or ""):
            return p
    return None


def read_reference(text: str, profiles: list[dict]) -> dict:
    """Text read off a label photo → the candidate references the ORG's own declarations recognise.

    `profiles` is required and is not defaulted. An organisation that has declared no label types
    gets `identified: False` with the reason said out loud — never another tenant's patterns.
    """
    if profiles is None:
        raise TypeError("read_reference needs the organisation's declared label types")
    if not profiles:
        return {"identified": False, "reason": "no_label_types_declared", "candidates": []}
    raw_body = (text or "")[:MAX_TEXT]
    # A font's glyphs are re-drawn as the characters they are BEFORE matching. Not a look-alike
    # guess: see GLYPH_ALIASES. What changed is reported per candidate, never hidden.
    body = normalize_glyphs(raw_body)
    # SEARCHED, not tokenised. An earlier version split the text on every non-alphanumeric character
    # and tested the pieces — which silently refused every reference containing a hyphen or a slash,
    # i.e. one of the two tenant shapes this was written for. The declaration says what a reference
    # looks like; the reader must not also decide which characters a reference may contain. What it
    # DOES impose is a boundary: a match must not continue into a longer alphanumeric run, so a
    # smudge that lengthens a reference cannot have a valid-looking prefix pulled out of it.
    seen: set[str] = set()
    candidates: list[dict] = []
    for profile in profiles:
        pattern = (profile.get("reference_pattern") or "").strip()
        _compiled(profile)                      # a broken declaration is named here, not skipped
        try:
            scanner = re.compile(rf"(?<![A-Za-z0-9])(?:{pattern})(?![A-Za-z0-9])")
        except re.error as e:                   # unreachable via _compiled, kept honest anyway
            raise ProfileError(f"label type {profile.get('label_name')!r} cannot be searched ({e})")
        for m in scanner.finditer(body):
            tok = m.group(0)
            if tok in seen:
                continue
            seen.add(tok)
            # Which characters in THIS token were re-drawn from a glyph alias, so the screen can
            # say "read Ø as 0" rather than silently presenting a character nobody printed.
            span = raw_body[m.start():m.end()]
            redrawn = [{"index": i, "printed": a, "read_as": b}
                       for i, (a, b) in enumerate(zip(span, tok)) if a != b] if len(span) == len(tok) else []
            candidates.append({
                "reference": tok,
                "label_name": profile.get("label_name"),
                "profile_id": profile.get("id"),
                "ambiguous": ambiguous_positions(tok),
                "redrawn": redrawn,
            })
    if not candidates:
        return {"identified": False, "reason": "no_reference_matched_a_declared_label_type",
                "candidates": []}
    return {"identified": True, "candidates": candidates}


def decode_carries_the_reference(decoded: str, profiles: Iterable[dict]) -> bool:
    """Do these decoded bars carry THIS package's reference? THE one home for that question.

    Decoding is published policy and needs no declaration; deciding that the decoded string is the
    reference a store will look this package up by is the tenant's declaration's call, because a
    page can carry a barcode that belongs to the PAPER rather than to the return — a drop-off
    receipt's own iShip id is exactly that (§STOREOPS-12.4).

    False is not "ignore this decode". It means: do not lead with it unconfirmed. Every caller
    still returns the decoded string, because for a tenant that has declared nothing it may be the
    only reading there is.
    """
    return bool((decoded or "").strip()) and matches_any(decoded, profiles or []) is not None


def _why_unmatched(profiles: Iterable[dict]) -> str:
    """Why an otherwise-good decode is being handed over for a person to look at."""
    return ("no_label_types_declared" if not list(profiles or [])
            else "decoded_code_matches_no_declared_label_type")


def resolve_reading(*, barcode: dict | None, text: str, profiles: list[dict]) -> dict:
    """Everything known about one photo → ONE answer the screen can act on.

    The order is the point. A DECODED barcode wins, because Code 128's check symbol makes it a fact
    and because it needs no declaration — so a tenant that has declared nothing can still rescue a
    package whose bars are merely too faint for a hand scanner. A text read is only ever a
    suggestion, and says so.

    Returns {source, reference, label_name, confirm_required, ambiguous, candidates, reason}.
    `source` is "barcode", "text" or None; `reference` is None whenever source is None. Nothing here
    ever returns a reference it is not prepared to name the provenance of.
    """
    decoded = ((barcode or {}).get("best") or "").strip()
    hit = matches_any(decoded, profiles or []) if decoded else None

    # 1. BARS THAT MATCH A DECLARATION. A check-verified fact in the shape this organisation says
    #    its references take — the strongest reading there is, and the only one printed unasked.
    if decoded and hit is not None:
        return {
            "source": "barcode", "reference": decoded,
            "label_name": hit.get("label_name"), "profile_id": hit.get("id"),
            "matched_declaration": True, "confirm_required": False,
            "ambiguous": [], "candidates": [], "other_codes": [], "reason": None,
        }

    read = read_reference(text, profiles if profiles is not None else [])

    # 2. A PRINTED REFERENCE THAT MATCHES A DECLARATION beats bars that match nothing. This is the
    #    drop-off-receipt case: the page's own barcode decodes perfectly and is not the return.
    if read.get("identified"):
        first = read["candidates"][0]
        return {
            "source": "text", "reference": first["reference"],
            "label_name": first.get("label_name"), "profile_id": first.get("profile_id"),
            "matched_declaration": True,
            # ALWAYS true for a text read, even when nothing looks ambiguous: the model read a
            # photograph, and the cost of a wrong reference is a package sent to the wrong vendor.
            "confirm_required": True,
            "ambiguous": first.get("ambiguous") or [],
            "redrawn": first.get("redrawn") or [],
            "candidates": read["candidates"],
            # The decode is NOT discarded — it is reported as what else is printed on this page, so
            # a person can see the platform read the bars and chose the declared reference over them.
            "other_codes": [decoded] if decoded else [],
            "reason": None,
        }

    # 3. BARS THAT MATCH NOTHING DECLARED, and no declared text to prefer. Still returned — for a
    #    tenant that has declared nothing it is the only reading there is, and a stranded package
    #    is the thing being fixed — but handed over for a person to look at, with the reason said.
    if decoded:
        return {
            "source": "barcode", "reference": decoded,
            "label_name": None, "profile_id": None,
            "matched_declaration": False, "confirm_required": True,
            "ambiguous": [], "candidates": [], "other_codes": [],
            "reason": _why_unmatched(profiles),
        }

    return {"source": None, "reference": None, "label_name": None, "profile_id": None,
            "matched_declaration": False, "confirm_required": True, "ambiguous": [],
            "candidates": [], "other_codes": [], "reason": read.get("reason")}


def resolve_readings(*, barcode: dict | None, text: str, profiles: list[dict]) -> list[dict]:
    """EVERY reference one photo yields, each with its own provenance — the bulk form of
    `resolve_reading`.

    Owner 2026-11-18: *"the screen should be able to read the picture as I sent not one by one and
    create bar codes in bulk"*. A back room holds a shelf of stranded packages, and photographing
    them one at a time is the reason a tool stops being used.

    The order is the same as the single form and for the same reason: decoded bars first, because
    each is check-verified in its own right, and a photo that yields three decodes yields three
    facts. Only when NO bars decoded does the printed text get a say, and then every candidate the
    organisation's own declarations recognise is returned — a screenshot of a consolidation list is
    a photo with twenty references on it.

    Returns [] when nothing was found; the caller reports that per photo rather than folding it into
    a total, because "that one did not read" is the thing a person needs to act on.
    """
    out: list[dict] = []
    seen: set[str] = set()
    decoded = list((barcode or {}).get("references") or [])
    best = ((barcode or {}).get("best") or "").strip()
    if best and best not in decoded:
        decoded.insert(0, best)

    # 1. Decodes that match a declaration — each a check-verified fact in the declared shape.
    unmatched: list[str] = []
    for ref in decoded:
        if not ref or ref in seen:
            continue
        seen.add(ref)
        hit = matches_any(ref, profiles or [])
        if hit is None:
            unmatched.append(ref)        # kept, ranked below the printed text — see §STOREOPS-12.4
            continue
        out.append({"source": "barcode", "reference": ref, "label_name": hit.get("label_name"),
                    "profile_id": hit.get("id"), "matched_declaration": True,
                    "confirm_required": False, "ambiguous": [], "reason": None})
    if out:
        return out

    # 2. Printed references this organisation recognises, preferred over bars that match nothing.
    read = read_reference(text, profiles if profiles is not None else [])
    for c in read.get("candidates") or []:
        if c["reference"] in seen:
            continue
        seen.add(c["reference"])
        out.append({"source": "text", "reference": c["reference"], "label_name": c.get("label_name"),
                    "profile_id": c.get("profile_id"), "matched_declaration": True,
                    "confirm_required": True, "ambiguous": c.get("ambiguous") or [],
                    "redrawn": c.get("redrawn") or [], "reason": None})
    if out:
        return out

    # 3. Nothing declared matched anything. An unmatched decode is still a reading — returned for a
    #    person to look at rather than dropped, which would stand a package back on the shelf.
    for ref in unmatched:
        out.append({"source": "barcode", "reference": ref, "label_name": None, "profile_id": None,
                    "matched_declaration": False, "confirm_required": True, "ambiguous": [],
                    "reason": _why_unmatched(profiles)})
    return out


# ── What the vision model is asked ───────────────────────────────────────────────────────────────
# Deliberately NOT "find the RMA". The model is asked to TRANSCRIBE, and this module decides what
# counts as a reference using the tenant's declarations. A prompt that names one tenant's field
# ("RMA") would be that tenant's vocabulary smuggled into shared code — RULE TWO — and would read
# nothing on a label that calls it something else.
TRANSCRIBE_PROMPT = (
    "This is a photo of a parcel/return shipping label. Transcribe EVERY line of printed text you "
    "can see, exactly as printed, one line per line, preserving upper and lower case precisely. "
    "Do not interpret, translate, correct or re-order anything. If a character is unclear, "
    "transcribe your best reading of it. Return ONLY the transcribed text, no prose, no code fences."
)


def transcribe_label(raw: bytes, ext: str, *, model: str, timeout_s: float, max_retries: int,
                     api_key: str) -> tuple[str, dict]:
    """Photo bytes → (transcribed text, meta). NEVER raises, and never returns a partial guess as
    text: a failure comes back as ("", {"error"/"skipped": …}) so the caller falls to manual entry
    with the reason visible rather than to an empty-looking label.

    Capped timeout and retries are arguments, not defaults invented here: the platform already
    learned (closing/ai_limits.py) that an uncapped vision call pins a worker thread for half an
    hour and that every store uploads inside the same hour.
    """
    if not api_key or not raw:
        return "", {"skipped": "no_vision_key"}
    # WHAT THESE BYTES ARE, asked of the one home that sniffs them (`core/upload_format`), never
    # guessed from the file's name. This line used to read
    #     media = "image/png" if str(ext).lower() == "png" else "image/jpeg"
    # so a phone photograph saved as HEIC — or any JPEG a phone named `.png` — was sent DECLARED AS
    # SOMETHING IT IS NOT, and the provider refused the request before reading it. That is why the
    # text read failed on every photograph while the trail said only `BadRequestError`
    # (index §CORE-20.10, 2026-11-29). `ext` is now read only to word a message, as the house rule
    # for this question has always required.
    media = _fmt.vision_media_type(raw)
    if not media:
        detected = _fmt.sniff(raw) or (str(ext).lower().strip(".") or None)
        return "", {"skipped": "unsupported_photo_format",
                    "refused_because": _fmt.vision_refusal_sentence(detected),
                    "detected_format": detected}
    if _fmt.vision_too_large(len(raw)):
        # The provider's published ceiling, refused HERE rather than spending a round trip to be
        # told. Not a dead end: the bars were already tried locally, and the screen's own copy
        # offers typing the reference in.
        return "", {"skipped": "photo_too_large_to_read",
                    "refused_because": ("This photo is too large to read text from "
                                        f"({len(raw) // (1024 * 1024)} MB). Type the reference in "
                                        "by hand, or take the photo closer in.")}
    try:
        from anthropic import Anthropic
        cli = Anthropic(api_key=api_key, timeout=timeout_s, max_retries=max_retries)
        import base64 as _b64
        msg = cli.messages.create(
            model=model, max_tokens=1200,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media,
                                             "data": _b64.b64encode(raw).decode("ascii")}},
                {"type": "text", "text": TRANSCRIBE_PROMPT}]}])
        text = "".join(getattr(b, "text", "") for b in (msg.content or []))
        return text.strip(), {"model": model, "response": msg}
    except Exception as e:   # never surface a provider string or a stack trace to a store screen
        # THE CLASS NAME IS NOT THE REASON. This returned `{"error": "BadRequestError"}` and threw
        # the provider's own explanation away, so the audit row said a 400 had happened and nothing
        # about WHY — the exact failure this module spent a day diagnosing by elimination. The
        # reason is now carried for the TRAIL (bounded and stripped by `ai_meter.build_row`); the
        # screen still shows only the sentence the page chooses, never this.
        return "", {"error": f"{type(e).__name__}: {str(e)}"}


def scan_row(*, org_id: str, store_code: str | None, reading: dict, confirmed_reference: str,
             source_photo_name: str | None, read_by: str | None) -> dict[str, Any]:
    """The audit row for one rescued package. PURE — it builds the dict; the caller writes it.

    Why this is recorded at all: the reference that gets re-printed is the one a PERSON confirmed,
    which may differ from what was read. Keeping both, with which of the two the machine proposed,
    is what makes a later "this package went to the wrong vendor" answerable instead of a mystery.
    """
    return {
        "org_id": org_id,
        "store_code": (store_code or "").strip() or None,
        "read_source": reading.get("source"),
        "read_reference": reading.get("reference"),
        "confirmed_reference": confirmed_reference,
        "corrected": bool(reading.get("reference")
                          and reading.get("reference") != confirmed_reference),
        "label_name": reading.get("label_name"),
        "profile_id": reading.get("profile_id"),
        "photo_name": (source_photo_name or "")[:200] or None,
        "read_by": read_by,
    }
