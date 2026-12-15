#!/usr/bin/env python3
"""Privacy guard: no tracker ships without consent and Global Privacy Control.

Standing rule (owner directive 2026-12-14): every app and website must follow
California privacy rules (CCPA/CPRA and its regulations, the opt-out
preference signal rules, and the wiretap/pixel lawsuit risk under CIPA):

  1. No tracking pixel, analytics or ad SDK may load or fire before the person
     says yes (web: a banner with Accept and Reject shown with equal
     prominence; mobile: an in-app choice, plus Apple's App Tracking
     Transparency prompt on iOS when the SDK tracks across apps).
  2. A browser that sends Global Privacy Control (navigator.globalPrivacyControl
     or the Sec-GPC: 1 header) is treated as "Reject" automatically.

This check FAILS THE BUILD when tracker code appears anywhere except in a file
listed in .privacy-guard.json -> "consent_gated_files". Listing a file there is
a reviewed decision: that file must load the tracker only after consent and
must read Global Privacy Control, and this check verifies the GPC part.

Stdlib only. Usage:
  python3 backend/harness_privacy_guard.py              scan the repository
  python3 backend/harness_privacy_guard.py --self-test  prove the scan can go red
"""
from __future__ import annotations

import json
import os
import re
import sys

# Tracker signatures. Each one is a third-party pixel, analytics or ad/attribution
# SDK, or the iOS tracking prompt that only exists when an app tracks.
TRACKERS: dict[str, str] = {
    # Meta / Facebook
    r"connect\.facebook\.net": "Meta pixel script",
    r"\bfbq\s*\(": "Meta pixel call",
    r"fbevents\.js": "Meta pixel script",
    r"react-native-fbsdk": "Meta mobile SDK",
    r"FBSDKCoreKit|FacebookCore": "Meta iOS SDK",
    # Google
    r"googletagmanager\.com": "Google Tag Manager / gtag",
    r"google-analytics\.com": "Google Analytics",
    r"\bgtag\s*\(": "Google tag call",
    r"@next/third-parties": "Next.js third-party (GA/GTM) loader",
    r"\breact-ga4?\b": "Google Analytics React wrapper",
    r"doubleclick\.net|googlesyndication\.com|googleadservices\.com": "Google Ads",
    r"firebase/analytics|@react-native-firebase/analytics|FirebaseAnalytics": "Firebase Analytics",
    # TikTok, LinkedIn, Snap, Pinterest, X/Twitter, Microsoft
    r"analytics\.tiktok\.com|\bttq\.(load|track|page)\b": "TikTok pixel",
    r"snap\.licdn\.com|px\.ads\.linkedin\.com|_linkedin_partner_id": "LinkedIn Insight tag",
    r"sc-static\.net/scevent|\bsnaptr\s*\(": "Snap pixel",
    r"ct\.pinterest\.com|\bpintrk\s*\(": "Pinterest tag",
    r"static\.ads-twitter\.com|\btwq\s*\(": "X/Twitter pixel",
    r"bat\.bing\.com|\buetq\b": "Microsoft Ads UET",
    r"clarity\.ms": "Microsoft Clarity",
    # Product analytics and session replay
    r"hotjar\.com|@hotjar/|\bhj\s*\(\s*['\"]": "Hotjar",
    r"@fullstory/|fullstory\.com": "FullStory",
    r"logrocket": "LogRocket",
    r"mixpanel-browser|mixpanel-react-native|mixpanel\.com|\bmixpanel\.(init|track)\b": "Mixpanel",
    r"@amplitude/|amplitude\.com": "Amplitude",
    r"cdn\.segment\.(com|io)|@segment/": "Segment",
    r"posthog": "PostHog",
    r"heapanalytics": "Heap",
    r"@vercel/analytics": "Vercel Analytics",
    # Mobile attribution
    r"appsflyer": "AppsFlyer",
    r"react-native-adjust|app\.adjust\.com": "Adjust",
    r"react-native-branch|api2?\.branch\.io": "Branch",
    # iOS cross-app tracking (only present when an app tracks)
    r"expo-tracking-transparency|ATTrackingManager|NSUserTrackingUsageDescription": "App Tracking Transparency (tracking)",
    r"import\s+AdSupport|ASIdentifierManager": "Advertising identifier (IDFA)",
    r'"NSPrivacyTracking"\s*:\s*true|<key>NSPrivacyTracking</key>\s*<true\s*/>': "Privacy manifest says the app tracks",
}

GPC = re.compile(r"globalPrivacyControl|Sec-GPC", re.I)
COMPILED = [(re.compile(p, re.I), why) for p, why in TRACKERS.items()]

SCAN_EXT = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".html", ".htm",
            ".json", ".swift", ".m", ".plist", ".xml", ".gradle", ".kts", ".vue", ".svelte"}
SKIP_DIRS = {"node_modules", ".git", ".next", "dist", "build", "out", ".expo",
             "Pods", "DerivedData", ".build", "vendor", "venv", ".venv", "coverage"}
SKIP_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", ".privacy-guard.json"}
SELF = os.path.basename(__file__)


def load_config(root: str) -> dict:
    path = os.path.join(root, ".privacy-guard.json")
    if not os.path.exists(path):
        return {"consent_gated_files": []}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def scan_text(text: str) -> list[str]:
    return sorted({why for rx, why in COMPILED if rx.search(text)})


def scan(root: str) -> list[str]:
    cfg = load_config(root)
    gated = {os.path.normpath(p) for p in cfg.get("consent_gated_files", [])}
    problems: list[str] = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for name in files:
            if name in SKIP_FILES or name == SELF:
                continue
            if os.path.splitext(name)[1].lower() not in SCAN_EXT:
                continue
            full = os.path.join(d, name)
            rel = os.path.normpath(os.path.relpath(full, root))
            try:
                with open(full, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
            except OSError:
                continue
            hits = scan_text(text)
            if not hits:
                continue
            if rel in gated:
                if not GPC.search(text):
                    problems.append(f"{rel}: listed as consent-gated but never reads Global Privacy Control "
                                    "(navigator.globalPrivacyControl / Sec-GPC header)")
                continue
            problems.append(f"{rel}: {', '.join(hits)} outside the consent gate")
    for p in sorted(gated):
        if not os.path.exists(os.path.join(root, p)):
            problems.append(f".privacy-guard.json lists {p}, which does not exist (stale allowlist)")
    return problems


def self_test() -> int:
    must_flag = [
        "<script src='https://connect.facebook.net/en_US/fbevents.js'></script>",
        "gtag('config', 'G-ABC123')",
        "import { GoogleAnalytics } from '@next/third-parties/google'",
        "ttq.load('C123')",
        '"NSUserTrackingUsageDescription": "x"',
        "import posthog from 'posthog-js'",
        "import mixpanel from 'mixpanel-browser'",
    ]
    must_pass = [
        "const amplitudeOfWave = 3",          # the word, not the SDK
        "const mixPanels = data.drilldown",   # a variable name, not Mixpanel
        "fetch('/api/events')",
        "navigator.geolocation.getCurrentPosition()",
        '"NSPrivacyTracking": false',
    ]
    failed = [s for s in must_flag if not scan_text(s)] + [s for s in must_pass if scan_text(s)]
    if failed:
        print("privacy-guard self-test FAILED on:", *failed, sep="\n  ")
        return 1
    print(f"privacy-guard self-test ok ({len(must_flag)} trackers caught, {len(must_pass)} look-alikes ignored)")
    return 0


def main(argv: list[str]) -> int:
    if "--self-test" in argv:
        return self_test()
    # The repository root, wherever the suite runner starts us (CI runs `cd backend; for f in harness_*.py`).
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    problems = scan(root)
    if problems:
        print("privacy-guard FAILED. Trackers must load only after consent and must honor GPC.")
        print("See docs/PRIVACY_TRACKING_RULES.md.\n")
        for p in problems:
            print("  -", p)
        return 1
    print("privacy-guard ok: no tracker loads outside a consent gate")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
