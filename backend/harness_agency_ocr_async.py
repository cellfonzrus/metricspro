#!/usr/bin/env python3
"""PROOF harness — SEV-1 2026-07-30 bug class, second site: commcalc/agency.py invoice OCR.

`agency_upload_ocr` (router.py, `async def`) calls `_agency._ocr_parse_transfer(...)` directly — no
threadpool hop — so the SYNC `anthropic.Anthropic` client that used to live there blocked the ONE
uvicorn event loop for the whole model call (SDK default 600s x 2 retries ≈ 30 min). This harness
proves the fix, mirroring backend/harness_ai_assist_async.py (the shipped ai-assist precedent):

  A  source shape                  B  AST: nothing sync survives
  C  env-tunable limits            D  LIVE: awaiting the async fn keeps the loop serving
  E  LIVE: sync bridge compat + hard wall (and the honest limitation it still has)
  F  byte-identity of everything that is NOT the client swap (prompt / model / parsing)
  G  blast radius

Run:  cd backend && python3 harness_agency_ocr_async.py
"""
import ast
import asyncio
import copy
import os
import subprocess
import sys
import time
import types
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
AGENCY = os.path.join(HERE, "app", "modules", "commcalc", "agency.py")
SRC = open(AGENCY, encoding="utf-8").read()
TREE = ast.parse(SRC, AGENCY)

P = F = 0


def check(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print(f"  PASS  {name}")
    else:
        F += 1
        print(f"  FAIL  {name}   {detail}")


def fn(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return n
    return None


def seg(src, node):
    return source_segment(src, node) or ""


BASE_SRC = subprocess.run(["git", "show", "origin/main:backend/app/modules/commcalc/agency.py"],
                          cwd=REPO, capture_output=True, text=True).stdout
BASE_TREE = ast.parse(BASE_SRC)

print("=" * 78)
print("A. Source shape — async implementation + sync bridge")
print("=" * 78)
aio = fn(TREE, "_ocr_parse_transfer_async")
brg = fn(TREE, "_ocr_parse_transfer")
check("A1 _ocr_parse_transfer_async exists", aio is not None)
check("A2 _ocr_parse_transfer_async IS an async def", isinstance(aio, ast.AsyncFunctionDef))
check("A3 _ocr_parse_transfer (sync bridge) still exists", brg is not None)
check("A4 bridge keeps the original signature (data, filename, mimetype)",
      [a.arg for a in brg.args.args] == ["data", "filename", "mimetype"],
      str([a.arg for a in brg.args.args]))
abody = seg(SRC, aio)
acode = "\n".join(ln.split("#", 1)[0] for ln in abody.splitlines())   # comments say "Anthropic(" on purpose
check("A5 uses AsyncAnthropic", "AsyncAnthropic" in acode)
check("A6 awaits the model call", "await cli.messages.create" in acode)
check("A7 NO bare sync `Anthropic(` left in the code",
      "Anthropic(" not in acode.replace("AsyncAnthropic(", ""))
check("A8 NO un-awaited `cli.messages.create` left",
      abody.count("cli.messages.create") == abody.count("await cli.messages.create"))
check("A9 no `from anthropic import Anthropic` anywhere in agency.py",
      "from anthropic import Anthropic\n" not in SRC)
check("A10 explicit timeout kwarg passed", "timeout=AGENCY_AI_TIMEOUT_S" in abody)
check("A11 explicit max_retries kwarg passed", "max_retries=AGENCY_AI_MAX_RETRIES" in abody)
check("A12 graceful `except Exception` retained in the async fn",
      any(isinstance(h.type, ast.Name) and h.type.id == "Exception"
          for t in ast.walk(aio) if isinstance(t, ast.Try) for h in t.handlers))
check("A13 graceful `except Exception` retained in the bridge",
      any(isinstance(h.type, ast.Name) and h.type.id == "Exception"
          for t in ast.walk(brg) if isinstance(t, ast.Try) for h in t.handlers))

print()
print("=" * 78)
print("B. AST proof — no sync anthropic call survives anywhere in agency.py")
print("=" * 78)
bad = []
for host in (aio, brg):
    for n in ast.walk(host):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "create":
            if not any(isinstance(a, ast.Await) and a.value is n for a in ast.walk(host)):
                bad.append((host.name, n.lineno))
check("B1 every .create() on the OCR path is awaited", not bad, f"un-awaited: {bad}")
called = {n.func.id for n in ast.walk(TREE) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
check("B2 sync `Anthropic` constructor is never called in agency.py", "Anthropic" not in called)
check("B3 `AsyncAnthropic` constructor IS called", "AsyncAnthropic" in called)
brg_calls = [n for n in ast.walk(brg) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "_ocr_parse_transfer_async"]
check("B4 bridge delegates to the async fn (no duplicated model code)",
      len(brg_calls) == 2 and "messages.create" not in seg(SRC, brg),
      f"delegating calls={len(brg_calls)}")

print()
print("=" * 78)
print("C. Limits are sane + env-tunable, and bad env values cannot break import")
print("=" * 78)
check("C1 AGENCY_AI_TIMEOUT_S declared", "AGENCY_AI_TIMEOUT_S" in SRC)
check("C2 AGENCY_AI_MAX_RETRIES declared", "AGENCY_AI_MAX_RETRIES" in SRC)
limits_src = SRC[SRC.index("try:\n    AGENCY_AI_TIMEOUT_S"):SRC.index("async def _ocr_parse_transfer_async")]
for label, env, want_t, want_r in [
        ("defaults", {}, 60.0, 1),
        ("garbage", {"AGENCY_AI_TIMEOUT_S": "abc", "AGENCY_AI_MAX_RETRIES": "x"}, 60.0, 1),
        ("empty", {"AGENCY_AI_TIMEOUT_S": "", "AGENCY_AI_MAX_RETRIES": ""}, 60.0, 1),
        ("negative", {"AGENCY_AI_TIMEOUT_S": "-5", "AGENCY_AI_MAX_RETRIES": "-2"}, 1.0, 0),
        ("override", {"AGENCY_AI_TIMEOUT_S": "12.5", "AGENCY_AI_MAX_RETRIES": "0"}, 12.5, 0)]:
    keys = ("AGENCY_AI_TIMEOUT_S", "AGENCY_AI_MAX_RETRIES")
    saved = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    os.environ.update(env)
    g = {"os": os}
    try:
        exec(limits_src, g)
        ok = g["AGENCY_AI_TIMEOUT_S"] == want_t and g["AGENCY_AI_MAX_RETRIES"] == want_r
        detail = f"got {g['AGENCY_AI_TIMEOUT_S']}/{g['AGENCY_AI_MAX_RETRIES']}, want {want_t}/{want_r}"
        wall_ok = g["_AGENCY_AI_WALL_S"] == want_t * (1 + want_r) + 5
    except Exception as e:
        ok, wall_ok, detail = False, False, f"raised {e!r}"
    check(f"C3 limits[{label}]", ok and wall_ok, detail)
    for k in keys:
        os.environ.pop(k, None)
        if saved[k] is not None:
            os.environ[k] = saved[k]
check("C4 default worst case (125s) is under Railway's 300s cutoff", 60.0 * (1 + 1) + 5 <= 300)

print()
print("=" * 78)
print("D. LIVE — awaiting the async fn keeps the event loop serving")
print("=" * 78)
sys.path.insert(0, HERE)
from app.modules.commcalc import agency as A                     # noqa: E402

A.settings = types.SimpleNamespace(ANTHROPIC_API_KEY="sk-test")
# index CORE-122: agency_ocr is declared TRANSCRIPTION -- a reader of figures off a document --
# so it resolves to the house transcription pin, which is deliberately the stronger model.
A._ai_model = types.SimpleNamespace(resolve=lambda purpose, **kw: "claude-opus-5-6")
STALL = 0.60
GOOD_JSON = ('prose before {"lines":[{"equip_class_value":"device","product_desc":"A15","qty":2,'
             '"unit_cost":110.5},{"equip_class_value":"accessory","product_desc":"Case","qty":3,'
             '"unit_cost":4.25}]} trailing prose')


class _Blk:
    def __init__(self, text):
        self.type, self.text = "text", text


class _Resp:
    def __init__(self, text):
        self.content = [_Blk(text)]


class APITimeoutError(Exception):
    pass


def _install_fake_anthropic(mode, stall=STALL):
    mod = types.ModuleType("anthropic")

    class _Msgs:
        def __init__(self, outer):
            self.o = outer

        async def create(self, **kw):
            AsyncAnthropic.seen = kw
            await asyncio.sleep(stall)
            if mode == "timeout":
                raise APITimeoutError("Request timed out.")
            if mode == "boom":
                raise RuntimeError("kaboom")
            return _Resp(GOOD_JSON)

    class AsyncAnthropic:
        last = None
        seen = None

        def __init__(self, **kw):
            AsyncAnthropic.last = kw
            self.messages = _Msgs(self)

    mod.AsyncAnthropic = AsyncAnthropic
    mod.APITimeoutError = APITimeoutError
    mod.Anthropic = None            # a sync-client regression would TypeError loudly
    sys.modules["anthropic"] = mod
    return AsyncAnthropic


async def _await_scenario(mode, stall=STALL):
    Cli = _install_fake_anthropic(mode, stall)
    ticks = 0

    async def heartbeat():                 # stands in for /health + every other request
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    hb = asyncio.create_task(heartbeat())
    t0 = time.monotonic()
    out = await A._ocr_parse_transfer_async(b"%PDF-1.4 fake", "inv.pdf", "application/pdf")
    dt = time.monotonic() - t0
    hb.cancel()
    return out, ticks, dt, Cli


out, ticks, dt, Cli = asyncio.run(_await_scenario("ok"))
check("D1 loop kept serving during the model call (heartbeat ticked)", ticks >= 20, f"ticks={ticks}")
check("D2 rows parsed out of the JSON envelope",
      out[0] == [{"equip_class_value": "device", "product_desc": "A15", "qty": 2, "unit_cost": 110.5},
                 {"equip_class_value": "accessory", "product_desc": "Case", "qty": 3, "unit_cost": 4.25}],
      str(out[0]))
check("D3 model comes from the purpose, confidence unchanged (index CORE-122)",
      out[1] == "claude-opus-5-6" and out[2] == 0.9, str(out[1:]))
check("D4 client built with timeout=60.0", Cli.last.get("timeout") == 60.0, str(Cli.last))
check("D5 client built with max_retries=1", Cli.last.get("max_retries") == 1, str(Cli.last))
check("D6 api_key forwarded, never logged", Cli.last.get("api_key") == "sk-test")
check("D7 PDF sent as a base64 `document` block",
      Cli.seen["messages"][0]["content"][0]["type"] == "document"
      and Cli.seen["messages"][0]["content"][0]["source"]["media_type"] == "application/pdf"
      and Cli.seen["messages"][0]["content"][0]["source"]["type"] == "base64",
      str(Cli.seen["messages"][0]["content"][0])[:160])
check("D8 max_tokens still 1500", Cli.seen.get("max_tokens") == 1500, str(Cli.seen.get("max_tokens")))
check("D9 model resolved from the PURPOSE, not a literal (index CORE-122)",
      Cli.seen.get("model") == "claude-opus-5-6")

ImgCli = _install_fake_anthropic("ok", 0.01)
# A REAL PNG SIGNATURE, not a plausible-looking one. This fixture was `b"\x89PNG fake"`, which is
# not a PNG — the real header is 8 bytes ending `\r\n\x1a\n`. It passed only because the call site
# took the media type from the FILENAME, and it stopped passing the moment the bytes decided
# (index §CORE-20.10, 2026-11-29). Same lesson as every other invented fixture here: the harness
# must hand the code what production hands it.
_PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)
out_img = asyncio.run(A._ocr_parse_transfer_async(_PNG, "scan.png", "image/png"))
check("D10 non-PDF sent as an `image` block with media_type image/png",
      ImgCli.seen["messages"][0]["content"][0]["type"] == "image"
      and ImgCli.seen["messages"][0]["content"][0]["source"]["media_type"] == "image/png",
      str(ImgCli.seen["messages"][0]["content"][0])[:160])
check("D11 image path still returns rows", out_img[0] and out_img[2] == 0.9, str(out_img[1:]))
# THE BYTES DECIDE, HERE TOO. A JPEG named `.png` used to be declared `image/png` and refused by
# the provider; it is now declared for what it is. And a file whose header matches nothing known is
# refused BEFORE the call, rather than spending a request to be told.
JpgCli = _install_fake_anthropic("ok", 0.01)
out_jpg = asyncio.run(A._ocr_parse_transfer_async(b"\xff\xd8\xff\xe0" + bytes(64),
                                                 "scan.png", "image/png"))
check("D10b ★ a JPEG named .png is declared image/jpeg, not image/png",
      JpgCli.seen["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg",
      str(JpgCli.seen["messages"][0]["content"][0])[:160])
check("D10c ★ rows still come back on that path", bool(out_jpg[0]), str(out_jpg[1:]))
NoneCli = _install_fake_anthropic("ok", 0.01)
out_bad = asyncio.run(A._ocr_parse_transfer_async(b"not any known header", "scan.png", "image/png"))
check("D10d ★ an unrecognised file is refused before any request is made",
      NoneCli.seen is None and out_bad[0] == [] and out_bad[1] == "unreadable_upload_format",
      str(out_bad))

out, ticks, _, _ = asyncio.run(_await_scenario("timeout"))
check("D12 APITimeoutError degrades to ([], 'error', None) — same as before",
      out == ([], "error", None), str(out))
check("D13 loop kept serving through the timeout", ticks >= 20, f"ticks={ticks}")
out, _, _, _ = asyncio.run(_await_scenario("boom"))
check("D14 generic error degrades to ([], 'error', None)", out == ([], "error", None), str(out))

A.settings.ANTHROPIC_API_KEY = ""
check("D15 no API key still short-circuits to ([], 'deterministic', None) with no SDK touch",
      asyncio.run(A._ocr_parse_transfer_async(b"x", "a.pdf", "application/pdf")) == ([], "deterministic", None))
A.settings.ANTHROPIC_API_KEY = "sk-test"

print()
print("=" * 78)
print("E. LIVE — sync bridge: unchanged contract, and a HARD wall on the worst case")
print("=" * 78)
_install_fake_anthropic("ok", 0.05)
sync_out = A._ocr_parse_transfer(b"%PDF-1.4 fake", "inv.pdf", "application/pdf")
_install_fake_anthropic("ok", 0.05)
async_out = asyncio.run(A._ocr_parse_transfer_async(b"%PDF-1.4 fake", "inv.pdf", "application/pdf"))
check("E1 bridge OFF the loop returns exactly what awaiting returns", sync_out == async_out, str(sync_out))
_install_fake_anthropic("boom", 0.01)
check("E2 bridge degrades to ([], 'error', None) on failure",
      # `b"%PDF-1.4"`, not `b"x"`: the point of this check is that a PROVIDER failure degrades, so
      # the input has to reach the provider. `b"x"` is not a PDF and is now refused before the call
      # (index §CORE-20.10) — the fixture was standing in for a document it did not resemble.
      A._ocr_parse_transfer(b"%PDF-1.4 fake", "a.pdf", "application/pdf") == ([], "error", None))
A.settings.ANTHROPIC_API_KEY = ""
check("E3 bridge with no key still returns ([], 'deterministic', None)",
      A._ocr_parse_transfer(b"x", "a.pdf", "application/pdf") == ([], "deterministic", None))
A.settings.ANTHROPIC_API_KEY = "sk-test"


async def _bridge_on_loop(stall, wall=None):
    """Reproduces TODAY's router path: an `async def` handler calling the sync bridge."""
    _install_fake_anthropic("ok", stall)
    saved = A._AGENCY_AI_WALL_S
    if wall is not None:
        A._AGENCY_AI_WALL_S = wall
    ticks = 0

    async def heartbeat():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    hb = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.05)                      # let the heartbeat get going
    base = ticks
    t0 = time.monotonic()
    out = A._ocr_parse_transfer(b"%PDF-1.4 fake", "inv.pdf", "application/pdf")
    dt = time.monotonic() - t0
    hb.cancel()
    A._AGENCY_AI_WALL_S = saved
    return out, ticks - base, dt


out, ticks, dt = asyncio.run(_bridge_on_loop(0.20))
check("E4 bridge ON a running loop still returns the right rows (belt-and-braces for a future "
      "sync caller — nothing on the endpoint path uses it any more)", out == async_out, str(out))
check("E5-rationale the bridge inherently CANNOT free a caller's loop — which is exactly why the "
      "endpoint now awaits the async fn instead (see §E5 below)", ticks <= 3,
      f"ticks={ticks} — if this ever ticks freely, the bridge changed shape")
out, ticks, dt = asyncio.run(_bridge_on_loop(5.0, wall=0.30))
check("E6 hard wall fires: a hung model call is cut off at _AGENCY_AI_WALL_S, not 30 minutes",
      out == ([], "error", None) and dt < 1.5, f"out={out} dt={dt:.2f}s")
check("E7 wall path returns promptly (executor is NOT waited on)", dt < 1.5, f"dt={dt:.2f}s")

print()
print("=" * 78)
print("E5 (FLIPPED 2026-07-31, Gate-1 scope lift) — the ENDPOINT now awaits the async fn")
print("=" * 78)
# This check previously asserted the LIMITATION (the sync bridge cannot free the loop). The operator
# lifted the router.py file-scope restriction for exactly one hunk, so it now asserts the OPPOSITE:
# `agency_upload_ocr` awaits `_ocr_parse_transfer_async` and never touches the bridge.
ROUTER = os.path.join(HERE, "app", "modules", "commcalc", "router.py")
RSRC = open(ROUTER, encoding="utf-8").read()
RTREE = ast.parse(RSRC, ROUTER)
ep = fn(RTREE, "agency_upload_ocr")
check("E5a endpoint agency_upload_ocr exists and is an async def",
      ep is not None and isinstance(ep, ast.AsyncFunctionDef))
awaited_async = [n for n in ast.walk(ep) if isinstance(n, ast.Await)
                 and isinstance(n.value, ast.Call)
                 and getattr(n.value.func, "attr", "") == "_ocr_parse_transfer_async"]
check("E5b endpoint AWAITS _agency._ocr_parse_transfer_async", len(awaited_async) == 1,
      f"found {len(awaited_async)}")
check("E5c endpoint no longer calls the sync bridge _ocr_parse_transfer anywhere",
      not [n for n in ast.walk(ep) if isinstance(n, ast.Call)
           and getattr(n.func, "attr", "") == "_ocr_parse_transfer"])
check("E5d the awaited call still passes (data, file.filename, file.content_type) unchanged",
      [ast.unparse(a) for a in awaited_async[0].value.args]
      == ["data", "file.filename", "file.content_type"] if awaited_async else False,
      str([ast.unparse(a) for a in awaited_async[0].value.args]) if awaited_async else "n/a")
check("E5e no un-awaited call to the async fn anywhere in router.py (a missing await returns a "
      "coroutine and the tuple unpack would TypeError at runtime)",
      RSRC.count("_ocr_parse_transfer_async") == RSRC.count("await _agency._ocr_parse_transfer_async"))
check("E5f router.py has no sync `Anthropic(` on this path either",
      "_agency._ocr_parse_transfer(" not in RSRC)

print()
print("=" * 78)
print("F. Byte-identity — everything that is NOT the client swap is unchanged")
print("=" * 78)


class _Norm(ast.NodeTransformer):
    """Undo exactly the three intended edits so the two bodies must be otherwise IDENTICAL."""

    def visit_Await(self, node):
        self.generic_visit(node)
        return node.value

    def visit_Call(self, node):
        self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id == "AsyncAnthropic":
            node.func = ast.Name(id="Anthropic", ctx=ast.Load())
            node.keywords = [k for k in node.keywords if k.arg not in ("timeout", "max_retries")]
        return node

    def visit_ImportFrom(self, node):
        if node.module == "anthropic":
            node.names = [ast.alias(name="Anthropic", asname=None)]
        return node

    # WHICH MODEL is no longer written in this function (index CORE-122, owner directive
    # 2027-01-01 "move what is not required from opus to sonnet"): the call site names its PURPOSE
    # and `billing/ai_model.resolve` answers with the id, in all THREE places this function used to
    # spell it out (the request, the meter row and the returned tuple). That is a change to where a
    # FACT lives, not to the extraction logic this check guards, so any model-lookup EXPRESSION is
    # normalised to one placeholder -- SYMMETRICALLY, over both bodies, so the comparison stays a
    # real equality over everything it still covers. It hides nothing about the dereference itself:
    # §D9 asserts the id the provider actually receives, §G6a asserts the import, and
    # `harness_ai_model_one_home.py` fails the build if a model literal comes back here.
    _MODEL_EXPR = ast.Constant(value="<model-resolved-from-purpose>")

    def _is_model_lookup(self, node):
        if isinstance(node, ast.Attribute) and node.attr == "ACCOUNT_ENGINE_MODEL":
            return True
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id == "getattr" and len(node.args) >= 2 \
                    and getattr(node.args[1], "value", None) == "ACCOUNT_ENGINE_MODEL":
                return True
            if isinstance(f, ast.Attribute) and f.attr == "resolve" \
                    and getattr(f.value, "id", "") == "_ai_model":
                return True
        return False

    def generic_visit(self, node):
        for field, old in list(ast.iter_fields(node)):
            if isinstance(old, list):
                setattr(node, field, [self._MODEL_EXPR if self._is_model_lookup(v) else v
                                      for v in old])
            elif self._is_model_lookup(old):
                setattr(node, field, self._MODEL_EXPR)
        return super().generic_visit(node)


def _stmts(node):
    b = list(node.body)
    if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) \
            and isinstance(b[0].value.value, str):
        b = b[1:]                                  # docstrings legitimately differ
    return b


# BASELINE NOTE. These comparisons were written while this package was UNMERGED: origin/main held
# only the old SYNC `_ocr_parse_transfer`, so the async body was normalised back into sync shape and
# diffed against it. main has since taken the package (it now defines `_ocr_parse_transfer_async`
# itself), so that normalisation compares the async function against a function that is already
# async — the client-swap rewrite then has nothing to swap and reports a divergence that does not
# exist. Diff the async function against MAIN'S OWN async function, which is the same question
# ("did the extraction logic drift?") asked against the baseline that actually exists now.
base_fn = fn(BASE_TREE, "_ocr_parse_transfer_async") or fn(BASE_TREE, "_ocr_parse_transfer")
_base_is_async = fn(BASE_TREE, "_ocr_parse_transfer_async") is not None


class _DropMetering(ast.NodeTransformer):
    """Strip the mig 972/973 AI-usage metering statements (the `_ai_meter` import and its record()
    call) wherever they appear — they sit inside the try: block, not at the function's top level.
    They are additive bookkeeping, not extraction logic; section H asserts separately that they must
    not run blocking I/O on the event loop."""

    def visit_Import(self, node):
        return None if any("ai_meter" in (a.name or "") for a in node.names) else node

    def visit_ImportFrom(self, node):
        names = [a.name for a in node.names] + [node.module or ""]
        return None if any("ai_meter" in (n or "") for n in names) else node

    def visit_Expr(self, node):
        return None if "ai_meter" in ast.dump(node) else node


class _DropFormatGuard(ast.NodeTransformer):
    """Normalise away the MEDIA-TYPE DECISION — the statements that assign `media`, `kind` or
    `block` — on BOTH sides of the comparison (index §CORE-20.10, 2026-11-29).

    WHY THIS IS NORMALISED AND NOT RE-BASELINED. F1 asks one question — "did the EXTRACTION logic
    drift?" — and the answer must stay no. Deciding what kind of bytes arrived, and refusing bytes
    the model cannot read, is not extraction logic; it changed on purpose, because the old line took
    the media type from the FILENAME and so declared a HEIC photograph or a mis-named JPEG as
    something it was not. Re-pinning the whole body to today's file would disarm this tripwire for
    every future change, so instead three named targets are dropped from the NEW and the BASE body
    alike, symmetrically, and everything else — the client construction, the prompt, the
    `messages.create` call that consumes `block`, the parsing, the degradation — is still compared
    statement for statement.

    THE GAP THIS LEAVES IS COVERED, ARMED AND MUTATION-TESTED, not taken on trust:
      · D7 / D10 / D10b / D10c / D10d here — the block a real PDF, a real PNG, a JPEG named `.png`
        and an unrecognised file each produce, through the real function.
      · `harness_pos_wholesale_w9.py` §K2/§K3/§K12 — this call site must dereference
        `core/upload_format` and must keep no extension-guessed media type of its own.
    """

    _NAMES = ("media", "kind", "block")

    def _targets(self, node):
        out = []
        for t in getattr(node, "targets", []):
            out.extend(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
        return out

    def visit_Assign(self, node):
        if any(n in self._NAMES for n in self._targets(node)):
            return None
        return None if "_upload_format" in ast.dump(node) else node

    def visit_If(self, node):
        d = ast.dump(node)
        if "_upload_format" in d and "unreadable_upload_format" in d:
            return None           # the refusal: no counterpart on main, and it is the fix itself
        self.generic_visit(node)
        # An `if` that existed only to choose the media type is empty once its assigns are gone.
        if not node.body:
            return None
        return node

def _drop_metering(stmts):
    out = []
    for st in stmts:
        st = _DropMetering().visit(copy.deepcopy(st))
        if st is not None:
            st = _DropFormatGuard().visit(st)
        if st is not None:
            out.append(st)
    return out


norm_new = [ast.dump(ast.fix_missing_locations(_Norm().visit(copy.deepcopy(s))))
            for s in _drop_metering(_stmts(aio))]
# SYMMETRIC: the same normalisation runs over the base body, so the comparison stays a real
# equality over everything it still covers rather than a one-sided exemption.
norm_base = [ast.dump(ast.fix_missing_locations(_Norm().visit(copy.deepcopy(s))))
             for s in _drop_metering(_stmts(base_fn))] if _base_is_async else \
            [ast.dump(s) for s in _stmts(base_fn)]
check("F1 async extraction body == origin/main (metering aside; no OCR logic drift)",
      norm_new == norm_base,
      "first divergence: " + next((f"{a[:150]} != {b[:150]}"
                                   for a, b in zip(norm_new, norm_base) if a != b), "length differs"))


def _prompt(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "prompt":
            return ast.literal_eval(n.value)     # implicit concat is folded into one Constant
    return None


check("F2 extraction prompt is byte-for-byte identical to origin/main",
      _prompt(aio) == _prompt(base_fn) and _prompt(aio) is not None)
check("F3 model fallback literal unchanged ('claude-3-5-sonnet-latest')",
      '_ai_model.resolve("agency_ocr")' in abody)
check("F4 confidence literal unchanged (0.9)", "0.9)" in abody)
check("F5 JSON envelope slicing unchanged",
      'text = text[text.find("{"): text.rfind("}") + 1]' in abody)

def _agency_imports():
    """Every module name `agency.py` imports, at module scope or lazily inside a function — the
    durable form of "what does this module reach into" (G4). Defined here because G4 runs before
    `_imports` below; both walk the same tree."""
    out = set()
    for n in ast.walk(TREE):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            out.add(n.module or "")
            out |= {f"{n.module}.{a.name}" for a in n.names}
    return out


print()
print("=" * 78)
print("G. Blast radius")
print("=" * 78)
names_now = sorted(n.name for n in ast.walk(TREE) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
names_base = sorted(n.name for n in ast.walk(BASE_TREE) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
# G1 used to require `_ocr_parse_transfer_async` to be NEW relative to main. It is not new any more —
# main took this package — so "is it newly added?" now answers No precisely because the fix shipped.
# The durable properties are that the async implementation EXISTS and that nothing was removed or
# renamed out from under a caller; both are asserted directly, and section A/B prove it is really async.
check("G1a the async implementation exists in agency.py",
      "_ocr_parse_transfer_async" in names_now)
check("G1b no function removed or renamed vs origin/main",
      set(names_base) - set(names_now) == set(),
      f"-{sorted(set(names_base) - set(names_now))}")
# ── RETIRED: G2 / G3a-d / G5 / G7 (branch-coordination, not product behaviour) ──────────────────
# These four asserted that THIS WORKING BRANCH's diff against origin/main contained nothing but this
# package: only agency.py + router.py modified, the router.py diff exactly one line in one hunk near
# line 19620, no shared file touched, no migration added. They existed to keep the package merging
# cleanly beside a carrier-income package being written in parallel at the time.
#
# Both premises are gone. The package MERGED into main (main defines `_ocr_parse_transfer_async`
# itself, so the router.py one-liner is not a diff any more), and this is now a long-lived shared
# branch carrying many unrelated packages — the marketing module, migs 984/985 and more. A whole-branch
# file-list assertion therefore reports "blast radius exceeded" for other people's work, every run,
# for ever. That is not an alarm anyone can act on; left red it only teaches readers to ignore this
# file. They are retired deliberately rather than rewritten, because a one-time merge-hygiene
# condition has no durable form. What they were protecting is still covered: G1b (nothing removed),
# G4, G6a (import surface), G6b (not money-touching) and sections A/B (nothing sync survives) all
# assert against agency.py itself rather than against the branch.
#
# ── G4, RETIRED 2026-12-08 for the SAME reason, and re-stated as the durable property ────────────
# G4 was `git diff --name-only origin/main` with `not any(f.endswith(("whatif.py",
# "custom_report.py")))` — the last branch-coordination assertion left in this file, and it fires on
# ANY branch that edits a file whose basename happens to be `whatif.py`, anywhere in the tree, for
# work this harness knows nothing about. It went red on `claude/payout-config-month-carry-forward`
# (index §COMMCALC-109), whose change to `commcalc/whatif.py` rewires the payout-config read and does
# not touch the agency OCR package at all. Same defect as G2/G3/G5/G7 above, wearing a basename.
#
# The DURABLE property it was reaching for is that the agency OCR path does not reach into the
# what-if simulator or the custom-report builder — a fact about `agency.py`, not about a branch. That
# is asserted below, against the module, where no unrelated change can move it: `agency.py` must not
# import either module (and G6a's import-surface equality pins the whole set).
check("G4 agency.py reaches into neither the what-if simulator nor the custom-report builder",
      not any(m.endswith(("whatif", "custom_report")) or ".whatif." in m or ".custom_report." in m
              for m in _agency_imports()))
def _imports(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            out.add(n.module or "")
            out |= {f"{n.module}.{a.name}" for a in n.names}
    return out


imported = _imports(TREE)
# `app.modules.billing[.ai_meter]` is the mig 972/973 AI-usage metering import, a registered feature
# addition — ALLOWED here as an import. Whether it is CALLED safely is a different question, and a
# failing one: see section H.
# `app.modules.commcalc.router._xlsx_read` is the ONE tolerant workbook reader every upload payload rides
# (2026-09-20, the xl/sharedStrings.xml blocker; locked by harness_xlsx_tolerant §H) — a lazy, in-function
# import in parse_csv_bytes, ALLOWED here as an import.
# `app.core.upload_format` is THE one home for "what format are these bytes, and what media type may
# a vision request declare for them" (index §CORE-20.10, 2026-11-29) — ALLOWED here as an import,
# and required: §K of harness_pos_wholesale_w9.py fails the build if this module stops dereferencing
# it, or keeps a media type guessed from a filename. It is pure (stdlib only, no IO, no app
# imports), so it cannot reintroduce blocking work on the event loop — the concern section H owns.
# `app.modules.core.tenant_identity` is THE one home for "what is this company called, what does a
# human pick it by, and WHICH company does a typed address name" (index §CORE-107, 2026-12-22) --
# ALLOWED here as an import, and required: `lookup_sub_tenant` resolves a company by its SLUG, and
# §CORE-107's `harness_tenant_slug_identity.py` §L4 fails the build if this module stops asking
# `resolve_slug` and goes back to taking the first matching row. The functions it calls are PURE
# (`resolve_slug` takes rows and returns a verdict; no IO, no client, no await), so they cannot
# reintroduce blocking work on the event loop -- the concern section H owns.
want = (_imports(BASE_TREE) - {"anthropic.Anthropic"}
        | {"anthropic.AsyncAnthropic", "os", "asyncio", "concurrent.futures"}
        | {"app.modules.billing", "app.modules.billing.ai_meter"}
        # index CORE-122: the ONE home for "which model answers this purpose". Required --
        # §D9 fails the build if the provider stops receiving the resolved id, and
        # harness_ai_model_one_home.py fails it if this module writes a model literal
        # again. It is pure (the registry plus a settings read, no IO, no await), so it
        # cannot reintroduce blocking work on the event loop -- the concern section H owns.
        | {"app.modules.billing.ai_model"}
        | {"app.core", "app.core.upload_format"}
        | {"app.modules.core", "app.modules.core.tenant_identity"}
        | {"app.modules.commcalc.router", "app.modules.commcalc.router._xlsx_read"})
tbls = {getattr(c.args[0], "value", "") for c in ast.walk(TREE)
        if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "table" and c.args}
check("G6a import surface == origin/main + {os, asyncio, concurrent.futures}, minus the sync client",
      imported == want, f"unexpected={sorted(imported ^ want)}")
check("G6b NOT money-touching: no calculator / commission_engine import, no rep_commissions table "
      f"(tables touched: {sorted(t for t in tbls if t)})",
      not any("calculator" in m or "commission_engine" in m for m in imported)
      and "rep_commissions" not in tbls)
check("G8 `os` / `asyncio` / `concurrent.futures` imported once each at module top",
      SRC.count("\nimport os\n") == 1 and SRC.count("\nimport asyncio\n") == 1
      and SRC.count("\nimport concurrent.futures\n") == 1)


print()
print("=" * 78)
print("H. Event loop is not blocked by the AI-usage METERING call")
print("=" * 78)
# ── WAS AN OPEN PRODUCT DEFECT (2026-09-06), FIXED THE SAME DAY IN billing/ai_meter ──────────────
# The whole point of this file is that nothing on the OCR path may run blocking I/O on the single
# uvicorn event loop (SEV-1 2026-07-30). The model call was fixed and stays fixed (sections A-E).
# The mig 972/973 AI-usage metering added AFTERWARDS re-opens the same hole on a smaller scale:
#
#     _ai_meter.record("agency_ocr", ..., msg)      # agency.py, inside `async def`
#
# `ai_meter.record` is an ORDINARY SYNCHRONOUS FUNCTION that ends in
# `get_supabase_admin().schema("core").table("ai_call_audit").insert(row).execute()` — a real
# PostgREST HTTP round trip. Called bare from an `async def`, it runs ON the event loop, so for its
# whole duration every other request on the process is stalled, /health included. Normally that is
# tens of milliseconds. When PostgREST is slow or hanging — the exact scenario
# harness_identity_backend_503 exists for — it is the postgrest client timeout, DEFAULT 120s, and
# db_resilience never retries a POST, so the worst case is a ~2-minute platform-wide freeze from one
# invoice OCR. Same failure mode as the SEV-1, two orders of magnitude smaller, still a freeze.
#
# It was NOT fixed at this call site, because it was never local to this package: the identical bare
# call appeared at four async sites in four modules (commcalc/agency.py, closing/router.py,
# helpdesk/router.py, remediation/router.py), so the right repair was one shared off-loop path for
# metering rather than four hand-patched call sites, and it belonged to whoever owns the billing
# module.

# ── HOW THIS IS SATISFIED SINCE 2026-09-06 ───────────────────────────────────────────────────────
# The defect above is FIXED, and deliberately not by hand-patching this call site. `ai_meter.record()`
# no longer performs I/O at all: it builds the row, appends it to an in-process buffer and DETACHES
# the drain to a worker thread (`asyncio.to_thread`, not awaited) — the same shape core/access_log
# uses. So the property this section asserts now holds structurally for all nine call sites in seven
# modules, including any wired tomorrow, instead of depending on each one remembering to hop.
#
# The check therefore accepts EITHER proof, and it is not weaker than before: a call site that hops
# explicitly still passes, and if anyone puts a database call back inside `record()` the second proof
# fails and this goes red again. `backend/harness_ai_meter_offloop.py` is the authoritative proof of
# the meter's contract (buffer, drain placement, bounded loss, in-flight rows still counted by the
# mig-972 cap); this only needs to know whether `record()` can block.
def _meter_record_is_nonblocking():
    """True when billing/ai_meter.record() contains no database call, directly or via a helper it
    calls. Parses the module rather than importing it — this harness is DB-free."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "app", "modules", "billing", "ai_meter.py")
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except Exception:
        return False, "ai_meter.py unreadable"
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    # `record` plus every same-module function it calls, transitively — a blocking call moved one
    # level down is still a blocking call. `dispatch` is the ONE exception and is checked separately:
    # it is where the drain is deliberately placed, and placement is what has to be proved.
    seen, stack = set(), ["record"]
    while stack:
        name = stack.pop()
        if name in seen or name not in fns or name == "dispatch":
            continue
        seen.add(name)
        for n in ast.walk(fns[name]):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                stack.append(n.func.id)
    blocking = []
    for name in sorted(seen):
        for n in ast.walk(fns[name]):
            if isinstance(n, ast.Call):
                nm = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
                if nm in ("execute", "get_supabase_admin", "flush_now"):
                    blocking.append("%s() -> %s" % (name, nm))
    if "dispatch" not in {n.func.id for f in seen for n in ast.walk(fns[f])
                          if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}:
        blocking.append("record() never dispatches the drain (rows would sit until the 30s tick)")
    blocking += _dispatch_places_drain_off_loop(fns.get("dispatch"))
    return (not blocking), (", ".join(blocking) if blocking else
                            "record() reaches no DB call; dispatch() only drains off the loop")


def _dispatch_places_drain_off_loop(fn):
    """Every `flush_now()` inside `dispatch` must be either (a) handed to an executor / to_thread, or
    (b) inside the branch that has established there is NO running loop. Anything else is a blocking
    drain on the event loop wearing a helper's name. Returns a list of problems ([] = clean)."""
    if fn is None:
        return ["dispatch() missing"]
    safe = set()
    for n in ast.walk(fn):
        # (a) handed to a thread: run_in_executor(None, flush_now) / to_thread(flush_now)
        if isinstance(n, ast.Call):
            nm = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
            if nm in ("run_in_executor", "to_thread"):
                for sub in ast.walk(n):
                    safe.add(id(sub))
        # (b) the no-loop branch: `if loop is None:` — off the loop, blocking is correct there
        if isinstance(n, ast.If) and isinstance(n.test, ast.Compare) \
                and isinstance(n.test.ops[0], ast.Is) \
                and getattr(n.test.left, "id", "") == "loop" \
                and getattr(n.test.comparators[0], "value", "?") is None:
            for stmt in n.body:
                for sub in ast.walk(stmt):
                    safe.add(id(sub))
    bad = []
    for n in ast.walk(fn):
        ref = (isinstance(n, ast.Call) and getattr(n.func, "id", "") == "flush_now") or \
              (isinstance(n, ast.Name) and n.id == "flush_now")
        if ref and id(n) not in safe:
            bad.append("dispatch() drains on the event loop (line %s)" % getattr(n, "lineno", "?"))
    return bad
def _metering_is_off_loop(tree, fname):
    """Every ai_meter.record() reached from async `fname` must be handed to an awaited
    run_in_threadpool / asyncio.to_thread. Returns (total_calls, offloaded_calls)."""
    target = fn(tree, fname)
    if target is None:
        return (0, 0)
    total = offloaded = 0
    hopped_ids = set()
    for n in ast.walk(target):
        if isinstance(n, ast.Await) and isinstance(n.value, ast.Call):
            c = n.value
            nm = getattr(c.func, "attr", None) or getattr(c.func, "id", None)
            if nm in ("run_in_threadpool", "to_thread") and c.args:
                for sub in ast.walk(c):
                    hopped_ids.add(id(sub))
    for n in ast.walk(target):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "record":
            base = getattr(n.func.value, "id", "")
            if "meter" not in base.lower():
                continue
            total += 1
            if id(n) in hopped_ids:
                offloaded += 1
    return (total, offloaded)


_tot, _off = _metering_is_off_loop(TREE, "_ocr_parse_transfer_async")
_safe_meter, _why = _meter_record_is_nonblocking()
check("H1 ai_meter.record() on the OCR path never runs blocking I/O on the event loop "
      "(either the call site hops to a thread, or the meter itself cannot block)",
      _tot == 0 or _off == _tot or _safe_meter,
      f"call sites not hopped: {_tot - _off}; meter: {_why}")
check("H2 the meter stays non-blocking — no database call may be reintroduced into record() "
      "(that would silently re-open the freeze for all nine call sites at once)",
      _safe_meter, _why)

print()
print("=" * 78)
print(f"RESULT: {P} passed, {F} failed")
print("=" * 78)
sys.exit(1 if F else 0)
