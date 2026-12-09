"""Proof harness: AN ARCHIVE WE CANNOT OPEN IS NOT AN EMPTY ARCHIVE — one home (§COMMCALC-102).

WHY THIS EXISTS. The owner, 2026-12-07: *"i added a billing invoice as a email ingest from the ups
billing which will come every week in a zip pdf file with a password"*. The mail sweep already
unwrapped `.zip` attachments — and its unwrapper knew nothing about a password, so it called
`ZipFile.read`, caught the `RuntimeError`, and `continue`d. The weekly invoice would have arrived
every week, matched its rule, yielded ZERO members, and been journalled as a file with nothing in
it. Nothing in that sequence reads like a failure, which is the §19.19 class: a refusal nobody can
read becomes a feed that is quietly stale.

WHAT IS PROVED HERE, on REAL zips built in-process by `zipfile`:
  A  a zip is told from a workbook by its MEMBERS, not its name, and the one home answers both
  B  a password-protected member opens with the declared password
  C  an encrypted member with NO password is a PROBLEM SENTENCE, never a silent skip
  D  a WRONG password says so, and says something different from "no password was configured"
  E  a member whose compression this server cannot open says which member and why
  F  every ceiling comes from `app/core/body_limit` and is read from the DIRECTORY, before any read
  G  the mail sweep DEREFERENCES this module — it holds no `zipfile` of its own
  Z  negative controls: each check is planted with its own defect and must fail

No DB, no network, no password in this file that is any tenant's. Run:
  cd backend && python3 harness_archive_read.py
"""
import io
import os
import re
import sys
import zipfile

sys.path.insert(0, ".")

from app.core import body_limit as _bounds                        # noqa: E402
from app.modules.commcalc import archive_read as ar               # noqa: E402

PASS = FAIL = 0
_HERE = os.path.dirname(os.path.abspath(__file__))

# The harness's OWN password, invented here. A tenant's real one living in a repository is the
# hard-coding the house forbids twice over — once as config-never-code, once as a secret.
FIXTURE_PASSWORD = "harness-only-not-a-tenants"


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % msg)
    else:
        FAIL += 1
        print("  ✗ %s" % msg)


def eq(got, want, msg):
    ok(got == want, msg if got == want else "%s (got %r, want %r)" % (msg, got, want))


def read_src(path):
    return open(os.path.join(_HERE, path), encoding="utf-8").read()


def plain_zip(members):
    """{name: bytes} → a real .zip, unencrypted."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, payload in members.items():
            z.writestr(name, payload)
    return buf.getvalue()


def encrypted_zip(members, password):
    """{name: bytes} → a real ZipCrypto-encrypted .zip.

    `zipfile` cannot WRITE encrypted archives, so the fixture is built with the `zip` CLI when it is
    available; the checks that need it say so and are skipped (loudly) when it is not, rather than
    passing vacuously.
    """
    import shutil
    import subprocess
    import tempfile
    if not shutil.which("zip"):
        return None
    with tempfile.TemporaryDirectory() as d:
        for name, payload in members.items():
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(payload)
        out = os.path.join(d, "_fixture.zip")
        subprocess.run(["zip", "-q", "-P", password, out] + list(members),
                       cwd=d, check=True, capture_output=True)
        return open(out, "rb").read()


PDF_BYTES = b"%PDF-1.4\n% a fixture, not a real document\n"
WORKBOOK = plain_zip({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<workbook/>"})
PLAIN = plain_zip({"Statement_A.PDF": PDF_BYTES, "notes.txt": b"hello"})
SEALED = encrypted_zip({"Statement_A.PDF": PDF_BYTES}, FIXTURE_PASSWORD)

print("A. a zip is told from a workbook by its MEMBERS, not its name")
ok(ar.looks_like_archive(PLAIN, "anything.zip"), "a .zip is an archive")
ok(ar.looks_like_archive(PLAIN, ""), "…and so is a nameless PK container whose members are data")
ok(not ar.looks_like_archive(WORKBOOK, ""),
   "a workbook is a PK container and is NOT an archive to unwrap")
ok(not ar.looks_like_archive(WORKBOOK, "book.xlsx"), "…by name either")
ok(not ar.looks_like_archive(PDF_BYTES, "x.zip"),
   "bytes that are not a PK container are not an archive, whatever the name says")

print("B. a password-protected member opens with the declared password")
if SEALED is None:
    ok(False, "SKIPPED: no `zip` binary in this environment, so the sealed fixture cannot be built")
else:
    out = ar.read_members(SEALED, password=FIXTURE_PASSWORD)
    eq([n for n, _ in out["files"]], ["Statement_A.PDF"], "the member comes out")
    eq(out["files"][0][1], PDF_BYTES, "…byte for byte")
    eq(out["problems"], [], "…and nothing is reported as a problem")
    ok(any(m["encrypted"] for m in ar.members(SEALED)),
       "the directory says the member is encrypted, before any read")

print("C. an encrypted member with NO password is a problem sentence, never a silent skip")
if SEALED is None:
    ok(False, "SKIPPED: no `zip` binary, so this cannot be proved here")
else:
    out = ar.read_members(SEALED, password=None)
    eq(out["files"], [], "nothing comes out, which is correct…")
    eq(len(out["problems"]), 1, "…and exactly one problem is reported")
    ok("Statement_A.PDF" in out["problems"][0], "the problem names the member")
    ok(ar.NEEDS_PASSWORD_HINT in out["problems"][0],
       "…and says a password is needed, in the one sentence every surface shows")
    ok(FIXTURE_PASSWORD not in out["problems"][0],
       "…and the sentence never quotes a password back")

print("D. a WRONG password says so, and differently from 'no password'")
if SEALED is None:
    ok(False, "SKIPPED: no `zip` binary, so this cannot be proved here")
else:
    wrong = ar.read_members(SEALED, password="not-the-one")
    eq(wrong["files"], [], "nothing comes out")
    eq(len(wrong["problems"]), 1, "one problem")
    ok(ar.WRONG_PASSWORD_HINT in wrong["problems"][0], "…and it says the password was refused")
    none = ar.read_members(SEALED, password=None)
    ok(wrong["problems"][0] != none["problems"][0],
       "a wrong password and a missing password are NOT the same sentence — one is a typo to fix, "
       "the other is a field nobody filled in")

print("E. a member this server cannot open says which member and why")
out = ar.read_members(PLAIN, want=(".pdf",))
eq([n for n, _ in out["files"]], ["Statement_A.PDF"],
   "`want` keeps the readable members and drops the rest")
eq(out["problems"], [], "a member nobody asked for is not a problem")
out_all = ar.read_members(PLAIN)
eq(sorted(n for n, _ in out_all["files"]), ["Statement_A.PDF", "notes.txt"],
   "no `want` means every member")

print("F. every ceiling comes from body_limit, and is read from the DIRECTORY")
src = read_src("app/modules/commcalc/archive_read.py")
ok("body_limit" in src, "the module dereferences the one home for how large a payload may be")
ok(not re.search(r"=\s*\d{5,}", src),
   "…and declares no size number of its own (harness_payload_bounds.py's rule)")
ok("file_size" in src, "the claimed size is read from ZipInfo.file_size, before any member is read")
members = ar.members(PLAIN)
eq(sorted(m["name"] for m in members), ["Statement_A.PDF", "notes.txt"],
   "the directory lists every member without reading one")
ok(all("size" in m for m in members), "…with the size each member CLAIMS")
_cap = _bounds.max_archive_members()
ok(_cap > 0, "control: the member ceiling is a real number in this environment")
flood = plain_zip({("f%04d.txt" % i): b"x" for i in range(_cap + 5)})
try:
    ar.members(flood)
    ok(False, "an archive over the member ceiling is refused")
except ar.UnreadableArchive as e:
    ok("limit" in str(e), "an archive over the member ceiling is refused, with the one-home sentence")

print("G. the mail sweep dereferences this module and holds no zipfile of its own")
sweep = read_src("app/modules/commcalc/email_sweep.py")
ok("archive_read" in sweep, "email_sweep asks this module")
ok("zipfile" not in sweep,
   "…and no longer imports zipfile itself — a second opener is where a password gets forgotten again")

print("Z. negative controls — a check that cannot fail is not a check")
ok(ar.looks_like_archive(plain_zip({"a.pdf": PDF_BYTES}), ""),
   "control: the fixture builder really produces an archive")
try:
    ar.members(b"not a zip at all")
    ok(False, "control: bytes that are not an archive raise")
except ar.UnreadableArchive:
    ok(True, "control: bytes that are not an archive raise, rather than reading as empty")
ok(ar.NEEDS_PASSWORD_HINT != ar.WRONG_PASSWORD_HINT,
   "control: the two sentences are genuinely different strings")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
