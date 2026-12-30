"""Build-time JSR Android UI & safe configuration bridge installer.

Applies:
1. Redacted read-only snapshots of original strategy JSON configs.
2. Real NSE50 watchlist symbols from original_engine/Config/NSE50.csv (no fake prices).
3. PAPER-only editable config_bridge.py with strict schema, type, credential, and live-lock checks.
4. AndroidManifest.xml network permissions (INTERNET, ACCESS_NETWORK_STATE) required for Breeze feed.
5. Complete broker-grade dark JSR MainActivity.kt covering:
   Dashboard, Market Watch, AI Industry Trader, Portfolio, Orders (with live offline simulation),
   Strategies (fixed non-duplicating profile switcher), P&L Calendar, Historical Replay,
   Historical Backtest, and Settings.
"""
from __future__ import annotations

import csv
import json
import re
import xml.etree.ElementTree as ET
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

# Package real NSE50 symbols from the original engine CSV (no fabricated prices).
nse50_csv = engine / "Config/NSE50.csv"
nse50_symbols = []
if nse50_csv.is_file():
    with nse50_csv.open("r", encoding="utf-8", errors="ignore", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            sym = (row.get("symbol") or row.get("SYMBOL") or "").strip()
            if sym:
                nse50_symbols.append(sym)
(assets / "nse50_symbols.json").write_text(
    json.dumps(nse50_symbols, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(f"Packaged {len(nse50_symbols)} real NSE50 symbols from {nse50_csv}")

# Ensure AndroidManifest.xml has required network permissions for Breeze market data / REST APIs.
manifest_path = Path("app/src/main/AndroidManifest.xml")
if manifest_path.is_file():
    ns = "{http://schemas.android.com/apk/res/android}"
    ET.register_namespace("android", "http://schemas.android.com/apk/res/android")
    tree = ET.parse(manifest_path)
    root_el = tree.getroot()
    existing_perms = {
        el.get(ns + "name")
        for el in root_el.findall("uses-permission")
    }
    for perm in (
        "android.permission.INTERNET",
        "android.permission.ACCESS_NETWORK_STATE",
    ):
        if perm not in existing_perms:
            el = ET.Element("uses-permission", {ns + "name": perm})
            root_el.insert(0, el)
            print(f"Added manifest permission: {perm}")
    tree.write(manifest_path, encoding="utf-8", xml_declaration=True)

# Install PAPER-only editable configuration bridge backed by the original JSON files.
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
    if profile not in FILES:
        raise ValueError("Unknown configuration profile")
    return FILES[profile]


def _atomic_write(path, content):
    fd, tmp = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _check_finite(value, key="configuration"):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite number: " + key)
    if isinstance(value, dict):
        for child_key, child in value.items():
            _check_finite(child, str(child_key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _check_finite(child, key + "[" + str(index) + "]")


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
    if not isinstance(new, dict):
        raise ValueError("Configuration must be a JSON object")
    _check_finite(new)
    _validate_same_schema(old, new)
    if new.get("live_enabled", False) is not False:
        raise ValueError("LIVE mode is locked")
    if new.get("paper_enabled", True) is not True:
        raise ValueError("PAPER mode must remain enabled")
    _check_finite(new)
    _atomic_write(path, json.dumps(new, ensure_ascii=False, indent=2))
    return load_config(profile)


def reset_config(profile):
    path = _path(profile)
    defaults = path.with_name(path.name + ".android_defaults")
    if not defaults.is_file():
        raise ValueError("Packaged original defaults unavailable")
    default_text = defaults.read_text(encoding="utf-8")
    json.loads(default_text)
    _atomic_write(path, default_text)
    return load_config(profile)
''', encoding="utf-8")

# Keep a separate immutable copy of each source config for Reset.
for rel in ("app_modules/user_default_config.json", "Data/AI_Industry_Trader/Config.json"):
    original = engine / rel
    if original.is_file():
        (original.with_name(original.name + ".android_defaults")).write_text(
            original.read_text(encoding="utf-8"), encoding="utf-8"
        )

# Write clean, complete, non-mutated MainActivity.kt (no fragile regex patching).
main_activity = Path("app/src/main/java/com/jsr/trading/MainActivity.kt")
main_activity.write_text(r'''package com.jsr.trading

import android.Manifest
import android.app.Activity
import android.app.AlarmManager
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.TimeZone

class MainActivity : Activity() {
    private lateinit var root: LinearLayout
    private lateinit var content: LinearLayout
    private lateinit var statusText: TextView
    private lateinit var bridgeBadge: TextView
    private val tabViews = linkedMapOf<String, TextView>()
    private var selectedTab = "Dashboard"
    private var configProfile = "main"
    private var configEditor: EditText? = null
    private var lastSimResult: JSONObject? = null

    private val bg = Color.rgb(10, 16, 27)
    private val topBg = Color.rgb(11, 20, 34)
    private val panel = Color.rgb(20, 29, 44)
    private val panelAlt = Color.rgb(26, 38, 56)
    private val muted = Color.rgb(151, 165, 184)
    private val white = Color.rgb(239, 244, 250)
    private val cyan = Color.rgb(53, 211, 211)
    private val green = Color.rgb(102, 224, 196)
    private val amber = Color.rgb(255, 190, 95)
    private val red = Color.rgb(240, 113, 120)
    private val stopBg = Color.rgb(91, 43, 52)

    private val allTabs = listOf(
        "Dashboard",
        "Market Watch",
        "AI Trader",
        "Portfolio",
        "Orders",
        "Strategies",
        "P&L Calendar",
        "Replay",
        "Backtest",
        "Settings",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            if (!Python.isStarted()) Python.start(AndroidPlatform(this))
            Python.getInstance().getModule("android_bridge.android_keystore")
                .callAttr("set_context", applicationContext)
            syncRuntimeBridge(false)
        } catch (e: Exception) {
            toast("Python runtime init failed: ${e.javaClass.simpleName}: ${e.message}")
        }
        if (hasTodayBreezeSession()) {
            selectedTab = "AI Trader"
            buildShell()
            refreshStatus()
        } else {
            buildCredentialGate()
        }
    }

    private fun buildCredentialGate() {
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(24), dp(32), dp(24), dp(24))
            setBackgroundColor(bg)
            fitsSystemWindows = true
        }
        window.statusBarColor = topBg
        window.navigationBarColor = bg
        root.addView(label("JSR  ·  JAI SHREE RAM", 15, cyan, true).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(24), 0, dp(8))
        })
        root.addView(label("Secure Breeze Login", 26, white, true).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(8), 0, dp(8))
        })
        root.addView(label("Connect your ICICI Direct account to continue to AI Trading.", 13, muted, false).apply {
            gravity = Gravity.CENTER
            setPadding(0, 0, 0, dp(28))
        })
        val fields = listOf(
            "breeze_api_key" to "Breeze API Key",
            "breeze_api_secret" to "Breeze API Secret",
            "breeze_session_token" to "Session Token (optional)",
        )
        val inputs = fields.map { (key, hint) ->
            val input = EditText(this).apply {
                this.hint = hint
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                setSingleLine(true)
                contentDescription = key
                setTextColor(white)
                setHintTextColor(muted)
                setPadding(dp(16), dp(14), dp(16), dp(14))
                setBackgroundColor(panel)
            }
            val lp = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) }
            root.addView(input, lp)
            key to input
        }
        val login = Button(this).apply {
            text = "SAVE & OPEN ICICI BREEZE"
            isAllCaps = false
            textSize = 15f
            setTextColor(bg)
            setBackgroundColor(cyan)
            setPadding(dp(12), dp(14), dp(12), dp(14))
            setOnClickListener {
                try {
                    val key = inputs.first { it.first == "breeze_api_key" }.second.text.toString().trim()
                    val secret = inputs.first { it.first == "breeze_api_secret" }.second.text.toString().trim()
                    val token = inputs.first { it.first == "breeze_session_token" }.second.text.toString().trim()
                    if (key.isBlank() || secret.isBlank()) {
                        toast("Enter Breeze API Key and API Secret first")
                        return@setOnClickListener
                    }
                    CredentialVault.put(applicationContext, "breeze_api_key", key)
                    CredentialVault.put(applicationContext, "breeze_api_secret", secret)
                    if (token.isNotBlank()) {
                        CredentialVault.put(applicationContext, "breeze_session_token", token)
                        CredentialVault.put(applicationContext, "breeze_session_date", todayIst())
                    }
                    syncRuntimeBridge(false)
                    inputs.forEach { it.second.text?.clear() }
                    if (hasTodayBreezeSession()) {
                        selectedTab = "AI Trader"
                        buildShell()
                        refreshStatus()
                    } else {
                        startOneClickBreezeLogin()
                    }
                } catch (e: Exception) {
                    toast("Secure login failed: ${e.message}")
                }
            }
        }
        root.addView(login, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
        root.addView(label("Credentials are encrypted locally. Complete ICICI OTP login in the official browser; the app will ask you to paste the returned session token until an approved redirect callback is configured.", 11, muted, false).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(18), 0, 0)
        })
        setContentView(root)
    }

    private fun buildShell() {
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            fitsSystemWindows = true
        }
        window.statusBarColor = topBg
        window.navigationBarColor = bg

        // Branded JSR header
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(16), dp(18), dp(12))
            setBackgroundColor(topBg)
        }
        val brandRow = row()
        brandRow.addView(label("JSR  ·  JAI SHREE RAM", 14, cyan, true), LinearLayout.LayoutParams(0, -2, 1f))
        brandRow.addView(label("● PAPER ONLY", 10, green, true))
        top.addView(brandRow)
        top.addView(label("Trading Terminal", 24, white, true).apply { setPadding(0, dp(4), 0, dp(2)) })
        val subRow = row()
        statusText = label("Broker not connected  ·  Feed unverified", 11, muted, false)
        subRow.addView(statusText, LinearLayout.LayoutParams(0, -2, 1f))
        subRow.addView(label("LIVE LOCKED", 10, amber, true))
        top.addView(subRow)
        root.addView(top)

        // Persistent horizontal navigation bar (does not reset scroll on tab change)
        val tabBarWrap = LinearLayout(this).apply {
            setBackgroundColor(Color.rgb(14, 22, 36))
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        val tabScroller = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            clipToPadding = false
        }
        val tabsRow = row()
        tabViews.clear()
        allTabs.forEach { tab ->
            val chip = label(tab, 11, if (selectedTab == tab) bg else white, true).apply {
                gravity = Gravity.CENTER
                setPadding(dp(14), dp(10), dp(14), dp(10))
                setBackgroundColor(if (selectedTab == tab) cyan else panel)
                setOnClickListener { selectTab(tab) }
            }
            tabViews[tab] = chip
            tabsRow.addView(chip, LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(6) })
        }
        tabScroller.addView(tabsRow)
        tabBarWrap.addView(tabScroller)
        root.addView(tabBarWrap)

        // Scrollable workspace body
        val scroll = ScrollView(this).apply { isFillViewport = true }
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(28))
        }
        scroll.addView(content)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        bridgeBadge = label("", 10, muted, false)
        setContentView(root)
        showTab(selectedTab)
    }

    private fun selectTab(tab: String) {
        selectedTab = tab
        tabViews.forEach { (name, view) ->
            view.setTextColor(if (name == tab) bg else white)
            view.setBackgroundColor(if (name == tab) cyan else panel)
        }
        showTab(tab)
    }

    private fun showTab(tab: String) {
        content.removeAllViews()
        when (tab) {
            "Dashboard" -> renderDashboard()
            "Market Watch" -> renderMarketWatch()
            "AI Trader" -> renderAiIndustryTrader()
            "Portfolio" -> renderPortfolio()
            "Orders" -> renderOrders()
            "Strategies" -> renderStrategies()
            "P&L Calendar" -> renderPnlCalendar()
            "Replay" -> renderHistoricalReplay()
            "Backtest" -> renderHistoricalBacktest()
            "Settings" -> renderSettings()
            else -> renderDashboard()
        }
        content.addView(
            label(
                "DATA INTEGRITY  ·  No fabricated prices, holdings, backtest results, or broker fills. Original Python engine remains authoritative. LIVE orders are permanently locked.",
                10,
                muted,
                false,
            ).apply { setPadding(dp(4), dp(18), dp(4), 0) }
        )
    }

    private fun renderDashboard() {
        val gateCard = card()
        if (hasTodayBreezeSession()) {
            gateCard.addView(label("DAILY SESSION READY  ·  ${todayIst()}", 11, green, true))
            gateCard.addView(label("Today's Breeze session is encrypted in Keystore and ready for PAPER / HISTORICAL runs.", 11, muted, false).apply {
                setPadding(0, dp(4), 0, 0)
            })
        } else {
            gateCard.addView(label("DAILY BREEZE SESSION REQUIRED  ·  ${todayIst()}", 12, amber, true))
            gateCard.addView(label("Breeze session is valid for one trading day only. Enter today's valid session before starting any engine mode.", 11, muted, false).apply {
                setPadding(0, dp(5), 0, dp(8))
            })
            gateCard.addView(actionButton("1-CLICK ENTER TODAY'S BREEZE SESSION", cyan, bg) { startOneClickBreezeLogin() })
        }
        content.addView(gateCard)

        val statusCard = card()
        val head = row()
        head.addView(label("ENGINE & CONNECTION", 10, cyan, true), weightParams())
        head.addView(label("API 36  ·  PAPER", 10, green, true))
        statusCard.addView(head)
        statusCard.addView(label("Live execution permanently locked (LIVE_EXECUTION_CERTIFIED = False).", 12, amber, true).apply {
            setPadding(0, dp(7), 0, dp(2))
        })
        statusCard.addView(label("Broker adapter requires verified ICICI Breeze credentials and live market-feed validation.", 11, muted, false))
        content.addView(statusCard)

        content.addView(sectionTitle("ACCOUNT SUMMARY"))
        val summary = card()
        summary.addView(label("TOTAL PORTFOLIO VALUE", 10, muted, true))
        summary.addView(label("—", 30, white, true).apply { setPadding(0, dp(2), 0, dp(2)) })
        summary.addView(label("Awaiting verified Breeze account connection", 11, muted, false))
        val mRow = row().apply { setPadding(0, dp(12), 0, 0) }
        mRow.addView(metric("DAY P&L", "—", "No live feed"), weightParams())
        mRow.addView(spaceW(8))
        mRow.addView(metric("AVAILABLE CASH", "—", "Not loaded"), weightParams())
        summary.addView(mRow)
        content.addView(summary)

        content.addView(sectionTitle("INDICES PREVIEW"))
        val idx = card()
        listOf("NIFTY 50", "BANK NIFTY").forEachIndexed { i, name ->
            val line = row().apply { if (i > 0) setPadding(0, dp(12), 0, 0) }
            line.addView(label(name, 14, white, true), weightParams())
            line.addView(label("—", 16, muted, true))
            idx.addView(line)
        }
        idx.addView(label("Live quotes appear only after a verified Breeze feed is connected.", 10, muted, false).apply {
            setPadding(0, dp(10), 0, 0)
        })
        content.addView(idx)

        content.addView(sectionTitle("QUICK ACTIONS"))
        val actions = card()
        actions.addView(actionButton("OPEN MARKET WATCH (NSE50)", panelAlt) { selectTab("Market Watch") })
        actions.addView(actionButton("RUN OFFLINE PAPER ORDER SIMULATION", cyan, bg) {
            runOrderSimulation()
            selectTab("Orders")
        })
        actions.addView(actionButton("START LIVE MARKET · PAPER ONLY", panelAlt) { startBridgePaper() })
        actions.addView(actionButton("HISTORICAL REPLAY", panelAlt) { selectTab("Replay") })
        actions.addView(actionButton("HISTORICAL BACKTEST", panelAlt) { selectTab("Backtest") })
        actions.addView(actionButton("CHECK ENGINE BRIDGE STATUS", panelAlt) { refreshBridgeStatus() })
        content.addView(actions)
    }

    private fun renderMarketWatch() {
        val header = card()
        header.addView(label("NSE 50 WATCHLIST", 16, white, true))
        header.addView(label("Source: original_engine/Config/NSE50.csv · Real symbols only. Quotes remain '—' until a verified Breeze feed connects.", 11, muted, false).apply {
            setPadding(0, dp(6), 0, 0)
        })
        content.addView(header)

        val listCard = card()
        try {
            val raw = assets.open("nse50_symbols.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val symbols = JSONArray(raw)
            listCard.addView(label("Loaded ${symbols.length()} NSE50 constituents", 10, cyan, true).apply {
                setPadding(0, 0, 0, dp(8))
            })
            for (i in 0 until symbols.length()) {
                val sym = symbols.getString(i)
                val line = row().apply {
                    setPadding(dp(10), dp(9), dp(10), dp(9))
                    setBackgroundColor(if (i % 2 == 0) panelAlt else panel)
                }
                line.addView(label(sym, 13, white, true), weightParams())
                line.addView(label("—  (no feed)", 11, muted, false))
                listCard.addView(line)
            }
        } catch (e: Exception) {
            listCard.addView(label("Could not load NSE50 symbol list: ${e.message}", 12, amber, false))
        }
        content.addView(listCard)
    }

    private fun renderAiIndustryTrader() {
        val box = card()
        box.addView(label("AI INDUSTRY TRADER", 16, white, true))
        box.addView(label("Original independent workflow (--auto-industry-paper-market)", 11, cyan, true).apply {
            setPadding(0, dp(5), 0, dp(8))
        })
        box.addView(label("1. Industry Identification  →  2. Industry Analysis  →  3. Stock Shortlist  →  4. Company Comparison  →  5. Valuation & PAPER Execution", 12, white, false))
        box.addView(actionButton("START AI INDUSTRY · PAPER ONLY", cyan, bg) { startBridgeAiPaper() })
        box.addView(actionButton("EDIT AI INDUSTRY CONFIG", panelAlt) {
            configProfile = "ai_industry"
            selectTab("Strategies")
        })
        box.addView(label("Status: Bridge wired to original PAPER flag. Live broker execution permanently locked.", 10, amber, true).apply {
            setPadding(0, dp(10), 0, 0)
        })
        content.addView(box)

        content.addView(sectionTitle("PACKAGED AI CONFIG SNAPSHOT (READ-ONLY)"))
        val cfgCard = card()
        renderConfigAsset(cfgCard, "strategy_ai_industry_config.json", maxItems = 40)
        content.addView(cfgCard)
    }

    private fun renderPortfolio() {
        val box = card()
        box.addView(label("PORTFOLIO & POSITIONS", 16, white, true))
        box.addView(label("Awaiting verified account & equity ledger data.", 12, amber, true).apply {
            setPadding(0, dp(7), 0, dp(4))
        })
        box.addView(label("Holdings, open positions, invested value, margin usage, and realised/unrealised P&L will populate only from the verified Breeze adapter and original equity_ledger.py.", 12, muted, false))
        val mRow = row().apply { setPadding(0, dp(14), 0, 0) }
        mRow.addView(metric("OPEN POSITIONS", "—", "Not loaded"), weightParams())
        mRow.addView(spaceW(8))
        mRow.addView(metric("INVESTED VALUE", "—", "Not connected"), weightParams())
        box.addView(mRow)
        content.addView(box)
    }

    private fun renderOrders() {
        val box = card()
        box.addView(label("PAPER ORDER LIFECYCLE", 16, white, true))
        box.addView(label("Executes deterministic offline ICICI order lifecycle simulation via python_core.icici_order_simulator. Zero real orders submitted.", 11, muted, false).apply {
            setPadding(0, dp(6), 0, dp(10))
        })
        box.addView(actionButton("RUN OFFLINE ORDER SIMULATION", cyan, bg) {
            runOrderSimulation()
            showTab("Orders")
        })
        content.addView(box)

        val sim = lastSimResult
        val resultCard = card()
        if (sim == null) {
            resultCard.addView(label("No simulation run in this session yet.", 13, white, true))
            resultCard.addView(label("Tap the button above to verify all 9 PAPER order lifecycle states (accepted, partial fill, rejected, cancel, timeout, mismatch block, duplicate guard, terminal lock).", 11, muted, false).apply {
                setPadding(0, dp(6), 0, 0)
            })
        } else {
            val passed = sim.optInt("passed", 0)
            val total = sim.optInt("scenario_count", 0)
            val orders = sim.optInt("orders_submitted", 0)
            resultCard.addView(label("SIMULATION RESULT: $passed / $total PASSED", 14, if (passed == total && total > 0) green else amber, true))
            resultCard.addView(label("Mode: ${sim.optString("mode")}  ·  Real orders submitted: $orders", 11, muted, false).apply {
                setPadding(0, dp(4), 0, dp(10))
            })
            val scenarios = sim.optJSONArray("scenarios") ?: JSONArray()
            for (i in 0 until scenarios.length()) {
                val sc = scenarios.getJSONObject(i)
                val ok = sc.optBoolean("pass", false)
                val line = row().apply {
                    setPadding(dp(10), dp(8), dp(10), dp(8))
                    setBackgroundColor(if (i % 2 == 0) panelAlt else panel)
                }
                line.addView(label(sc.optString("scenario"), 12, white, false), weightParams())
                line.addView(label(if (ok) "PASS" else "FAIL", 11, if (ok) green else red, true))
                resultCard.addView(line)
            }
        }
        content.addView(resultCard)
    }

    private fun renderStrategies() {
        val box = card()
        box.addView(label("EDIT ORIGINAL STRATEGY SETTINGS", 16, white, true))
        box.addView(label("Main Strategy and AI Industry Trader remain separate. Save validates schema, types, credentials, and keeps LIVE locked.", 11, muted, false).apply {
            setPadding(0, dp(6), 0, dp(10))
        })
        val editorHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(editorHost)
        renderEditableConfig(editorHost)
        content.addView(box)
    }

    private fun renderEditableConfig(target: LinearLayout) {
        // Fix: always clear previous children so switching profiles never stacks duplicate editors.
        target.removeAllViews()
        val profileRow = row()
        listOf("Main Strategy" to "main", "AI Industry Trader" to "ai_industry").forEach { (title, key) ->
            val isActive = configProfile == key
            profileRow.addView(
                actionButton(title, if (isActive) cyan else panelAlt, if (isActive) bg else white) {
                    configProfile = key
                    renderEditableConfig(target)
                },
                LinearLayout.LayoutParams(0, dp(46), 1f).apply { marginEnd = dp(6) },
            )
        }
        target.addView(profileRow)
        val editor = EditText(this).apply {
            setTextColor(white)
            setHintTextColor(muted)
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setPadding(dp(12), dp(12), dp(12), dp(12))
            setBackgroundColor(panelAlt)
            minLines = 14
            gravity = Gravity.TOP
            inputType = InputType.TYPE_CLASS_TEXT or
                InputType.TYPE_TEXT_FLAG_MULTI_LINE or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        }
        try {
            editor.setText(configCall("load", configProfile))
        } catch (e: Exception) {
            editor.setText("Load failed: ${e.message}")
        }
        configEditor = editor
        target.addView(editor, LinearLayout.LayoutParams(-1, dp(380)).apply { topMargin = dp(8) })
        target.addView(actionButton("SAVE CHANGES", cyan, bg) {
            try {
                val parsed = JSONObject(editor.text.toString())
                if (parsed.has("live_enabled") && parsed.optBoolean("live_enabled")) {
                    throw IllegalArgumentException("LIVE mode is locked.")
                }
                if (parsed.has("paper_enabled") && !parsed.optBoolean("paper_enabled")) {
                    throw IllegalArgumentException("PAPER mode must remain enabled.")
                }
                val saved = configCall("save", configProfile, parsed.toString(2))
                editor.setText(saved)
                toast("Saved to original $configProfile JSON")
            } catch (e: Exception) {
                toast("Save rejected: ${e.message}")
            }
        })
        target.addView(actionButton("RESET TO ORIGINAL DEFAULTS", panelAlt) {
            AlertDialog.Builder(this)
                .setTitle("Reset original defaults?")
                .setMessage("This replaces the selected profile with its packaged original defaults.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Reset") { _, _ ->
                    try {
                        editor.setText(configCall("reset", configProfile))
                        toast("Original defaults restored")
                    } catch (e: Exception) {
                        toast("Reset failed: ${e.message}")
                    }
                }.show()
        })
    }

    private fun renderPnlCalendar() {
        val cal = Calendar.getInstance()
        val monthTitle = SimpleDateFormat("MMMM yyyy", Locale.getDefault()).format(cal.time)
        val box = card()
        box.addView(label("P&L CALENDAR  ·  $monthTitle", 16, white, true))
        box.addView(label("No ledger records connected yet. Daily cells show '—' rather than fabricated profit or loss.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(12))
        })
        val daysRow = row()
        listOf("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat").forEach { d ->
            daysRow.addView(
                label(d, 10, cyan, true).apply { gravity = Gravity.CENTER },
                weightParams(),
            )
        }
        box.addView(daysRow)
        cal.set(Calendar.DAY_OF_MONTH, 1)
        val firstDow = cal.get(Calendar.DAY_OF_WEEK) - 1
        val daysInMonth = cal.getActualMaximum(Calendar.DAY_OF_MONTH)
        var day = 1
        var started = false
        while (day <= daysInMonth) {
            val wk = row().apply { setPadding(0, dp(4), 0, 0) }
            for (slot in 0 until 7) {
                if (!started && slot == firstDow) started = true
                val cell = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.CENTER
                    setPadding(dp(2), dp(8), dp(2), dp(8))
                    setBackgroundColor(if (started && day <= daysInMonth) panelAlt else panel)
                }
                if (started && day <= daysInMonth) {
                    cell.addView(label("$day", 11, white, true).apply { gravity = Gravity.CENTER })
                    cell.addView(label("—", 9, muted, false).apply { gravity = Gravity.CENTER })
                    day++
                } else {
                    cell.addView(label("", 11, muted, false))
                }
                wk.addView(cell, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(3) })
            }
            box.addView(wk)
        }
        content.addView(box)
    }

    private fun renderHistoricalReplay() {
        val box = card()
        box.addView(label("HISTORICAL REPLAY", 16, white, true))
        box.addView(label("Runs original BreezeTrading.py --live-shadow-historical with zero broker orders.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(10))
        })
        val start = EditText(this).apply {
            hint = "Start date YYYY-MM-DD"
            setText("2025-01-01")
            setTextColor(white); setHintTextColor(muted)
            setBackgroundColor(panelAlt); setPadding(dp(12), dp(10), dp(12), dp(10))
            setSingleLine(true)
        }
        val end = EditText(this).apply {
            hint = "End date YYYY-MM-DD"
            setText("2025-01-31")
            setTextColor(white); setHintTextColor(muted)
            setBackgroundColor(panelAlt); setPadding(dp(12), dp(10), dp(12), dp(10))
            setSingleLine(true)
        }
        val universes = arrayOf("NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ")
        val intervals = arrayOf("1minute", "1second", "full", "hybrid")
        val univSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, universes)
        }
        val intSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, intervals)
        }
        box.addView(label("START DATE", 10, cyan, true))
        box.addView(start, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4); bottomMargin = dp(10) })
        box.addView(label("END DATE", 10, cyan, true))
        box.addView(end, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4); bottomMargin = dp(10) })
        box.addView(label("UNIVERSE", 10, cyan, true))
        box.addView(univSpinner)
        box.addView(label("INTERVAL", 10, cyan, true).apply { setPadding(0, dp(10), 0, 0) })
        box.addView(intSpinner)
        box.addView(actionButton("START HISTORICAL REPLAY", cyan, bg) {
            try {
                val res = bridgeMessage(
                    "replay",
                    start.text.toString().trim(),
                    end.text.toString().trim(),
                    univSpinner.selectedItem.toString(),
                    intSpinner.selectedItem.toString(),
                )
                showBridgeResult("Historical Replay", res)
            } catch (e: Exception) {
                showBridgeResult("Replay start rejected", e.message ?: "Use YYYY-MM-DD dates.")
            }
        })
        content.addView(box)
    }

    private fun renderHistoricalBacktest() {
        val box = card()
        box.addView(label("HISTORICAL BACKTEST", 16, white, true))
        box.addView(label("Runs original BreezeTrading.py --backtest --holding-days N. No synthetic or fabricated results are displayed.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(10))
        })
        val daysInput = EditText(this).apply {
            hint = "Holding days (1-365)"
            setText("5")
            inputType = InputType.TYPE_CLASS_NUMBER
            setTextColor(white); setHintTextColor(muted)
            setBackgroundColor(panelAlt); setPadding(dp(12), dp(10), dp(12), dp(10))
            setSingleLine(true)
        }
        box.addView(label("HOLDING DAYS", 10, cyan, true))
        box.addView(daysInput, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4); bottomMargin = dp(10) })
        box.addView(actionButton("START HISTORICAL BACKTEST", cyan, bg) {
            try {
                val d = daysInput.text.toString().trim().toInt()
                showBridgeResult("Historical Backtest", bridgeMessage("backtest", d.toString()))
            } catch (e: Exception) {
                showBridgeResult("Backtest start rejected", e.message ?: "Enter holding days 1–365.")
            }
        })
        box.addView(actionButton("CHECK ENGINE BRIDGE STATUS", panelAlt) { refreshBridgeStatus() })
        content.addView(box)
    }

    private fun renderSettings() {
        val conn = card()
        conn.addView(label("SETTINGS & CONTROLS", 16, white, true))
        conn.addView(label("Manage PAPER service, secure Android Keystore credentials, schedule, and diagnostics.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(8))
        })
        conn.addView(actionButton("START PAPER MONITOR SERVICE", cyan, bg) { startPaperMonitor() })
        conn.addView(actionButton("AUTO-START · WEEKDAYS 9:00 AM", panelAlt) { enableSchedule() })
        conn.addView(actionButton("1-CLICK BREEZE LOGIN & AUTO-FILL SESSION", cyan, bg) { startOneClickBreezeLogin() })
        conn.addView(actionButton("BREEZE SECURE CREDENTIALS (KEYSTORE)", panelAlt) { showCredentialDialog() })
        conn.addView(actionButton("SYNC STORAGE & KEYS TO BRIDGE", panelAlt) { syncRuntimeBridge(true) })
        conn.addView(actionButton("CLEAR IN-MEMORY BREEZE KEYS", stopBg) { clearRuntimeKeys() })
        conn.addView(actionButton("ENGINE BRIDGE STATUS", panelAlt) { refreshBridgeStatus() })
        conn.addView(actionButton("CHECK PAPER BRIDGE STATUS", panelAlt) { runPythonAction("status") })
        conn.addView(actionButton("ANDROID RUNTIME DIAGNOSTICS", panelAlt) { runPythonAction("android_runtime_probe") })
        conn.addView(actionButton("STOP PAPER MONITOR SERVICE", stopBg) { confirmStop() })
        content.addView(conn)

        val safety = card()
        safety.addView(label("PERMANENT SAFETY LOCK", 11, amber, true))
        safety.addView(label("LIVE trading is permanently disabled in this build (LIVE_EXECUTION_CERTIFIED = False). Credentials are encrypted locally using Android Keystore AES-256-GCM and never written to source control.", 11, muted, false).apply {
            setPadding(0, dp(6), 0, 0)
        })
        content.addView(safety)
    }

    private fun bridgeModule() = Python.getInstance().getModule("android_bridge.mobile_engine_bridge")

    private fun syncRuntimeBridge(showDialog: Boolean = false): String {
        val runtimeDir = File(filesDir, "jsr_runtime").apply { mkdirs() }.absolutePath
        val apiKey = try { CredentialVault.get(applicationContext, "breeze_api_key") } catch (_: Exception) { null }
        val apiSecret = try { CredentialVault.get(applicationContext, "breeze_api_secret") } catch (_: Exception) { null }
        val sessionToken = try { CredentialVault.get(applicationContext, "breeze_session_token") } catch (_: Exception) { null }
        val result = bridgeModule().callAttr("configure_runtime", runtimeDir, apiKey, apiSecret, sessionToken).toString()
        if (showDialog) showBridgeResult("Runtime storage & Keystore synced", result)
        return result
    }

    private fun clearRuntimeKeys() {
        try {
            val result = bridgeModule().callAttr("clear_runtime_credentials").toString()
            showBridgeResult("In-memory Breeze keys cleared", result)
        } catch (e: Exception) {
            showBridgeResult("Clear failed", e.message ?: "Unknown error")
        }
    }

    private fun todayIst(): String {
        val fmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        fmt.timeZone = TimeZone.getTimeZone("Asia/Kolkata")
        return fmt.format(Calendar.getInstance().time)
    }

    private fun hasTodayBreezeSession(): Boolean {
        val savedDate = try { CredentialVault.get(applicationContext, "breeze_session_date") } catch (_: Exception) { null }
        val token = try { CredentialVault.get(applicationContext, "breeze_session_token") } catch (_: Exception) { null }
        return savedDate == todayIst() && !token.isNullOrBlank()
    }

    private fun bridgeMessage(action: String, vararg args: String): String {
        val module = bridgeModule()
        if (action in setOf("paper", "ai_paper", "backtest", "replay")) {
            if (!hasTodayBreezeSession()) {
                startOneClickBreezeLogin()
                throw IllegalStateException("Daily Breeze session missing or expired for ${todayIst()}. Engine will not start until today's credential is saved.")
            }
            syncRuntimeBridge(false)
        }
        return when (action) {
            "paper" -> module.callAttr("start_live_market_paper", args.firstOrNull() ?: "NSE50").toString()
            "ai_paper" -> module.callAttr("start_ai_industry_paper", args.firstOrNull() ?: "NSE50").toString()
            "backtest" -> module.callAttr("start_historical_backtest", (args.firstOrNull() ?: "5").toInt()).toString()
            "replay" -> module.callAttr(
                "start_historical_replay",
                args[0],
                args[1],
                args.getOrNull(2) ?: "NSE50",
                args.getOrNull(3) ?: "1minute",
            ).toString()
            "summary" -> module.callAttr("get_engine_summary").toString()
            else -> module.callAttr("get_status").toString()
        }
    }

    private fun showBridgeResult(title: String, result: String) {
        AlertDialog.Builder(this).setTitle(title).setMessage(result)
            .setPositiveButton("OK", null).show()
    }

    private fun startBridgePaper() {
        try { showBridgeResult("Live market · PAPER only", bridgeMessage("paper", "NSE50")) }
        catch (e: Exception) { showBridgeResult("PAPER start rejected", e.message ?: "Unknown error") }
    }

    private fun startBridgeAiPaper() {
        try { showBridgeResult("AI Industry Trader · PAPER only", bridgeMessage("ai_paper", "NSE50")) }
        catch (e: Exception) { showBridgeResult("AI PAPER start rejected", e.message ?: "Unknown error") }
    }

    private fun refreshBridgeStatus() {
        try { showBridgeResult("Original engine bridge status", bridgeMessage("summary")) }
        catch (e: Exception) { showBridgeResult("Bridge status unavailable", e.message ?: "Unknown error") }
    }

    private fun runOrderSimulation() {
        try {
            val response = Python.getInstance().getModule("android_bridge.paper_bridge")
                .callAttr("handle_json", JSONObject().put("action", "offline_order_simulation").toString()).toString()
            val rootJson = JSONObject(response)
            lastSimResult = rootJson.optJSONObject("data")
            toast("Offline PAPER order simulation completed")
        } catch (e: Exception) {
            toast("Simulation error: ${e.javaClass.simpleName}: ${e.message}")
        }
    }

    private fun configCall(action: String, profile: String, data: String? = null): String {
        val module = Python.getInstance().getModule("android_bridge.config_bridge")
        return when (action) {
            "load" -> module.callAttr("load_config", profile).toString()
            "save" -> module.callAttr("save_config", profile, data ?: "{}").toString()
            else -> module.callAttr("reset_config", profile).toString()
        }
    }

    private fun renderConfigAsset(target: LinearLayout, assetName: String, maxItems: Int = 200) {
        try {
            val raw = assets.open(assetName).bufferedReader(Charsets.UTF_8).use { it.readText() }
            val entries = JSONArray(raw)
            val limit = minOf(entries.length(), maxItems)
            for (i in 0 until limit) {
                val item = entries.getJSONObject(i)
                val section = item.optString("section", "Configuration")
                val key = item.optString("key", "Setting")
                val value = item.optString("value", "—")
                if (key == "__SECTION__") {
                    target.addView(label(section.uppercase(), 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(5)) })
                } else {
                    val line = row().apply {
                        setPadding(dp(10), dp(7), dp(10), dp(7))
                        setBackgroundColor(if (i % 2 == 0) panelAlt else panel)
                    }
                    line.addView(label(key, 11, white, false), weightParams())
                    line.addView(label(value, 10, cyan, true))
                    target.addView(line)
                }
            }
            if (entries.length() > limit) {
                target.addView(label("Showing first $limit of ${entries.length()} keys. Open Strategies tab to inspect/edit full JSON.", 10, muted, false).apply {
                    setPadding(0, dp(8), 0, 0)
                })
            }
        } catch (e: Exception) {
            target.addView(label("Could not load packaged configuration: ${e.message}", 10, amber, false))
        }
    }

    private fun refreshStatus() {
        try {
            val response = Python.getInstance().getModule("android_bridge.paper_bridge")
                .callAttr("handle_json", JSONObject().put("action", "status").toString()).toString()
            val data = JSONObject(response).optJSONObject("data")
            val connected = data?.optBoolean("broker_connected", false) ?: false
            statusText.text = if (connected) "Broker connected  ·  PAPER mode" else "Broker not connected  ·  Feed unverified"
        } catch (_: Exception) {
            statusText.text = "Bridge status unavailable"
        }
    }

    private fun startPaperMonitor() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 10)
        }
        val i = Intent(this, PaperMonitorService::class.java).setAction(PaperMonitorService.ACTION_START)
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(i) else startService(i)
        toast("PAPER monitor start requested")
    }

    private fun enableSchedule() {
        if (Build.VERSION.SDK_INT >= 31) {
            val am = getSystemService(Context.ALARM_SERVICE) as AlarmManager
            if (!am.canScheduleExactAlarms()) {
                startActivity(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM))
                toast("Allow exact alarms, return, then tap schedule again")
                return
            }
        }
        WeekdayAlarmReceiver.scheduleNext(this)
        toast("Weekday 9:00 AM alarm scheduled")
    }

    private fun confirmStop() {
        AlertDialog.Builder(this).setTitle("Confirm stop")
            .setMessage("Stop the PAPER monitor?")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Stop") { _, _ ->
                stopService(Intent(this, PaperMonitorService::class.java))
                toast("PAPER monitor stop requested")
            }.show()
    }

    private fun extractBreezeSessionToken(rawInput: String): String {
        val trimmed = rawInput.trim()
        if (trimmed.isEmpty()) return ""
        if (trimmed.contains("apisession=", ignoreCase = true) ||
            trimmed.contains("api_session=", ignoreCase = true) ||
            trimmed.contains("session_token=", ignoreCase = true)
        ) {
            val uri = try { Uri.parse(trimmed) } catch (_: Exception) { null }
            val queryToken = uri?.getQueryParameter("apisession")
                ?: uri?.getQueryParameter("api_session")
                ?: uri?.getQueryParameter("session_token")
            if (!queryToken.isNullOrBlank()) return queryToken.trim()
            val m = Regex("(?:apisession|api_session|session_token)=([^&\\s]+)", RegexOption.IGNORE_CASE).find(trimmed)
            if (m != null) return m.groupValues[1].trim()
        }
        return trimmed
    }

    private fun startOneClickBreezeLogin() {
        val apiKey = try { CredentialVault.get(applicationContext, "breeze_api_key") } catch (_: Exception) { null }
        if (apiKey.isNullOrBlank()) {
            toast("First save your Breeze API Key & Secret in Keystore")
            showCredentialDialog()
            return
        }
        val loginUrl = "https://api.icicidirect.com/apiuser/login?api_key=" + Uri.encode(apiKey.trim())
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(loginUrl)))
        } catch (e: Exception) {
            toast("Could not open browser: ${e.message}")
        }
        showSessionPasteDialog()
    }

    private fun showSessionPasteDialog() {
        val input = EditText(this).apply {
            hint = "Paste Breeze redirect URL (?apisession=...) or session token"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine(true)
            contentDescription = "breeze_session_paste_input"
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(8), dp(20), 0)
            addView(input)
        }
        AlertDialog.Builder(this)
            .setTitle("Auto-fill Breeze Session")
            .setMessage("Complete ICICI Breeze OTP login in browser, then paste the redirected URL or apisession token below. It will be encrypted in Keystore and synced to the engine bridge automatically.")
            .setView(box)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save & Sync") { _, _ ->
                try {
                    val token = extractBreezeSessionToken(input.text.toString())
                    if (token.isBlank()) {
                        toast("Session token cannot be empty")
                        return@setPositiveButton
                    }
                    CredentialVault.put(applicationContext, "breeze_session_token", token)
                    CredentialVault.put(applicationContext, "breeze_session_date", todayIst())
                    syncRuntimeBridge(false)
                    selectedTab = "AI Trader"
                    buildShell()
                    refreshStatus()
                    toast("Today's Breeze session (${todayIst()}) encrypted & synced!")
                } catch (e: Exception) {
                    toast("Session save failed: ${e.message}")
                } finally {
                    input.text?.clear()
                }
            }
            .show()
    }

    private fun showCredentialDialog() {
        val fields = listOf(
            "breeze_api_key" to "Breeze API Key",
            "breeze_api_secret" to "Breeze API Secret",
            "breeze_session_token" to "Breeze Session Token",
        )
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        val inputs = fields.map { (key, hint) ->
            val input = EditText(this).apply {
                this.hint = hint
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                setSingleLine(true)
                contentDescription = key
            }
            box.addView(input)
            key to input
        }
        AlertDialog.Builder(this).setTitle("Secure Breeze credentials")
            .setMessage("Stored locally using Android Keystore AES-256-GCM. Saving does not connect the broker or enable live orders.")
            .setView(box)
            .setNeutralButton("Clear from RAM") { _, _ -> clearRuntimeKeys() }
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Encrypt and save") { _, _ ->
                try {
                    var savedSession = false
                    inputs.forEach { (key, input) ->
                        if (input.text.isNotBlank()) {
                            CredentialVault.put(applicationContext, key, input.text.toString())
                            if (key == "breeze_session_token") savedSession = true
                        }
                    }
                    if (savedSession) {
                        CredentialVault.put(applicationContext, "breeze_session_date", todayIst())
                    }
                    syncRuntimeBridge(false)
                    showTab(selectedTab)
                    toast("Credentials saved locally & synced to bridge")
                } catch (e: Exception) {
                    toast("Save failed: ${e.message}")
                } finally {
                    inputs.forEach { it.second.text?.clear() }
                }
            }.show()
    }

    private fun runPythonAction(action: String) {
        try {
            val response = Python.getInstance().getModule("android_bridge.paper_bridge")
                .callAttr("handle_json", JSONObject().put("action", action).toString()).toString()
            AlertDialog.Builder(this).setTitle("$action result").setMessage(response)
                .setPositiveButton("OK", null).show()
            refreshStatus()
        } catch (e: Exception) {
            toast("Bridge error: ${e.javaClass.simpleName}: ${e.message}")
        }
    }

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(15), dp(15), dp(15), dp(15))
        setBackgroundColor(panel)
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
    }

    private fun metric(title: String, value: String, note: String): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(12), dp(12), dp(12), dp(12))
        setBackgroundColor(panelAlt)
        addView(label(title, 9, muted, true))
        addView(label(value, 22, white, true).apply { setPadding(0, dp(4), 0, dp(2)) })
        addView(label(note, 10, muted, false))
    }

    private fun sectionTitle(s: String) = label(s, 10, cyan, true).apply { setPadding(dp(2), dp(18), 0, dp(2)) }

    private fun label(s: String, size: Int, color: Int, bold: Boolean) = TextView(this).apply {
        text = s
        textSize = size.toFloat()
        setTextColor(color)
        if (bold) setTypeface(typeface, Typeface.BOLD)
    }

    private fun row() = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
    }

    private fun actionButton(s: String, bgColor: Int, textColor: Int = white, action: () -> Unit) = Button(this).apply {
        text = s
        textSize = 11f
        isAllCaps = false
        setTextColor(textColor)
        setBackgroundColor(bgColor)
        setOnClickListener { action() }
        layoutParams = LinearLayout.LayoutParams(-1, dp(46)).apply { topMargin = dp(8) }
    }

    private fun weightParams() = LinearLayout.LayoutParams(0, -2, 1f)
    private fun spaceW(w: Int) = View(this).apply { layoutParams = LinearLayout.LayoutParams(dp(w), 1) }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()
}
''', encoding="utf-8")

print("Applied complete 10-screen JSR broker-grade UI, NSE50 watchlist, fixed config editor switcher, and manifest permissions.")
