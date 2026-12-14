# Privacy and tracking rules (cookies, pixels, Global Privacy Control)

Standing rule (owner directive 2026-12-14): everything we build follows
California's privacy rules for tracking. This is not legal advice; a privacy
lawyer should confirm the wording of any banner and privacy policy before launch.

## Where we stand today

The marketing site (`website/`), the web app (`frontend/`) and the mobile app
(`mobile/`) load **no** tracking pixel, analytics, advertising or attribution
SDK, and the app keeps only strictly necessary browser storage (sign-in token,
two-factor marker, screen preferences), as `website/legal/cookies.html` says.
The site's one third-party request is Google Fonts, disclosed on that page. So today it
needs no cookie banner and has nothing for Global Privacy Control to switch off.
The `privacy-guard` check (`backend/harness_privacy_guard.py`, index §CORE-82) keeps it that way: the build fails if tracker code
appears anywhere outside a reviewed consent gate.

## The rules, if we ever add a tracker

1. **Nothing fires before "yes".** A pixel, tag or analytics/ad SDK (Meta,
   Google tag/GA, TikTok, LinkedIn, Snap, Pinterest, X, Microsoft, Hotjar,
   Mixpanel, Segment, PostHog, Firebase Analytics, AppsFlyer, Adjust, Branch...)
   is loaded only after the person taps Accept. Not on page load, not "until
   they decide".
2. **Accept and Reject look the same.** Same size, same colour weight, same
   number of clicks. No pre-ticked boxes, no "Reject" hidden behind "Settings".
   (CCPA regulations, 11 CCR section 7004, "symmetry in choice".)
3. **Global Privacy Control means Reject.** If `navigator.globalPrivacyControl`
   is `true` in the browser, or a request carries the `Sec-GPC: 1` header,
   treat the person as opted out of sale/sharing without asking, and show
   "Opt-out request honored". (CCPA regulations, 11 CCR section 7025.)
4. **Easy to change later.** A "Your Privacy Choices" / "Do Not Sell or Share My
   Personal Information" link in the footer reopens the choice.
5. **Mobile apps:** ask in the app before starting any tracking SDK. On iOS, an
   SDK that tracks across other companies' apps also needs Apple's App Tracking
   Transparency prompt, and the privacy manifest must say `NSPrivacyTracking: true`.
6. **Say it in the privacy policy** before it ships: what is collected, by
   whom, why, and how to opt out.
7. **List the file in `.privacy-guard.json`** under `consent_gated_files`. The
   check then allows the tracker in that one file and fails if that file never
   reads Global Privacy Control.

Minimal web pattern (the only place a pixel may be injected):

```js
const gpc = navigator.globalPrivacyControl === true;
const choice = localStorage.getItem('consent');            // 'accept' | 'reject' | null
if (gpc) localStorage.setItem('consent', 'reject');        // GPC wins, no banner needed
else if (choice === null) showBanner();                    // Accept and Reject, equal buttons
if (!gpc && choice === 'accept') loadPixel();              // the ONLY call site
```

## Why (California, checked 2026-12-14)

* **"SB 90"** in the 2025-26 session is a wildfire/evacuation bond bill, not a
  privacy law. The laws that actually govern cookies and pixels are below.
* **CCPA/CPRA and its regulations** (updated rules in force 1 Jan 2026): opt-out
  of sale/sharing, honoring opt-out preference signals such as GPC, equal-choice
  consent screens.
* **AB 566, the "California Opt Me Out Act"** (signed 8 Oct 2025): from
  1 Jan 2027 every browser must offer a built-in opt-out signal, so far more
  visitors will send GPC.
* **SB 690** (signed 30 Sep 2026, in force 1 Jan 2027) stops private
  "pen register" lawsuits over pixels, but wiretap (CIPA section 631) and other
  claims over pixels that fire without consent remain. Firing only after
  consent is the protection.
