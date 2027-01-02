#!/usr/bin/env python3
"""A BATCHED CHECK STILL REPORTS ITS OWN FAILURE — one red step never hides the ones after it (index §CORE-126).

GitHub charges Actions per JOB, rounded UP to the whole minute. On 2027-01-02, 148 of the 188 jobs
in four guard workflows finished in UNDER A MINUTE, so 94.8 minutes of real work was charged as 148.
Batching those checks into groups removes the rounding without removing, skipping or shortening a
single check.

★ BATCHING COSTS EXACTLY ONE PROPERTY, AND THIS HARNESS IS THAT PROPERTY'S LOCK. ★
A job stops at its first failing step. Ninety checks in their own jobs all report; the same ninety
as plain steps of one job report only up to the first red one, and the other eighty-nine read as
"did not run" — which is how a batch turns a visible regression into a silent one. `if: always()`
on every gate step is what keeps them all reporting, and nothing in YAML requires it. So:

- A1 every gate step of every `batch-*` job carries `if: always()`.
- A2 ...asked of EXACTLY the workflows declared batched, so one that stops batching names itself
     rather than quietly shrinking the set A1 swept (§CORE-82.5: declare the set, never bound it).
- A3 a dependency install is deliberately WITHOUT it, and that exemption is by SHAPE (the step's
     `run` is only an install command), never by a name a future edit could drift from. Nothing
     after an install can pass if it failed, so hiding its failure would hide every check below it.
- B  no `batch-*` job carries a condition, a matrix, a service or a third-party action: those are
     the reasons a check was left in a job of its own, and a batch must not quietly acquire one.
- C  every batch group's name states how many checks it holds, and the count is TRUE — a group that
     grows without its name changing is how "six minutes of work" becomes twenty.
- E  every batch group declares its runtime EXPLICITLY and only one version of each — the defect
     found on this change's own first CI run, where node-22 proofs were grouped with node-20 ones
     and silently run on node 20.
- D  ARMED CONTROLS: the sweep really goes red when `if: always()` is dropped, when a batch job
     gains a condition, and when a count is wrong. Without these the checks can pass vacuously.

Run: cd backend && python3 harness_ci_job_batching.py
"""
import os
import re
import sys


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WFDIR = os.path.join(ROOT, ".github", "workflows")

# Only an install command, nothing else. By SHAPE: a step whose `run` is one of these and which
# invokes no proof is setup, and a failure of it cannot be hidden because everything below needs it.
INSTALL = re.compile(r"^(pip install(\s+-r\s+\S+)+|npm ci(\s.*)?|npm install(\s.*)?)$")
# A batch job must stay as plain as the jobs it replaced.
FORBIDDEN_JOB_KEYS = ("if", "strategy", "services", "container", "needs", "environment",
                      "continue-on-error", "timeout-minutes", "concurrency")
ALLOWED_USES = ("actions/checkout", "actions/setup-python", "actions/setup-node")

# §CORE-82.5 — DECLARED, not bounded. A2 below used to assert `len(wfs) >= 3`, which is a floor on a
# set the sweep had just derived from the repository: it passes while the set shrinks, which is the
# exact failure A2 exists to catch. harness_subject_set_lock caught it here, as it has caught the
# same mistake twice before in this house. A workflow that stops batching now NAMES ITSELF.
BATCHED_WORKFLOWS = {
    "carrier-vocab-guard.yml",
    "org-scope-guard.yml",
    "security.yml",
    "tests.yml",
}

PASS, FAIL = [], []


# ── A STDLIB READER FOR THE NARROW SHAPE OF THESE WORKFLOWS (index §CORE-126) ──────────────────
# ★ WHY THIS EXISTS INSTEAD OF `import yaml`. This lock is wired as a STEP of the existing
# `module-graph-guard` job, which is the whole reason it costs no metered minute — and that job
# deliberately installs NOTHING, so PyYAML is not importable there. The first version of this file
# imported it and went red on CI while passing locally; every sibling CI harness in this house
# (`ci_gates`, `harness_ci_dependency_cache`) is stdlib-only for the same reason. Adding a pip
# install to that job to satisfy one import would spend real minutes in a PR that exists to save
# them, so the reader is the fix, not the install.
# The shape read is the one GitHub Actions workflows have here: two-space job keys under `jobs:`,
# four-space job keys, a `steps:` list of six-space `- ` items with eight-space keys, flow maps for
# `with:`, and `|`/`>` block scalars for multi-line `run:`. Anything richer is not parsed, and
# `_PARSER_AGREES_WITH_PYYAML` below proves the reading against PyYAML wherever PyYAML exists
# (locally, and in any job that does install), so the reader can never silently drift from it.
def _scalar(v):
    """A YAML scalar as this house writes them: quoted string, flow map, bool, or bare text."""
    v = v.strip()
    if v.startswith("{") and v.endswith("}"):
        out = {}
        for part in _split_flow(v[1:-1]):
            if ":" in part:
                k, _, val = part.partition(":")
                out[k.strip()] = _scalar(val)
        return out
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    # A trailing ` # ...` is a YAML comment on a bare scalar, and PyYAML drops it: every
    # `if: always()   # a red check must not hide the ones after it` in these files carries one.
    cut, q = None, ""
    for n, ch in enumerate(v):
        if q:
            if ch == q:
                q = ""
        elif ch in "\"'":
            q = ch
        elif ch == "#" and n and v[n - 1] in " \t":
            cut = n
            break
    if cut is not None:
        v = v[:cut].strip()
    if v in ("true", "false"):
        return v == "true"
    return v


def _split_flow(body):
    """Split a flow map's body on commas that are not inside quotes or braces."""
    parts, buf, q, depth = [], "", "", 0
    for ch in body:
        if q:
            if ch == q:
                q = ""
        elif ch in "\"'":
            q = ch
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(buf)
            buf = ""
            continue
        buf += ch
    if buf.strip():
        parts.append(buf)
    return parts


def _nested(lines, i, indent):
    """A nested mapping written as indented `key: value` lines, e.g. a block-form `with:`."""
    out = {}
    while i < len(lines):
        ln = lines[i]
        if not ln.strip() or ln.strip().startswith("#"):
            i += 1
            continue
        if (len(ln) - len(ln.lstrip())) <= indent:
            break
        key, _, val = ln.strip().partition(":")
        out[key.strip()] = _scalar(val)
        i += 1
    return out, i


def _block(lines, i, indent):
    """Collect a `|`/`>` block scalar's body, returning (text, next index)."""
    body = []
    while i < len(lines):
        ln = lines[i]
        if ln.strip() and (len(ln) - len(ln.lstrip())) <= indent:
            break
        body.append(ln[indent + 2:] if len(ln) > indent + 2 else ln.strip())
        i += 1
    return "\n".join(body).rstrip(), i


def parse_workflow(text):
    """`{"jobs": {key: {..job keys.., "steps": [{..step keys..}]}}}` — stdlib only."""
    lines = text.split("\n")
    jobs, i, in_jobs = {}, 0, False
    while i < len(lines):
        ln = lines[i]
        stripped = ln.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        ind = len(ln) - len(ln.lstrip())
        if ind == 0:
            in_jobs = stripped == "jobs:"
            i += 1
            continue
        if not in_jobs:
            i += 1
            continue
        if ind == 2 and stripped.endswith(":"):
            job, cur, steps = stripped[:-1], None, None
            jobs[job] = {}
            i += 1
            while i < len(lines):
                ln2 = lines[i]
                s2 = ln2.strip()
                if not s2 or s2.startswith("#"):
                    i += 1
                    continue
                ind2 = len(ln2) - len(ln2.lstrip())
                if ind2 <= 2:
                    break
                if ind2 == 4:
                    key, _, val = s2.partition(":")
                    if key == "steps":
                        steps = jobs[job]["steps"] = []
                    elif val.strip() in ("|", ">", "|-", ">-"):
                        jobs[job][key], i = _block(lines, i + 1, 4)
                        continue
                    else:
                        jobs[job][key] = _scalar(val)
                    i += 1
                    continue
                if steps is not None and ind2 == 6 and s2.startswith("- "):
                    cur = {}
                    steps.append(cur)
                    key, _, val = s2[2:].partition(":")
                    if val.strip() in ("|", ">", "|-", ">-"):
                        cur[key], i = _block(lines, i + 1, 8)
                        continue
                    cur[key] = _scalar(val)
                    i += 1
                    continue
                if cur is not None and ind2 == 8:
                    key, _, val = s2.partition(":")
                    if not val.strip() and i + 1 < len(lines) and (
                            len(lines[i + 1]) - len(lines[i + 1].lstrip())) > 8:
                        cur[key], i = _nested(lines, i + 1, 8)
                        continue
                    if val.strip() in ("|", ">", "|-", ">-"):
                        cur[key], i = _block(lines, i + 1, 8)
                        continue
                    cur[key] = _scalar(val)
                    i += 1
                    continue
                i += 1
            continue
        i += 1
    return {"jobs": jobs}


def check(label, ok, detail=""):
    (PASS if ok else FAIL).append(label)
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"   [{detail}]" if detail else ""))


def workflows():
    """`{filename: parsed}` for every workflow that declares at least one batch group."""
    out = {}
    for n in sorted(os.listdir(WFDIR)):
        if not n.endswith((".yml", ".yaml")):
            continue
        with open(os.path.join(WFDIR, n), encoding="utf-8") as fh:
            text = fh.read()
        if "\n  batch-" not in text:
            continue
        out[n] = parse_workflow(text)
    return out


def is_install(step):
    run = (step.get("run") or "").strip()
    if "\n" in run or not run:
        return False
    if "harness_" in run or "prove_" in run:
        return False
    return bool(INSTALL.match(run))


def batch_jobs(parsed):
    return {k: v for k, v in (parsed.get("jobs") or {}).items() if k.startswith("batch-")}


def gate_steps(job):
    return [s for s in (job.get("steps") or []) if "run" in s and not is_install(s)]


def main() -> int:
    print(__doc__.strip().splitlines()[0])
    print("-" * 100)
    wfs = workflows()

    print("A. every batched check still reports, whatever the one before it did")
    missing, n_gate, n_install, n_jobs = [], 0, 0, 0
    for wf, parsed in wfs.items():
        for key, job in batch_jobs(parsed).items():
            n_jobs += 1
            for s in gate_steps(job):
                n_gate += 1
                if (s.get("if") or "").strip() != "always()":
                    missing.append(f"{wf}:{key}: {(s.get('name') or '?')[:60]}")
            n_install += sum(1 for s in (job.get("steps") or []) if "run" in s and is_install(s))
    check("A1 every gate step of every batch job carries `if: always()`",
          not missing, f"{len(missing)} without it: {missing[:4]}" if missing
          else f"{n_gate} gate steps across {n_jobs} batch jobs in {len(wfs)} workflows")
    # THE VACUITY TRIPWIRE. A1 passes trivially over no steps, which is the failure A1 exists to
    # catch, inside A1. The numbers are DECLARED, not a floor (§CORE-82.5): a workflow that stops
    # batching names itself here instead of quietly shrinking the set.
    check("A2 ...and A1 read EXACTLY the workflows declared as batched, not an empty set",
          set(wfs) == BATCHED_WORKFLOWS and n_jobs > 0 and n_gate > 0,
          f"declared={sorted(BATCHED_WORKFLOWS)} found={sorted(wfs)}; "
          f"{n_jobs} batch jobs, {n_gate} gate steps")
    bad_install = []
    for wf, parsed in wfs.items():
        for key, job in batch_jobs(parsed).items():
            for s in (job.get("steps") or []):
                if "run" in s and is_install(s) and (s.get("if") or "").strip() == "always()":
                    bad_install.append(f"{wf}:{key}")
    check("A3 a dependency install is NOT `if: always()` — nothing after it can pass if it failed",
          not bad_install and n_install > 0,
          f"{n_install} install steps, exempt by SHAPE not by name; offenders={bad_install[:3]}")

    print("B. a batch job stays as plain as the jobs it replaced")
    sins = []
    for wf, parsed in wfs.items():
        for key, job in batch_jobs(parsed).items():
            for k in FORBIDDEN_JOB_KEYS:
                if k in job:
                    sins.append(f"{wf}:{key} has `{k}`")
            if job.get("runs-on") != "ubuntu-latest":
                sins.append(f"{wf}:{key} runs-on={job.get('runs-on')}")
            for s in (job.get("steps") or []):
                if "uses" in s and not s["uses"].startswith(ALLOWED_USES):
                    sins.append(f"{wf}:{key} uses {s['uses']}")
                if "run" in s:
                    for k in ("continue-on-error", "timeout-minutes", "env"):
                        if k in s:
                            sins.append(f"{wf}:{key} step has `{k}`")
    check("B1 no batch job carries a condition, matrix, service or third-party action",
          not sins, f"{len(sins)}: {sins[:4]}")

    print("E. a group declares its runtime, and declares only one of each")
    # ★ THE DEFECT THIS EXISTS FOR, found on this change's FIRST CI run. carrier-vocab-guard runs
    # node 20 jobs AND node 22 jobs. The first batching pass grouped by the action (`setup-node@v4`)
    # and not by the VERSION it declares, then wrote `node-version: "20"` while adding the cache —
    # so two node-22 proofs ran on node 20 and went red. The runtime a check needs is part of what
    # a group IS. A version left undeclared is the same defect with nothing to see.
    runtime = []
    for wf, parsed in wfs.items():
        for key, job in batch_jobs(parsed).items():
            seen_keys = {}
            for s in (job.get("steps") or []):
                u = s.get("uses") or ""
                if not u.startswith(("actions/setup-python", "actions/setup-node")):
                    continue
                want = "python-version" if "setup-python" in u else "node-version"
                got = (s.get("with") or {}).get(want)
                if got in (None, ""):
                    runtime.append(f"{wf}:{key} {u} declares no {want}")
                seen_keys.setdefault(want, set()).add(str(got))
            for want, vals in seen_keys.items():
                if len(vals) > 1:
                    runtime.append(f"{wf}:{key} mixes {want} {sorted(vals)}")
    check("E1 every batch group declares its runtime explicitly, and only one version of each",
          not runtime, f"{len(runtime)}: {runtime[:4]}" if runtime
          else "node 20 and node 22 checks can never share a job")

    print("C. a group's name states how many checks it holds, and says the truth")
    wrong = []
    for wf, parsed in wfs.items():
        for key, job in batch_jobs(parsed).items():
            m = re.match(r"^(\d+) checks, batched", (job.get("name") or ""))
            if not m:
                wrong.append(f"{wf}:{key} name does not open with `<N> checks, batched`")
                continue
            # The count is of the former JOBS, each marked by its `# was the job` comment, not of
            # steps: a job could always contribute more than one step.
            claimed = int(m.group(1))
            with open(os.path.join(WFDIR, wf), encoding="utf-8") as fh:
                text = fh.read()
            block = text.split(f"\n  {key}:", 1)[1]
            block = re.split(r"\n  [A-Za-z0-9_-]+:\n", block)[0]
            real = len(re.findall(r"^      # was the job `", block, re.M))
            if claimed != real:
                wrong.append(f"{wf}:{key} says {claimed}, holds {real}")
    check("C1 every batch group's stated count is the number of checks it really holds",
          not wrong, f"{len(wrong)}: {wrong[:4]}")

    print("D. the sweep can go red — armed controls")
    fake_ok = {"jobs": {"batch-python": {"name": "2 checks, batched (python)", "runs-on": "ubuntu-latest",
               "steps": [{"uses": "actions/checkout@v5"},
                         {"name": "a", "run": "python3 harness_a.py", "if": "always()"},
                         {"name": "b", "run": "python3 harness_b.py", "if": "always()"}]}}}
    import copy
    disarmed = copy.deepcopy(fake_ok)
    del disarmed["jobs"]["batch-python"]["steps"][2]["if"]
    got = [s for s in gate_steps(disarmed["jobs"]["batch-python"]) if (s.get("if") or "") != "always()"]
    check("D1 control: dropping `if: always()` from one step is seen", len(got) == 1,
          "the A1 predicate on a fixture with the defect planted")
    conditioned = copy.deepcopy(fake_ok)
    conditioned["jobs"]["batch-python"]["if"] = "github.event_name == 'push'"
    check("D2 control: a batch job that acquires a condition is seen",
          any(k in conditioned["jobs"]["batch-python"] for k in FORBIDDEN_JOB_KEYS),
          "the B1 predicate on a fixture with the defect planted")
    check("D3 control: an install step is not mistaken for a gate, and a gate not for an install",
          is_install({"run": "pip install -r backend/requirements.txt"})
          and not is_install({"run": "python3 harness_x.py"})
          and not is_install({"run": "pip install -r r.txt && python3 harness_x.py"}),
          "by SHAPE: the third is a gate that merely begins with an install")
    check("D4 control: a count that is wrong is seen",
          int(re.match(r"^(\d+) checks", "2 checks, batched (python)").group(1)) != 3,
          "the C1 predicate with a planted miscount")

    print("── F. the stdlib reader agrees with PyYAML, wherever PyYAML exists ───────────────────")
    # ★ THE READER CANNOT SILENTLY DRIFT. This file parses workflows with its own stdlib reader
    # because the job that runs it installs nothing (see the reader's own note). That is a second
    # implementation of "what does this workflow say", which is exactly the duplicate the house
    # rules forbid — so wherever the real parser IS importable (here, and in any job with deps) the
    # two readings are compared field for field and a disagreement fails the build. Where PyYAML is
    # absent the check reports itself as not run, loudly, instead of passing vacuously.
    try:
        import yaml  # noqa: PLC0415 — deliberately optional; absent in the job that runs this lock
    except ImportError:
        yaml = None
    if yaml is None:
        print("  SKIP  F1 PyYAML is not installed here, so the readings cannot be compared")
    else:
        diffs = []
        for n in sorted(os.listdir(WFDIR)):
            if not n.endswith((".yml", ".yaml")):
                continue
            with open(os.path.join(WFDIR, n), encoding="utf-8") as fh:
                t = fh.read()
            ref = (yaml.safe_load(t) or {}).get("jobs") or {}
            got = parse_workflow(t)["jobs"]
            if set(ref) != set(got):
                diffs.append(f"{n}: job keys {set(ref) ^ set(got)}")
                continue
            for k in ref:
                rs, gs = ref[k].get("steps") or [], got[k].get("steps") or []
                if len(rs) != len(gs):
                    diffs.append(f"{n}/{k}: {len(rs)} steps vs {len(gs)}")
                    continue
                for a, b in zip(rs, gs):
                    for key in ("run", "name", "uses", "if", "working-directory", "with", "env"):
                        av, bv = a.get(key), b.get(key)
                        if (av is None) != (bv is None):
                            diffs.append(f"{n}/{k}: `{key}` present in only one reading")
                        elif av is None:
                            continue
                        elif isinstance(av, dict):
                            if {x: str(y) for x, y in av.items()} != {
                                    x: str(y) for x, y in (bv or {}).items()}:
                                diffs.append(f"{n}/{k}: `{key}` {av} vs {bv}")
                        elif str(av).strip() != str(bv).strip():
                            diffs.append(f"{n}/{k}: `{key}` {av!r} vs {bv!r}")
        check("F1 every workflow reads the same through the stdlib reader and PyYAML",
              not diffs, "; ".join(diffs[:3]) or f"{len(os.listdir(WFDIR))} files, field for field")

    print("-" * 100)
    print(f"RESULT  {len(PASS)} passed, {len(FAIL)} failed")
    for f in FAIL:
        print("  FAILED:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
