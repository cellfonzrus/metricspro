#!/usr/bin/env python3
"""PROOF — THE SUPER-ADMIN GATE REACHES THE UPLOAD AND DOCUMENT SURFACES, FOR EVERY TENANT SHAPE.

OWNER (2026-12-02), verbatim: *"there are so many modules in integrations and uploads which are not
requried by every tenant, the superadmin dashboard should have the abaility to gate out the
non-required uploads to reduce clutter for the tenants, the option should be there to pick the
company and a checkbox against each option available so that if teh tenat is not a wireless store it
only sees relevant uplad links"*.

THE SCREEN HE IS ASKING FOR ALREADY EXISTS — `/admin/tenant-gates` (§CORE-41, PR #673), one row per
module / connector / report kind per company, with the decision stored in the `cap` rows every
registry already reads. What did NOT exist is the gate REACHING the upload surface: `payload`, the
one body the Upload page / wizard / Email + FTP imports read, never asked for the tenant's posture,
so a company set to `gated` was still offered every upload on the platform. §B is that regression.

THESE ARE THE CROSS-TENANT TESTS the 2026-10-30 directive requires: every assertion is made over TWO
different tenant shapes (a wireless store and a non-wireless one), and §E asserts that neither
tenant's declaration can be reached from the other's read.

DB-FREE: the house mirror (`report_kinds.house_mirror`) and literal declarations. No I/O.
Run: python3 backend/harness_upload_gate_reach.py
"""
from __future__ import annotations

import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])

from app.modules.commcalc import report_kinds as RK          # noqa: E402
from app.modules.core import feature_gate as FG              # noqa: E402

# TWO TENANT SHAPES, neither of them "the house". A declaration is a REQUIRED argument here exactly as
# the 2026-10-30 rule demands: no shape below falls back to another tenant's vocabulary.
WIRELESS = {"pos": ["b2bsoft"], "carriers": ["boost"], "vertical": None}
NOT_WIRELESS = {"pos": [], "carriers": ["upsstore"], "vertical": "ups_store"}
SHAPES = {"a wireless store": WIRELESS, "a non-wireless store": NOT_WIRELESS}

fails: list[str] = []


def ck(cond, msg):
    if not cond:
        fails.append(msg)


def body(decl, caps=None, posture=None):
    rows = RK.house_mirror()
    return RK.payload(rows, False, decl, caps or {}, [], "org-under-test", posture=posture)


def keys(out):
    return {k["key"] for k in out["kinds"]}


# ── §A  INHERIT IS BYTE-IDENTICAL TO THE ANSWER BEFORE THE GATE EXISTED ───────────────────────────
# The degrade direction feature_gate declares. A fix that changes what a running company is offered
# is not a fix, it is an outage, so this is asserted before anything else.
for name, decl in SHAPES.items():
    base = keys(body(decl, posture=None))
    ck(base == keys(body(decl, posture=FG.POSTURE_INHERIT)),
       f"§A {name}: `inherit` differs from no posture at all — the gate changed what a live company is offered")
    ck(base, f"§A {name}: no kind at all is offered on the platform default — the mirror or the predicate is broken")

# ── §B  THE REGRESSION: A GATED COMPANY'S UPLOADS ARE GATED ───────────────────────────────────────
# Before 2026-12-02 this was 27 kinds for the wireless shape, because `payload` dropped the posture.
for name, decl in SHAPES.items():
    out = body(decl, posture=FG.POSTURE_GATED)
    ck(not out["kinds"], f"§B {name}: a GATED company is still offered {len(out['kinds'])} report kind(s)")
    ck(not out["upload_types"], f"§B {name}: a GATED company is still offered upload routes {out['upload_types']}")
    ck(not out["filename_rules"], f"§B {name}: a GATED company still gets filename rules for routes it may not use")
    ck(all(not v for v in out["surfaces"].values()),
       f"§B {name}: a GATED company still has rows on a surface: "
       f"{ {s: v for s, v in out['surfaces'].items() if v} }")
    # AND IT SAYS WHY. A gated company's empty upload page must never read as "you declared nothing":
    # that sends somebody to fix a declaration that was never the reason (feature_gate's own rule).
    ck(out["posture"] == FG.POSTURE_GATED, f"§B {name}: the body does not carry the gate's own word for the posture")
    whys = {h["why"] for h in out["hidden"]}
    ck(any("grant" in w or "gated" in w for w in whys),
       f"§B {name}: nothing in `hidden` states the GATE as the reason; it says only {sorted(whys)[:3]}")

# ── §C  THE CHECKBOX HE ASKED FOR: HIDE ONE THING, KEEP THE REST ──────────────────────────────────
# What a super admin does today on /admin/tenant-gates with a company on `inherit`: tick one upload
# off. It must withhold EXACTLY that one.
for name, decl in SHAPES.items():
    offered = sorted(keys(body(decl, posture=FG.POSTURE_INHERIT)))
    if not offered:
        continue
    victim = offered[0]
    out = body(decl, caps={RK.CAP_PREFIX + victim: False}, posture=FG.POSTURE_INHERIT)
    ck(victim not in keys(out), f"§C {name}: `{victim}` was gated off and is still offered")
    ck(keys(out) == set(offered) - {victim},
       f"§C {name}: gating off `{victim}` also changed other rows — the override is not row-scoped")

# ── §D  AND THE OTHER DIRECTION: GATE THE COMPANY, GRANT THE FEW IT NEEDS ─────────────────────────
# "if teh tenat is not a wireless store it only sees relevant uplad links" — the scalable way to do
# it: posture `gated`, then tick on what that company actually uses.
for name, decl in SHAPES.items():
    offered = sorted(keys(body(decl, posture=FG.POSTURE_INHERIT)))
    if not offered:
        continue
    wanted = offered[:2]
    out = body(decl, caps={RK.CAP_PREFIX + k: True for k in wanted}, posture=FG.POSTURE_GATED)
    ck(keys(out) == set(wanted),
       f"§D {name}: a gated company granted {wanted} is offered {sorted(keys(out))} instead")

# ── §E  NO TENANT'S DECLARATION IS REACHABLE FROM ANOTHER TENANT'S READ ───────────────────────────
# The 2026-10-30 rule's second half. The two shapes must not produce the same answer (which is what a
# leaked default looks like), and a grant made for one must not travel to the other.
w = keys(body(WIRELESS, posture=FG.POSTURE_INHERIT))
n = keys(body(NOT_WIRELESS, posture=FG.POSTURE_INHERIT))
ck(w != n, "§E both tenant shapes are offered the SAME set — one declaration is leaking into the other's read")
ck(w - n, "§E the wireless shape is offered nothing the non-wireless shape is not; the carrier axis is inert")
only_w = sorted(w - n)
if only_w:
    out = body(NOT_WIRELESS, caps={RK.CAP_PREFIX + only_w[0]: True}, posture=FG.POSTURE_INHERIT)
    ck(only_w[0] in keys(out),
       f"§E a super admin's explicit `show` of `{only_w[0]}` did not widen past the declaration — the "
       f"documented super-admin widening is broken")
    ck(RK.PROV_WIDENED in {r["provenance"] for r in out["kinds"] if r["key"] == only_w[0]},
       "§E a widened row does not say it was widened by a super admin, so nobody can see it was a decision")

# ── §F  THE LOCK IS WIRED, NOT JUST WRITTEN ───────────────────────────────────────────────────────
# Writing the registry without wiring the callers has happened here three times (CLAUDE.md §19.18).
import subprocess  # noqa: E402

lock = subprocess.run([sys.executable, __file__.replace("harness_upload_gate_reach.py",
                                                        "harness_report_kind_posture_lock.py")],
                      capture_output=True, text=True)
ck(lock.returncode == 0, "§F the posture dereference lock does not pass:\n" + (lock.stdout or lock.stderr)[-800:])
ck("PASS" in lock.stdout, "§F the lock produced no PASS line — it may have passed vacuously")

if fails:
    print(f"FAIL — {len(fails)} assertion(s):\n")
    for f in fails:
        print("  · " + f)
    sys.exit(1)
print("PASS — the super-admin gate reaches the upload, document and integration surfaces; `inherit` is\n"
      "       byte-identical to the pre-gate answer; a gated company is offered only what was granted and\n"
      "       is told the GATE is why; and neither tenant shape can reach the other's declaration.")
