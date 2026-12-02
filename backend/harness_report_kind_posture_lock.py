#!/usr/bin/env python3
"""LOCK — EVERY CALLER OF THE VISIBILITY FUNCTIONS DEREFERENCES THE TENANT'S GATE.

OWNER (2026-12-02), verbatim: *"there are so many modules in integrations and uploads which are not
requried by every tenant, the superadmin dashboard should have the abaility to gate out the
non-required uploads to reduce clutter for the tenants"*.

THE DEFECT THIS LOCKS, named as a CLASS so nobody re-derives it. The super-admin gate
(`core/feature_gate`, mig 1119, §CORE-41) has ONE truth table and three grant kinds. Both halves of
the registry pair ask it: `report_kinds.visible_kinds` / `hidden_kinds` take a `posture` and honour
it. But `posture` defaults to None (= `inherit`) so that the gate could ship without touching any
caller — and that default then let a caller answer the question WITHOUT ASKING THE TENANT. Measured
DB-free on 2026-12-02: `report_kinds.payload` (the one body the Upload page, the wizard, Email and
FTP imports, `upload_types` and `filename_rules` all read) and `setup_documents.tenant_context` (the
document checklist and the readiness board) both dropped it, while `connector_registry.payload`
passed it. So a company a super admin put on `gated` had every integration withheld and every single
upload still offered: 27 of 31 kinds instead of 0. One half fixed and the other not is the same
defect wearing a hat (CLAUDE.md, "find the siblings before you ship").

WHY AN AST, NOT A TEXT SEARCH. A source-text lock on this repo has been fooled twice — by comment
strip order and by anchoring on a NAME that can match a declaration while nothing is wired. This
reads the real call graph: every `Call` node whose callee is named `visible_kinds`, `hidden_kinds` or
`payload` of a report-kind/connector registry module must carry a `posture` keyword (or `**kwargs`).
A new caller fails the build by existing, which is the point: the default cannot come back.

DB-FREE. Reads source only. Run: python3 backend/harness_report_kind_posture_lock.py
"""
from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
APP = ROOT / "app"

# The functions whose answer CHANGES with the tenant's posture. `payload` is included because it is
# the one body the upload surfaces read: a payload built without the posture is a page that cannot
# gate, however correct the function underneath it is.
GATED_CALLS = {"visible_kinds", "hidden_kinds"}
PAYLOAD_MODULES = ("report_kinds", "connector_registry")

# The two modules that DEFINE the functions may call them internally with the posture they were
# handed; those calls are checked like any other, so nothing is excused by file.
SKIP_FILES: set[str] = set()


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)
            if name:
                yield node, name


def _has_posture(node):
    for kw in node.keywords:
        if kw.arg == "posture" or kw.arg is None:      # posture=… or **kwargs forwarding
            return True
    return False


def _module_of(func):
    """For `X.payload(...)`, the name `X` — so only the two registries' payloads are judged."""
    return func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ""


def main():
    fails, checked = [], 0
    for path in sorted(APP.rglob("*.py")):
        if path.name in SKIP_FILES:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as e:                                    # a file that will not parse is a red
            fails.append(f"{path.relative_to(ROOT)}: does not parse ({e})")
            continue
        for node, name in _calls(tree):
            judge = name in GATED_CALLS
            if name == "payload":
                mod = _module_of(node.func).lstrip("_").lower()
                judge = any(m in mod for m in PAYLOAD_MODULES)
            if not judge:
                continue
            checked += 1
            if not _has_posture(node):
                fails.append(
                    f"{path.relative_to(ROOT)}:{node.lineno}: `{name}(...)` is called without a "
                    f"`posture=` argument, so it answers as if the tenant were on `inherit` whatever "
                    f"the super admin decided. Read it from the one home "
                    f"(`report_kinds.load_posture` / `connector_registry.load_posture`, both of which "
                    f"dereference `core.feature_gate.load_posture`) and pass it through.")

    if not checked:
        print("FAIL §A: the lock found NO call to any visibility function — it is anchored on names "
              "that no longer exist, so it would pass vacuously. Re-point it before trusting it.")
        return 1
    if fails:
        print(f"FAIL — {len(fails)} caller(s) of the visibility functions do not ask the gate:\n")
        for f in fails:
            print("  · " + f)
        return 1
    print(f"PASS — all {checked} call site(s) of visible_kinds / hidden_kinds / registry payload pass "
          f"the tenant's posture, so the super-admin gate reaches every upload, document and "
          f"integration surface alike.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
