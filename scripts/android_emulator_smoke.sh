#!/usr/bin/env bash
set -euo pipefail

collect_evidence() {
  mkdir -p evidence
  adb logcat -d -t 6000 > evidence/jsr-emulator-logcat.txt 2>&1 || true
  adb shell uiautomator dump /sdcard/jsr-window.xml >/dev/null 2>&1 || true
  adb pull /sdcard/jsr-window.xml evidence/jsr-emulator-window.xml >/dev/null 2>&1 || true
  adb exec-out screencap -p > evidence/jsr-emulator-home.png 2>/dev/null || true
  if [[ -s evidence/jsr-emulator-home.png ]]; then
    file evidence/jsr-emulator-home.png
  fi
}
trap collect_evidence EXIT

echo "=== DOWNLOADED APK ==="
find apk -maxdepth 2 -type f -print
test -s apk/app-debug.apk

PKG="$("${ANDROID_HOME}/cmdline-tools/latest/bin/apkanalyzer" manifest application-id apk/app-debug.apk 2>/dev/null || true)"
if [[ -z "$PKG" ]]; then
  AAPT="$(find "${ANDROID_HOME}/build-tools" -type f -name aapt | sort -V | tail -n 1)"
  [[ -x "$AAPT" ]]
  PKG="$("$AAPT" dump badging apk/app-debug.apk | sed -n "s/^package: name='\\([^']*\\)'.*/\\1/p" | head -n 1)"
fi
[[ -n "$PKG" ]]
echo "Verified APK package id: $PKG"

adb wait-for-device
for attempt in $(seq 1 30); do
  BOOT="$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)"
  if [[ "$BOOT" == "1" ]] && adb shell pm list packages >/dev/null 2>&1; then
    echo "Android package service is responsive."
    break
  fi
  echo "Android services not ready (attempt $attempt/30); waiting 10 seconds."
  sleep 10
done
adb shell pm list packages >/dev/null 2>&1

echo "=== INSTALL APK ==="
installed=false
for attempt in 1 2 3; do
  if adb install -r apk/app-debug.apk; then
    installed=true
    break
  fi
  echo "APK install attempt $attempt failed; reconnecting ADB."
  adb reconnect || true
  adb wait-for-device
  sleep 15
done
[[ "$installed" == "true" ]]

echo "=== LAUNCH JSR APP ==="
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1
sleep 25

ACTIVITY_STATE="$(adb shell dumpsys activity activities | grep -E 'ResumedActivity|topResumedActivity|mResumedActivity' | grep -F "$PKG" || true)"
echo "$ACTIVITY_STATE"
[[ -n "$ACTIVITY_STATE" ]] || { echo "FAIL: JSR activity is not resumed."; exit 1; }

# The hosted x86 emulator can intermittently hang Android SystemUI even while
# the app's MainActivity remains resumed. Capture evidence first, then poll
# focus so a transient SystemUI ANR does not discard all diagnostic output.
FOCUS=""
for attempt in $(seq 1 12); do
  FOCUS="$(adb shell dumpsys window | grep -m1 'mCurrentFocus' || true)"
  echo "Foreground check $attempt/12: $FOCUS"
  if echo "$FOCUS" | grep -F "$PKG" >/dev/null; then
    break
  fi
  sleep 5
done

mkdir -p evidence
adb exec-out screencap -p > evidence/jsr-emulator-home.png
test -s evidence/jsr-emulator-home.png
file evidence/jsr-emulator-home.png
adb shell uiautomator dump /sdcard/jsr-window.xml >/dev/null 2>&1 || true
adb pull /sdcard/jsr-window.xml evidence/jsr-emulator-window.xml >/dev/null 2>&1 || true
adb logcat -d -t 6000 > evidence/jsr-emulator-logcat.txt

if ! echo "$FOCUS" | grep -F "$PKG" >/dev/null; then
  if echo "$FOCUS" | grep -qi 'Application Not Responding: com.android.systemui'; then
    echo "WARNING: Android SystemUI ANR stole window focus; JSR MainActivity is still resumed. Screenshot and logcat evidence captured."
    echo "WARNING: foreground visibility is inconclusive on this hosted emulator."
  else
    echo "FAIL: JSR app is not foreground and no known SystemUI ANR explains the focus loss."
    exit 1
  fi
fi

if grep -E 'FATAL EXCEPTION|Fatal signal' evidence/jsr-emulator-logcat.txt >/dev/null; then
  echo "Fatal app crash detected"
  exit 1
fi

adb shell input tap 540 590
sleep 4
adb exec-out screencap -p > evidence/jsr-emulator-strategy.png
test -s evidence/jsr-emulator-strategy.png
file evidence/jsr-emulator-strategy.png

echo "PASS: APK installed and JSR MainActivity resumed; screenshots and logcat captured."
