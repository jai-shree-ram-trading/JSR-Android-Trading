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
  PKG="$("$AAPT" dump badging apk/app-debug.apk | sed -n "s/^package: name='\([^']*\)'.*/\1/p" | head -n 1)"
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
  echo "Android services not ready (attempt $attempt/30); waiting 5 seconds."
  sleep 5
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
  sleep 10
done
[[ "$installed" == "true" ]]

echo "=== LAUNCH JSR APP ==="
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1

# Poll up to 60s for Chaquopy first-launch initialization and MainActivity resume.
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
    echo "WARNING: Android SystemUI ANR stole window focus; JSR MainActivity is still resumed."
  else
    echo "FAIL: JSR app is not foreground."
    exit 1
  fi
fi

if grep -E 'FATAL EXCEPTION|Fatal signal' evidence/jsr-emulator-logcat.txt >/dev/null; then
  echo "Fatal app crash detected"
  exit 1
fi

# Navigate each of the ten tabs by their actual accessibility text.
# Fixes:
# 1. Single-escaped raw regex for bounds="[x1,y1][x2,y2]"
# 2. Dynamic HorizontalScrollView center Y for reliable tab scrolling
# 3. html.unescape() so '&amp;' matches 'PORTFOLIO & POSITIONS' / 'SETTINGS & CONTROLS'
# 4. Retry uiautomator dump briefly when Android UI is settling
python3 - <<'PY'
import html, re, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path

BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")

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

def parse_bounds(bounds):
    m = BOUNDS_RE.fullmatch(bounds.strip())
    if not m:
        return None
    return tuple(map(int, m.groups()))

def dump():
    for _ in range(3):
        try:
            adb("shell", "uiautomator", "dump", "/sdcard/jsr-window.xml")
            adb("pull", "/sdcard/jsr-window.xml", "evidence/current-window.xml")
            if Path("evidence/current-window.xml").stat().st_size > 0:
                return
        except subprocess.CalledProcessError:
            pass
        time.sleep(1)

def load_root():
    try:
        return ET.parse("evidence/current-window.xml").getroot()
    except Exception:
        return None

def find_text(target):
    root = load_root()
    if root is None:
        return None
    for node in root.iter("node"):
        txt = node.attrib.get("text", "").strip()
        if txt == target:
            b = parse_bounds(node.attrib.get("bounds", ""))
            if b:
                x1, y1, x2, y2 = b
                return ((x1 + x2) // 2, (y1 + y2) // 2)
    return None

def tab_bar_swipe_y():
    root = load_root()
    if root is not None:
        for node in root.iter("node"):
            if "HorizontalScrollView" in node.attrib.get("class", ""):
                b = parse_bounds(node.attrib.get("bounds", ""))
                if b:
                    return (b[1] + b[3]) // 2
    return 300

Path("evidence").mkdir(exist_ok=True)
for index, (tab, marker) in enumerate(screens, 1):
    point = None
    for attempt in range(8):
        dump()
        point = find_text(tab)
        if point:
            break
        y = tab_bar_swipe_y()
        adb("shell", "input", "swipe", "900", str(y), "150", str(y), "300")
        time.sleep(0.6)
    if not point:
        raise SystemExit(f"FAIL: navigation tab not found by accessibility text: {tab}")
    adb("shell", "input", "tap", str(point[0]), str(point[1]))
    time.sleep(1.5)
    dump()
    raw_xml = Path("evidence/current-window.xml").read_text(errors="ignore")
    unescaped = html.unescape(raw_xml)
    if not find_text(marker) and marker not in unescaped:
        raise SystemExit(f"FAIL: {tab} opened but expected screen marker is missing: {marker}")
    safe = "".join(ch.lower() if ch.isalnum() else "-" for ch in tab).strip("-")
    with open(f"evidence/jsr-screen-{index:02d}-{safe}.png", "wb") as out:
        out.write(subprocess.check_output(["adb", "exec-out", "screencap", "-p"]))
    Path(f"evidence/jsr-screen-{index:02d}-{safe}.xml").write_text(raw_xml)
    print(f"PASS: {tab} screen opened; marker verified: {marker}")

print("PASS: all ten JSR screens navigated and individually captured.")
PY

echo "PASS: APK installed, JSR MainActivity resumed, all ten screens navigated and captured."
