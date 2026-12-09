"""AN ARCHIVE WE CANNOT OPEN IS NOT AN EMPTY ARCHIVE — the one home (index §COMMCALC-102).

WHY THIS EXISTS. The owner, 2026-12-07: *"i added a billing invoice as a email ingest from the ups
billing which will come every week in a zip pdf file with a password"*.

THE CLASS, not the instance. The defect was never "the UPS zip has a password". It was that
"open this archive and give me its data files" had ONE implementation, inside the mail sweep, which
could not express the three ways opening fails — and so expressed all of them as nothing:

    try:    out.append((base, z.read(n)))
    except Exception:  continue

A member that is encrypted, a password that is wrong and a compression this server cannot open all
arrived as a file with no members in it. The sweep then journalled the attachment as seen, said
nothing that reads like a failure, and the feed was quietly stale — the §19.19 class exactly, and
the same shape as §COMMCALC-07.7's "a PDF with no table reads as nothing, with a sentence, never as
an empty report that looks like a quiet day".

So "what is in this archive" lives here, once, and says WHY when it cannot say what.

WHAT A PROBLEM IS, AND WHY IT IS NOT AN EXCEPTION. A member that cannot be opened does not spoil
the archive: a zip holding one sealed invoice and one readable manifest should yield the manifest
AND report the invoice. So per-member failures come back as `problems` — sentences a person can act
on, which the caller journals — while a refusal of the WHOLE archive (it is not a PK container, or
its own directory claims more work than the ceiling allows) raises `UnreadableArchive`.

THE PASSWORD IS NOT A FACT ABOUT AN ARCHIVE, so it is not read here. It is a stored per-source
credential (`core/portal_secret`, index §CORE-03), handed in by the caller, and this module never
logs it, never returns it and never puts it in a sentence — `WRONG_PASSWORD_HINT` says that the
password was refused without saying what was tried.

THE CEILINGS ARE NOT DECLARED HERE. `app/core/body_limit` owns "how large may a payload be", with
the `MAX_UPLOAD_MB` break-glass, and every ceiling is dereferenced from it. They are read from the
archive's own DIRECTORY — `ZipInfo.file_size` — BEFORE any member is read, which is the only point
at which a zip bomb can be refused for the price of reading a listing.

AES IS NOT SUPPORTED BY THE STANDARD LIBRARY, and that is said rather than discovered. `zipfile`
reads ZipCrypto (the "legacy" password every mail-delivered statement uses) and raises on WinZip
AES. A caller is told which member and why, so the answer is "ask the sender for a legacy-encrypted
zip", not an unexplained empty week.

PURE: no DB, no network, no app state. Bytes in, members and sentences out.
Proof: `backend/harness_archive_read.py` (DB-free, browser-free, on real zips).
"""
from __future__ import annotations

import io
import zipfile

from app.core import body_limit as _bounds

#: The first bytes of every PK container — a zip, and also a workbook, which is why
#: `looks_like_archive` looks at the MEMBERS and not only at these.
MAGIC = b"PK\x03\x04"

#: Members that mark a PK container as a WORKBOOK rather than an archive to unwrap. A workbook is a
#: zip; unwrapping one would hand its internal XML parts to a feed as if they were reports.
_WORKBOOK_MEMBERS = ("[Content_Types].xml", "xl/")
_WORKBOOK_EXTS = (".xlsx", ".xlsm", ".xlsb")

#: The two halves of a password failure, as the ONE sentence every surface shows. They are
#: deliberately different strings: a wrong password is a typo somebody can fix in a minute, a
#: missing one is a field nobody has filled in, and a surface that says the same thing for both
#: sends a person to the wrong screen.
NEEDS_PASSWORD_HINT = ("is password-protected and no archive password is stored for this source — "
                       "add it on the feed's settings and the next sweep will open it")
WRONG_PASSWORD_HINT = ("is password-protected and the stored archive password was refused — check "
                       "it against the one in the sender's message")
UNSUPPORTED_HINT = ("is encrypted in a way this server cannot open (AES). Ask the sender for a "
                    "standard password-protected zip")


class UnreadableArchive(ValueError):
    """Raised with a sentence a person can act on, never a zipfile stack trace.

    Only for a refusal of the WHOLE archive. A single member that cannot be opened is a `problem`,
    because the archive's other members are still data somebody is waiting for.
    """


def _open(contents):
    try:
        return zipfile.ZipFile(io.BytesIO(bytes(contents or b"")))
    except Exception as e:
        raise UnreadableArchive("This archive could not be opened: %s" % e) from e


def _refuse_if_oversized(infos) -> None:
    """Refuse an archive whose own DIRECTORY claims more work than the ceiling allows.

    Three independent ceilings, all dereferenced from `app/core/body_limit`, because three different
    shapes cost: one enormous member, a total expansion no honest delivery reaches, and a flood of
    tiny members. The same three `xlsx_tolerant._refuse_if_oversized` applies to a workbook's parts —
    one question, one set of numbers, read in two places from the one home that owns them.
    """
    member_cap = _bounds.max_archive_members()
    if member_cap and len(infos) > member_cap:
        raise UnreadableArchive(
            _bounds.too_large_note("archive", len(infos), member_cap, unit="members"))
    size_cap = _bounds.max_payload_bytes()
    total_cap = _bounds.max_expanded_bytes()
    total = 0
    for info in infos:
        claimed = int(getattr(info, "file_size", 0) or 0)
        if size_cap and claimed > size_cap:
            raise UnreadableArchive(_bounds.too_large_note("archive member", claimed, size_cap))
        total += claimed
        if total_cap and total > total_cap:
            raise UnreadableArchive(_bounds.too_large_note("archive", total, total_cap))


def looks_like_archive(contents, filename: str = "") -> bool:
    """True when these bytes are an archive a reader should UNWRAP — and not a workbook.

    By the container's MEMBERS, never by its name alone: `.xlsx` is a PK container too, and a
    statement arrives named anything a mail client likes. The filename is used only where it is
    decisive (a declared workbook extension), which is the `upload_format` posture.
    """
    fl = (filename or "").strip().lower()
    if fl.endswith(_WORKBOOK_EXTS):
        return False
    if bytes(contents or b"")[:len(MAGIC)] != MAGIC:
        return False
    if fl.endswith(".zip"):
        return True
    try:
        with _open(contents) as z:
            names = z.namelist()
    except UnreadableArchive:
        return False
    if any(n == _WORKBOOK_MEMBERS[0] or n.startswith(_WORKBOOK_MEMBERS[1]) for n in names):
        return False
    return True


def _is_encrypted(info) -> bool:
    """Whether the DIRECTORY says this member is encrypted — bit 0 of the general-purpose flags.

    Read from the listing, so a caller can tell "a password is needed" before paying for a read.
    """
    return bool(int(getattr(info, "flag_bits", 0) or 0) & 0x1)


def _is_aes(info) -> bool:
    """Whether this member uses WinZip AES, which the standard library cannot open (method 99)."""
    return int(getattr(info, "compress_type", 0) or 0) == 99


def members(contents) -> list:
    """Every member of the archive, from its directory alone: `[{name, size, encrypted, aes}]`.

    No member is read, so this is what bounds the work: the ceilings are applied here and an archive
    that claims too much is refused before a single byte is decompressed.
    """
    with _open(contents) as z:
        infos = [i for i in z.infolist() if not i.filename.endswith("/")]
        _refuse_if_oversized(infos)
        return [{"name": i.filename, "size": int(getattr(i, "file_size", 0) or 0),
                 "encrypted": _is_encrypted(i), "aes": _is_aes(i)} for i in infos]


def read_members(contents, *, password=None, want=None) -> dict:
    """Open an archive: `{"files": [(name, bytes)], "problems": [sentence]}`.

    `want` is the set of lowercase extensions the CALLER can read, passed in rather than assumed —
    a reader's own vocabulary is the reader's, and a member nobody asked for is skipped silently
    because it is not a problem, merely not wanted. `None` means every member.

    `password` is the stored per-source archive credential, handed in opened (`portal_secret`). It
    is never returned, never logged and never named in a problem sentence.

    A member that cannot be opened becomes a PROBLEM and the rest still come out. The name is the
    member's BASENAME, matching what the mail sweep has always yielded, so a filename rule written
    for an attachment keeps working when that attachment arrives inside an archive.
    """
    out, problems = [], []
    pw = (password or "").strip() or None
    with _open(contents) as z:
        infos = [i for i in z.infolist() if not i.filename.endswith("/")]
        _refuse_if_oversized(infos)
        for info in infos:
            base = info.filename.split("/")[-1]
            if want is not None and not base.lower().endswith(tuple(want)):
                continue
            if _is_aes(info):
                problems.append("%s %s." % (base, UNSUPPORTED_HINT))
                continue
            if _is_encrypted(info) and pw is None:
                # SAID, not skipped. This is the whole point of the module: the one failure that
                # used to be indistinguishable from an empty archive.
                problems.append("%s %s." % (base, NEEDS_PASSWORD_HINT))
                continue
            try:
                payload = z.read(info, pwd=pw.encode() if pw else None)
            except NotImplementedError as e:
                problems.append("%s could not be opened by this server: %s." % (base, e))
                continue
            except Exception:
                # ZipCrypto surfaces a refused password as RuntimeError, and a password that passed
                # its one-byte check by luck as a CRC failure. Both mean the same thing to a person.
                if _is_encrypted(info):
                    problems.append("%s %s." % (base, WRONG_PASSWORD_HINT))
                else:
                    problems.append("%s could not be read from this archive." % base)
                continue
            out.append((base, payload))
    return {"files": out, "problems": problems}
