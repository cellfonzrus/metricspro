import type { ExpoConfig, ConfigContext } from 'expo/config'

// ── App configuration ────────────────────────────────────────────────────────────────────────────
// Secrets never live here. The Supabase URL + ANON (publishable) key and the API base URL are read
// from environment variables at build time and exposed under `extra` (see src/config/env.ts). The
// anon key is a *public* client key by design (Row Level Security + the backend's token verification
// are the real trust boundary), so shipping it in the bundle is expected — but the service-role key
// must NEVER appear in this app.
//
// Provide these via EAS build env vars (eas.json `env`) or a local `.env` consumed by your shell:
//   EXPO_PUBLIC_SUPABASE_URL, EXPO_PUBLIC_SUPABASE_ANON_KEY, EXPO_PUBLIC_API_URL
// EAS project id — the anchor for both build attribution and the OTA (EAS Update) URL below.
const projectId = process.env.EAS_PROJECT_ID || 'a3ab84a6-1706-473b-9046-f66dbf2c8b9a'

// ── What the app tells a person when it asks for a permission — ONE HOME ─────────────────────────
// Each of these sentences is declared here ONCE and dereferenced wherever iOS or Android needs it.
// It has to be one home because the same sentence is required in two places: `ios.infoPlist` sets
// the usage-description key directly, and the config plugins (`expo-location`, `expo-image-picker`)
// set the SAME key during prebuild. Two copies means the one that happens to win is whichever the
// plugin pipeline writes last, and on 2026-11-20 they had already diverged:
//
//   · LOCATION — infoPlist carried the both-ends wording the owner asked for on 2026-11-01
//     ("when you clock in and when you clock out"), while the expo-location plugin still carried
//     the older clock-in-only sentence. A permission string that names one end while the app reads
//     both is asking for something broader than it admits, which is the exact thing the
//     2026-11-01 change existed to stop.
//   · CAMERA — infoPlist promised "a verification selfie when you clock in". The app does not
//     capture one: `ClockInBody.selfie`, `face_match_pct` and `TimeEntry.selfie_url` exist in
//     src/api/timeclock.ts, but no screen fills them, and expo-image-picker is reached only from
//     closing/submit.tsx and pos/receipt-import.tsx. So the app asked for the camera partly for a
//     feature that was never built.
//
// Locked by backend/harness_running_bundle_lock.py §R9: a second literal copy of any of these
// sentences fails the build, a usage-description key that does not dereference this object fails
// the build, and the camera sentence may mention a selfie only once a screen actually captures one.
const PERMISSION_COPY = {
  faceId:
    'MetricsPro uses Face ID to unlock the app and protect store, sales and payroll data.',
  // Both ENDS of a punch, stated plainly. One reading at each tap; never a background position.
  location:
    'MetricsPro records your location when you clock in and when you clock out, to confirm the punch was made at your store. It is read only at that moment and never in the background.',
  // Only what the app actually does with the camera.
  camera:
    "MetricsPro uses the camera to photograph a receipt for import and to record the day's closing.",
  photoLibrary:
    'MetricsPro lets you choose a receipt photo from your library to import it as a sale.',
} as const

// ── WHAT ID EACH STORE KNOWS THIS APP BY — ONE HOME ────────────────────────────────────────────
// A store record's id is PERMANENT: neither store lets it change once the record exists, so this
// value is never ours to tidy once a binary has been accepted under it. That is why it is declared
// here, once, rather than typed into each platform block where it reads like a detail somebody
// could correct — "correcting" it sends a binary to a record that refuses it, after the build
// minutes are spent (index §CORE-29.8).
//
// BOTH stores know this app by `com.metricspro.app`:
//   · iOS — App Store Connect record 6804841051 was created with it, and Apple named it back to us
//     in the error that found the wrong ascAppId (see harness R6.17).
//   · ANDROID — the owner's FIRST Play record had been created as `playstore.metricspro.tech` (a
//     typed subdomain, beside the real app./api.metricspro.tech), and this file briefly carried
//     that id to match it. That record also already held an upload certificate nobody here has, so
//     it refused our bundle on the SIGNING key as well — a thing no rebuild can repair, because
//     Play learns a certificate only from a bundle it has already accepted. On 2026-12-09 the
//     owner chose a FRESH Play record instead, created with `com.metricspro.app`, which binds to
//     the EAS-held keystore we do have. The id moved and moved back; the lesson that it cannot
//     move again, now that it is bound, is the part worth keeping.
//
// Pinned by harness_running_bundle_lock.py §R12: the value, and the fact that there is one
// declaration of it rather than a literal sitting in each platform block.
const STORE_APP_ID = {
  ios: 'com.metricspro.app',
  android: 'com.metricspro.app',
} as const

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: 'MetricsPro',
  slug: 'metricspro',
  owner: 'cellfonzrus',
  scheme: 'metricspro',
  version: '0.1.0',
  orientation: 'portrait',
  icon: './assets/icon.png',
  userInterfaceStyle: 'automatic',
  // ── OTA updates (EAS Update) ────────────────────────────────────────────────────────────────
  // Lets JS/asset-only changes (like a new dashboard screen) reach installed apps without a store
  // build: `eas update --branch <channel>` publishes, and a build stamped with the matching channel
  // (see eas.json) pulls it on next launch. `runtimeVersion` is the compatibility key — an OTA only
  // lands on a build whose runtime matches, so a NATIVE change (new module, permission, SDK bump)
  // must ship as a fresh build, never OTA. Policy 'appVersion' ties the runtime to `version` above,
  // so bumping the app version correctly invalidates OTA against the old native binary.
  runtimeVersion: { policy: 'appVersion' },
  updates: { url: `https://u.expo.dev/${projectId}` },
  // The New Architecture is the default (and only) architecture from React Native 0.81+ / Expo SDK
  // 54+, so there is no `newArchEnabled` flag to set — the old-arch opt-out no longer exists.
  // The splash screen is configured through the expo-splash-screen config plugin below (the
  // top-level `splash` field was removed in SDK 54); keeping only the plugin avoids a duplicate.
  assetBundlePatterns: ['**/*'],
  // NO `ios.buildNumber` / `android.versionCode` HERE. eas.json sets
  // `cli.appVersionSource: "remote"`, so EAS owns the build number and increments it per build
  // (`autoIncrement` on the production profile). A value here is IGNORED for the build and EAS says
  // so on every run — but it still lands in the manifest, where expo-constants will report it, so
  // the copy that is ignored is also the copy that lies. One home: EAS.
  ios: {
    supportsTablet: true,
    bundleIdentifier: STORE_APP_ID.ios,
    // The app talks only to your own HTTPS backend + Supabase — keep ATS on (no arbitrary loads).
    infoPlist: {
      NSFaceIDUsageDescription: PERMISSION_COPY.faceId,
      NSLocationWhenInUseUsageDescription: PERMISSION_COPY.location,
      NSCameraUsageDescription: PERMISSION_COPY.camera,
      NSPhotoLibraryUsageDescription: PERMISSION_COPY.photoLibrary,
      ITSAppUsesNonExemptEncryption: false,
    },
  },
  android: {
    package: STORE_APP_ID.android,
    adaptiveIcon: {
      foregroundImage: './assets/adaptive-icon.png',
      backgroundColor: '#0B1220',
    },
    permissions: [
      'ACCESS_FINE_LOCATION',
      'ACCESS_COARSE_LOCATION',
      'CAMERA',
      'USE_BIOMETRIC',
      'USE_FINGERPRINT',
    ],
  },
  plugins: [
    // ── The minimum iOS this app declares ─────────────────────────────────────────────────────
    // REQUIRED, and its absence is what the first real build from GitHub actually found
    // (2026-10-31, EAS build d4d6b18d): EAS now builds on a current Xcode, which refuses any pod
    // declaring an iOS deployment target below 15.0 — and this app's dependency set still carries
    // `RNCAsyncStorage` at 9.0, `ReachabilitySwift` at 12.0 and `SDWebImage` at 9.0. The build died
    // in fastlane with "the range of supported deployment target versions is 15.0 to 27.1.x".
    //
    // Setting it here raises the floor for the app AND, through Expo's Podfile post-install, for
    // every pod, which is the one lever that reaches dependencies we do not own. It is PINNED by
    // harness_running_bundle_lock.py (R6.4) so it cannot silently drop back.
    //
    // KEPT AFTER THE SDK 54 UPGRADE (index §CORE-29.4). 15.1 is SDK 54's own iOS floor, so this
    // line now agrees with the platform rather than raising it — and it stays declared because the
    // floor is what three pods still need and a silent default is not evidence.
    ['expo-build-properties', { ios: { deploymentTarget: '15.1' } }],
    // And the half `expo-build-properties` does NOT reach. Setting `ios.deploymentTarget` raises the
    // Podfile's platform and the APP target; it does not touch the targets CocoaPods GENERATES for
    // each pod and each pod's resource bundle, which inherit the pod's own declared minimum. Three
    // of this app's dependencies still declare iOS 9 or 12, and the second build failed on exactly
    // those three WITH the line above already in place (EAS d34458a2). An earlier note here said to
    // delete this with the SDK upgrade; MEASURED on SDK 54 (2026-12-07) that is WRONG — the SDK 54
    // Podfile still carries no pod-wide floor of its own, and the plugin's anchor is still there and
    // still injects exactly one hook. It is EXCUSED rather than deleted, which the house rules
    // require to be stated rather than assumed. See plugins/with-pod-deployment-floor.js.
    ['./plugins/with-pod-deployment-floor', { floor: '15.1' }],
    'expo-router',
    'expo-secure-store',
    'expo-local-authentication',
    [
      'expo-location',
      { locationWhenInUsePermission: PERMISSION_COPY.location },
    ],
    [
      'expo-splash-screen',
      { backgroundColor: '#0B1220', image: './assets/splash.png', imageWidth: 200 },
    ],
    [
      'expo-image-picker',
      {
        photosPermission: PERMISSION_COPY.photoLibrary,
        cameraPermission: PERMISSION_COPY.camera,
      },
    ],
  ],
  experiments: { typedRoutes: true },
  extra: {
    supabaseUrl: process.env.EXPO_PUBLIC_SUPABASE_URL ?? '',
    supabaseAnonKey: process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY ?? '',
    apiUrl: process.env.EXPO_PUBLIC_API_URL ?? '',
    eas: { projectId },
  },
})
