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

echo "=== WAKE & LAUNCH JSR APP ==="
adb shell input keyevent 224 >/dev/null 2>&1 || true
adb shell wm dismiss-keyguard >/dev/null 2>&1 || true
adb shell input keyevent 82 >/dev/null 2>&1 || true
adb shell am start -W -n "$PKG/.MainActivity" || adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1

ACTIVITY_STATE=""
for attempt in $(seq 1 18); do
  sleep 5
  ACTIVITY_STATE="$(adb shell dumpsys activity activities | grep -E 'ResumedActivity|topResumedActivity|mResumedActivity' | grep -F "$PKG" || true)"
  if [[ -n "$ACTIVITY_STATE" ]]; then
    echo "Resumed check $attempt/18: PASS"
    echo "$ACTIVITY_STATE"
    break
  fi
  if [[ "$attempt" -eq 6 || "$attempt" -eq 12 ]]; then
    echo "Re-issuing am start for $PKG/.MainActivity at attempt $attempt..."
    adb shell input keyevent 224 >/dev/null 2>&1 || true
    adb shell wm dismiss-keyguard >/dev/null 2>&1 || true
    adb shell am start -W -n "$PKG/.MainActivity" >/dev/null 2>&1 || true
  fi
  CUR_FOCUS="$(adb shell dumpsys window | grep -m1 'mCurrentFocus' || true)"
  echo "Resumed check $attempt/18: waiting for $PKG MainActivity... ($CUR_FOCUS)"
done
[[ -n "$ACTIVITY_STATE" ]] || { echo "FAIL: JSR activity is not resumed after 90s."; exit 1; }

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

python3 - <<'PY'
import html, json, re, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path

BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
SIZE_RE = re.compile(r"(\d+)x(\d+)")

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

def screen_size():
    try:
        dm = SIZE_RE.search(adb("shell", "wm", "size"))
        if dm:
            return map(int, dm.groups())
    except Exception:
        pass
    return 1080, 1920

def tab_bar_swipe_y(height):
    try:
        root = ET.parse("evidence/current-window.xml").getroot()
        for node in root.iter("node"):
            if "HorizontalScrollView" in node.attrib.get("class", ""):
                m = BOUNDS_RE.fullmatch(node.attrib.get("bounds", ""))
                if m:
                    x1, y1, x2, y2 = map(int, m.groups())
                    return max(1, min(height - 2, (y1 + y2) // 2))
    except Exception:
        pass
    return int(height * 0.20)

def find_text(target, width, height):
    try:
        root = ET.parse("evidence/current-window.xml").getroot()
    except Exception:
        return None
    for node in root.iter("node"):
        if node.attrib.get("text", "").strip() == target:
            m = BOUNDS_RE.fullmatch(node.attrib.get("bounds", ""))
            if m:
                x1, y1, x2, y2 = map(int, m.groups())
                if x2 <= 0 or x1 >= width or y2 <= 0 or y1 >= height:
                    continue
                return (max(1, min(width - 2, (x1 + x2) // 2)), max(1, min(height - 2, (y1 + y2) // 2)))
    return None

Path("evidence").mkdir(exist_ok=True)
width, height = screen_size()
# Fresh CI installs have no broker session. Exercise the full local credential
# gate with synthetic CI-only values, then navigate all app screens. This does
# NOT authenticate with ICICI, call broker APIs, or place any orders.
dump()
initial_xml = Path("evidence/current-window.xml").read_text(errors="ignore")
if "Secure Breeze Login" in initial_xml:
    def locate(predicate, description, timeout=12):
        for _ in range(timeout):
            dump()
            root = ET.parse("evidence/current-window.xml").getroot()
            for node in root.iter("node"):
                if predicate(node.attrib):
                    m = BOUNDS_RE.fullmatch(node.attrib.get("bounds", ""))
                    if m:
                        x1, y1, x2, y2 = map(int, m.groups())
                        return max(1, min(width - 2, (x1 + x2) // 2)), max(1, min(height - 2, (y1 + y2) // 2))
            time.sleep(0.5)
        raise SystemExit(f"FAIL: could not locate {description} in Android accessibility tree")

    def tap_node(predicate, description):
        x, y = locate(predicate, description)
        adb("shell", "input", "tap", str(x), str(y))

    def type_text(value):
        adb("shell", "input", "text", value.replace(" ", "%s"))
        time.sleep(0.25)

    # Supply all three local fields together. A synthetic session token is
    # stored locally by the app and opens the authenticated UI shell; no broker
    # authentication/API request or order execution is performed.
    required = ["breeze_api_key", "breeze_api_secret", "breeze_session_token"]
    for key in required:
        if key not in initial_xml:
            raise SystemExit(f"FAIL: credential gate missing field: {key}")
    if "SAVE &amp; OPEN ICICI BREEZE" not in initial_xml and "SAVE & OPEN ICICI BREEZE" not in html.unescape(initial_xml):
        raise SystemExit("FAIL: credential gate save/login action is missing")

    for key, value in [
        ("breeze_api_key", "CI_TEST_API_KEY"),
        ("breeze_api_secret", "CI_TEST_API_SECRET"),
        ("breeze_session_token", "CI_TEST_SESSION_TOKEN"),
    ]:
        tap_node(lambda a, k=key: a.get("content-desc") == k, key)
        type_text(value)

    # The Android IME covers the save button on the emulator. Dismiss it
    # before resolving the button's accessibility bounds and tapping it.
    adb("shell", "input", "keyevent", "4")
    time.sleep(1)
    dump()
    tap_node(lambda a: a.get("text", "").strip() == "SAVE & OPEN ICICI BREEZE", "Save & Open ICICI Breeze button")

    # The app should accept the synthetic local token and open its trading UI.
    # This verifies navigation only; it does not contact ICICI or place orders.
    ai_marker_ok = False
    for attempt in range(15):
        dump()
        xml = Path("evidence/current-window.xml").read_text(errors="ignore")
        if "AI INDUSTRY TRADER" in html.unescape(xml):
            ai_marker_ok = True
            break
        time.sleep(1)
    if not ai_marker_ok:
        raise SystemExit("FAIL: synthetic local session did not reach AI Industry Trader screen")

    Path("evidence/jsr-emulator-login.png").write_bytes(
        subprocess.check_output(["adb", "exec-out", "screencap", "-p"])
    )
    Path("evidence/jsr-emulator-login.xml").write_text(xml, encoding="utf-8")
    summary = {
        "result": "PASS",
        "unauthenticated_login_gate": "PASS",
        "credential_fields": "PASS",
        "synthetic_keystore_save_flow": "PASS",
        "synthetic_session_paste_and_sync": "PASS",
        "ai_trader_screen_after_local_session_flow": "PASS",
        "synthetic_values_used": True,
        "authenticated_trading_screens": "CI_NAVIGATION_CHECKED",
        "broker_connectivity": "NOT_TESTED",
        "market_data": "NOT_TESTED",
        "paper_order_lifecycle": "NOT_TESTED",
        "live_orders": "LOCKED_NOT_TESTED",
        "note": "CI-only dummy credentials/session token; no ICICI authentication or broker API request was performed."
    }
    Path("evidence/jsr-emulator-test-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print("PASS: credential fields and save/login action verified with synthetic CI values.")
    print("PASS: local session paste/sync flow reached AI Industry Trader screen.")
    print("NOTE: no real ICICI authentication, broker connectivity, market data, or order execution was tested.")

for index, (tab, marker) in enumerate(screens, 1):
    point = None
    for attempt in range(8):
        dump()
        point = find_text(tab, width, height)
        if point:
            break
        sy = tab_bar_swipe_y(height)
        x_start, x_end = int(width * 0.85), int(width * 0.15)
        if attempt >= 5:
            x_start, x_end = x_end, x_start
        adb("shell", "input", "swipe", str(x_start), str(sy), str(x_end), str(sy), "350")
        time.sleep(0.5)
    if not point:
        raise SystemExit(f"FAIL: navigation tab not found by accessibility text: {tab}")
    adb("shell", "input", "tap", str(point[0]), str(point[1]))
    time.sleep(2)
    dump()
    if not find_text(marker, width, height):
        xml = Path("evidence/current-window.xml").read_text(errors="ignore")
        unescaped = html.unescape(xml)
        if marker not in xml and marker not in unescaped:
            raise SystemExit(f"FAIL: {tab} opened but expected screen marker is missing: {marker}")
    safe = "".join(ch.lower() if ch.isalnum() else "-" for ch in tab).strip("-")
    with open(f"evidence/jsr-screen-{index:02d}-{safe}.png", "wb") as out:
        out.write(subprocess.check_output(["adb", "exec-out", "screencap", "-p"]))
    Path(f"evidence/jsr-screen-{index:02d}-{safe}.xml").write_text(
        Path("evidence/current-window.xml").read_text(errors="ignore")
    )
    print(f"PASS: {tab} screen opened; marker verified: {marker}")

print("PASS: all ten JSR screens navigated and individually captured.")

# Exercise the packaged Chaquopy bridge on-device without starting any engine
# worker or using credentials: this is a read-only status call.
bridge_status_button = find_text("ENGINE BRIDGE STATUS", width, height)
if not bridge_status_button:
    raise SystemExit("FAIL: Settings screen is missing ENGINE BRIDGE STATUS action")
adb("shell", "input", "tap", str(bridge_status_button[0]), str(bridge_status_button[1]))
bridge_status_xml = ""
for attempt in range(12):
    time.sleep(0.5)
    dump()
    bridge_status_xml = html.unescape(Path("evidence/current-window.xml").read_text(errors="ignore"))
    if "live_execution_locked" in bridge_status_xml or "Original engine bridge status" in bridge_status_xml:
        break
if "Original engine bridge status" not in bridge_status_xml:
    raise SystemExit("FAIL: Android could not invoke/display the packaged Python engine bridge status")
if '"engine_present": true' not in bridge_status_xml and '"engine_present":true' not in bridge_status_xml:
    raise SystemExit("FAIL: packaged original Python engine was not detected by Android bridge")
if '"live_execution_locked": true' not in bridge_status_xml and '"live_execution_locked":true' not in bridge_status_xml:
    raise SystemExit("FAIL: Android bridge did not confirm LIVE execution remains locked")
Path("evidence/jsr-engine-bridge-status.xml").write_text(bridge_status_xml, encoding="utf-8")
print("PASS: Android Chaquopy bridge loaded; original engine detected; LIVE lock confirmed.")
PY

echo "PASS: APK installed and JSR MainActivity resumed; UI smoke-test branch completed. Authenticated screen coverage is reported separately above and is not implied by this line."
