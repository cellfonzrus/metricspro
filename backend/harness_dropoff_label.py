"""Harness — the drop-off label rescue: the tenant rule, the reading decision, and the photo reader.
DB-free and network-free (the photo part renders its own barcodes and photographs them in memory).

WHAT IT PROVES, and the defect each part is aimed at:

  A. THE TENANT RULE (CLAUDE.md, owner 2026-10-30). An organisation that has declared no label types
     is TOLD so; it never gets another tenant's patterns. And one tenant's declaration never
     recognises another tenant's reference — the negative half, which is what pins the mechanism
     rather than the symptom. `profiles` is a REQUIRED argument; calling without it is an error, so
     a future caller cannot quietly answer on the house org's behalf.
  B. A BROKEN DECLARATION IS NAMED, not skipped. A tenant whose pattern will not compile must hear
     that, because the alternative reads on screen as "this label has no reference on it".
  C. PATTERNS ARE ANCHORED. An unanchored pattern matches INSIDE a longer string, which would hand
     back a truncated reference that scans perfectly into the wrong record.
  D. THE READING ORDER. A decoded barcode (check-verified) beats a text read, needs no declaration,
     and is not marked for confirmation; a text read ALWAYS is, and names its ambiguous characters.
  E. LOOK-ALIKES ARE REPORTED, NEVER CORRECTED. The platform does not choose between `1` and `l`.
  F. THE PHOTO READER finds a barcode in a photograph — tilted, blurred, inverted, under a shadow —
     and finds NOTHING in a picture that has no barcode, which is the property that keeps it from
     inventing a reference out of printed text.
  G. THE AUDIT ROW keeps both what was read and what the person confirmed, and flags the difference.

Run: cd backend && python3 harness_dropoff_label.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.core.code128 import encode_modules  # noqa: E402
from app.modules.storeops import dropoff_label as L  # noqa: E402
from app.modules.storeops import dropoff_photo as P  # noqa: E402
from app.modules.storeops import dropoff_render as R  # noqa: E402

PASS, FAIL = [], []


def check(label, got, want=True):
    """EQUALITY, with `want` defaulting to True. Deliberately not check(label, cond, detail): that
    shape passes whenever the third argument is truthy and reports green while proving nothing."""
    if got == want:
        PASS.append(label)
        print(f"  ✓ {label}")
    else:
        FAIL.append(label)
        print(f"  ✗ {label}\n      got:  {got!r}\n      want: {want!r}")


def section(t):
    print(f"\n── {t}")


# Two tenants, each with its OWN description of its OWN paperwork. Neither is a house default.
TENANT_A = [{"id": "a1", "label_name": "Amazon return (RED/GREEN/BLUE)",
             "reference_pattern": r"D[A-Za-z0-9]{7}RRMA"}]
TENANT_B = [{"id": "b1", "label_name": "Returns partner bag",
             "reference_pattern": r"HR-\d{10}"}]

A_LABEL = ("RMA: DTHdkRH1RRMA\nTrack No: 1ZXJ29269035544760\nRED   Fri 11/13\n"
           "Description:\nDr. Brown's Anti-Colic Options+ Wide-Neck Glass Baby Bottle, 5 oz, 3-Pack\n"
           "To/Return Center:\nBKY1 D6 Noram International Partners LLC\n1085 Aviation Blvd\n"
           "Hebron  KY 41048")
B_LABEL = "Return bag\nHR-0192837465\nDrop at counter"


# ── A. the tenant rule ───────────────────────────────────────────────────────────────────────────
section("A. a tenant's labels are a tenant's vocabulary")
check("an org that declared nothing is told so, and gets no candidates",
      L.read_reference(A_LABEL, [])["reason"], "no_label_types_declared")
check("…and identifies nothing", L.read_reference(A_LABEL, [])["identified"], False)
check("tenant A's label reads under tenant A's declaration",
      [c["reference"] for c in L.read_reference(A_LABEL, TENANT_A)["candidates"]], ["DTHdkRH1RRMA"])
check("tenant B's label reads under tenant B's declaration",
      [c["reference"] for c in L.read_reference(B_LABEL, TENANT_B)["candidates"]], ["HR-0192837465"])
check("★ tenant A's label is NOT recognised by tenant B's declaration",
      L.read_reference(A_LABEL, TENANT_B)["identified"], False)
check("★ tenant B's label is NOT recognised by tenant A's declaration",
      L.read_reference(B_LABEL, TENANT_A)["identified"], False)
check("the reason names the missing recognition, not a missing label",
      L.read_reference(B_LABEL, TENANT_A)["reason"], "no_reference_matched_a_declared_label_type")
try:
    L.read_reference(A_LABEL, None)      # type: ignore[arg-type]
    check("declarations cannot be omitted", False)
except TypeError:
    check("declarations cannot be omitted", True)
check("the matched candidate carries the tenant's OWN name for the label",
      L.read_reference(A_LABEL, TENANT_A)["candidates"][0]["label_name"],
      "Amazon return (RED/GREEN/BLUE)")
# A tenant declaring BOTH shapes gets both, each attributed — one org, several vendors.
BOTH = TENANT_A + TENANT_B
names = sorted(c["label_name"] for c in L.read_reference(A_LABEL + "\n" + B_LABEL, BOTH)["candidates"])
check("one org may declare several label types and each match is attributed",
      names, ["Amazon return (RED/GREEN/BLUE)", "Returns partner bag"])


# ── B. a broken declaration is named ─────────────────────────────────────────────────────────────
section("B. a declaration that cannot be used is named, not skipped")
for bad, why in [({"label_name": "x", "reference_pattern": "D[("}, "unclosed group"),
                 ({"label_name": "x", "reference_pattern": "   "}, "blank pattern"),
                 ({"label_name": "x"}, "no pattern at all")]:
    try:
        L._compiled(bad)
        check(f"refuses a declaration with {why}", False)
    except L.ProfileError:
        check(f"refuses a declaration with {why}", True)


# ── C. patterns are anchored ─────────────────────────────────────────────────────────────────────
section("C. a pattern matches a whole reference or nothing")
check("a reference with a trailing character does not match",
      L.matches_any("DTHdkRH1RRMAX", TENANT_A), None)
check("a reference with a leading character does not match",
      L.matches_any("XDTHdkRH1RRMA", TENANT_A), None)
check("the exact reference matches", (L.matches_any("DTHdkRH1RRMA", TENANT_A) or {}).get("id"), "a1")
check("a reference embedded in a longer run of text is not pulled out mid-string",
      L.read_reference("ZZDTHdkRH1RRMAZZ", TENANT_A)["identified"], False)


# ── D. what is trusted, and what must be confirmed ───────────────────────────────────────────────
section("D. a decoded barcode is a fact; a text read is a suggestion")
r = L.resolve_reading(barcode={"best": "DTHdkRH1RRMA"}, text="", profiles=TENANT_A)
check("a decoded barcode is the source", r["source"], "barcode")
check("a decoded barcode needs no confirmation", r["confirm_required"], False)
check("a decoded barcode is attributed to the declaration it matches", r["label_name"],
      "Amazon return (RED/GREEN/BLUE)")

r0 = L.resolve_reading(barcode={"best": "DTHdkRH1RRMA"}, text="", profiles=[])
check("★ a decode works for a tenant that has declared nothing", r0["reference"], "DTHdkRH1RRMA")
check("…and says it matched no declaration", r0["matched_declaration"], False)
# CHANGED 2026-11-29, deliberately, and not a relaxation: the reference is still returned, so a
# tenant that has declared nothing still rescues the package. What changed is that it is handed
# over for a person to look at, because with no declaration the platform genuinely cannot tell a
# return reference from the drop-off receipt's own iShip id (§STOREOPS-12.4).
check("…and now DOES ask for a person to look, because nothing says what a reference looks like",
      r0["confirm_required"], True)
check("…with that reason said out loud, not left as a bare flag",
      r0["reason"], "no_label_types_declared")

rt = L.resolve_reading(barcode={"best": None}, text=A_LABEL, profiles=TENANT_A)
check("a text read is the source when the bars could not be decoded", rt["source"], "text")
check("a text read is ALWAYS confirmed by a person", rt["confirm_required"], True)
check("a text read returns the reference it found", rt["reference"], "DTHdkRH1RRMA")
check("a text read names its look-alike characters",
      [a["char"] for a in rt["ambiguous"]], ["1"])

rn = L.resolve_reading(barcode={"best": None}, text="nothing useful here", profiles=TENANT_A)
check("nothing readable returns no reference", rn["reference"], None)
check("…with no source claimed", rn["source"], None)
check("…and the reason said out loud", rn["reason"], "no_reference_matched_a_declared_label_type")
check("nothing readable and nothing declared says THAT instead",
      L.resolve_reading(barcode=None, text="x", profiles=[])["reason"], "no_label_types_declared")
# The tracking number on the same label must never be mistaken for the reference.
check("the tracking number on the label is not returned as the reference",
      "1ZXJ29269035544760" not in str(L.read_reference(A_LABEL, TENANT_A)), True)


# ── E. look-alikes are reported, never corrected ─────────────────────────────────────────────────
section("E. the platform never chooses between 1 and l")
amb = L.ambiguous_positions("D1lO5RRMA")
check("every confusable character is flagged with its position",
      [(a["index"], a["char"]) for a in amb], [(1, "1"), (2, "l"), (3, "O"), (4, "5")])
check("'1' offers l and I", amb[0]["could_be"], ["l", "I"])
check("a reference with no confusable characters flags nothing",
      L.ambiguous_positions("DxJKPcHgRRMA"), [])
check("the reference itself is returned untouched",
      L.resolve_reading(barcode={"best": None}, text="RMA: DTHdkRH1RRMA",
                        profiles=TENANT_A)["reference"], "DTHdkRH1RRMA")


# ── F. the photo reader ──────────────────────────────────────────────────────────────────────────
section("F. finding a barcode in a photograph")
try:
    import numpy as np
    from PIL import Image, ImageFilter
    _IMAGING = True
except Exception:                                        # pragma: no cover - environment
    _IMAGING = False
    print("  ! numpy/Pillow not installed — photo checks skipped (the API degrades by name)")

if _IMAGING:
    def photograph(text, *, rotate=0.0, blur=0.0, scale=3, shade=False, invert=False):
        """Render a real Code 128 barcode and then abuse it the way a store photo abuses one."""
        bits = encode_modules(text)
        quiet = 14
        w = (len(bits) + 2 * quiet) * scale
        h = 150
        arr = np.full((h, w), 255, dtype=np.uint8)
        for i, b in enumerate(bits):
            if b == "1":
                x = (quiet + i) * scale
                arr[20:h - 40, x:x + scale] = 0
        img = Image.fromarray(arr).convert("L")
        if rotate:
            img = img.rotate(rotate, expand=True, fillcolor=255)
        if blur:
            img = img.filter(ImageFilter.GaussianBlur(blur))
        if shade:
            a = np.asarray(img, dtype=float)
            ramp = np.linspace(1.0, 0.45, a.shape[1])[None, :]   # one half of the label in shadow
            img = Image.fromarray((a * ramp).astype(np.uint8))
        if invert:
            img = img.rotate(180, expand=True, fillcolor=255)
        import io
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=88)
        return buf.getvalue()

    REF = "DTHdkRH1RRMA"
    for name, kw in [("a clean photo", {}),
                     ("a photo taken at an angle", {"rotate": 6.0}),
                     ("a blurred photo", {"blur": 0.8}),
                     ("an upside-down package", {"invert": True}),
                     ("half the label in shadow", {"shade": True}),
                     ("angled, blurred and shaded at once",
                      {"rotate": -5.0, "blur": 0.9, "shade": True})]:
        got = P.decode_barcode_image(photograph(REF, **kw)).get("best")
        check(f"reads the reference off {name}", got, REF)

    # Blur is the hard limit, and it is a RATIO, not an absolute: the bars survive to roughly a
    # third of a module and then they are physically gone. Past that the honest answer is "I could
    # not read it", which hands the person the text path — not a guess at what the bars said.
    check("a badly blurred photo yields no barcode rather than a guess",
          P.decode_barcode_image(photograph(REF, blur=2.6)).get("best"), None)
    check("…and the same blur over fatter bars still reads",
          P.decode_barcode_image(photograph(REF, blur=2.0, scale=8)).get("best"), REF)

    # ★ SIDEWAYS. A scanline is a row of pixels, so a label photographed with the package lying on
    # the counter has its bars running DOWN the picture and no row crosses them. One of the first
    # eight real photos was exactly this.
    import io as _io2
    turned = Image.open(_io2.BytesIO(photograph(REF))).rotate(90, expand=True, fillcolor=255)
    buf = _io2.BytesIO(); turned.convert("RGB").save(buf, format="JPEG", quality=92)
    check("★ a label photographed sideways still reads",
          P.decode_barcode_image(buf.getvalue()).get("best"), REF)

    # Several packages in one photo: the batch form must not stop at the first one it agrees on.
    many = photograph(REF)
    stacked = Image.new("L", (900, 420), 255)
    stacked.paste(Image.open(_io2.BytesIO(many)).convert("L").resize((860, 150)), (20, 20))
    stacked.paste(Image.open(_io2.BytesIO(photograph("HR-0192837465"))).convert("L").resize((860, 150)),
                  (20, 230))
    buf = _io2.BytesIO(); stacked.convert("RGB").save(buf, format="JPEG", quality=92)
    both = P.decode_barcode_image(buf.getvalue(), expect_many=True)["references"]
    check("★ two labels in one photo both read", sorted(both), sorted([REF, "HR-0192837465"]))
    check("…and the single form still answers with one",
          P.decode_barcode_image(buf.getvalue())["best"] in (REF, "HR-0192837465"), True)

    other = P.decode_barcode_image(photograph("HR-0192837465")).get("best")
    check("reads a different tenant's reference shape just as well", other, "HR-0192837465")

    # ★ The property that stops it inventing a reference: a picture with no barcode reads as none.
    import io as _io
    blank = Image.new("RGB", (900, 500), "white")
    buf = _io.BytesIO(); blank.save(buf, format="JPEG")
    check("★ a blank photo yields no barcode", P.decode_barcode_image(buf.getvalue())["best"], None)

    noise = Image.fromarray((np.random.default_rng(7).integers(0, 255, (400, 900))
                             ).astype(np.uint8)).convert("RGB")
    buf = _io.BytesIO(); noise.save(buf, format="JPEG")
    check("★ a photo of noise yields no barcode", P.decode_barcode_image(buf.getvalue())["best"], None)

    # Striped things that are NOT barcodes: a shelf edge, a radiator, printed text at a distance.
    stripes = np.full((300, 900), 255, dtype=np.uint8)
    stripes[:, ::7] = 0
    buf = _io.BytesIO(); Image.fromarray(stripes).convert("RGB").save(buf, format="JPEG")
    check("★ regular stripes are not read as a barcode",
          P.decode_barcode_image(buf.getvalue())["best"], None)

    tiny = P.decode_barcode_image(photograph(REF, scale=1))
    check("a barcode too small to measure is reported as unread, not guessed",
          tiny["best"] in (None, REF), True)


# ── H. the symbology a label type declares ──────────────────────────────────────────────────────
section("H. which code to draw is the tenant's declaration, the symbology itself is a policy")
check("an undeclared label type draws the house default", R.normalize(None), R.CODE128)
check("a nonsense declaration draws the house default rather than refusing",
      R.normalize("wingdings"), R.CODE128)
for spelling in ("qr", "QR", "qr-code", "QR_Code", "qrcode"):
    check(f"'{spelling}' is understood as a QR", R.normalize(spelling), R.QR)
check("★ Code 128 is the only symbology this platform has PROVED carries the printed reference",
      (R.verified_symbology("code128b"), R.verified_symbology("qr")), (True, False))
svg_1d = R.render("DTHdkRH1RRMA")
svg_qr = R.render("HRVX3CYZ-7710-1", "qr")
check("a 1D code renders as an svg", svg_1d.startswith("<svg") and "DTHdkRH1RRMA" in svg_1d)
check("a QR renders as an svg", svg_qr.startswith("<svg"))
check("the two are not the same drawing", svg_1d != svg_qr)
for bad in ("", "   "):
    try:
        R.render(bad, "qr")
        check("an empty reference is refused as a QR too", False)
    except Exception:
        check("an empty reference is refused as a QR too", True)
        break

section("H2. several references from one photo, each with its own provenance")
P_A = TENANT_A
multi = L.resolve_readings(barcode={"references": ["DTHdkRH1RRMA", "DxJKPcHgRRMA"]}, text="",
                           profiles=P_A)
check("every decoded barcode comes back", [m["reference"] for m in multi],
      ["DTHdkRH1RRMA", "DxJKPcHgRRMA"])
check("…each needing no confirmation", [m["confirm_required"] for m in multi], [False, False])
lst = L.resolve_readings(barcode=None,
                         text="DQ84bsHIRRMA TSK\nDH54V6HGRRMA TSK\nDv2NpvIYRRMA CMS", profiles=P_A)
check("a photo of a LIST yields every reference on it", len(lst), 3)
check("…all of them flagged for a person to check",
      all(x["confirm_required"] for x in lst), True)
check("nothing readable yields nothing, not a blank row",
      L.resolve_readings(barcode=None, text="no references here", profiles=P_A), [])
check("an org that declared nothing gets nothing from the TEXT of a photo",
      L.resolve_readings(barcode=None, text=A_LABEL, profiles=[]), [])
check("★ …but a decoded barcode still comes back for that org",
      [m["reference"] for m in L.resolve_readings(barcode={"references": ["DTHdkRH1RRMA"]},
                                                  text="", profiles=[])], ["DTHdkRH1RRMA"])


# ── G. the audit row ─────────────────────────────────────────────────────────────────────────────
section("G. what was read, what was confirmed, and the difference")
reading = L.resolve_reading(barcode={"best": None}, text="RMA: DTHdkRH1RRMA", profiles=TENANT_A)
same = L.scan_row(org_id="org-a", store_code=" 7710 ", reading=reading,
                  confirmed_reference="DTHdkRH1RRMA", source_photo_name="IMG_1.jpg",
                  read_by="rep@example.com")
check("the row keeps what the platform read", same["read_reference"], "DTHdkRH1RRMA")
check("the row keeps what the person confirmed", same["confirmed_reference"], "DTHdkRH1RRMA")
check("an unchanged reference is not flagged as corrected", same["corrected"], False)
check("the store code is trimmed", same["store_code"], "7710")
fixed = L.scan_row(org_id="org-a", store_code=None, reading=reading,
                   confirmed_reference="DTHdkRHlRRMA", source_photo_name=None, read_by=None)
check("★ a person's correction is recorded as a correction", fixed["corrected"], True)
check("…with both readings kept",
      (fixed["read_reference"], fixed["confirmed_reference"]),
      ("DTHdkRH1RRMA", "DTHdkRHlRRMA"))
check("no store is None, never an empty string", fixed["store_code"], None)

# ── H. an unread photo is not an empty one ───────────────────────────────────────────────────────
section("H. WHY a photo yielded nothing — a refusal is never reported as a bad photograph")
# THE DEFECT THIS PINS (2026-11-20). The screen printed "Nothing readable on this photo" in three
# different situations, only one of which was about the photograph. The vision read was being
# refused by the AI guard before it ran — the purpose was never registered and the call site read
# the verdict off the wrong field — and a store re-took photos of a label nothing would ever read.
# `unread_reason` is the ONE home both `/read` and `/read-batch` ask, so the two endpoints cannot
# drift into telling a rep different stories about the same photo.
from app.modules.storeops.dropoff_label_api import unread_reason as WHY      # noqa: E402

check("no label types declared is said as itself",
      WHY(profiles=[], ai_meta={"skipped": "no_label_types_declared"}, text=""),
      "no_label_types_declared")
check("…and still says itself when the guard is what reported it",
      WHY(profiles=[], ai_meta={"skipped": "ai_gate:not_storeops_operator"}, text=""),
      "no_label_types_declared")
check("★ a photo the text read was REFUSED on is not called unreadable",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:not_storeops_operator"}, text=""),
      "text_read_did_not_run")
check("★ …nor when the guard itself could not be reached",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate_unavailable:TimeoutError"}, text=""),
      "text_read_did_not_run")
# WHICH KIND of "did not run" — pinned separately (2026-11-28), because the one sentence that used
# to cover all of them ended "tell your manager the photo reading is not switched on", and a rep at
# a tenant that HAD it switched on was shown it six times while the real cause was a defect in the
# platform's own gate. A fault must never be reported as a setting, and a setting never as a fault.
check("★ a tenant that has this switched OFF is told that, not that something failed",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:disabled"}, text=""),
      "text_read_not_enabled")
check("★ …and so is a backend with no AI key — nothing is broken, it is just not on",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:no_key"}, text=""),
      "text_read_not_enabled")
check("a spent hourly allowance says so (it worked earlier and will work again)",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:rate_limited"}, text=""),
      "text_read_limit_reached")
check("…and so does a spent daily budget",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:budget_exhausted"}, text=""),
      "text_read_limit_reached")
check("★ THE LIVE DEFECT: a key the guard refuses is the PLATFORM's fault, not a setting",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:unknown_check"}, text=""),
      "text_read_did_not_run")
check("an unrecognised refusal code is treated as the platform's fault, never as a setting",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:some_code_shipped_later"}, text=""),
      "text_read_did_not_run")
check("CONTROL: 'off' and 'failed' really are different answers",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:disabled"}, text="")
      != WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:unknown_check"}, text=""))
# ★ WHERE THE SCREEN COPY LIVES, asked ONCE (2026-12-16, §CORE-96). These two checks used to open
# `page.tsx` and `.split("text_read_did_not_run:")[1]` on it. When the phone gained the same screen
# the sentences moved to `frontend/src/lib/dropoff-copy.ts` — one home, mirrored in `mobile/` — and
# this harness DIED with an IndexError instead of going red, which reads as a broken harness rather
# than as a finding (the §CORE-93 lesson, in the command you reach for to check it). So: one path,
# and a missing anchor FAILS the check rather than raising.
_COPY_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "frontend", "src", "lib", "dropoff-copy.ts")
_copy_src = open(_COPY_FILE, encoding="utf-8").read()


def _between(text, start, end):
    """The slice between two anchors, or '' when either is missing — never an IndexError."""
    i = text.find(start)
    if i < 0:
        return ""
    j = text.find(end, i + len(start))
    return text[i + len(start):] if j < 0 else text[i + len(start):j]


check("CONTROL: the screen-copy anchors still resolve (a dead read is not a pass)",
      bool(_between(_copy_src, "text_read_did_not_run:", "photo_format_not_readable")))
check("the screen never tells anybody to switch on something that IS on",
      "not switched on" in _between(_copy_src, "text_read_did_not_run:", "photo_format_not_readable"),
      False)
check("★ but a photo that WAS read and yielded nothing IS called unreadable",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "not_attempted"}, text="RED Fri 11/13 no reference"),
      "nothing_readable")
check("a bars-only read that found nothing is the photo's own fault, not a refusal",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "not_attempted"}, text=""), "nothing_readable")
check("an empty ai record is treated as 'nothing was refused'",
      WHY(profiles=TENANT_A, ai_meta={}, text=""), "nothing_readable")
check("CONTROL: the two answers really are different strings",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "ai_gate:x"}, text="")
      != WHY(profiles=TENANT_A, ai_meta={}, text=""))
# The screen must have a sentence for every reason this can return, or a rep sees a bare fallback.
import re as _re                                                             # noqa: E402
# The SAME one home as above — and both halves of it, because the phone carries a mirror of these
# words (mobile/ is a separate npm package and cannot import from frontend/, the §CORE-77 reason).
# A reason with a sentence on one surface and none on the other is a rep somewhere seeing a bare
# code, so coverage is asked of BOTH files or of neither.
_named = set(_re.findall(r"^\s{2}([a-z_]+):", _between(_copy_src, "const REASONS", "\n}"), _re.M))
_mobile_copy = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "mobile", "src", "lib", "dropoff-copy.ts"),
                    encoding="utf-8").read()
_named_app = set(_re.findall(r"^\s{2}([a-z_]+):", _between(_mobile_copy, "const REASONS", "\n}"), _re.M))
check("the phone's copy of the sentences names exactly the same reasons", sorted(_named ^ _named_app), [])
_returned = {"no_label_types_declared", "nothing_readable", "text_read_did_not_run",
             "text_read_not_enabled", "text_read_limit_reached"}
check("every reason the server can return has a sentence on the screen",
      sorted(_returned - _named), [])
check("CONTROL: the screen-copy scan actually found the reasons",
      "nothing_readable" in _named and "text_read_did_not_run" in _named)

# ── H3. a read that was MADE and FAILED is not a photo with nothing on it ───────────────────────
section("H3. a FAILED text read is reported as a platform fault, never as a bad photograph")
# THE LIVE DEFECT (2027-01-01). Between 28 and 31 December 2026 every drop-off read came back
# `BadRequestError: 400 You have reached your specified API usage limits` — this platform's own AI
# account, nothing to do with the photograph — and the screen printed "Nothing readable on this
# photo — check it shows the barcode or the reference line". 24 reads, four days, and a store person
# re-photographing a label that was never going to be read. THE CLASS, which §H already fixed for
# the OTHER half of the same meta: `transcribe_label` reports `skipped` for a call that was never
# made and `error` for a call that WAS made and raised, and only `skipped` was ever asked about, so
# every provider failure fell past six correct branches into the photograph's-fault one.
from app.modules.billing import ai_meter as _METER                           # noqa: E402

_LIVE_ERROR = ("BadRequestError: 400 You have reached your specified API usage limits. "
               "You will regain access on 2027-01-01 at 00:00 UTC")
check("★ THE LIVE DEFECT: the spend cap that stopped 24 reads is the PLATFORM's fault",
      WHY(profiles=TENANT_A, ai_meta={"error": _LIVE_ERROR}, text=""), "text_read_did_not_run")
for _e in ("APITimeoutError: request timed out", "InternalServerError: 500 overloaded",
           "AuthenticationError: 401 invalid x-api-key", "RateLimitError: 429 too many requests",
           "ConnectionError: [Errno 111] Connection refused"):
    check("…and so is %s" % _e.split(":")[0],
          WHY(profiles=TENANT_A, ai_meta={"error": _e}, text=""), "text_read_did_not_run")
check("a failed read still yields to a tenant that declared nothing (nothing to match against)",
      WHY(profiles=[], ai_meta={"error": _LIVE_ERROR}, text=""), "no_label_types_declared")
check("a read that failed but still returned TEXT is judged on the text, as before",
      WHY(profiles=TENANT_A, ai_meta={"error": "x"}, text="RED Fri 11/13"), "nothing_readable")
check("CONTROL: 'it failed' and 'it found nothing' really are different answers",
      WHY(profiles=TENANT_A, ai_meta={"error": _LIVE_ERROR}, text="")
      != WHY(profiles=TENANT_A, ai_meta={}, text=""))

# ONE FACT, ONE HOME, DEREFERENCED. The fact "this AI result records a call that failed" lives in
# `billing/ai_meter.attempt_failed` — the module every call site already hands this exact string to
# via `record(..., error=...)` — and a surface READS it. A second spelling of `meta.get("error")` at
# a surface is the future divergence the house forbids, so the sweep below fails the build if one
# appears, and the negative control proves the sweep can go red.
check("the one home refuses to judge anything that is not a result meta",
      [_METER.attempt_failed(x) for x in (None, "", "error", 7, [], {})], [False] * 6)
check("…and a call that was never MADE is not a call that failed",
      _METER.attempt_failed({"skipped": "ai_gate:disabled"}), False)
check("…nor is a successful read", _METER.attempt_failed({"model": "m", "response": object()}),
      False)
check("★ presence is the whole fact — the vendor's sentence is never parsed",
      all(_METER.attempt_failed({"error": e}) for e in ("x", _LIVE_ERROR, "Boom: 1")))
check("CONTROL: an empty error string is not a failure (nothing was recorded)",
      _METER.attempt_failed({"error": "   "}), False)

_WHY_SRC = _re.search(r"\ndef unread_reason\(.*?\n(?=\n\n|# )", open(
    os.path.join(HERE, "app", "modules", "storeops", "dropoff_label_api.py"),
    encoding="utf-8").read(), _re.S)
_why_body = _WHY_SRC.group(0) if _WHY_SRC else ""
check("CONTROL: the source scan found `unread_reason` (a dead read is not a pass)",
      "text_read_did_not_run" in _why_body)
check("★ the screen DEREFERENCES the one home", "attempt_failed(" in _why_body)
check("★ …and does not spell the error key itself (a second copy is a future divergence)",
      'get("error")' in _why_body or "['error']" in _why_body, False)

# THE SIBLING, fixed in the same change (owner 2026-09-20: find the siblings before you ship). The
# POS receipt import answers the SAME question about the SAME two-shape meta, and its own comment
# named two causes while a failed call landed there as a third, unnamed.
_POS_SRC = open(os.path.join(HERE, "app", "modules", "pos", "router.py"), encoding="utf-8").read()
_pos_branch = _between(_POS_SRC, "def receipt_import_create", "def receipt_imports_list")
check("CONTROL: the sibling's branch was found", "imported\": False" in _pos_branch)
check("★ the POS receipt import reads the same one home", "attempt_failed(" in _pos_branch)
check("★ …and does not spell the error key itself either",
      'raw_ocr.get("error")' in _pos_branch, False)
check("★ …and says something DIFFERENT when the read failed",
      _pos_branch.count("Couldn't read the receipt automatically") == 1
      and "nothing on your side needs changing" in _pos_branch)

# ── I. a refusal leaves a record ─────────────────────────────────────────────────────────────────
section("I. the guard's refusal is AUDITED — a denial nobody records is not a signal")
# WHY (2026-11-20). The first real refusal in production left NO audit row, because `_transcribe`
# returned early without one. The reason had to be reconstructed from the refused person's role row
# instead of read from the trail. Every other adopter of the guard audits refusals, and this
# module's own header says a wall of denials IS the signal that something is wrong.
import inspect as _inspect                                                   # noqa: E402
from app.modules.storeops import dropoff_label_api as _API                   # noqa: E402
from app.modules.core import control_box as _CB                              # noqa: E402

_src = _inspect.getsource(_API._transcribe)
_refusal = _src[_src.index("decision_allows(decision)"):]
check("the refusal branch audits before it returns",
      "_ai_gate.audit(" in _refusal and _refusal.index("_ai_gate.audit(") < _refusal.index("return"))
check("it audits through the SHARED row builder, not a shape of its own",
      "ai_audit_row(" in _refusal)
check("…carrying this purpose, so the row is findable by it", "purpose=AI_PURPOSE" in _refusal)
check("a failing audit never costs the person their read (the typing path must survive)",
      "except Exception:" in _refusal and "pass" in _refusal)
check("CONTROL: the scan is reading the real refusal branch, not the whole file",
      "transcribe_label(" not in _refusal.split("return")[0])

# ── J. the subject's shape has ONE home ─────────────────────────────────────────────────────────
section("J. the photo's guard subject is BUILT by the guard, never formatted here")
# THE DEFECT THIS PINS (2026-11-28). This module formatted its own subject — `"photo:" + digest` —
# and a colon is not legal in a `registry_key` subject, so the guard refused every photograph in
# every tenant with `unknown_check` from the day the feature shipped. The producer and the validator
# now live in the same file (`core/control_box.digest_subject_key` / `validate_check_key`), and this
# check fails the build if this module starts formatting one again.
_subj_src = _inspect.getsource(_API._photo_subject)
check("it asks control_box for the key", "digest_subject_key(" in _subj_src)
check("★ it does NOT hash or format one of its own", "hashlib" in _subj_src or "sha256" in _subj_src,
      False)
check("★ …and no colon is spelled anywhere in it (the character that broke it)",
      ":" in _subj_src.split('"""')[-1], False)
check("★ a photo format the model cannot read is said as the PHOTO's problem, not the platform's",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "unsupported_photo_format"}, text=""),
      "photo_format_not_readable")
check("★ …and so is a photo too large to send",
      WHY(profiles=TENANT_A, ai_meta={"skipped": "photo_too_large_to_read"}, text=""),
      "photo_too_large")
check("the transcriber refuses an unreadable format BEFORE it spends anything",
      L.transcribe_label(bytes(4) + b"ftypheic" + bytes(40), "jpg", model="m", timeout_s=1,
                         max_retries=0, api_key="k")[1].get("skipped"),
      "unsupported_photo_format")
check("…and names the format in the refusal it hands back",
      "HEIC" in (L.transcribe_label(bytes(4) + b"ftypheic" + bytes(40), "jpg", model="m",
                                    timeout_s=1, max_retries=0,
                                    api_key="k")[1].get("refused_because") or ""))
check("a photo past the provider's size ceiling is refused before it is encoded",
      L.transcribe_label(b"\xff\xd8\xff" + bytes(11 * 1024 * 1024), "jpg", model="m",
                         timeout_s=1, max_retries=0, api_key="k")[1].get("skipped"),
      "photo_too_large_to_read")
check("CONTROL: a real JPEG is NOT refused by either guard (it gets as far as the call)",
      L.transcribe_label(b"\xff\xd8\xff" + bytes(400), "jpg", model="m", timeout_s=1,
                         max_retries=0, api_key="k")[1].get("skipped") is None)
check("the key it returns satisfies the guard's own validator",
      _CB.validate_check_key(_API._photo_subject(b"jpeg"), [_API._photo_subject(b"jpeg")])
      == _API._photo_subject(b"jpeg"))


# ── K. A BARCODE ON THE PAGE IS NOT AUTOMATICALLY THIS PACKAGE'S REFERENCE (§STOREOPS-12.4) ───────
# MEASURED from a real customer drop-off photographed 2026-11-29: the package carried The UPS
# Store's own "Drop-Off Package Receipt" instead of the carrier label. It prints the Amazon
# reference as text and carries a barcode of its OWN — the iShip receipt id. Before this section
# the receipt id came back as the reference with confirm_required False.
section("K. a decode is a fact about the bars, not about the package")

RECEIPT_ID = "EEB53D0B28464DF98B378A3D7DE37CE8"
RECEIPT_TEXT = (
    "Drop-Off Package Receipt: 1 of 1\n"
    "THIS IS NOT A SHIPPING LABEL. PLEASE SAVE FOR YOUR RECORDS.\n"
    "DROP-OFF LOCATION: The UPS Store #7710, 2224 AVENUE U, BROOKLYN NY 11229-3648\n"
    "DROP-OFF DATE/TIME: Thu 17 Sep 2026 3:45 PM\n"
    "TRACKING/REFERENCE\nD2N\u00d8RfHYRRMA\n"          # a slashed ZERO, as the receipt prints it
    "CARRIER & SERVICE  Contact Amazon for status\nWEIGHT 5.0 lb\n"
    + RECEIPT_ID + "\nPowered by iShip(r) :S  09/17/2026 12:45 PM Pacific Time\n"
)

# K1 REPRODUCE the defect, by running the OLD rule rather than asserting it from memory: "any
# decode wins, and a decode never needs confirmation".
def _old_order(decoded, text, profiles):
    if (decoded or "").strip():
        hit = L.matches_any(decoded, profiles or [])
        return {"source": "barcode", "reference": decoded,
                "matched_declaration": hit is not None, "confirm_required": False}
    return {"source": None, "reference": None, "confirm_required": True}


_was = _old_order(RECEIPT_ID, RECEIPT_TEXT, TENANT_A)
check("K1 REPRODUCE the old order returned the receipt's own id as the reference",
      _was["reference"], RECEIPT_ID)
check("K1b …with full confidence, which is what printed a barcode nobody is holding the package by",
      _was["confirm_required"], False)

k = L.resolve_reading(barcode={"best": RECEIPT_ID}, text=RECEIPT_TEXT, profiles=TENANT_A)
check("K2 the declared PRINTED reference wins over bars that match no declaration",
      k["reference"], "D2N0RfHYRRMA")
check("K3 …attributed to the text, not the bars", k["source"], "text")
check("K4 …and confirmed by a person, as every text read is", k["confirm_required"], True)
check("K5 the receipt's own code is NOT returned as the reference",
      RECEIPT_ID not in str(k["reference"]), True)
check("K6 …but it is not thrown away either — the page says what else it carries",
      k["other_codes"], [RECEIPT_ID])
check("K7 the slashed zero the receipt prints is read as a zero",
      "\u00d8" not in k["reference"], True)
check("K8 …and what was re-drawn is reported, never silently presented",
      [(d["printed"], d["read_as"]) for d in k["redrawn"]], [("\u00d8", "0")])

# K9-K11: the ONE home, and the rule it encodes.
check("K9 bars in the declared shape DO carry the reference",
      L.decode_carries_the_reference("DTHdkRH1RRMA", TENANT_A), True)
check("K10 the receipt's own id does not", L.decode_carries_the_reference(RECEIPT_ID, TENANT_A), False)
check("K11 …and neither does anything, for a tenant that declared nothing",
      L.decode_carries_the_reference("DTHdkRH1RRMA", []), False)

# K12-K14: an unmatched decode with NO declared text to prefer is still a reading.
ku = L.resolve_reading(barcode={"best": RECEIPT_ID}, text="no reference printed here",
                       profiles=TENANT_A)
check("K12 an unmatched decode is still returned — a package on a shelf helps nobody",
      ku["reference"], RECEIPT_ID)
check("K13 …but it asks for eyes", ku["confirm_required"], True)
check("K14 …and names why", ku["reason"], "decoded_code_matches_no_declared_label_type")

# K15-K17: the bulk form ranks identically.
kb = L.resolve_readings(barcode={"references": [RECEIPT_ID]}, text=RECEIPT_TEXT, profiles=TENANT_A)
check("K15 in bulk too, the declared printed reference is what comes back",
      [x["reference"] for x in kb], ["D2N0RfHYRRMA"])
check("K16 …from the text", [x["source"] for x in kb], ["text"])
kb2 = L.resolve_readings(barcode={"references": [RECEIPT_ID]}, text="nothing here",
                         profiles=TENANT_A)
check("K17 …and an unmatched decode alone still comes back, flagged",
      [(x["reference"], x["confirm_required"]) for x in kb2], [(RECEIPT_ID, True)])

# K18-K19: NEGATIVE CONTROLS — the strong case must not have been weakened.
kg = L.resolve_readings(barcode={"references": ["DTHdkRH1RRMA", "DxJKPcHgRRMA"]},
                        text=RECEIPT_TEXT, profiles=TENANT_A)
check("K18 NEG declared decodes still win outright and need no confirmation",
      [(x["reference"], x["source"], x["confirm_required"]) for x in kg],
      [("DTHdkRH1RRMA", "barcode", False), ("DxJKPcHgRRMA", "barcode", False)])
check("K19 NEG a glyph alias is not a look-alike: 0 and O are still never substituted",
      L.normalize_glyphs("D0O1lRRMA"), "D0O1lRRMA")

# K20: the API must not skip the text read when the bars matched nothing — the second copy of the
# same assumption, which is what made the printed reference unreachable on this receipt.
_api_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "app", "modules", "storeops", "dropoff_label_api.py"),
                encoding="utf-8").read()
check("K20 both read endpoints gate the text read on decode_carries_the_reference, not on a decode",
      _api_src.count("decode_carries_the_reference"), 2)
check("K21 …and neither still gates it on a bare decode",
      ('if not barcode.get("best") and not body.get("skip_text")' not in _api_src
       and 'if not barcode.get("references") and not body.get("skip_text")' not in _api_src), True)

# K22: the SCREEN must read the server's verdict, not re-derive it from the source.
_page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend", "src",
                          "app", "(platform)", "storeops", "dropoff-barcode", "page.tsx"),
             encoding="utf-8").read()
check("K22 the page asks for eyes on the server's confirm_required",
      "r.include && r.reading.confirm_required" in _page, True)
check("K23 …and no longer keeps its own copy of that decision",
      "r.include && r.source !== 'barcode'" not in _page, True)


print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
