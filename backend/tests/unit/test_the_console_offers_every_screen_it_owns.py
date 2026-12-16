"""OWNER DIRECTIVE 2026-12-16: *"console should liv e out side teh main platform"*.

The eleven platform-only screens moved out of the company application's route group and into the
console's. ★ NO LOCKOUT ★ depends entirely on the console then OFFERING them: a screen whose only
home was the company sidebar, removed from it and not added here, is a screen nobody can reach.

So this asserts the two sets against each other rather than counting. The frontend declares which
hrefs are platform-only (`rbac.PLATFORM_ONLY_HREFS`, derived from NAV); `operator.CONSOLE_SECTIONS`
declares what the console's own nav offers. Every platform-only screen must appear in the second.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("SUPABASE_URL", "")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "")

from app.modules.core import operator as OP  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
RBAC = os.path.join(ROOT, "frontend", "src", "lib", "rbac.ts")

OWNER = {"is_operator": True, "capabilities": list(OP.ALL_CAPABILITIES)}


def _platform_only_hrefs():
    """The hrefs whose every NAV occurrence is platform-only — `PLATFORM_ONLY_HREFS`' own rule,
    read off the real registry rather than restated as a list that could drift."""
    src = open(RBAC, encoding="utf-8").read()
    occ = {}
    for gm in re.finditer(r"\{\s*group: '([^']+)'(.*?)\n  \]\s*\}", src, re.S):
        body = gm.group(2)
        head = body.split("items: [", 1)[0]
        group_po = "platformOnly: true" in head
        for im in re.finditer(r"\{[^{}]*?href: '([^']+)'[^{}]*?\}", body):
            href, entry = im.group(1), im.group(0)
            po = group_po or "platformOnly: true" in entry
            occ[href] = occ.get(href, True) and po
    return {h for h, po in occ.items() if po}


def test_the_registry_really_declares_some_platform_only_screens():
    """A parse that silently found nothing would make every assertion below vacuous."""
    assert len(_platform_only_hrefs()) >= 10


def test_every_platform_only_screen_is_offered_by_the_console():
    offered = {href for href, *_ in OP.CONSOLE_SECTIONS}
    missing = sorted(h for h in _platform_only_hrefs() if h not in offered
                     # The toolbox hub page was the company application's tiled index of these
                     # screens. The console's own home replaces it; it is not a screen of its own.
                     and not h.startswith("/hub/"))
    assert not missing, (
        "these screens left the company application and the console does not offer them, so "
        "nobody can reach them: " + ", ".join(missing))


def test_the_console_offers_nothing_a_tenant_screen_owns():
    """The reverse direction. A console nav entry pointing at an ordinary company screen would put
    the company application back inside the console — the same mixing, facing the other way."""
    po = _platform_only_hrefs()
    for href, *_ in OP.CONSOLE_SECTIONS:
        if href.startswith("/operator"):
            continue          # the console's own pages are not in the tenant registry at all
        assert href in po, f"the console offers {href}, which is not a platform-only screen"


def test_every_section_names_a_capability_the_vocabulary_holds():
    for href, label, icon, cap, desc in OP.CONSOLE_SECTIONS:
        assert label and icon and desc, f"{href} is offered with no label, icon or description"
        if cap is not None:
            assert cap in OP.ALL_CAPABILITIES, f"{href} names an unknown capability {cap!r}"


def test_the_owner_is_offered_every_one_of_them():
    """★ NO LOCKOUT ★ — whatever the capability filter does to a narrower role, the owner sees all."""
    offered = {s["href"] for s in OP.console_sections(OWNER)}
    assert offered == {href for href, *_ in OP.CONSOLE_SECTIONS}


def test_a_narrower_operator_is_never_shown_what_it_cannot_open():
    reader = {"is_operator": True, "capabilities": [OP.CAP_AUDIT_READ]}
    for s in OP.console_sections(reader):
        assert s["capability"] in (None, OP.CAP_AUDIT_READ)
