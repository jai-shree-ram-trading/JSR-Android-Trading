#!/usr/bin/env bash
set -euo pipefail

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
sleep 20

adb shell uiautomator dump /sdcard/jsr-window.xml >/dev/null 2>&1 || true
adb pull /sdcard/jsr-window.xml jsr-emulator-window.xml >/dev/null 2>&1 || true

ACTIVITY_STATE="$(adb shell dumpsys activity activities | grep -E 'ResumedActivity|topResumedActivity|mResumedActivity' | grep -F "$PKG" || true)"
echo "$ACTIVITY_STATE"
[[ -n "$ACTIVITY_STATE" ]] || { echo "FAIL: JSR activity is not resumed."; exit 1; }

FOCUS="$(adb shell dumpsys window | grep -m1 'mCurrentFocus' || true)"
echo "$FOCUS"
echo "$FOCUS" | grep -F "$PKG" >/dev/null || { echo "FAIL: JSR app is not foreground."; exit 1; }

adb exec-out screencap -p > jsr-emulator-home.png
test -s jsr-emulator-home.png
file jsr-emulator-home.png
echo "PASS: home screenshot captured"

adb shell input tap 540 590
sleep 3
adb exec-out screencap -p > jsr-emulator-strategy.png
test -s jsr-emulator-strategy.png
file jsr-emulator-strategy.png
echo "PASS: second UI screenshot captured"

adb logcat -d -t 4000 > jsr-emulator-logcat.txt
if grep -E 'FATAL EXCEPTION|Fatal signal' jsr-emulator-logcat.txt >/dev/null; then
  echo "Fatal app crash detected"
  exit 1
fi
echo "PASS: no fatal app crash signatures found"
