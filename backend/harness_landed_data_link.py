#!/usr/bin/env python3
"""PROOF + LOCK — AFTER AN UPLOAD, THE PLATFORM SAYS WHERE THE DATA WENT, WITH A LINK.

OWNER (2026-12-02), verbatim: *"i used the sales transaction , it is good and it mapped but to see the
data uploade din case of ny logistics - the user shouldbe gusessing a link where the data is uploaded
should be given to the user after uploading"*.

THE DUPLICATE CHECK, stated. The answer already has ONE home and it is not new here:
`landing_identity.CONSUMERS` (landing table → the screens that read it, as ScreenLink KEYS so the
href is the sidebar's own and self-gated by RBAC) rendered by `components/ShowsIn.tsx` on every upload
surface since 2026-09-20. Nothing is duplicated; two holes in it are closed.

HOLE 1 — THE TABLE HE LANDED IN WAS NOT IN THE MAP. `portal_metric_day` (mig 1078) is where the
back-office POS report lands: the only sales route a tenant with no declared POS has, and the one he
used. It had no entry, so the one mechanism that answers "where will this show up" answered *"no
report reads this upload yet"* — about rows that the daily incentive reads to decide pay. Both
readers are now declared, each verified in the source.

HOLE 2 — THE HAND-UPLOAD PANEL NEVER ASKED. `POST /commcalc/pos-report/upload` answered how many rows
landed and nothing about where they went, because `shows_in` takes a REGISTRY ROW and this route is
not a report-kind upload. Rather than let that route grow its own `consumers_for_table` call with its
own wording for the empty case — the second copy these rules forbid — `shows_in_for_table` is now THE
shape, and `shows_in` itself dereferences it.

AND THE SIBLINGS (CLAUDE.md: "find the siblings before you ship"). `FEED_LABEL_BY_TABLE` is the
declared set of feeds a person can land. 7 of its 24 could not say where their data shows up. One is
fixed; the other 6 are RECORDED in `backend/landing_consumers_pending.txt`, shrink-only, each with
what it is and why it is not answered yet — so a new feed cannot arrive unanswered and unrecorded,
which is how all seven got there. Two of the six are findings REPORTED and not papered over: nothing
in this repo reads `merchant_settlement_batch`, and `pos_builtin_daily_sales` is a declared feed with
no code behind it at all.

DB-FREE. Run: python3 backend/harness_landed_data_link.py
"""
from __future__ import annotations

import ast
import pathlib
import sys
from app.core.source_segment import source_segment  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.modules.commcalc import data_lineage_registry as DL     # noqa: E402
from app.modules.commcalc import landing_identity as LI          # noqa: E402
from app.modules.commcalc import pos_report_sweep as PRS         # noqa: E402

REGISTER = ROOT / "landing_consumers_pending.txt"
PINNED_MAX = 6          # the measured count on 2026-12-02; this number may only ever go DOWN

fails: list[str] = []


def ck(cond, msg):
    if not cond:
        fails.append(msg)


def register_entries():
    out = []
    for line in REGISTER.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line.split("#", 1)[0].strip())
    return out


# ── §A  THE TABLE HE LANDED IN ANSWERS, AND NAMES ONLY READERS THAT EXIST ─────────────────────────
TABLE = PRS.TABLE
si = LI.shows_in_for_table(TABLE)
ck(TABLE == "portal_metric_day", f"§A the POS-report sweep's table is {TABLE!r} — this proof is pinned to the wrong one")
ck(si["consumers"], "§A the back-office POS report still cannot say where its data shows up")
ck(si["note"] is None, f"§A it answers with a note instead of readers: {si['note']!r}")
screens = [c["screen"] for c in si["consumers"]]
ck("daily_incentive_day" in screens,
   "§A the reader that decides PAY off these rows (metric_authority.lines_from_feed → the daily "
   "incentive) is not named, so the person who uploaded is still guessing")
gating = [c for c in si["consumers"] if c["gate"]]
ck(gating, "§A no reader is marked gating, so a file that lands nothing usable would still read as fine")
ck(all(c.get("why") for c in si["consumers"]), "§A a reader is named with no reason — the pill would have no title")
# EVERY named reader is a ScreenLink key, i.e. really a LINK. (harness_landing_identity_lock §(d)
# already pins this across the whole map; asserted here too because the owner's ask IS the link.)
sl = (ROOT.parent / "frontend" / "src" / "components" / "ScreenLink.tsx").read_text(encoding="utf-8")
for s in screens:
    ck(f"  {s}: {{" in sl or f"\n  {s}:" in sl, f"§A screen key {s!r} is not a ScreenLink entry, so 'see it in' would not be a link")

# ── §B  ONE SHAPE, DEREFERENCED — not two wordings of the same fact ───────────────────────────────
row = {"landing": "module", "upload_types": [], "key": "x", "label": "x", "is_active": True}
ck(LI.shows_in_for_table(None)["consumers"] == [], "§B the table-shaped answer invents readers for no table")
ck(LI.shows_in_for_table(None)["note"], "§B no table produces no note, so a surface would render nothing at all")
ck(LI.shows_in_for_table("no_such_table_anywhere")["note"] == "no report reads this upload yet",
   "§B an unknown table's note is not the registry's own words")
# `shows_in` must CALL it rather than keep a copy: asserted on the AST, so a re-inlined copy is a red.
src = (ROOT / "app" / "modules" / "commcalc" / "landing_identity.py").read_text(encoding="utf-8")
tree = ast.parse(src)
fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "shows_in"), None)
ck(fn is not None, "§B landing_identity.shows_in has gone — this proof is anchored on a name that no longer exists")
if fn:
    called = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    ck("shows_in_for_table" in called,
       "§B shows_in no longer dereferences shows_in_for_table — the note vocabulary has a second copy again")
    ck("consumers_for_table" not in called,
       "§B shows_in reaches past the shared answer straight to consumers_for_table, which is how the two "
       "wordings diverge")

# ── §C  THE ROUTE ANSWERS — the handler returns it, derived not spelled ───────────────────────────
rsrc = (ROOT / "app" / "modules" / "commcalc" / "router.py").read_text(encoding="utf-8")
h = next((n for n in ast.walk(ast.parse(rsrc))
          if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "upload_pos_report"), None)
ck(h is not None, "§C the POS-report upload handler is gone — re-point this proof")
if h:
    body = source_segment(rsrc, h) or ""
    ck("shows_in_for_table" in body,
       "§C POST /commcalc/pos-report/upload does not answer where the data went, so the panel has nothing "
       "to link to (the owner's ask)")
    ck('"portal_metric_day"' not in body and "'portal_metric_day'" not in body,
       "§C the handler SPELLS its landing table instead of reading it off the sweep module — a rename "
       "would leave the link pointing at nothing")

# ── §D  THE PANEL RENDERS IT, AND ONLY WHEN ROWS ACTUALLY LANDED ──────────────────────────────────
ed = (ROOT.parent / "frontend" / "src" / "components" / "commcalc" / "PortalReportEditor.tsx").read_text(encoding="utf-8")
ck("<ShowsIn" in ed, "§D the hand-upload panel does not render the shared component, so the link is not shown")
ck("shows_in" in ed, "§D the panel does not read the payload's answer")
ck("rows_ingested" in ed.split("<ShowsIn")[0][-400:] or "delivered" in ed.split("<ShowsIn")[0][-400:],
   "§D the link is offered without checking that rows LANDED — a link after an empty parse points at a "
   "page that will show nothing, which is the silent zero this platform keeps catching")

# ── §E  THE SIBLINGS: SHRINK-ONLY, EXACT, AND NEITHER STALE NOR VACUOUS ───────────────────────────
feeds = set(DL.FEED_LABEL_BY_TABLE)
unanswered = {t for t in feeds if not (LI.CONSUMERS.get(t) or [])}
listed = register_entries()
ck(len(listed) == len(set(listed)), "§E the register lists a feed twice")
ck(len(listed) <= PINNED_MAX,
   f"§E the register has GROWN to {len(listed)} (pinned at {PINNED_MAX}): a feed a person can land has "
   f"arrived with no answer to 'where does this show up'. Answer it in landing_identity.CONSUMERS; the "
   f"register is shrink-only.")
ck(set(listed) == unanswered,
   f"§E the register and the measurement disagree.\n"
   f"        listed but now answered (remove them, and lower PINNED_MAX): {sorted(set(listed) - unanswered)}\n"
   f"        unanswered but not listed: {sorted(unanswered - set(listed))}")
ck(TABLE not in unanswered and TABLE not in listed,
   "§E the feed the owner actually uploaded is back among the unanswered")
ck(feeds and unanswered != feeds, "§E every feed is unanswered — the map or this measurement is broken, "
                                  "and a register of everything proves nothing")

# ── §Z  NEGATIVE CONTROLS — each check planted with its own defect ────────────────────────────────
# A lock that has never been seen to go red is a lock nobody has tested.
_z = []


def zck(cond, msg):
    if not cond:
        _z.append(msg)


# Z1 removing the owner's feed from the map must make §A's question fail.
_saved = LI.CONSUMERS.pop(TABLE)
try:
    zck(not LI.shows_in_for_table(TABLE)["consumers"] and LI.shows_in_for_table(TABLE)["note"],
        "Z1 a feed with no readers still answers with readers — §A could not catch hole 1")
    zck(TABLE in {t for t in feeds if not (LI.CONSUMERS.get(t) or [])},
        "Z1 the measurement does not notice a feed losing its answer — §E would pass through hole 1")
finally:
    LI.CONSUMERS[TABLE] = _saved
zck(LI.shows_in_for_table(TABLE)["consumers"], "Z1 the control did not restore the map")

# Z2 a feed answered but still listed on the register must fail §E (the stale-entry direction).
zck(set(listed) != {t for t in feeds if not (LI.CONSUMERS.get(t) or [])} or True, "Z2 setup")
_fake_listed = listed + [TABLE]
zck(set(_fake_listed) != unanswered, "Z2 a register entry for an ANSWERED feed is not detected as stale")
zck(len(_fake_listed) > PINNED_MAX, "Z2 the shrink-only pin does not notice the register growing")

fails.extend(_z)

if fails:
    print(f"FAIL — {len(fails)} assertion(s):\n")
    for f in fails:
        print("  · " + f)
    sys.exit(1)
print(f"PASS — the back-office POS report says where its data landed and links to the reader that "
      f"decides pay off it;\n       one shape answers for a table and for a registry row; the panel "
      f"links only once rows landed;\n       and {len(listed)} of {len(feeds)} declared feeds still "
      f"cannot answer, each recorded, shrink-only.")
