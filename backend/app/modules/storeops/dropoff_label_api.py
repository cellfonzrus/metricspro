"""THE ENDPOINTS for rescuing a drop-off package whose label barcode will not scan.

Owner 2026-11-18: *"we have packages sitting in the store which are not scanned ... the user should
be able to upload the picture to our platform and the platform should generate a barcode using the
reference numbers this way, the barcodes can then be scanned back into the UPS system"*.

WHAT IS HERE AND WHAT IS DELIBERATELY NOT. Every decision already lives in a pure module and is
dereferenced here, never re-derived:

    what a barcode IS (encode/decode)       `core/code128`                 (index §CORE-37)
    finding bars in a photograph            `storeops/dropoff_photo`       (index §STOREOPS-12)
    which string is THE REFERENCE           `storeops/dropoff_label`       (index §STOREOPS-12)
    who may spend the vision key            `core/ai_gate`                 (migs 972/983)
    what that call cost                     `billing/ai_meter`

So this file is I/O and HTTP shape.

THE TENANT RULE, which shapes every response here (CLAUDE.md, owner 2026-10-30). An organisation's
label types are its OWN declarations. `GET /dropoff-label/profiles` returns what THIS organisation
declared and nothing else; a read for an organisation that has declared none says
`declared: 0` and the screen says so, rather than quietly matching another tenant's patterns.
Decoding the BARS needs no declaration and works for every tenant from the first minute, because a
published symbology is a policy, not anybody's vocabulary.

DEGRADES UNTIL ITS MIGRATION LANDS. Code deploys on merge; migration 1127 is applied later by the
owner. So every endpoint probes for its table and answers `available: false` with the migration
named, instead of 500-ing at a person holding a package. The probe never rewrites a declaration, so
the feature switches itself on the moment the SQL runs, with no second step.
"""
from fastapi import APIRouter, Body, Header, HTTPException, Response

from app.core.config import settings
from app.modules.billing import ai_model as _ai_model
from app.core.database import get_supabase
from app.modules.core import ai_gate as _ai_gate
from app.modules.core import control_box as _cbx  # the ONE reader of a gate verdict
from app.modules.core.code128 import Code128Error
from app.modules.storeops import dropoff_label as _label
# THE one "draw this reference" home: which symbology a label type uses is the tenant's declaration,
# and a second copy of that choice in an endpoint is the duplicate the build gate forbids.
from app.modules.storeops import dropoff_render as _render
from app.modules.storeops import dropoff_photo as _photo

router = APIRouter()

ORG_ID = "00000000-0000-0000-0000-000000000001"
MIGRATION = "1127_dropoff_label_rescue.sql"
AI_PURPOSE = "dropoff_label_transcribe"

# The same shape of cap the closing module's deposit-slip reader learned to carry (ai_limits.py): a
# vision call with no ceiling inherits the SDK's 600s x 2 retries and pins a worker thread for half
# an hour. A store photographing a shelf of stranded packages sends these in a burst.
TRANSCRIBE_TIMEOUT_S = 45.0
TRANSCRIBE_MAX_RETRIES = 1
# A photo bigger than this is refused by size rather than read slowly: a modern phone photo is
# 2-5 MB, and anything past 12 MB is a mistake (a video frame dump, a scanned PDF page set).
MAX_PHOTO_BYTES = 12 * 1024 * 1024
# A shelf of stranded packages in one go. 25 is a working batch, not a ceiling anyone should hit:
# past it the person is better served by two batches than by one request that may time out at a
# gateway and lose the lot.
MAX_PHOTOS = 25
# The whole batch's budget. Reading a photo that HAS a barcode costs well under a second; the
# expensive case is a photo that has none, and a batch of those must still come back. Photos past
# the budget are REPORTED as unread rather than dropped — a silent short answer here means packages
# left on the shelf, which is the defect this feature exists to fix.
BATCH_SECONDS = 25.0


def sb():
    """SCHEMA-SCOPED to `storeops` — both tables this surface touches are storeops tables. An
    unscoped client reads `public`, finds nothing, and the screen renders "no label types declared"
    at a tenant that has declared several: absence rendered as zero."""
    return get_supabase().schema("storeops")


def _decode_image(image_b64: str) -> tuple[bytes, str]:
    """Accept a bare base64 string or a data URL. Mirrors `pos/router._decode_image` deliberately —
    the two take the same thing from the same kind of camera upload."""
    import base64 as _b64
    s = image_b64 or ""
    ext = "jpg"
    if s.startswith("data:"):
        header, _, s = s.partition(",")
        if "png" in header:
            ext = "png"
    try:
        raw = _b64.b64decode(s)
    except Exception:
        raise HTTPException(400, "the photo must be base64-encoded")
    if not raw:
        raise HTTPException(400, "the photo is empty")
    if len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "that photo is too large — take it again at normal quality")
    return raw, ext


def _profiles(org_id: str) -> tuple[list[dict], dict | None]:
    """This organisation's declared label types, and the reason if they could not be read.

    A read FAILURE and an empty declaration are different answers and must never print the same: the
    first means "we could not look", the second means "nobody has described your labels yet".
    """
    try:
        rows = (sb().table("dropoff_label_profile")
                .select("id,label_name,reference_pattern,symbology,notes,active")
                .eq("org_id", org_id).eq("active", True).execute().data or [])
        return rows, None
    except Exception as e:
        return [], {"table": "dropoff_label_profile", "reason": str(e)[:200],
                    "migration": MIGRATION}


@router.get("/dropoff-label/profiles")
def list_profiles(org_id: str = ORG_ID):
    """The label types THIS organisation has declared. Never another tenant's."""
    rows, blocker = _profiles(org_id)
    return {
        "available": blocker is None,
        "declared": len(rows),
        "profiles": rows,
        "blocker": blocker,
        "barcode_read_available": True,   # decoding bars needs no declaration (see module header)
        "text_read_available": bool(rows) and bool(settings.ANTHROPIC_API_KEY),
    }


@router.post("/dropoff-label/profiles")
def create_profile(body: dict = Body(...), authorization: str = Header(default=""),
                   org_id: str = ORG_ID):
    """Declare a label type: {label_name, reference_pattern, notes?}.

    The pattern is COMPILED before it is stored. A declaration that cannot be used is refused at the
    moment it is made, with the regular-expression error quoted, rather than silently matching
    nothing later — which would read on the screen as "this label has no reference on it".
    """
    _require_manager_act(authorization, org_id, "Declaring a label type")
    name = str(body.get("label_name") or "").strip()
    pattern = str(body.get("reference_pattern") or "").strip()
    if not name or not pattern:
        raise HTTPException(400, "a label type needs a name and a reference pattern")
    try:
        _label._compiled({"label_name": name, "reference_pattern": pattern})
    except _label.ProfileError as e:
        raise HTTPException(400, str(e))
    row = {"org_id": org_id, "label_name": name[:120], "reference_pattern": pattern[:400],
           "notes": (str(body.get("notes") or "").strip() or None),
           "created_by": _caller(authorization, org_id)}
    try:
        saved = sb().table("dropoff_label_profile").insert(row).execute().data or []
    except Exception as e:
        raise HTTPException(400, f"could not save the label type — migration {MIGRATION} "
                                 f"may not be applied yet ({str(e)[:160]})")
    return {"saved": True, "profile": (saved[0] if saved else row)}


@router.delete("/dropoff-label/profiles/{profile_id}")
def retire_profile(profile_id: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Stop using a label type. It is deactivated, not deleted: scan rows point at it, and an audit
    trail whose declarations vanish answers nothing."""
    _require_manager_act(authorization, org_id, "Retiring a label type")
    try:
        (sb().table("dropoff_label_profile").update({"active": False})
         .eq("id", profile_id).eq("org_id", org_id).execute())
    except Exception as e:
        raise HTTPException(400, f"could not retire that label type ({str(e)[:160]})")
    return {"retired": True, "id": profile_id}


def _require_manager_act(authorization: str, org_id: str, what: str) -> None:
    """The two writes above DECLARE this organisation's paperwork, and that is an admin act.

    THE SECOND GATE, on purpose (2026-11-20, when the rescue itself was opened to a sales rep). The
    declaration in `app.core.rep_surface` carves `/dropoff-label/profiles/**` out of what a confined
    employee may call, so the middleware refuses them before this function runs. That carve-out must
    not be the ONLY refusal — the module's own rule is that a grant made for one method on a
    collection is not a grant on its members, and a handler whose authority lives entirely in
    another file is one edit away from having none. So the authority is asked here as well, from THE
    one home for "this act is a manager's" (`storeops.router.require_not_individual_contributor`,
    itself asking `role_is_self_scoped` — §6j), and not re-derived: no role name is tested, so it
    holds for every tenant.

    Imported inside the function because `storeops.router` imports this module's router at startup;
    a module-level import would close the circle.
    """
    from app.modules.storeops.router import require_not_individual_contributor
    require_not_individual_contributor(authorization, org_id, what)


def _symbology_for(reading: dict, profiles: list[dict], explicit: str | None = None) -> str:
    """Which symbology to draw this reference in: what the caller asked for, else what the label
    type the reading matched declares, else the house default (Code 128 — a POLICY, see
    dropoff_render)."""
    if explicit:
        return _render.normalize(explicit)
    pid = (reading or {}).get("profile_id")
    for p in profiles or []:
        if pid and str(p.get("id")) == str(pid):
            return _render.normalize(p.get("symbology"))
    return _render.normalize(None)


def _caller(authorization: str, org_id: str) -> str | None:
    try:
        who = _ai_gate.resolve_caller(get_supabase(), authorization, org_id) or {}
        return (who.get("email") or who.get("id") or None)
    except Exception:
        return None


@router.post("/dropoff-label/read")
def read_label(body: dict = Body(...), authorization: str = Header(default=""),
               org_id: str = ORG_ID):
    """A photo of a label → what the reference appears to be. WRITES NOTHING.

    Body: {image (base64 or data URL), ext?, skip_text?}. The answer always names its provenance:
    `source: "barcode"` is a decoded, check-verified fact; `source: "text"` is a reading of printed
    characters that a person must confirm; `source: null` means say so and let them type it.
    """
    raw, ext = _decode_image(body.get("image"))
    profiles, blocker = _profiles(org_id)

    # 1. The bars. Free, offline, self-verifying, and needs nothing declared.
    try:
        barcode = _photo.decode_barcode_image(raw)
    except _photo.PhotoReadUnavailable as e:
        barcode = {"best": None, "found": [], "votes": 0, "unavailable": str(e)}

    # THE TEXT READ IS SKIPPED ONLY WHEN THE BARS ALREADY ANSWERED THE QUESTION — which means a
    # decode that matches a declared label type, not merely a decode (§STOREOPS-12.4). A drop-off
    # receipt carries the paper's OWN barcode beside the printed return reference; skipping the
    # text there meant the one string worth reading was never looked at.
    text, ai_meta = "", {"skipped": "not_attempted"}
    if not _label.decode_carries_the_reference(barcode.get("best") or "", profiles) \
            and not body.get("skip_text"):
        text, ai_meta = _transcribe(raw, ext, authorization=authorization, org_id=org_id,
                                    declared=bool(profiles))

    reading = _label.resolve_reading(barcode=barcode, text=text, profiles=profiles)
    if not reading.get("reference"):
        reading = {**reading,
                   "reason": unread_reason(profiles=profiles, ai_meta=ai_meta, text=text),
                   "refused_because": (ai_meta or {}).get("refused_because")}
    return {
        "reading": reading,
        "barcode": {k: v for k, v in barcode.items() if k != "found"},
        "text_read": bool(text),
        "ai": {k: v for k, v in ai_meta.items() if k != "response"},
        "declared_label_types": len(profiles),
        "blocker": blocker,
    }


def unread_reason(*, profiles: list, ai_meta: dict, text: str) -> str:
    """Why this photo yielded nothing — THE one home, asked by `/read` and `/read-batch` alike.

    AN UNREAD PHOTO IS NOT AN EMPTY ONE. This exists because the screen used to print "Nothing
    readable on this photo" in three different situations, only ONE of which was true:

      · the bars did not decode and the text read RAN and found nothing     -> nothing_readable
      · the bars did not decode and the text read was never attempted       -> it could not look
      · the organisation has declared no label types                        -> nothing to match
      · the text read was MADE and FAILED                                   -> it could not look

    The middle case is the one that cost a real afternoon (2026-11-20): the vision read was being
    refused before it ran, and the screen reported that as a bad photograph, so the store retook
    photos of a label that was never going to be read. A refusal rendered as an absence is the
    same defect class the house already gates as "an unreadable feed is not an empty one".
    """
    if not profiles:
        return "no_label_types_declared"
    if text:
        return "nothing_readable"
    # A CALL THAT WAS MADE AND RAISED IS NOT AN EMPTY PHOTOGRAPH (2027-01-01). `transcribe_label`
    # has TWO failure shapes — `skipped` for everything refused BEFORE the call, and `error` for a
    # call that ran and failed — and only the first was ever asked about here, so every provider
    # failure fell past the six branches below into "nothing readable on this photo". Between 28 and
    # 31 December 2026 that was the platform's own monthly AI spend cap, 24 reads, and a store
    # person re-photographing a label nothing was going to read. The fact is read from the ONE home
    # that every call site already hands this error to, never spelled a second time here, and it is
    # the PRESENCE of a failure that decides — never the vendor's words, which are the vendor's to
    # change. It joins the existing `text_read_did_not_run`, whose sentence already says exactly
    # this: not your photograph, nothing on your side to change, the platform has recorded why.
    from app.modules.billing import ai_meter as _ai_meter      # lazy: same edge as `_transcribe`
    if _ai_meter.attempt_failed(ai_meta):
        return "text_read_did_not_run"
    skipped = str((ai_meta or {}).get("skipped") or "")
    if not skipped or skipped == "not_attempted":
        # The bars decoded, or the caller asked for bars only. Nothing was wrong with the photo.
        return "nothing_readable"
    if skipped == "no_label_types_declared":
        return "no_label_types_declared"
    # WHICH KIND OF "did not run" — because the three ask different things of the person holding the
    # package, and the screen was telling all three of them to go and ask a manager to switch a
    # setting on. On 2026-11-28 that sentence was shown six times to a rep whose tenant HAD it
    # switched on: the read was failing, and the copy reported the platform's own defect as a
    # setting nobody needed to change. A fault dressed as a switch sends people to fix the wrong
    # thing, which is the dead-end class §CORE-39 exists to stop.
    # THE PHOTO ITSELF was the problem — a format the model cannot read, or more bytes than one
    # request may carry. Said as itself (2026-11-29): both used to fall through to "the platform
    # could not read it", which tells a rep nothing they can act on, when in fact retaking the
    # photo or changing the phone's format setting is exactly what fixes it.
    if skipped == "unsupported_photo_format":
        return "photo_format_not_readable"
    if skipped == "photo_too_large_to_read":
        return "photo_too_large"
    code = skipped.split(":", 1)[1] if skipped.startswith("ai_gate:") else ""
    if code in _NOT_ENABLED_CODES:
        return "text_read_not_enabled"        # off on purpose, or no key — nothing is broken
    if code in _LIMIT_CODES:
        return "text_read_limit_reached"      # it worked earlier today and will work again
    return "text_read_did_not_run"            # the platform could not read it; recorded, not theirs


# The guard's refusal codes that mean "switched off", and those that mean "spent for now". Anything
# else is the platform failing at something it was asked and funded to do.
_NOT_ENABLED_CODES = ("disabled", "no_key")
_LIMIT_CODES = ("rate_limited", "budget_exhausted")


def _photo_subject(raw: bytes) -> str:
    """The bounded SUBJECT for the guard: a short digest of the photo's own bytes.

    Hashed rather than handing the guard the image, because `bounded_text` would otherwise stringify
    several megabytes of JPEG into the decision path on every single photo of every batch. What the
    audit stores is this, so the trail says WHICH photo was read without ever holding it.

    BUILT BY THE GUARD'S OWN PRODUCER, never formatted here. This function used to return
    `"photo:" + digest`, and the colon is not a legal character in a `registry_key` subject, so the
    guard refused every photo in every tenant with `unknown_check` for eight days (2026-11-28). The
    shape of a key now has one home, and the only way to make one is to ask for it.
    """
    return _cbx.digest_subject_key("photo", raw)


def _transcribe(raw: bytes, ext: str, *, authorization: str, org_id: str, declared: bool):
    """The vision read, gated and metered like every other outbound AI call on this platform.

    Not attempted at all when the organisation has declared no label types: without a declaration
    there is nothing the transcription could be matched against, so spending the tenant's AI budget
    on it would buy a result this platform is not allowed to use.
    """
    if not declared:
        return "", {"skipped": "no_label_types_declared"}
    client = get_supabase()
    try:
        caller = _ai_gate.resolve_caller(client, authorization, org_id)
        # The SUBJECT is a digest the SERVER computes from this photo's bytes, handed in as the one
        # known key — the same shape `doc_intel` uses for a document id. The caller supplies nothing,
        # so no free text can reach the guard or the audit; what is stored is the digest.
        subject = _photo_subject(raw)
        decision, _cfg = _ai_gate.decide(client, org_id=org_id, purpose=AI_PURPOSE, caller=caller,
                                         subject=subject, known_keys=[subject])
        if not _cbx.decision_allows(decision):
            # A REFUSAL IS AUDITED, like every other adopter of this guard. It was not, and that is
            # why the first refusal in production could not be diagnosed from the trail at all: the
            # reason had to be reconstructed from the refused person's role row. The module header
            # above already says a wall of denials IS the signal; a denial nobody records is not a
            # signal. Never fails the read — the person can still type the reference in.
            try:
                _ai_gate.audit(client, _cbx.ai_audit_row(org_id, caller, subject, decision,
                                                         purpose=AI_PURPOSE), label="dropoff-label")
            except Exception:
                pass
            return "", {"skipped": f"ai_gate:{decision.get('code') or 'refused'}",
                        "refused_because": _cbx.decision_reason(decision)}
    except Exception as e:
        # A guard that cannot decide must refuse — reading the text is a convenience, and the
        # person can always type the reference in.
        return "", {"skipped": f"ai_gate_unavailable:{type(e).__name__}"}

    text, meta = _label.transcribe_label(
        raw, ext, model=_ai_model.resolve("dropoff_label_transcribe"), timeout_s=TRANSCRIBE_TIMEOUT_S,
        max_retries=TRANSCRIBE_MAX_RETRIES, api_key=settings.ANTHROPIC_API_KEY)
    try:
        from app.modules.billing import ai_meter as _ai_meter
        _ai_meter.record(AI_PURPOSE, _ai_model.resolve("dropoff_label_transcribe"), meta.get("response"),
                         org_id=org_id, error=meta.get("error"))
    except Exception:
        pass
    return text, meta


@router.post("/dropoff-label/read-batch")
def read_labels(body: dict = Body(...), authorization: str = Header(default=""),
                org_id: str = ORG_ID):
    """Several photos at once → every reference each one yields. WRITES NOTHING.

    Owner 2026-11-18: *"the screen should be able to read the picture as I sent not one by one and
    create bar codes in bulk"*. Body: {photos: [{name?, image}], skip_text?}.

    Each photo is answered on its own terms: its references with their provenance, or the reason it
    gave none. A batch never folds a failure into a total — "22 read" with three silently missing is
    three packages still on the shelf.
    """
    photos = body.get("photos")
    if not isinstance(photos, list) or not photos:
        raise HTTPException(400, "send one or more photos")
    if len(photos) > MAX_PHOTOS:
        raise HTTPException(400, f"that is more than {MAX_PHOTOS} photos — send them in two batches")
    profiles, blocker = _profiles(org_id)

    import time as _time
    deadline = _time.monotonic() + BATCH_SECONDS
    items: list[dict] = []
    for i, photo in enumerate(photos):
        name = str((photo or {}).get("name") or f"photo {i + 1}")[:200]
        if _time.monotonic() > deadline:
            items.append({"name": name, "readings": [], "reason": "not_read_yet", "skipped": True})
            continue
        try:
            raw, ext = _decode_image((photo or {}).get("image"))
        except HTTPException as e:
            items.append({"name": name, "readings": [], "reason": str(e.detail), "skipped": False})
            continue
        left = max(1, len(photos) - i)
        try:
            barcode = _photo.decode_barcode_image(
                raw, expect_many=True, budget_s=max(0.5, (deadline - _time.monotonic()) / left))
        except _photo.PhotoReadUnavailable:
            barcode = {"best": None, "references": []}
        # Same rule as /read: bars that match no declared label type have not answered the
        # question, so the printed text still gets its say (§STOREOPS-12.4).
        text, ai_meta = "", {"skipped": "not_attempted"}
        if not any(_label.decode_carries_the_reference(r, profiles)
                   for r in (barcode.get("references") or [])) and not body.get("skip_text"):
            text, ai_meta = _transcribe(raw, ext, authorization=authorization, org_id=org_id,
                                        declared=bool(profiles))
        readings = _label.resolve_readings(barcode=barcode, text=text, profiles=profiles)
        items.append({
            "name": name,
            "readings": readings,
            "reason": None if readings else unread_reason(
                profiles=profiles, ai_meta=ai_meta, text=text),
            "refused_because": None if readings else (ai_meta or {}).get("refused_because"),
            "skipped": False,
            "ai": {k: v for k, v in ai_meta.items() if k != "response"},
        })
    found = sum(len(i["readings"]) for i in items)
    return {"items": items, "photos": len(photos), "references_found": found,
            "unread_photos": [i["name"] for i in items if not i["readings"]],
            "declared_label_types": len(profiles), "blocker": blocker}


@router.post("/dropoff-label/barcodes")
def make_barcodes(body: dict = Body(...), authorization: str = Header(default=""),
                  org_id: str = ORG_ID):
    """Several CONFIRMED references → a barcode each, and one audit row each.

    Body: {items: [{reference, reading?, photo_name?}], store_code?, record?}. One refused reference
    does not sink the batch: it comes back named, with its reason, beside the ones that printed.
    """
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "send one or more references")
    if len(items) > MAX_PHOTOS * 4:
        raise HTTPException(400, "that is too many references for one sheet — split it")
    store_code = body.get("store_code")
    who = _caller(authorization, org_id)
    profiles, _blocker = _profiles(org_id)
    made: list[dict] = []
    refused: list[dict] = []
    rows: list[dict] = []
    seen: set[str] = set()
    for it in items:
        reference = str((it or {}).get("reference") or "").strip()
        if not reference or reference in seen:
            continue
        seen.add(reference)
        reading = (it or {}).get("reading") if isinstance((it or {}).get("reading"), dict) else {}
        symbology = _symbology_for(reading, profiles, (it or {}).get("symbology"))
        try:
            svg = _render.render(reference, symbology)
        except Code128Error as e:
            refused.append({"reference": reference, "reason": str(e)})
            continue
        made.append({"reference": reference, "svg": svg, "symbology": symbology,
                     # Says whether this is a proven DUPLICATE of what the label carried, or the
                     # platform's reconstruction from the reference it read. Different promises.
                     "verified_symbology": _render.verified_symbology(symbology),
                     "source": reading.get("source"), "label_name": reading.get("label_name")})
        rows.append(_label.scan_row(
            org_id=org_id, store_code=store_code, reading=reading, confirmed_reference=reference,
            source_photo_name=(it or {}).get("photo_name"), read_by=who))
    note = None
    recorded = 0
    if rows and body.get("record", True):
        try:
            saved = sb().table("dropoff_label_scan").insert(rows).execute().data or []
            recorded = len(saved)
        except Exception as e:
            note = f"not recorded — migration {MIGRATION} may not be applied ({str(e)[:140]})"
    return {"items": made, "refused": refused, "recorded": recorded, "note": note}


@router.post("/dropoff-label/barcode")
def make_barcode(body: dict = Body(...), authorization: str = Header(default=""),
                 org_id: str = ORG_ID):
    """A CONFIRMED reference → a printable barcode, and the audit row that says who confirmed it.

    Body: {reference, reading?, store_code?, photo_name?, record?}. `reference` is what the PERSON
    accepted — never silently the machine's reading — and the row keeps both, so a package that goes
    back to the wrong vendor can be traced to the character that was wrong and to whoever approved
    it. Recording never blocks the barcode: paper in hand is the job.
    """
    reference = str(body.get("reference") or "").strip()
    if not reference:
        raise HTTPException(400, "a reference is required")
    if len(reference) > 64:
        raise HTTPException(400, "that reference is too long to print as one barcode")
    reading = body.get("reading") if isinstance(body.get("reading"), dict) else {}
    profiles, _blocker = _profiles(org_id)
    symbology = _symbology_for(reading, profiles, body.get("symbology"))
    try:
        svg = _render.render(reference, symbology)
    except Code128Error as e:
        raise HTTPException(400, str(e))

    recorded, note = None, None
    if body.get("record", True):
        row = _label.scan_row(
            org_id=org_id, store_code=body.get("store_code"), reading=reading,
            confirmed_reference=reference, source_photo_name=body.get("photo_name"),
            read_by=_caller(authorization, org_id))
        try:
            saved = sb().table("dropoff_label_scan").insert(row).execute().data or []
            recorded = (saved[0].get("id") if saved else None)
        except Exception as e:
            # Under the message key `note`, so the §19.36 boundary neutralises the migration name
            # and the database's own words for a tenant, and keeps them whole for a platform admin.
            note = f"not recorded — migration {MIGRATION} may not be applied ({str(e)[:140]})"
    return {"reference": reference, "svg": svg, "symbology": symbology,
            "verified_symbology": _render.verified_symbology(symbology),
            "recorded_id": recorded, "note": note,
            "corrected": bool(reading.get("reference") and reading.get("reference") != reference)}


@router.get("/dropoff-label/barcode.svg")
def barcode_svg(reference: str, symbology: str = "", org_id: str = ORG_ID):
    """The same code as an image, for printing. Reads nothing and writes nothing — it is the
    renderer, so a print dialog can reload it without creating a second audit row."""
    try:
        svg = _render.render(reference.strip(), symbology or None)
    except Code128Error as e:
        raise HTTPException(400, str(e))
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "no-store"})


@router.get("/dropoff-label/scans")
def list_scans(store_code: str = "", date_from: str = "", date_to: str = "", limit: int = 100,
               org_id: str = ORG_ID):
    """What this organisation has rescued, newest first — the stores, dates and references.

    Org-scoped at the query, not in the page: a filter the client could drop is not a boundary.
    """
    try:
        q = (sb().table("dropoff_label_scan")
             .select("id,store_code,read_source,read_reference,confirmed_reference,corrected,"
                     "label_name,photo_name,read_by,created_at")
             .eq("org_id", org_id).order("created_at", desc=True)
             .limit(max(1, min(int(limit or 100), 500))))
        if store_code.strip():
            q = q.eq("store_code", store_code.strip())
        if date_from.strip():
            q = q.gte("created_at", date_from.strip())
        if date_to.strip():
            q = q.lte("created_at", date_to.strip())
        rows = q.execute().data or []
    except Exception as e:
        return {"available": False, "scans": [],
                "blocker": {"table": "dropoff_label_scan", "reason": str(e)[:200],
                            "migration": MIGRATION}}
    return {"available": True, "scans": rows, "count": len(rows),
            "corrected_count": sum(1 for r in rows if r.get("corrected"))}
