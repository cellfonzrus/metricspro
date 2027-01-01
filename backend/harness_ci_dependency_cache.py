"""LOCK — a CI job that installs dependencies declares the cache that makes the install cheap.

THE DEFECT (measured 2026-12-30, owner asked "what actions are we getting billed for and how can we
minimize the usage"). December 2026 on this repository: **169,444 Actions minutes**, and
`carrier-vocab-guard` alone ran `pip install -r backend/requirements.txt` in **43 separate jobs of
one run**, 24.9 seconds each — **17.8 minutes of every run spent downloading wheels that the
previous job had already downloaded**. Across the four heavy workflows that is roughly a third of an
hour per pull request, and nothing was wrong with any of them: `actions/setup-python` simply had not
been told to keep the wheels, so each job started from an empty pip cache.

The repository is PUBLIC, so GitHub discounts that to **$0.00 billed** against $1,016.66 gross. The
minutes are therefore not a bill today — they are WAIT, and they are the bill the day this
repository goes private. OWNER DIRECTIVE 2027-01-01: *"Let us limit the action."*

THE RULE, and it is conditional on purpose. A `setup-python` step is required to declare
`cache: pip` **only when its own job installs from a requirements file**, and a `setup-node` step
`cache: npm` **only when its own job runs `npm ci` / `npm install` from a lockfile directory**. A job
that installs nothing (`pip install bandit`, a text-only Node proof) is left alone: a cache keyed on
a file it never reads would be noise, and a lock that demanded one would be asking for a thing that
cannot help.

THE SECOND HALF, which is the one that makes the cache CORRECT rather than merely present: the
declared `cache-dependency-path` must NAME the file the job actually installs from. A
`cache-dependency-path` pointing at `requirements-dev.txt` in a job that installs `requirements.txt`
restores the wrong cache and silently re-downloads everything — present, and useless. So the
requirement files are READ OUT OF THE JOB'S OWN `run:` lines, never restated here, and a job that
installs from two files must name both.

WHY THIS IS A LOCK AND NOT A ONE-OFF EDIT (house rule, §19.18's shape): wiring the cache into 80-odd
jobs repairs today's instance. Without a check that fails the build, the next job copied from an
older one brings the uncached shape back, and the minutes climb again with nobody noticing, because
a slow build looks exactly like a big build.

Stdlib only (it runs in the no-dependency job): run `python backend/harness_ci_dependency_cache.py`.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOWS = os.path.normpath(os.path.join(HERE, "..", ".github", "workflows"))

SETUP_PYTHON = re.compile(r"uses:\s*actions/setup-python@")
SETUP_NODE = re.compile(r"uses:\s*actions/setup-node@")
# `pip install -r backend/requirements.txt`, `pip install -r requirements-dev.txt`, `-r ./x.txt`.
PIP_REQUIREMENTS = re.compile(r"pip\s+install\b[^\n|&;]*?-r\s+(\S+\.txt)")
NPM_INSTALL = re.compile(r"^\s*(?:-\s*)?(?:run:\s*)?(?:npm\s+ci|npm\s+install)(?!\s+-g)(?!\s+--global)\b", re.M)
WORKING_DIR = re.compile(r"working-directory:\s*(\S+)")


def workflow_files():
    return sorted(
        os.path.join(WORKFLOWS, n)
        for n in os.listdir(WORKFLOWS)
        if n.endswith((".yml", ".yaml"))
    )


def split_jobs(text):
    """Yield (job_key, job_text) for each job in a workflow. Jobs are the 2-space keys under `jobs:`."""
    lines = text.split("\n")
    try:
        start = next(i for i, ln in enumerate(lines) if ln.rstrip() == "jobs:")
    except StopIteration:
        return
    key = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
    current, body = None, []
    for ln in lines[start + 1:]:
        m = key.match(ln)
        if m:
            if current is not None:
                yield current, "\n".join(body)
            current, body = m.group(1), []
            continue
        if ln and not ln.startswith(" ") and ln.rstrip() != "":
            break                      # a new top-level key ends `jobs:`
        if current is not None:
            body.append(ln)
    if current is not None:
        yield current, "\n".join(body)


def steps_of(job_text):
    """Yield (first_line_index, step_text) for each `- ` step of a job."""
    lines = job_text.split("\n")
    starts = [i for i, ln in enumerate(lines) if re.match(r"^\s{6}-\s", ln)]
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        yield i, "\n".join(lines[i:end])


def step_declares(step_text, key):
    """The value a step's `with:` gives `key`, flow style or block style, or None."""
    m = re.search(r"\b" + re.escape(key) + r"\s*:\s*([^,}\n]+)", step_text)
    return m.group(1).strip().strip('"\'') if m else None


def requirement_files(job_text):
    """Every requirements file this job installs from, as a repo-relative path."""
    out = []
    for i, step_text in steps_of(job_text):
        wd = WORKING_DIR.search(step_text)
        wd = wd.group(1).strip().strip('"\'') if wd else ""
        for hit in PIP_REQUIREMENTS.findall(step_text):
            path = hit.strip().strip('"\'')
            if path.startswith("./"):
                path = path[2:]
            if wd and wd != "." and not path.startswith(wd + "/"):
                path = wd.rstrip("/") + "/" + path
            if path not in out:
                out.append(path)
    return out


def npm_lockfiles(job_text):
    """Every package-lock.json this job installs from, as a repo-relative path."""
    out = []
    for i, step_text in steps_of(job_text):
        if not NPM_INSTALL.search(step_text):
            continue
        wd = WORKING_DIR.search(step_text)
        wd = wd.group(1).strip().strip('"\'') if wd else ""
        if not wd or wd == ".":
            continue                    # a global install, or the repo root, which has no lockfile
        path = wd.rstrip("/") + "/package-lock.json"
        if path not in out:
            out.append(path)
    return out


def violations(text, filename):
    """Every (job, rule, message) this workflow breaks."""
    out = []
    for job, job_text in split_jobs(text):
        reqs = requirement_files(job_text)
        locks = npm_lockfiles(job_text)
        for i, step_text in steps_of(job_text):
            if SETUP_PYTHON.search(step_text) and reqs:
                cache = step_declares(step_text, "cache")
                paths = step_declares(step_text, "cache-dependency-path")
                if cache != "pip":
                    out.append((job, "A1", "installs %s but setup-python declares cache: %r"
                                % (", ".join(reqs), cache)))
                elif not paths:
                    out.append((job, "A2", "declares cache: pip with no cache-dependency-path"))
                else:
                    named = [p.strip() for p in re.split(r"[\s,]+", paths) if p.strip()]
                    missing = [r for r in reqs if r not in named]
                    if missing:
                        out.append((job, "A3", "installs %s which cache-dependency-path (%s) does not name"
                                    % (", ".join(missing), paths)))
            if SETUP_NODE.search(step_text) and locks:
                cache = step_declares(step_text, "cache")
                paths = step_declares(step_text, "cache-dependency-path")
                if cache != "npm":
                    out.append((job, "B1", "runs npm ci from %s but setup-node declares cache: %r"
                                % (", ".join(locks), cache)))
                elif not paths:
                    out.append((job, "B2", "declares cache: npm with no cache-dependency-path"))
                else:
                    named = [p.strip() for p in re.split(r"[\s,]+", paths) if p.strip()]
                    missing = [l for l in locks if l not in named]
                    if missing:
                        out.append((job, "B3", "installs from %s which cache-dependency-path (%s) does not name"
                                    % (", ".join(missing), paths)))
    return out


def negative_controls():
    """Prove each rule can go RED: a hand-written workflow the sweep must reject."""
    checks = []
    uncached_python = (
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-python@v6\n"
        '        with: { python-version: "3.11" }\n'
        "      - name: Install\n"
        "        run: pip install -r backend/requirements.txt\n"
    )
    checks.append(("A1 goes red on an uncached install",
                   any(v[1] == "A1" for v in violations(uncached_python, "<control>"))))
    wrong_path = uncached_python.replace(
        'with: { python-version: "3.11" }',
        'with: { python-version: "3.11", cache: pip, cache-dependency-path: backend/requirements-dev.txt }')
    checks.append(("A3 goes red when the cache names the wrong file",
                   any(v[1] == "A3" for v in violations(wrong_path, "<control>"))))
    right_path = uncached_python.replace(
        'with: { python-version: "3.11" }',
        'with: { python-version: "3.11", cache: pip, cache-dependency-path: backend/requirements.txt }')
    checks.append(("a correctly cached install is ACCEPTED (no over-catch)",
                   violations(right_path, "<control>") == []))
    installs_nothing = (
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-python@v6\n"
        '        with: { python-version: "3.11" }\n'
        "      - run: pip install bandit\n"
    )
    checks.append(("a job that installs no requirements file is NOT asked for a cache",
                   violations(installs_nothing, "<control>") == []))
    uncached_node = (
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-node@v4\n"
        '        with: { node-version: "22" }\n'
        "      - name: Install\n"
        "        working-directory: frontend\n"
        "        run: npm ci --ignore-scripts\n"
    )
    checks.append(("B1 goes red on an uncached npm ci",
                   any(v[1] == "B1" for v in violations(uncached_node, "<control>"))))
    text_only_node = (
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-node@v4\n"
        '        with: { node-version: "22" }\n'
        "      - run: node frontend/prove_thing.mjs\n"
    )
    checks.append(("a text-only Node job is NOT asked for a cache",
                   violations(text_only_node, "<control>") == []))
    return checks


def main():
    failures = []
    checked = 0
    for path in workflow_files():
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        name = os.path.basename(path)
        checked += 1
        for job, rule, message in violations(text, name):
            failures.append("%s  %s  job `%s`: %s" % (rule, name, job, message))

    print("Workflows checked: %d" % checked)
    for line in failures:
        print("FAIL  " + line)

    reds = 0
    for label, passed in negative_controls():
        if not passed:
            reds += 1
            print("FAIL  NEGATIVE CONTROL did not behave: %s" % label)
    controls = len(negative_controls())

    ok = not failures and reds == 0
    print("VERDICT: %d workflows, %d violations · %d/%d negative controls behaved · %s"
          % (checked, len(failures), controls - reds, controls, "OK" if ok else "RED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
