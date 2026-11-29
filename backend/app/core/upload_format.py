"""THE one home for "what format may an uploaded document be" (index §POS-16.3).

**Why it is here and not in a module.** The rule — sniff the MAGIC BYTES, never trust the
extension, check the result against the tenant's allow-list — was written inside `hr/router.py`
and reachable only from the three onboarding upload routes. A wholesale customer sending back a
completed W-9 (§POS-16) asks the identical question from a different module, and a second sniffer
there is how one upload path would come to accept a renamed executable while the other refused it.
One fact, one home, dereferenced.

**The load-bearing rule, stated once.** A file IS what its bytes say. The filename's extension can
never grant access: it is read only to word the refusal when the header matches nothing known. That
is deliberate — a renamed `.exe`, a shell script, a zip bomb, a `.txt` called `w9.pdf` all have no
PDF/JPEG/PNG signature, so none of them pass however they are named.

PURE: no IO, no app imports, stdlib only. The caller supplies the bytes, the name and the tenant's
allow-list (the rows it already read).
"""
from __future__ import annotations

#: The signature of each format this platform can recognise. A format absent from here cannot be
#: allowed by any tenant — an allow-list entry nothing can sniff accepts nothing, which is the safe
#: direction.
MAGIC = {
    "pdf": (lambda b: b[:5] == b"%PDF-"),
    "jpeg": (lambda b: b[:3] == b"\xff\xd8\xff"),
    "png": (lambda b: b[:8] == b"\x89PNG\r\n\x1a\n"),
    # ── The camera formats (added 2026-11-29, index §CORE-20.10) ────────────────────────────────
    # RECOGNISING A FORMAT IS NOT ACCEPTING IT. `allowed()` still requires the sniffed format to be
    # on the TENANT's list, and `DEFAULT_FORMATS` is unchanged, so nothing new passes any upload
    # route. What these buy is the ability to NAME what arrived: a phone photograph is very often
    # HEIC, and "this looks like a HEIC file" is actionable where "could not be recognized" is not.
    "gif": (lambda b: b[:6] in (b"GIF87a", b"GIF89a")),
    "webp": (lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    # ISO-BMFF: the brand sits at bytes 8-12 after the `ftyp` box marker.
    "heic": (lambda b: b[4:8] == b"ftyp" and b[8:12] in (b"heic", b"heix", b"hevc", b"heim",
                                                         b"heis", b"hevm", b"mif1", b"msf1")),
    "avif": (lambda b: b[4:8] == b"ftyp" and b[8:12] in (b"avif", b"avis")),
    "tiff": (lambda b: b[:4] in (b"II*\x00", b"MM\x00*")),
    "bmp": (lambda b: b[:2] == b"BM"),
}
#: Every format key, derived. Callers offering a settings picker read this rather than listing them.
FORMATS: tuple[str, ...] = tuple(MAGIC)
#: Extension spellings that mean the same format. Used ONLY to normalise an allow-list entry and to
#: label an unrecognised file in the refusal — never to decide that a file is acceptable.
EXT_ALIASES = {"jpg": "jpeg", "jpeg": "jpeg", "pdf": "pdf", "png": "png", "gif": "gif",
               "webp": "webp", "heic": "heic", "heif": "heic", "avif": "avif", "tif": "tiff",
               "tiff": "tiff", "bmp": "bmp"}
#: What a tenant that has declared nothing accepts: a scan or a photo of a signed form.
DEFAULT_FORMATS: tuple[str, ...] = ("pdf", "jpeg")


def sniff(data: bytes):
    """The REAL format of these bytes, or None when the header matches nothing known."""
    head = (data or b"")[:16]
    for fmt, test in MAGIC.items():
        try:
            if test(head):
                return fmt
        except Exception:
            continue
    return None


def normalise(allowed) -> tuple[str, ...]:
    """A tenant's allow-list as format keys: aliases folded, blanks dropped, the declared default
    when nothing readable was declared (an empty list must not read as "anything goes")."""
    out = []
    for a in (allowed or ()):
        key = EXT_ALIASES.get(str(a).strip().lower(), str(a).strip().lower())
        if key and key not in out:
            out.append(key)
    return tuple(out) or DEFAULT_FORMATS


def allowed(data: bytes, filename: str, allow) -> tuple[bool, str | None]:
    """`(ok, detected)` — ok iff the bytes sniff to a format on the tenant's list.

    `detected` is the sniffed format when there is one; otherwise the EXTENSION's claim, carried
    only so the refusal can say what the file looked like. It is never why a file passes.
    """
    sniffed = sniff(data)
    if not sniffed:
        name = filename or ""
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        return False, (EXT_ALIASES.get(ext, ext) or None)
    return sniffed in normalise(allow), sniffed


def label(formats) -> str:
    """How a list of formats is written for a person: `PDF/JPEG`."""
    return "/".join(f.upper() for f in normalise(formats))


def refusal_sentence(allow, detected) -> str:
    """The one wording of "we cannot take this file", so two upload screens cannot differ."""
    accepted = label(allow)
    if detected:
        looked = f" — this looks like a {str(detected).upper()} file"
    else:
        looked = " — this file's format could not be recognized"
    return f"Only {accepted} files are accepted here{looked}. Please upload a {accepted} file."


# ── WHAT MEDIA TYPE AN AI VISION REQUEST MAY DECLARE ────────────────────────────────────────────
# THE one home for that question too, and for the same reason the sniffer is here: three separate
# outbound vision calls each answered it from the FILENAME —
#   storeops/dropoff_label.transcribe_label   "image/png" if ext == "png" else "image/jpeg"
#   closing/router (two call sites)           the same line, twice
#   commcalc/agency                           "image/png" for anything that is not a PDF
# so a photograph the phone encoded as HEIC, or a JPEG named `.png`, was sent to the model
# DECLARED AS SOMETHING IT IS NOT. The provider rejects that with a 400 before it reads anything,
# which is how the drop-off label text read came to fail on every photograph while the audit trail
# said only `BadRequestError` (index §CORE-20.10, 2026-11-29).
#
# An extension cannot be the answer here for exactly the reason stated at the top of this file: a
# file IS what its bytes say. The difference from `allowed()` is WHOSE list decides — a tenant
# chooses what it will accept from its own staff, and the provider's supported formats are a
# POLICY of the platform, identical for every tenant (RULE TWO).

#: The image formats an Anthropic vision request may carry, and the media type each is declared as.
#: Source: platform.claude.com/docs/en/build-with-claude/vision (read 2026-11-29) — "Claude supports
#: JPEG, PNG, GIF, and WebP images". A format absent here cannot be sent, whatever it is named.
VISION_MEDIA_TYPES = {"jpeg": "image/jpeg", "png": "image/png",
                      "gif": "image/gif", "webp": "image/webp"}

#: The provider's published hard ceilings for ONE image on the first-party Claude API (same source).
#: Past either of these the request is refused rather than downscaled, so a caller must shrink the
#: image or say plainly that it cannot send it. The base64 figure is the ENCODED size, which is why
#: it is compared against `base64_len_of`, never against `len(raw)`.
VISION_MAX_BASE64_BYTES = 10 * 1024 * 1024
VISION_MAX_EDGE_PX = 8000


def vision_media_type(data: bytes):
    """The media type to declare for these bytes, or None when the model cannot read this format.

    None is not an error to swallow: the caller must stop before spending a token and say what the
    photograph actually was (`vision_refusal_sentence`), because sending it anyway buys a 400.
    """
    return VISION_MEDIA_TYPES.get(sniff(data) or "")


def base64_len_of(n_bytes: int) -> int:
    """The length base64 encoding will produce for `n_bytes` — 4 characters per 3 bytes, padded.

    Spelled out because the ceiling above is an ENCODED size and `len(raw)` under-reports it by a
    third, which is exactly the margin a phone photograph sits in.
    """
    return ((max(0, int(n_bytes)) + 2) // 3) * 4


def vision_too_large(n_bytes: int) -> bool:
    """True when these bytes cannot be sent as one image, base64-encoded, whatever their format."""
    return base64_len_of(n_bytes) > VISION_MAX_BASE64_BYTES


def vision_refusal_sentence(detected) -> str:
    """The one wording of "the model cannot read this picture", for a person holding a package.

    Names the format when it is known, because a rep CAN act on "your phone saved this as HEIC" —
    and never prints a provider string or an error class, which is what a store saw instead.
    """
    readable = "/".join(f.upper() for f in VISION_MEDIA_TYPES)
    if detected:
        return (f"This photo is a {str(detected).upper()} file, which cannot be read for text. "
                f"Photos must be {readable}.")
    return (f"This photo's format could not be recognized, so its text cannot be read. "
            f"Photos must be {readable}.")
