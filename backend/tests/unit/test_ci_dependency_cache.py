"""Unit tests for the CI dependency-cache lock (index §CORE-113).

The lock's value is entirely in WHICH jobs it asks for a cache and which it leaves alone, so these
tests are about the boundary: an uncached install is refused, a cache naming the wrong file is
refused, a job that installs nothing is not asked for anything, and a correct declaration passes.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import harness_ci_dependency_cache as H  # noqa: E402


def wf(setup_with, install_step):
    return (
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v5\n"
        "      - uses: actions/setup-python@v6\n"
        "        with: { %s }\n"
        "%s" % (setup_with, install_step)
    )


INSTALL_REQS = "      - name: Install\n        run: pip install -r backend/requirements.txt\n"
PY = 'python-version: "3.11"'
PY_CACHED = 'python-version: "3.11", cache: pip, cache-dependency-path: backend/requirements.txt'


def rules(text):
    return sorted({r for _, r, _ in H.violations(text, "<test>")})


# ── A: pip ───────────────────────────────────────────────────────────────────────────────────────
def test_uncached_requirements_install_is_refused():
    assert rules(wf(PY, INSTALL_REQS)) == ["A1"]


def test_correctly_cached_install_passes():
    assert rules(wf(PY_CACHED, INSTALL_REQS)) == []


def test_cache_without_a_dependency_path_is_refused():
    assert rules(wf('python-version: "3.11", cache: pip', INSTALL_REQS)) == ["A2"]


def test_cache_naming_the_wrong_file_is_refused():
    wrong = 'python-version: "3.11", cache: pip, cache-dependency-path: backend/requirements-dev.txt'
    assert rules(wf(wrong, INSTALL_REQS)) == ["A3"]


def test_a_job_that_installs_nothing_is_not_asked_for_a_cache():
    assert rules(wf(PY, "      - run: pip install bandit\n")) == []


def test_a_job_installing_two_files_must_name_both():
    two = INSTALL_REQS + "      - run: pip install -r backend/requirements-dev.txt\n"
    assert rules(wf(PY_CACHED, two)) == ["A3"]
    both = ('python-version: "3.11", cache: pip, '
            "cache-dependency-path: backend/requirements.txt backend/requirements-dev.txt")
    assert rules(wf(both, two)) == []


def test_working_directory_makes_the_path_repo_relative():
    scoped = ("      - name: Install\n"
              "        working-directory: backend\n"
              "        run: pip install -r requirements.txt\n")
    assert rules(wf(PY_CACHED, scoped)) == []
    assert rules(wf(PY, scoped)) == ["A1"]


# ── B: npm ───────────────────────────────────────────────────────────────────────────────────────
def node_wf(setup_with, steps):
    return (
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-node@v4\n"
        "        with: { %s }\n"
        "%s" % (setup_with, steps)
    )


NPM_CI = "      - name: Install\n        working-directory: frontend\n        run: npm ci --ignore-scripts\n"


def test_uncached_npm_ci_is_refused():
    assert rules(node_wf('node-version: "22"', NPM_CI)) == ["B1"]


def test_correctly_cached_npm_ci_passes():
    ok = 'node-version: "22", cache: npm, cache-dependency-path: frontend/package-lock.json'
    assert rules(node_wf(ok, NPM_CI)) == []


def test_a_text_only_node_job_is_not_asked_for_a_cache():
    assert rules(node_wf('node-version: "22"', "      - run: node frontend/prove_thing.mjs\n")) == []


def test_a_global_npm_install_is_not_a_lockfile_install():
    glob = "      - run: npm install --global @lhci/cli@0.13.0\n"
    assert rules(node_wf('node-version: "22"', glob)) == []


# ── the repository itself, and the controls ──────────────────────────────────────────────────────
def test_every_workflow_on_disk_passes():
    offenders = []
    for path in H.workflow_files():
        with open(path, encoding="utf-8") as fh:
            offenders += [(os.path.basename(path),) + v for v in H.violations(fh.read(), path)]
    assert offenders == []


def test_every_negative_control_behaves():
    assert [label for label, ok in H.negative_controls() if not ok] == []
