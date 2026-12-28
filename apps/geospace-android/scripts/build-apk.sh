#!/usr/bin/env bash
# Build/test against the same SDK and Gradle versions as the Windows helper.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "$sdk" || ! -f "$sdk/platforms/android-36/android.jar" || ! -f "$sdk/build-tools/36.1.0/source.properties" ]]; then
  printf '%s\n' 'Install Android SDK API 36 and Build Tools 36.1.0 from Android Studio/sdkmanager, and set ANDROID_HOME.' >&2
  exit 2
fi
if [[ -z "${JAVA_HOME:-}" || ! -x "$JAVA_HOME/bin/javac" || ! -x "$JAVA_HOME/bin/jlink" ]]; then
  printf '%s\n' 'Set JAVA_HOME to a complete JDK 17 or 21 (not a JRE).' >&2
  exit 2
fi
gradle="${GRADLE_BIN:-gradle}"
if ! command -v "$gradle" >/dev/null; then
  printf '%s\n' 'Install Gradle 8.13 and set GRADLE_BIN to its executable.' >&2
  exit 2
fi
if ! "$gradle" --version | grep -qx 'Gradle 8.13'; then
  printf '%s\n' 'This build requires Gradle 8.13.' >&2
  exit 2
fi
export ANDROID_HOME="$sdk" ANDROID_SDK_ROOT="$sdk"
cd "$root"
"$gradle" --no-daemon --console=plain testDebugUnitTest assembleDebug "$@"
apk="$root/app/build/outputs/apk/debug/app-debug.apk"
test -s "$apk"
printf '\nDebug APK (local, not released): %s\n' "$apk"
if command -v sha256sum >/dev/null; then sha256sum "$apk"; else shasum -a 256 "$apk"; fi
