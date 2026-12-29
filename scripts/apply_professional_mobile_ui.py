from pathlib import Path
import re
import json

# Package a redacted, complete read-only snapshot of the original JSON configurations.
import json
import re
from pathlib import Path

engine = Path("app/src/main/python/original_engine")
assets = Path("app/src/main/assets")
assets.mkdir(parents=True, exist_ok=True)
sensitive = re.compile(r"api.?key|secret|token|password|credential|session|auth", re.I)

def flatten(data, output, section="General"):
    if isinstance(data, dict):
        for key, value in data.items():
            name = str(key)
            if sensitive.search(name):
                output.append({"section": section, "key": name, "value": "[REDACTED]"})
            elif isinstance(value, dict):
                output.append({"section": name, "key": "__SECTION__", "value": ""})
                flatten(value, output, name)
            elif isinstance(value, list):
                output.append({"section": section, "key": name, "value": json.dumps(value, ensure_ascii=False)})
            else:
                output.append({"section": section, "key": name, "value": str(value)})
    elif isinstance(data, list):
        for index, value in enumerate(data):
            flatten(value, output, f"{section} [{index}]")

for source, target in [
    (engine / "app_modules/user_default_config.json", assets / "strategy_main_config.json"),
    (engine / "Data/AI_Industry_Trader/Config.json", assets / "strategy_ai_industry_config.json"),
]:
    if not source.is_file():
        raise SystemExit(f"Required original strategy config missing: {source}")
    parsed = json.loads(source.read_text(encoding="utf-8"))
    rows = []
    flatten(parsed, rows)
    target.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Packaged {len(rows)} redacted configuration entries from {source} -> {target}")

p = Path("app/src/main/java/com/jsr/trading/MainActivity.kt")
s = p.read_text()

if "import android.widget.HorizontalScrollView" not in s:
    s = s.replace("import android.widget.ScrollView", "import android.widget.ScrollView\nimport android.widget.HorizontalScrollView")

dashboard = r'''    private fun buildDashboard() {
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            fitsSystemWindows = true
        }
        window.statusBarColor = Color.rgb(11, 20, 34)
        window.navigationBarColor = bg
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(18), dp(20), dp(16))
            setBackgroundColor(Color.rgb(11, 20, 34))
        }
        val brandRow = row()
        brandRow.addView(label("JSR", 17, cyan, true), LinearLayout.LayoutParams(0, -2, 1f))
        brandRow.addView(label("● PAPER ACCOUNT", 10, Color.rgb(102, 224, 196), true))
        top.addView(brandRow)
        top.addView(label("Markets at a glance", 25, white, true).apply { setPadding(0, dp(9), 0, dp(2)) })
        top.addView(label("JAI SHREE RAM TRADING  /  ANDROID", 10, muted, true))
        val mode = row().apply { setPadding(0, dp(13), 0, 0) }
        mode.addView(label("Paper trading workspace", 12, white, true), LinearLayout.LayoutParams(0, -2, 1f))
        mode.addView(label("LIVE LOCKED", 10, Color.rgb(255, 190, 95), true))
        top.addView(mode)
        root.addView(top)

        val scroll = ScrollView(this).apply { isFillViewport = true }
        val page = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(14), dp(16), dp(26)) }

        val statusCard = card()
        val statusHead = row()
        statusHead.addView(label("ACCOUNT CONNECTION", 10, cyan, true), LinearLayout.LayoutParams(0, -2, 1f))
        statusHead.addView(label("● STATUS", 9, muted, true))
        statusCard.addView(statusHead)
        statusText = label("Broker not connected  ·  Market feed not verified", 12, white, true).apply { setPadding(0, dp(8), 0, 0) }
        statusCard.addView(statusText)
        page.addView(statusCard)

        page.addView(sectionTitle("YOUR ACCOUNT"))
        val summary = card()
        summary.addView(label("TOTAL PORTFOLIO VALUE", 10, muted, true))
        summary.addView(label("—", 30, white, true).apply { setPadding(0, dp(3), 0, 0) })
        summary.addView(label("Connect your verified account to view live holdings and balances.", 11, muted, false).apply { setPadding(0, dp(3), 0, dp(13)) })
        val metrics = row()
        metrics.addView(metric("DAY P&L", "—", "Not connected"), weightParams())
        metrics.addView(spaceW(8))
        metrics.addView(metric("AVAILABLE CASH", "—", "Not loaded"), weightParams())
        summary.addView(metrics)
        page.addView(summary)

        page.addView(sectionTitle("MARKET WATCH"))
        val market = card()
        val nifty = row()
        nifty.addView(label("NIFTY 50", 14, white, true), LinearLayout.LayoutParams(0, -2, 1f))
        nifty.addView(label("—", 16, muted, true))
        market.addView(nifty)
        val bank = row().apply { setPadding(0, dp(13), 0, 0) }
        bank.addView(label("BANK NIFTY", 14, white, true), LinearLayout.LayoutParams(0, -2, 1f))
        bank.addView(label("—", 16, muted, true))
        market.addView(bank)
        market.addView(label("Quotes will appear after a verified market-data connection.", 10, muted, false).apply { setPadding(0, dp(12), 0, 0) })
        page.addView(market)

        page.addView(sectionTitle("WORKSPACE"))
        val tabScroller = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; clipToPadding = false }
        val tabs = row()
        listOf("Portfolio", "Watchlist", "Orders", "AI Trader", "Research", "Strategy", "P&L").forEach { tab ->
            val chip = label(tab, 11, if (selectedTab == tab) bg else white, true).apply {
                gravity = android.view.Gravity.CENTER
                setPadding(dp(15), dp(11), dp(15), dp(11))
                setBackgroundColor(if (selectedTab == tab) cyan else panel)
                setOnClickListener { selectedTab = tab; showTab(tab); buildDashboard() }
            }
            tabs.addView(chip, LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(7) })
        }
        tabScroller.addView(tabs)
        page.addView(tabScroller)
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(10), 0, 0) }
        page.addView(content)
        showTab(selectedTab)

        page.addView(sectionTitle("PAPER ENGINE"))
        val controls = card()
        controls.addView(label("Run and monitor your existing PAPER engine.", 12, muted, false).apply { setPadding(0, 0, 0, dp(10)) })
        controls.addView(actionButton("START PAPER MONITOR", cyan) { startPaperMonitor() })
        controls.addView(actionButton("LIVE MARKET · PAPER SIMULATION", cyan) { startBridgePaper() })
        controls.addView(actionButton("HISTORICAL REPLAY · DATE RANGE", panel) { showHistoricalReplayDialog() })
        controls.addView(actionButton("HISTORICAL BACKTEST · 5 DAY HOLD", panel) { startBridgeBacktest() })
        controls.addView(actionButton("ENGINE BRIDGE STATUS", panel) { refreshBridgeStatus() })
        controls.addView(actionButton("AUTO-START · WEEKDAYS 9:00 AM", panel) { enableSchedule() })
        controls.addView(actionButton("BREEZE CONNECTION & SECURE CREDENTIALS", panel) { showCredentialDialog() })
        controls.addView(actionButton("RUN OFFLINE ORDER SIMULATION", panel) { runPythonAction("offline_order_simulation") })
        controls.addView(actionButton("CHECK ENGINE STATUS", panel) { runPythonAction("status") })
        controls.addView(actionButton("ANDROID DIAGNOSTICS", panel) { runPythonAction("android_runtime_probe") })
        controls.addView(actionButton("STOP PAPER MONITOR", Color.rgb(91, 43, 52)) { confirmStop() })
        page.addView(controls)
        page.addView(label("DATA INTEGRITY  ·  No sample prices, fabricated holdings or estimated P&L. Existing Python engine remains the source of trading logic. Live orders are disabled.", 10, muted, false).apply { setPadding(dp(3), dp(14), dp(3), 0) })
        scroll.addView(page)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
    }'''

tab = r'''
    private fun bridgeModule() = Python.getInstance().getModule("android_bridge.mobile_engine_bridge")

    private fun bridgeMessage(action: String, vararg args: String): String {
        val module = bridgeModule()
        return when (action) {
            "paper" -> module.callAttr("start_live_market_paper", args.firstOrNull() ?: "NSE50").toString()
            "backtest" -> module.callAttr("start_historical_backtest", (args.firstOrNull() ?: "5").toInt()).toString()
            "replay" -> module.callAttr("start_historical_replay", args[0], args[1], "NSE50", "1minute").toString()
            else -> module.callAttr("get_status").toString()
        }
    }

    private fun showBridgeResult(title: String, result: String) {
        android.app.AlertDialog.Builder(this).setTitle(title).setMessage(result)
            .setPositiveButton("OK", null).show()
    }

    private fun startBridgePaper() {
        try { showBridgeResult("Live market · PAPER only", bridgeMessage("paper", "NSE50")) }
        catch (e: Exception) { showBridgeResult("PAPER start rejected", e.message ?: "Unknown error") }
    }

    private fun startBridgeBacktest() {
        try { showBridgeResult("Historical backtest", bridgeMessage("backtest", "5")) }
        catch (e: Exception) { showBridgeResult("Backtest start rejected", e.message ?: "Unknown error") }
    }

    private fun showHistoricalReplayDialog() {
        val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(18), dp(8), dp(18), 0) }
        val start = EditText(this).apply { hint = "Start date YYYY-MM-DD"; setSingleLine(true); setText("2025-01-01") }
        val end = EditText(this).apply { hint = "End date YYYY-MM-DD"; setSingleLine(true); setText("2025-01-31") }
        wrap.addView(start); wrap.addView(end)
        android.app.AlertDialog.Builder(this).setTitle("Historical replay · NSE50")
            .setView(wrap)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Run replay") { _, _ ->
                try { showBridgeResult("Historical replay started", bridgeMessage("replay", start.text.toString().trim(), end.text.toString().trim())) }
                catch (e: Exception) { showBridgeResult("Replay start rejected", e.message ?: "Use YYYY-MM-DD dates.") }
            }.show()
    }

    private fun refreshBridgeStatus() {
        try { showBridgeResult("Original engine bridge status", bridgeMessage("status")) }
        catch (e: Exception) { showBridgeResult("Bridge status unavailable", e.message ?: "Unknown error") }
    }

    private fun renderConfigAsset(target: LinearLayout, assetName: String) {
        try {
            val raw = assets.open(assetName).bufferedReader(Charsets.UTF_8).use { it.readText() }
            val entries = org.json.JSONArray(raw)
            for (i in 0 until entries.length()) {
                val item = entries.getJSONObject(i)
                val section = item.optString("section", "Configuration")
                val key = item.optString("key", "Setting")
                val value = item.optString("value", "—")
                if (key == "__SECTION__") {
                    target.addView(label(section.uppercase(), 10, cyan, true).apply { setPadding(0, dp(12), 0, dp(7)) })
                } else {
                    val line = row().apply { setPadding(dp(11), dp(9), dp(11), dp(9)); setBackgroundColor(panel) }
                    line.addView(label(key, 11, white, true), LinearLayout.LayoutParams(0, -2, 1f))
                    line.addView(label(value, 10, cyan, true))
                    target.addView(line)
                    target.addView(android.view.View(this), LinearLayout.LayoutParams(-1, dp(4)))
                }
            }
        } catch (e: Exception) {
            target.addView(label("Could not load packaged configuration: " + e.message, 10, Color.rgb(255, 190, 95), false))
        }
    }

    private fun showTab(tab: String) {
        content.removeAllViews()
        val box = card()
        when (tab) {
            "Portfolio" -> {
                box.addView(label("Portfolio is awaiting account data", 16, white, true))
                box.addView(label("Holdings, positions, invested value and P&L will populate after the secure Breeze account adapter is verified.", 12, muted, false).apply { setPadding(0, dp(7), 0, 0) })
            }
            "Watchlist" -> {
                box.addView(label("Market watchlist", 16, white, true))
                box.addView(label("The original strategy watchlist requires the Android market-data integration. No placeholder symbols or prices are shown as live data.", 12, muted, false).apply { setPadding(0, dp(7), 0, 0) })
            }
            "Orders" -> {
                box.addView(label("PAPER orders", 16, white, true))
                box.addView(label("Simulation orders will be listed here when returned by the existing PAPER bridge. Live broker order placement remains locked.", 12, muted, false).apply { setPadding(0, dp(7), 0, 0) })
            }
            "AI Trader" -> {
                box.addView(label("AI INDUSTRY TRADER", 16, white, true))
                box.addView(label("Industry Identification  ·  Industry Analysis  ·  Stock Shortlist  ·  Company Comparison  ·  Stock Research & Valuation", 12, cyan, true).apply { setPadding(0, dp(9), 0, 0) })
                box.addView(label("These original desktop workflows are listed here as mobile destinations. Their live results will appear only after each existing Python module is connected and validated through the Android bridge.", 12, muted, false).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Integration status: NOT YET VERIFIED", 10, Color.rgb(255, 190, 95), true).apply { setPadding(0, dp(12), 0, 0) })
            }
            "Research" -> {
                box.addView(label("STOCK RESEARCH & SHORTLIST", 16, white, true))
                box.addView(label("Stock shortlist, company comparison and valuation workspace.", 12, cyan, true).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Research output is not fabricated. Connect the original research modules to the Android bridge before showing results.", 12, muted, false).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Integration status: NOT YET VERIFIED", 10, Color.rgb(255, 190, 95), true).apply { setPadding(0, dp(12), 0, 0) })
            }
            "Strategy" -> {
                box.addView(label("VERIFIED ORIGINAL STRATEGY SETTINGS", 16, white, true))
                box.addView(label("Source: original_engine/app_modules/user_default_config.json · read-only snapshot", 10, muted, false).apply { setPadding(0, dp(5), 0, dp(12)) })
                fun setting(name: String, value: String) {
                    val line = row().apply { setPadding(dp(11), dp(9), dp(11), dp(9)); setBackgroundColor(panel) }
                    line.addView(label(name, 11, white, true), LinearLayout.LayoutParams(0, -2, 1f))
                    line.addView(label(value, 10, cyan, true))
                    box.addView(line)
                    box.addView(android.view.View(this), LinearLayout.LayoutParams(-1, dp(4)))
                }
                fun heading(value: String) { box.addView(label(value, 10, cyan, true).apply { setPadding(0, dp(13), 0, dp(7)) }) }
                heading("COMPLETE MAIN STRATEGY CONFIGURATION")
                renderConfigAsset(box, "strategy_main_config.json")
                box.addView(label("AI INDUSTRY TRADER CONFIGURATION", 13, white, true).apply { setPadding(0, dp(18), 0, dp(5)) })
                box.addView(label("Separate original configuration; not merged with main strategy defaults.", 10, muted, false).apply { setPadding(0, 0, 0, dp(8)) })
                renderConfigAsset(box, "strategy_ai_industry_config.json")
                box.addView(label("Configuration is generated from the original JSON files at build time and displayed read-only. Original Python engine remains authoritative. Values can change if source configuration changes; this screen is a packaged snapshot, not a live editable control surface.", 10, muted, false).apply { setPadding(0, dp(14), 0, 0) })
                box.addView(label("Values above are the verified configuration snapshot from Build #29 diagnostics. The original Python engine remains authoritative and may hot-reload its config; this panel is a read-only snapshot, not an editable control surface. Runtime display and device behavior still require on-device validation.", 10, muted, false).apply { setPadding(0, dp(14), 0, 0) })
            }
            "P&L" -> {
                box.addView(label("P&L CALENDAR", 16, white, true))
                box.addView(label("Daily and monthly realised / unrealised performance calendar.", 12, cyan, true).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Calendar values will be sourced from the original ledger only after Android data integration is validated.", 12, muted, false).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Integration status: NOT YET VERIFIED", 10, Color.rgb(255, 190, 95), true).apply { setPadding(0, dp(12), 0, 0) })
            }
            else -> {
                box.addView(label("PAPER orders", 16, white, true))
                box.addView(label("Simulation orders will be listed here when returned by the existing PAPER bridge. Live broker order placement remains locked.", 12, muted, false).apply { setPadding(0, dp(7), 0, 0) })
            }
        }
        content.addView(box)
    }'''

def replace_function(source, name, replacement):
    pattern = rf"    private fun {name}\([^\n]*\) \{{.*?\n    \}}(?=\n\n    private fun |\n\}})"
    updated, count = re.subn(pattern, lambda _: replacement, source, count=1, flags=re.S)
    if count != 1:
        raise SystemExit(f"Could not safely locate {name}() for replacement (matches={count})")
    return updated

s = replace_function(s, "buildDashboard", dashboard)
s = replace_function(s, "showTab", tab)

# Add a PAPER-only editable configuration editor backed by the original JSON files.
bridge = Path("app/src/main/python/android_bridge/config_bridge.py")
bridge.parent.mkdir(parents=True, exist_ok=True)
bridge.write_text(r'''import json
import math
import os
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "original_engine"
FILES = {
    "main": ROOT / "app_modules" / "user_default_config.json",
    "ai_industry": ROOT / "Data" / "AI_Industry_Trader" / "Config.json",
}
def _path(profile):
    if profile not in FILES: raise ValueError("Unknown configuration profile")
    return FILES[profile]
def _atomic_write(path, content):
    fd, tmp = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(content); out.flush(); os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def _check_finite(value, key="configuration"):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite number: " + key)
    if isinstance(value, dict):
        for child_key, child in value.items(): _check_finite(child, str(child_key))
    elif isinstance(value, list):
        for index, child in enumerate(value): _check_finite(child, key + "[" + str(index) + "]")

def _validate_same_schema(original, proposed, path="configuration"):
    if type(original) is not type(proposed):
        raise ValueError("Wrong value type: " + path)
    if isinstance(original, dict):
        if set(original) != set(proposed):
            raise ValueError("Nested keys cannot be added or removed: " + path)
        for key in original:
            child_path = path + "." + str(key)
            if re.search(r"api.?key|secret|token|password|credential|session|auth", str(key), re.I):
                if proposed[key] != original[key]:
                    raise ValueError("Credential fields cannot be edited here: " + child_path)
            _validate_same_schema(original[key], proposed[key], child_path)
    elif isinstance(original, list):
        if len(original) != len(proposed):
            raise ValueError("List length cannot be changed: " + path)
        for index, (old_item, new_item) in enumerate(zip(original, proposed)):
            _validate_same_schema(old_item, new_item, path + "[" + str(index) + "]")

def load_config(profile):
    return json.dumps(json.loads(_path(profile).read_text(encoding="utf-8")), ensure_ascii=False, indent=2)
def save_config(profile, proposed):
    path = _path(profile)
    old = json.loads(path.read_text(encoding="utf-8"))
    new = json.loads(proposed)
    if not isinstance(new, dict): raise ValueError("Configuration must be a JSON object")
    _check_finite(new)
    _validate_same_schema(old, new)
    if new.get("live_enabled", False) is not False: raise ValueError("LIVE mode is locked")
    if new.get("paper_enabled", True) is not True: raise ValueError("PAPER mode must remain enabled")
    _check_finite(new)
    _atomic_write(path, json.dumps(new, ensure_ascii=False, indent=2))
    return load_config(profile)
def reset_config(profile):
    path = _path(profile)
    defaults = path.with_name(path.name + ".android_defaults")
    if not defaults.is_file(): raise ValueError("Packaged original defaults unavailable")
    default_text = defaults.read_text(encoding="utf-8")
    json.loads(default_text)
    _atomic_write(path, default_text)
    return load_config(profile)
''', encoding="utf-8")
# Keep a separate immutable copy of each source config for Reset.
for rel in ("app_modules/user_default_config.json", "Data/AI_Industry_Trader/Config.json"):
    original = engine / rel
    if original.is_file():
        (original.with_name(original.name + ".android_defaults")).write_text(original.read_text(encoding="utf-8"), encoding="utf-8")

# Replace the read-only Strategy branch with a JSON editor for both independent profiles.
old_start = '            "Strategy" -> {'
old_end = '            "P&L" -> {'
a = s.index(old_start, s.index('private fun showTab'))
b = s.index(old_end, a)
editable_branch = r'''            "Strategy" -> {
                box.addView(label("EDIT ORIGINAL STRATEGY SETTINGS", 16, white, true))
                box.addView(label("Main Strategy and AI Industry Trader remain separate. Save validates types and keeps LIVE locked.", 11, muted, false).apply { setPadding(0, dp(6), 0, dp(10)) })
                renderEditableConfig(box)
            }
'''
s = s[:a] + editable_branch + s[b:]

helpers = r'''
    private var configProfile = "main"
    private var configEditor: android.widget.EditText? = null

    private fun configCall(action: String, profile: String, data: String? = null): String {
        val module = Python.getInstance().getModule("android_bridge.config_bridge")
        return when (action) {
            "load" -> module.callAttr("load_config", profile).toString()
            "save" -> module.callAttr("save_config", profile, data ?: "{}").toString()
            else -> module.callAttr("reset_config", profile).toString()
        }
    }

    private fun renderEditableConfig(target: LinearLayout) {
        val profileRow = row()
        listOf("Main Strategy" to "main", "AI Industry Trader" to "ai_industry").forEach { (title, key) ->
            profileRow.addView(actionButton(title, if (configProfile == key) cyan else panel) {
                configProfile = key
                renderEditableConfig(target)
            }, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(6) })
        }
        target.addView(profileRow)
        val editor = android.widget.EditText(this).apply {
            setTextColor(white); setHintTextColor(muted); textSize = 12f
            typeface = android.graphics.Typeface.MONOSPACE
            setPadding(dp(12), dp(12), dp(12), dp(12))
            setBackgroundColor(panel)
            minLines = 14; gravity = android.view.Gravity.TOP
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE or android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        }
        try { editor.setText(configCall("load", configProfile)) }
        catch (e: Exception) { editor.setText("Load failed: " + e.message) }
        configEditor = editor
        target.addView(editor, LinearLayout.LayoutParams(-1, dp(430)).apply { topMargin = dp(8) })
        target.addView(actionButton("SAVE CHANGES", cyan) {
            try {
                val parsed = org.json.JSONObject(editor.text.toString())
                if (parsed.has("live_enabled") && parsed.optBoolean("live_enabled")) throw IllegalArgumentException("LIVE mode is locked.")
                if (parsed.has("paper_enabled") && !parsed.optBoolean("paper_enabled")) throw IllegalArgumentException("PAPER mode must remain enabled.")
                val saved = configCall("save", configProfile, parsed.toString(2))
                editor.setText(saved)
                android.widget.Toast.makeText(this, "Saved to original " + configProfile + " JSON", android.widget.Toast.LENGTH_LONG).show()
            } catch (e: Exception) {
                android.widget.Toast.makeText(this, "Save rejected: " + e.message, android.widget.Toast.LENGTH_LONG).show()
            }
        })
        target.addView(actionButton("RESET TO ORIGINAL DEFAULTS", panel) {
            android.app.AlertDialog.Builder(this)
                .setTitle("Reset original defaults?")
                .setMessage("This replaces the selected profile with its packaged original defaults.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Reset") { _, _ ->
                    try { editor.setText(configCall("reset", configProfile)); android.widget.Toast.makeText(this, "Original defaults restored", android.widget.Toast.LENGTH_LONG).show() }
                    catch (e: Exception) { android.widget.Toast.makeText(this, "Reset failed: " + e.message, android.widget.Toast.LENGTH_LONG).show() }
                }.show()
        })
    }
'''
anchor = '    private fun showTab(tab: String) {'
if anchor not in s: raise SystemExit("Kotlin showTab anchor missing")
s = s.replace(anchor, helpers + "\n" + anchor, 1)
p.write_text(s)
print("Added editable Main/AI JSON settings screen and PAPER-only save/reset bridge.")

p.write_text(s)
print("Applied JSR professional dashboard UI while preserving bridge, credentials, monitor and scheduling functions.")
