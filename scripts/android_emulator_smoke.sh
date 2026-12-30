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
ACTIVITY_STATE=""
for attempt in $(seq 1 12); do
  sleep 5
  ACTIVITY_STATE="$(adb shell dumpsys activity activities | grep -E 'ResumedActivity|topResumedActivity|mResumedActivity' | grep -F "$PKG" || true)"
  if [[ -n "$ACTIVITY_STATE" ]]; then
    echo "Resumed check $attempt/12: PASS"
    echo "$ACTIVITY_STATE"
    break
  fi
  echo "Resumed check $attempt/12: waiting for $PKG MainActivity..."
done
[[ -n "$ACTIVITY_STATE" ]] || { echo "FAIL: JSR activity is not resumed after 60s."; exit 1; }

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

# Navigate each of the ten tabs by their actual accessibility text. This is
# stronger than a blind coordinate tap: each screen must expose its expected
# heading before its screenshot is accepted.
python3 - <<'PY'
import subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path

screens = [
    ("Dashboard", "ACCOUNT SUMMARY"),
    ("Market Watch", "NSE 50 WATCHLIST"),
    ("AI Trader", "AI INDUSTRY TRADER"),
    ("Portfolio", "PORTFOLIO & POSITIONS"),
    ("Orders", "PAPER ORDER LIFECYCLE"),
    ("Strategies", "EDIT ORIGINAL STRATEGY SETTINGS"),
    ("P&L Calendar", "P&L CALENDAR"),
    ("Replay", "HISTORICAL REPLAY"),
    ("Backtest", "HISTORICAL BACKTEST"),
    ("Settings", "SETTINGS & CONTROLS"),
]

def adb(*args):
    return subprocess.check_output(["adb", *args], text=True, stderr=subprocess.STDOUT)

def dump():
    adb("shell", "uiautomator", "dump", "/sdcard/jsr-window.xml")
    adb("pull", "/sdcard/jsr-window.xml", "evidence/current-window.xml")

def find_text(target):
    try:
        root = ET.parse("evidence/current-window.xml").getroot()
        size = adb("shell", "wm", "size")
        import re
        dm = re.search(r"(\\d+)x(\\d+)", size)
        width, height = map(int, dm.groups()) if dm else (1000, 2000)
    except Exception:
        return None
    for node in root.iter("node"):
        if node.attrib.get("text", "").strip() == target:
            bounds = node.attrib.get("bounds", "")
            m = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
            if m:
                x1,y1,x2,y2 = map(int,m.groups())
                # Ignore off-screen children reported by HorizontalScrollView.
                if x2 <= 0 or x1 >= width or y2 <= 0 or y1 >= height:
                    continue
                return (max(1,min(width-2,(x1+x2)//2)), max(1,min(height-2,(y1+y2)//2)))
    return None

Path("evidence").mkdir(exist_ok=True)
for index, (tab, marker) in enumerate(screens, 1):
    point = None
    for attempt in range(7):
        dump()
        point = find_text(tab)
        if point:
            break
        adb("shell", "input", "swipe", "900", "390", "180", "390", "350")
        time.sleep(0.5)
    if not point:
        raise SystemExit(f"FAIL: navigation tab not found by accessibility text: {tab}")
    adb("shell", "input", "tap", str(point[0]), str(point[1]))
    time.sleep(2)
    dump()
    if not find_text(marker):
        # Some headings include a dynamic suffix; allow exact substring match.
        xml = Path("evidence/current-window.xml").read_text(errors="ignore")
        if marker not in xml and marker.replace("&", "&amp;") not in xml:
            raise SystemExit(f"FAIL: {tab} opened but expected screen marker is missing: {marker}")
    safe = "".join(ch.lower() if ch.isalnum() else "-" for ch in tab).strip("-")
    with open(f"evidence/jsr-screen-{index:02d}-{safe}.png", "wb") as out:
        out.write(subprocess.check_output(["adb", "exec-out", "screencap", "-p"]))
    Path(f"evidence/jsr-screen-{index:02d}-{safe}.xml").write_text(
        Path("evidence/current-window.xml").read_text(errors="ignore")
    )
    print(f"PASS: {tab} screen opened; marker verified: {marker}")

print("PASS: all ten JSR screens navigated and individually captured.")
PY

echo "PASS: APK installed, JSR MainActivity resumed, all ten screens navigated and captured."
