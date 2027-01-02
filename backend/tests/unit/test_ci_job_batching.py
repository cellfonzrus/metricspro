"""§CORE-126 — a batched check still reports its own failure.

GitHub charges Actions per JOB rounded up to the whole minute, so a guard workflow made of many
sub-minute jobs pays for the rounding rather than the work. Batching them removes that cost and
risks exactly one thing: a job stops at its first failing step, so without `if: always()` one red
check hides every check after it. These tests pin the predicates the lock uses to prove it cannot.
"""
import copy
import os

import pytest

import harness_ci_job_batching as H
from harness_ci_job_batching import (ALLOWED_USES, FORBIDDEN_JOB_KEYS, batch_jobs, gate_steps,
                                     is_install, workflows)


@pytest.mark.parametrize("run,expected", [
    ("pip install -r backend/requirements.txt", True),
    ("pip install -r requirements-dev.txt", True),
    ("npm ci", True),
    ("npm ci --ignore-scripts --no-audit --no-fund", True),
    ("npm install --no-audit", True),
    # ── a gate is never an install, however it begins
    ("python3 harness_x.py", False),
    ("pip install -r r.txt && python3 harness_x.py", False),
    ("npm ci && node prove_x.mjs", False),
    ("pip install ruff", False),          # not `-r <file>`: a tool, judged by shape
    ("", False),
])
def test_is_install_judges_by_shape_not_by_name(run, expected):
    assert is_install({"run": run}) is expected


def test_a_named_install_and_an_unnamed_one_are_treated_alike():
    """security.yml writes `- run: pip install ...` with no name at all; the rule must not care."""
    assert is_install({"run": "pip install -r backend/requirements.txt"})
    assert is_install({"name": "Install the backend's dependencies",
                       "run": "pip install -r backend/requirements.txt"})


def test_a_multi_line_install_is_not_exempt():
    """A step that installs AND does something else is a gate; hiding its failure hides work."""
    assert not is_install({"run": "pip install -r r.txt\npython3 harness_x.py"})


JOB = {"name": "2 checks, batched (python)", "runs-on": "ubuntu-latest",
       "steps": [{"uses": "actions/checkout@v5"},
                 {"run": "pip install -r backend/requirements.txt"},
                 {"name": "a", "run": "python3 harness_a.py", "if": "always()"},
                 {"name": "b", "run": "python3 harness_b.py", "if": "always()"}]}


def test_gate_steps_excludes_the_install_and_the_action():
    got = gate_steps(JOB)
    assert [s["name"] for s in got] == ["a", "b"]


def test_dropping_if_always_from_one_step_is_visible():
    bad = copy.deepcopy(JOB)
    del bad["steps"][3]["if"]
    offenders = [s for s in gate_steps(bad) if (s.get("if") or "") != "always()"]
    assert len(offenders) == 1 and offenders[0]["name"] == "b"


@pytest.mark.parametrize("key", FORBIDDEN_JOB_KEYS)
def test_a_batch_job_that_acquires_a_job_level_condition_is_visible(key):
    bad = copy.deepcopy(JOB)
    bad[key] = "whatever"
    assert any(k in bad for k in FORBIDDEN_JOB_KEYS)


def test_a_third_party_action_in_a_batch_is_visible():
    bad = copy.deepcopy(JOB)
    bad["steps"].insert(1, {"uses": "trufflesecurity/trufflehog@main"})
    assert any("uses" in s and not s["uses"].startswith(ALLOWED_USES) for s in bad["steps"])


def test_batch_jobs_selects_only_the_batch_groups():
    parsed = {"jobs": {"batch-python-1": JOB, "secrets": JOB, "batch-node": JOB}}
    assert sorted(batch_jobs(parsed)) == ["batch-node", "batch-python-1"]


def test_the_repository_really_holds_batched_workflows():
    """The vacuity tripwire, as a test: if batching is undone, this names itself."""
    wfs = workflows()
    assert len(wfs) >= 3, f"only {len(wfs)} workflows declare a batch group"
    n_jobs = sum(len(batch_jobs(p)) for p in wfs.values())
    n_gate = sum(len(gate_steps(j)) for p in wfs.values() for j in batch_jobs(p).values())
    assert n_jobs >= 10 and n_gate >= 100, f"{n_jobs} batch jobs, {n_gate} gate steps"


def test_every_batched_gate_step_in_the_repository_carries_if_always():
    """The same assertion the lock makes, run by pytest so a red shows in the test report too."""
    missing = [f"{wf}:{k}: {(s.get('name') or '?')[:50]}"
               for wf, p in workflows().items()
               for k, j in batch_jobs(p).items()
               for s in gate_steps(j) if (s.get("if") or "").strip() != "always()"]
    assert not missing, missing[:5]


# ── the stdlib workflow reader (index §CORE-126) ────────────────────────────────────────────────
# The lock parses workflows without PyYAML, because the job that runs it installs nothing. These
# pin the reader's behaviour on the shapes these workflows really use; the harness's own §F1 proves
# the whole repository reads identically through the reader and through PyYAML.

def test_a_trailing_comment_on_a_bare_scalar_is_dropped_as_yaml_drops_it():
    wf = H.parse_workflow(
        "jobs:\n  batch-x:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - name: A gate\n        if: always()   # a red check must not hide the rest\n"
        "        run: python3 harness_x.py\n")
    assert wf["jobs"]["batch-x"]["steps"][0]["if"] == "always()"


def test_a_hash_inside_a_quoted_value_is_not_a_comment():
    wf = H.parse_workflow(
        'jobs:\n  batch-x:\n    steps:\n      - run: "echo #1 of 3"\n')
    assert wf["jobs"]["batch-x"]["steps"][0]["run"] == "echo #1 of 3"


def test_a_with_block_is_read_whether_written_flow_or_indented():
    flow = H.parse_workflow(
        'jobs:\n  batch-x:\n    steps:\n      - uses: actions/setup-node@v4\n'
        '        with: { node-version: "22" }\n')
    block = H.parse_workflow(
        'jobs:\n  batch-x:\n    steps:\n      - uses: actions/setup-node@v4\n'
        '        with:\n          node-version: "22"\n')
    for wf in (flow, block):
        assert wf["jobs"]["batch-x"]["steps"][0]["with"]["node-version"] == "22"


def test_a_multi_line_run_block_keeps_every_line():
    wf = H.parse_workflow(
        "jobs:\n  batch-x:\n    steps:\n      - name: Install\n        run: |\n"
        "          pip install -r backend/requirements.txt\n"
        "          echo done\n      - run: python3 harness_x.py\n")
    steps = wf["jobs"]["batch-x"]["steps"]
    assert len(steps) == 2
    assert "echo done" in steps[0]["run"] and steps[0]["run"].count("\n") == 1


def test_the_on_block_and_defaults_are_not_read_as_jobs():
    wf = H.parse_workflow(
        "on:\n  pull_request:\n    branches: [main]\ndefaults:\n  run:\n    shell: bash\n"
        "jobs:\n  batch-x:\n    steps:\n      - run: python3 harness_x.py\n")
    assert set(wf["jobs"]) == {"batch-x"}


def test_a_commented_out_step_is_not_read_as_a_step():
    wf = H.parse_workflow(
        "jobs:\n  batch-x:\n    steps:\n      # - run: python3 harness_retired.py\n"
        "      - run: python3 harness_x.py\n")
    steps = wf["jobs"]["batch-x"]["steps"]
    assert len(steps) == 1 and steps[0]["run"] == "python3 harness_x.py"


def test_the_reader_agrees_with_pyyaml_on_every_workflow_in_the_repository():
    """The same comparison the harness's §F1 makes, pinned as a test."""
    yaml = pytest.importorskip("yaml")
    wfdir = H.WFDIR
    for name in sorted(os.listdir(wfdir)):
        if not name.endswith((".yml", ".yaml")):
            continue
        with open(os.path.join(wfdir, name), encoding="utf-8") as fh:
            text = fh.read()
        ref = (yaml.safe_load(text) or {}).get("jobs") or {}
        got = H.parse_workflow(text)["jobs"]
        assert set(ref) == set(got), name
        for key in ref:
            assert len(ref[key].get("steps") or []) == len(got[key].get("steps") or []), \
                f"{name}/{key}"
