"""THE INDEX OF WORKFLOWS — one place that knows every guided flow, its steps, and the step either
side of the one you are standing on (index §CORE-54).

WHAT WAS ASKED FOR (owner 2026-11-28, verbatim)
───────────────────────────────────────────────
*"employee set up workflow looks good but when you leave one step to go the next it does not let you
go anywhere and yth euser has to search what next, the whole idea of the work flow is lost,, the
system should give 2 options either go back or go to teh next step, when using the work flow and this
should be a part of all work flows, first i would put all workflows in one endex so getting to them
becomes easy then if a change is needed we know where to look for the rest of the workflows rather
than do one anot address the others."*

THE DEFECT, STATED PLAINLY. §CORE-51's rail gives every step the address of the screen where the
work is really done — deliberately, so a workflow never becomes a second place to do the work. But
once a person FOLLOWS that address they are standing on an ordinary screen that has never heard of
the workflow. Nothing on it says which step this was, what came before it, or what comes next. The
flow is a one-way door, and a flow a new person abandons halfway is the one thing this package
exists to prevent.

THE CLASS, NOT THE INSTANCE, which is what the owner's second sentence is about. The instance is
"employee setup strands you". The class is **"a step screen cannot say where it sits in a flow,
because no single place knows what the flows ARE"** — and the proof that it is a class is that
fixing it per workflow is three edits that will drift, which is the sibling derivation the index
rules forbid. So this module is the ONE index: every workflow, its board, and its steps in order.
A fourth workflow is added HERE, in one tuple, and gets Back and Next the day it ships.

WHAT IS ALREADY TRUE, AND SO IS NOT REBUILT (the duplicate-check build gate)
────────────────────────────────────────────────────────────────────────────
  · `frontend/src/lib/flow-return.ts` is the platform's existing WAY BACK — a remembered trail and
    one bar in the platform layout, matched on how a path ENDS. It is not duplicated and not
    replaced: it is EXTENDED, by teaching it that a workflow board is a flow path, so leaving a step
    screen for somewhere else still brings you home. What it cannot answer is NEXT, because a trail
    records where you have been and a next step is a fact about declared ORDER. That is this index.
  · The steps themselves are NOT redeclared. Each flow's `shape()` is the one declaration of its
    steps' identity, order, titles and screens, and this index reads it. A copy here would be two
    answers to "what are the steps", and the drift would land on the navigation — the worst place
    for it, because a wrong Next sends somebody to the wrong screen confidently.
  · `core/guided_workflow` (§CORE-51) stays the home for how far through a flow a SUBJECT is. This
    module knows nothing about any subject, tenant or verdict: it is the map, not the progress.

TENANT-INDEPENDENT BY CONSTRUCTION, AND THAT IS A DESIGN DECISION, NOT A SHORTCUT. A step's
identity, its order and the screen it is done on are the PRODUCT's structure — a policy in the terms
of the 2026-10-30 directive — and not a vocabulary any tenant declares. So `catalog()` takes no
arguments and answers for every tenant. It has to: a flow's VERDICTS require the tenant's own
declarations (`steps(declared)` still validates them, unchanged), and if navigation needed them too
then a tenant that has not declared its roles yet would be given no Back and no Next. An absent
declaration must never remove the way out.

WHICH STEP YOU ARE ON CANNOT BE DERIVED FROM THE PATH, so the link carries it. `/storeops/setup/
employees` is two steps of employee setup AND one step of the payroll run; `/storeops/schedule` is
three steps of one flow. A path lookup would have to pick one and would be wrong most of the time,
which is why `step_href` writes the workflow and the step into the link and the screen reads them
back. Pinned by `backend/tests/unit/test_workflow_index.py`.

PURE: no I/O, no database client, no framework import. Proof: `backend/harness_workflow_index.py`
(DB-free) + `backend/tests/unit/test_workflow_index.py`.
"""
from __future__ import annotations

from app.modules.commcalc import email_feed_flow as _feed
from app.modules.storeops import employee_setup_flow as _emp
from app.modules.storeops import payroll_run_flow as _pay
from app.modules.storeops import schedule_week_flow as _sch

#: The two things a step link carries. The screen reads them back to say where it sits.
PARAM_WORKFLOW = "wf"
PARAM_STEP = "wfstep"

#: THE INDEX. One row per guided workflow. `steps` is the flow module's OWN declaration, read, never
#: copied — see the header. A fourth workflow is one row here and needs no screen to opt in.
#:
#: `subject` is what one run of the flow is ABOUT, in words a person reads ("this employee"), because
#: a bar that says "step 3 of 7" without saying of what is a progress bar for nothing.
WORKFLOWS = (
    {
        "key": "employee_setup",
        "title": "Employee setup",
        "subject": "this employee",
        "board": "/storeops/setup/employee-workflow",
        "index": "STOREOPS-14",
        "shape": _emp.shape,
    },
    {
        "key": "schedule_week",
        "title": "Scheduling",
        "subject": "this store's week",
        "board": "/storeops/schedule-workflow",
        "index": "STOREOPS-15",
        "shape": _sch.shape,
    },
    {
        "key": "payroll_run",
        "title": "Running payroll",
        "subject": "this store's pay period",
        "board": "/storeops/payroll-workflow",
        "index": "STOREOPS-16",
        "shape": _pay.shape,
    },
    # THE FOURTH, and the one that shows the index did its job: it is a commcalc flow, its steps
    # cross three modules (imports, closing's categories, the daily figures), and it needed one row
    # here plus one NAV row to get Back, Next and a tile of its own. Nothing else had to change.
    {
        "key": "email_feed_setup",
        "title": "Getting a report emailed in",
        "subject": "this report",
        "board": "/commcalc/email-feed-workflow",
        "index": "COMMCALC-07.8",
        "shape": _feed.shape,
    },
)


def _s(v) -> str:
    return str(v or "").strip()


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE MAP
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def catalog() -> list:
    """Every workflow, with its steps in declared order. Takes no arguments, by design (header).

    Each step carries only what a screen or a board needs to render a link: the key, the title, the
    one line a new person reads, whether it is required, and the screen the work is done on.
    """
    out = []
    for w in WORKFLOWS:
        steps = [{"key": s["key"], "title": s["title"], "why": s["why"],
                  "required": s["required"], "screen": s["screen"]}
                 for s in w["shape"]()]
        out.append({"key": w["key"], "title": w["title"], "subject": w["subject"],
                    "board": w["board"], "index": w["index"], "steps": steps})
    return out


def workflow(key) -> dict | None:
    """One workflow by key, or None. Never a guess: an unknown key is an unknown key."""
    want = _s(key)
    for w in catalog():
        if w["key"] == want:
            return w
    return None


def keys() -> tuple:
    return tuple(w["key"] for w in WORKFLOWS)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHERE AM I, AND WHAT IS EITHER SIDE OF ME
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _link(w, step, *, board_label) -> dict:
    """One end of the bar: either a sibling step, or the workflow itself when there is none."""
    if step is None:
        return {"is_board": True, "step": None, "title": board_label,
                "href": w["board"], "why": ""}
    return {"is_board": False, "step": step["key"], "title": step["title"],
            "href": step_href_for(step["screen"], w["key"], step["key"]), "why": step["why"]}


def locate(workflow_key, step_key) -> dict | None:
    """Everything a step screen needs to stop being a dead end, or None when it is not a step.

    Returns `{workflow, workflow_title, subject, step, step_title, position, total, href, board,
    board_title, back, next}`. `back` is the step BEFORE this one, and `next` the step after; where
    there is none, that end is the workflow board instead, flagged `is_board` — because a flow has
    to begin and end somewhere, and offering a step that does not exist is the same dead end facing
    the other way.

    None, not an exception and not a guess, for an unknown workflow or step: a screen opened with a
    stale or hand-typed link renders no bar rather than a confident wrong one.
    """
    w = workflow(workflow_key)
    if not w:
        return None
    want = _s(step_key)
    steps = w["steps"]
    for i, s in enumerate(steps):
        if s["key"] != want:
            continue
        before = steps[i - 1] if i > 0 else None
        after = steps[i + 1] if i + 1 < len(steps) else None
        return {
            "workflow": w["key"], "workflow_title": w["title"], "subject": w["subject"],
            "step": s["key"], "step_title": s["title"], "why": s["why"],
            "position": i + 1, "total": len(steps),
            "href": s["screen"],
            "board": w["board"], "board_title": w["title"],
            "back": _link(w, before, board_label=w["title"]),
            "next": _link(w, after, board_label=w["title"]),
        }
    return None


def locate_params(params) -> dict | None:
    """`locate` straight off a query string's parsed parameters — the shape a screen actually has."""
    p = params or {}
    return locate(p.get(PARAM_WORKFLOW), p.get(PARAM_STEP))


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE LINK A BOARD HANDS OUT
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def step_href_for(screen, workflow_key, step_key) -> str:
    """`screen` with the workflow and step written into its query string.

    A step screen may already take parameters (`/storeops/schedule?week=…`), so this APPENDS rather
    than replacing — dropping a screen's own week is how a Next button would land somebody on the
    right page showing the wrong thing.
    """
    base = _s(screen)
    joiner = "&" if "?" in base else "?"
    return f"{base}{joiner}{PARAM_WORKFLOW}={_s(workflow_key)}&{PARAM_STEP}={_s(step_key)}"


def step_href(workflow_key, step_key) -> str:
    """The link to one declared step. RAISES on an unknown step, because a board writing a link to a
    step that does not exist is a defect in the board, not something to render around."""
    got = locate(workflow_key, step_key)
    if not got:
        raise ValueError(f"no step {step_key!r} in workflow {workflow_key!r}")
    return step_href_for(got["href"], got["workflow"], got["step"])


def step_rows(workflow_key, steps) -> list:
    """The step list a board's payload carries: what a person reads, plus the LINK that keeps the
    workflow with them.

    All three boards wrote this same dict out themselves before 2026-11-28, and all three wrote
    `screen` as the link — which is how following a step became a one-way door. One place builds it
    now, so a fourth board cannot ship a link that forgets which step it was, and `href` is added
    everywhere at once. `screen` is still carried, unchanged, for any reader that wants the bare
    page.
    """
    out = []
    for s in steps or ():
        key = s["key"]
        out.append({"key": key, "title": s["title"], "why": s["why"],
                    "required": s["required"], "screen": s["screen"],
                    "href": step_href_for(s["screen"], _s(workflow_key), key)})
    return out
