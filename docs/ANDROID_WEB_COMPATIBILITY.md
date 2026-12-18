# Android and web compatibility report

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## Feature status

| Feature | Status | Evidence / limitation |
| --- | --- | --- |
| Normal web production build | VERIFIED COMPLETE | `npm run build` passed after the assistant/admin changes. |
| Combined web production build | VERIFIED COMPLETE | `npm run build:combined` passed. |
| TypeScript and changed-file lint | VERIFIED COMPLETE | TypeScript build and targeted ESLint passed. Repository-wide legacy lint remains separate. |
| Full Brain Lab browser workflow | VERIFIED COMPLETE | Chromium rendered a visible 3D canvas and passed front/reset/detail/hippocampus/lesson/quiz interactions. Only the external Google Fonts request failed. |
| Assistant browser workflow | VERIFIED COMPLETE | Chromium returned HTTP 200, `LOCAL_KNOWLEDGE_MODE`, one source, and a visible citation panel with no page errors. |
| Administrator browser screen | VERIFIED COMPLETE | Chromium opened School AI configuration and Subjects and account access without page errors. |
| PWA safe offline fallback | VERIFIED COMPLETE | Service worker control, shell cache, two manifest shortcuts, offline page, and network-only private API behavior passed. |
| Full offline Brain Lab/private records | NOT IMPLEMENTED | The shell deliberately does not cache private records; no full offline 3D/private-data workflow is claimed. |
| Android web build and Capacitor sync | VERIFIED COMPLETE | `npm run build:android` and `npx cap sync android` passed. |
| Android APK | BLOCKED | Gradle cannot start because Java/`JAVA_HOME` is unavailable; no APK was generated or located. |
| Physical Android device compatibility | IMPLEMENTED, NOT VERIFIED | No real-device or emulator test was performed; no physical-device compatibility claim is made. |

## Android project

Project folder: `/home/user/learn/android`

On a machine with a compatible JDK and Android SDK installed, run `./gradlew assembleDebug` from that folder, then test on a real device or emulator. No secret keys are included in the Capacitor configuration.

## Browser evidence

The combined preview was served on `0.0.0.0:13100` with an isolated temporary school. The Chromium harness used `/tmp/learn-live-pw`; Brain Lab, administrator, assistant, and PWA checks exited `0`. Expected offline/font network errors were recorded and were not treated as application successes.

The backend acceptance suites are not a substitute for a physical-device test.
