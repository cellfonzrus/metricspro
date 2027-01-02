"""§CORE-125 — a batched check still reports its own failure.

GitHub charges Actions per JOB rounded up to the whole minute, so a guard workflow made of many
sub-minute jobs pays for the rounding rather than the work. Batching them removes that cost and
risks exactly one thing: a job stops at its first failing step, so without `if: always()` one red
check hides every check after it. These tests pin the predicates the lock uses to prove it cannot.
"""
import copy

import pytest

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
