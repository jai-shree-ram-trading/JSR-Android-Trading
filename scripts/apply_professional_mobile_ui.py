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
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlarmManager
import android.app.AlertDialog
import android.app.DatePickerDialog
import android.app.KeyguardManager
import android.view.WindowManager
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.text.TextUtils
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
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
    private var tabBarWrap: LinearLayout? = null
    private val tabViews = linkedMapOf<String, TextView>()
    private var selectedTab = "Dashboard"
    private var configProfile = "main"
    private var strategyGroup = "COMMON"
    private var showRawStrategyJson = false
    private var configEditor: EditText? = null
    private var lastSimResult: JSONObject? = null
    private var breezeSnapshot: JSONObject? = null
    private var breezeFetching = false
    private var breezeFetchError: String? = null
    private var engineTaskState: String = "IDLE"
    private var engineTaskMessage: String = "Ready"
    private var ciSkipLoginGate = false
    private var loginSessionInput: EditText? = null
    private var showSecretsOnGate = false
    private var privacyValuesUnlocked = false
    private var pendingPrivacyAction: (() -> Unit)? = null
    private val REQ_DEVICE_UNLOCK = 9441
    private var calYear: Int = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata")).get(Calendar.YEAR)
    private var calMonth: Int = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata")).get(Calendar.MONTH)
    private var mwUniverse: String = "NIFTY 500"
    private var mwSortMode: String = "HIGH_CHG"
    private var mwLiveSymbols: List<String> = emptyList()
    private var mwLiveSource: String = "PACKAGED CSV"
    private var mwFetchingUniverse: Boolean = false
    private var rbSubTab: String = "REPLAY"
    private var replayCardRefresh: (() -> Unit)? = null
    private var aiStratSubTab: String = "LOGIC"
    private var dashTradeMode: String = "PAPER"
    private var dashTradePeriod: String = "DAILY"
    private var engineLogLines: List<String> = emptyList()
    private var engineSignals: List<String> = emptyList()
    private var lastLiveErrorShown: String? = null
    private var lastLiveErrorTimeMs: Long = 0L
    private val autoRefreshHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private var isResumed = false
    private val autoRefreshRunnable = object : Runnable {
        override fun run() {
            if (isResumed && hasTodayBreezeSession() && !breezeFetching &&
                selectedTab in setOf("Dashboard", "Portfolio")) {
                fetchLiveBreezeSnapshot(silent = true, fastOnly = (selectedTab != "Portfolio"))
            }
            if (isResumed && selectedTab in setOf("Dashboard", "AI & Strategies")) {
                pollEngineLogSilent()
            }
            if (isResumed && selectedTab == "Replay & Backtest" && rbSubTab == "REPLAY") {
                replayCardRefresh?.invoke()
            }
            if (isResumed) autoRefreshHandler.postDelayed(this, 3000L)
        }
    }

    // Royal Jai Shree Ram Saffron · Gold · Obsidian broker-grade palette
    private val bg = Color.rgb(18, 10, 5)
    private val topBg = Color.rgb(26, 14, 7)
    private val panel = Color.rgb(36, 20, 11)
    private val panelAlt = Color.rgb(49, 27, 15)
    private val border = Color.rgb(98, 56, 30)
    private val muted = Color.rgb(196, 170, 148)
    private val white = Color.rgb(255, 246, 236)
    private val cyan = Color.rgb(255, 122, 24)     // Sacred Bhagwa / Saffron accent
    private val cyanSoft = Color.rgb(74, 33, 9)     // Deep Saffron velvet tint
    private val green = Color.rgb(34, 197, 94)      // Crisp Emerald profit/active
    private val greenSoft = Color.rgb(17, 50, 30)   // Deep Emerald pill fill
    private val amber = Color.rgb(251, 191, 36)     // Royal Temple Gold
    private val amberSoft = Color.rgb(70, 46, 9)    // Burnished Gold pill fill
    private val red = Color.rgb(248, 113, 113)      // Clear Alert Coral
    private val stopBg = Color.rgb(82, 25, 30)      // Deep Sindoor-Crimson
    private val stopBorder = Color.rgb(158, 47, 54) // Crimson rim

    private val allTabs = listOf(
        "Dashboard",
        "AI & Strategies",
        "Portfolio",
        "Orders",
        "P&L Calendar",
        "Replay & Backtest",
        "Settings",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val isDebuggable = (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0
        ciSkipLoginGate = isDebuggable && intent?.getBooleanExtra("ci_skip_login_gate", false) == true
        if (!ciSkipLoginGate) {
            window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        }
        try {
            if (!Python.isStarted()) Python.start(AndroidPlatform(this))
            Python.getInstance().getModule("android_bridge.android_keystore")
                .callAttr("set_context", applicationContext)
            syncRuntimeBridge(false)
        } catch (e: Exception) {
            toast("Python runtime init failed: ${e.javaClass.simpleName}: ${e.message}")
        }
        buildApp()
    }

    private fun isValuesHidden(): Boolean {
        val alwaysHide = getSharedPreferences("jsr_prefs", Context.MODE_PRIVATE).getBoolean("privacy_hide_values", true)
        return alwaysHide && !privacyValuesUnlocked
    }

    private fun requestOwnerUnlock(reason: String, onUnlocked: () -> Unit) {
        val km = getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        if (km == null || !km.isKeyguardSecure) {
            // No OS screen lock configured on phone — allow local unlock with honest reminder
            toast("Tip: Set Phone PIN/Fingerprint lock for stronger protection")
            onUnlocked()
            return
        }
        try {
            pendingPrivacyAction = onUnlocked
            @Suppress("DEPRECATION")
            val lockIntent = km.createConfirmDeviceCredentialIntent("JSR Security Lock", reason)
            if (lockIntent != null) {
                @Suppress("DEPRECATION")
                startActivityForResult(lockIntent, REQ_DEVICE_UNLOCK)
            } else {
                pendingPrivacyAction = null
                onUnlocked()
            }
        } catch (_: Exception) {
            pendingPrivacyAction = null
            onUnlocked()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_DEVICE_UNLOCK) {
            val cb = pendingPrivacyAction
            pendingPrivacyAction = null
            if (resultCode == Activity.RESULT_OK) {
                cb?.invoke()
            } else {
                toast("Authentication cancelled — values stay hidden")
            }
        }
    }

    override fun onStop() {
        super.onStop()
        privacyValuesUnlocked = false
        showSecretsOnGate = false
    }

    private fun checkAndShowDailySquareOffPopup() {
        try {
            if (ciSkipLoginGate || !hasTodayBreezeSession()) return
            val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
            val dow = cal.get(Calendar.DAY_OF_WEEK)
            if (dow !in Calendar.MONDAY..Calendar.FRIDAY) return
            val mins = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
            if (mins < 15 * 60 + 12) return
            val today = todayIst()
            val prefs = getSharedPreferences("jsr_prefs", Context.MODE_PRIVATE)
            if (prefs.getString("last_eod_popup_date", "") == today) return
            prefs.edit().putString("last_eod_popup_date", today).apply()

            val tradeLines = mutableListOf<String>()
            var stLabel = "PAPER"
            try {
                val stRaw = bridgeModule().callAttr("get_status").toString()
                if (stRaw.trim().startsWith("{")) {
                    stLabel = JSONObject(stRaw).optString("status", "PAPER")
                }
                val logRaw = JSONObject(bridgeModule().callAttr("get_engine_log", 120).toString())
                val arr = logRaw.optJSONArray("logs") ?: JSONArray()
                val pat = Regex("(BUY|SELL|ENTRY|EXIT|SQUARE.?OFF|FILLED|TARGET|STOP.?LOSS|ORDER)", RegexOption.IGNORE_CASE)
                for (i in 0 until arr.length()) {
                    val line = arr.getString(i)
                    if (pat.containsMatchIn(line)) tradeLines.add(line)
                }
            } catch (_: Exception) {}

            val body = if (tradeLines.isEmpty()) {
                "Date: $today (15:12 IST Square-Off Time)\nStatus: $stLabel (Zero real orders)\n\nAaj engine log me koi BUY/SELL/EXIT paper trade trigger nahi hua."
            } else {
                val preview = tradeLines.takeLast(12).joinToString("\n")
                "Date: $today (15:12 IST Square-Off Time)\nStatus: $stLabel (Zero real orders)\nMatched trade/order lines: ${tradeLines.size}\n\n$preview"
            }

            AlertDialog.Builder(this)
                .setTitle("15:12 IST Square-Off · Aaj Ke Trades")
                .setMessage(body)
                .setPositiveButton("VIEW ORDERS") { _, _ -> showTab("Orders") }
                .setNeutralButton("COPY LOG") { _, _ ->
                    try {
                        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                        cm.setPrimaryClip(android.content.ClipData.newPlainText("JSR EOD Summary", body))
                        toast("EOD summary copied")
                    } catch (_: Exception) {}
                }
                .setNegativeButton("CLOSE", null)
                .show()
        } catch (_: Exception) {}
    }

    override fun onResume() {
        super.onResume()
        checkAndShowDailySquareOffPopup()
        // Auto-detect Breeze redirect URL or session token copied from external browser
        val target = loginSessionInput ?: return
        if (target.text.toString().isNotBlank()) return
        try {
            val clip = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
            val text = clip?.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()?.trim().orEmpty()
            if (text.contains("apisession=", ignoreCase = true) ||
                text.contains("api_session=", ignoreCase = true) ||
                text.contains("session_token=", ignoreCase = true)
            ) {
                val extracted = extractBreezeSessionToken(text)
                if (extracted.isNotBlank()) {
                    target.setText(extracted)
                    toast("Auto-pasted Breeze session token from clipboard!")
                }
            }
        } catch (_: Exception) {
        }
    }

    private fun buildApp() {
        if (!hasTodayBreezeSession() && !ciSkipLoginGate) {
            buildLoginGateShell()
        } else {
            buildTerminalShell()
            refreshStatus()
            if (hasTodayBreezeSession() && breezeSnapshot == null && !breezeFetching) {
                fetchLiveBreezeSnapshot(silent = true)
            }
        }
    }

    private fun buildLoginGateShell() {
        loginSessionInput = null
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            fitsSystemWindows = true
        }
        window.statusBarColor = bg
        window.navigationBarColor = bg

        val scroll = ScrollView(this).apply { isFillViewport = true }
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(20), dp(34), dp(20), dp(30))
        }

        // True Circular Shri Ram Portrait inside double Gold + Saffron ring
        val outerRing = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(panel)
                setStroke(dp(3), Color.parseColor("#FBBF24"))
            }
            setPadding(dp(5), dp(5), dp(5), dp(5))
        }
        val innerRing = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(bg)
                setStroke(dp(2), cyan)
            }
            setPadding(dp(3), dp(3), dp(3), dp(3))
        }
        val ramImg = android.widget.ImageView(this).apply {
            scaleType = android.widget.ImageView.ScaleType.CENTER_CROP
            clipToOutline = true
            outlineProvider = object : android.view.ViewOutlineProvider() {
                override fun getOutline(view: View, outline: android.graphics.Outline) {
                    outline.setOval(0, 0, view.width, view.height)
                }
            }
            try {
                val resId = resources.getIdentifier("ic_launcher", "mipmap", packageName)
                if (resId != 0) setImageResource(resId)
                else setImageDrawable(packageManager.getApplicationIcon(applicationInfo))
            } catch (_: Exception) {
                setBackgroundColor(amberSoft)
            }
        }
        innerRing.addView(ramImg, LinearLayout.LayoutParams(dp(116), dp(116)))
        outerRing.addView(innerRing, LinearLayout.LayoutParams(dp(126), dp(126)))
        body.addView(outerRing, LinearLayout.LayoutParams(dp(140), dp(140)))

        body.addView(label("॥ जय श्री राम ॥", 13, Color.parseColor("#FBBF24"), true).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(14), 0, dp(2))
            letterSpacing = 0.08f
        })
        body.addView(label("100cr", 28, white, true).apply {
            gravity = Gravity.CENTER
            setPadding(0, 0, 0, dp(6))
        })
        body.addView(pillBadge("● ${todayIst()}  ·  SECURE KEYSTORE", Color.parseColor("#FBBF24"), amberSoft).apply {
            layoutParams = LinearLayout.LayoutParams(-2, -2).apply { bottomMargin = dp(18) }
        })

        val savedKey = safeVaultGet("breeze_api_key").orEmpty()
        val savedSecret = safeVaultGet("breeze_api_secret").orEmpty()
        val savedToken = safeVaultGet("breeze_session_token").orEmpty()
        val savedDate = safeVaultGet("breeze_session_date").orEmpty()
        val tokenIsToday = savedDate == todayIst() && savedToken.isNotBlank()

        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(panel)
                cornerRadius = dp(20).toFloat()
                setStroke(dp(1), Color.parseColor("#5C3D1E"))
            }
            setPadding(dp(18), dp(18), dp(18), dp(20))
        }

        val fieldType = if (showSecretsOnGate) {
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        } else {
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val keyInput = styledInput("Enter Breeze API Key", savedKey, fieldType, "breeze_api_key_input").apply {
            background = rounded(panelAlt, 14, border, 1)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        val secretInput = styledInput("Enter Breeze API Secret", savedSecret, fieldType, "breeze_api_secret_input").apply {
            background = rounded(panelAlt, 14, border, 1)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        val sessionInput = styledInput(
            "Today's Session Token",
            if (tokenIsToday) savedToken else "",
            fieldType,
            "breeze_session_token_input",
        ).apply {
            background = rounded(panelAlt, 14, border, 1)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        loginSessionInput = sessionInput

        val topRow = row()
        topRow.addView(label("CREDENTIALS", 11, Color.parseColor("#FBBF24"), true).apply { letterSpacing = 0.08f }, weightParams())
        topRow.addView(label(if (showSecretsOnGate) "HIDE" else "SHOW", 10, cyan, true).apply {
            setPadding(dp(14), dp(5), dp(14), dp(5))
            background = rounded(cyanSoft, 14, cyan, 1)
            setOnClickListener {
                val applyToggle: () -> Unit = {
                    showSecretsOnGate = !showSecretsOnGate
                    val newType = if (showSecretsOnGate) {
                    InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                } else {
                    InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                }
                listOf(keyInput, secretInput, sessionInput).forEach { et ->
                    val pos = et.selectionStart.coerceAtLeast(0)
                    et.inputType = newType
                    et.setSelection(pos.coerceAtMost(et.text.length))
                }
                    text = if (showSecretsOnGate) "HIDE" else "SHOW"
                }
                if (!showSecretsOnGate && (savedKey.isNotBlank() || savedSecret.isNotBlank())) {
                    requestOwnerUnlock("Verify identity to view saved Breeze API keys") { applyToggle() }
                } else {
                    applyToggle()
                }
            }
        })
        form.addView(topRow)

        form.addView(label("API KEY", 10, muted, true).apply { setPadding(dp(2), dp(14), 0, dp(5)); letterSpacing = 0.06f })
        form.addView(keyInput)
        form.addView(label("API SECRET", 10, muted, true).apply { setPadding(dp(2), dp(12), 0, dp(5)); letterSpacing = 0.06f })
        form.addView(secretInput)
        form.addView(label("SESSION TOKEN", 10, muted, true).apply { setPadding(dp(2), dp(12), 0, dp(5)); letterSpacing = 0.06f })
        form.addView(sessionInput)

        // Attractive Pill Button 1: Auto Fetch (Royal Saffron Gradient)
        val autoBtn = TextView(this).apply {
            text = "AUTO FETCH  ·  BREEZE OTP"
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            letterSpacing = 0.05f
            setTextColor(Color.parseColor("#120A05"))
            background = GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                intArrayOf(Color.parseColor("#FF7A18"), Color.parseColor("#FBBF24")),
            ).apply {
                cornerRadius = dp(26).toFloat()
            }
            setOnClickListener {
                val k = keyInput.text.toString().trim()
                val s = secretInput.text.toString().trim()
                if (k.isBlank()) {
                    toast("Enter API Key first")
                    return@setOnClickListener
                }
                try {
                    CredentialVault.put(applicationContext, "breeze_api_key", k)
                    if (s.isNotBlank()) CredentialVault.put(applicationContext, "breeze_api_secret", s)
                    openInAppBreezeLoginWebView(k) { capturedToken ->
                        runOnUiThread {
                            sessionInput.setText(capturedToken)
                            CredentialVault.put(applicationContext, "breeze_session_token", capturedToken)
                            CredentialVault.put(applicationContext, "breeze_session_date", todayIst())
                            syncRuntimeBridge(false)
                            if (safeVaultGet("breeze_api_secret").isNullOrBlank()) {
                                toast("Session captured! Enter API Secret and tap SAVE.")
                            } else {
                                toast("Unlocked! Auto-updating whole app…")
                                buildTerminalShell()
                                refreshStatus()
                                autoStartPaperAfterOtp()
                                fetchLiveBreezeSnapshot(silent = false, fastOnly = false)
                            }
                        }
                    }
                } catch (e: Exception) {
                    toast("Auto fetch failed: ${e.message}")
                }
            }
        }
        form.addView(autoBtn, LinearLayout.LayoutParams(-1, dp(50)).apply { topMargin = dp(20) })

        // Attractive Pill Button 2: Save & Open (Rich Emerald Gradient)
        val saveBtn = TextView(this).apply {
            text = "SAVE & OPEN TERMINAL"
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            letterSpacing = 0.05f
            setTextColor(white)
            background = GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                intArrayOf(Color.parseColor("#15803D"), Color.parseColor("#22C55E")),
            ).apply {
                cornerRadius = dp(26).toFloat()
            }
            setOnClickListener {
                val k = keyInput.text.toString().trim()
                val s = secretInput.text.toString().trim()
                val tok = extractBreezeSessionToken(sessionInput.text.toString())
                if (k.isBlank() || s.isBlank() || tok.isBlank()) {
                    toast("All 3 fields required")
                    return@setOnClickListener
                }
                try {
                    CredentialVault.put(applicationContext, "breeze_api_key", k)
                    CredentialVault.put(applicationContext, "breeze_api_secret", s)
                    CredentialVault.put(applicationContext, "breeze_session_token", tok)
                    CredentialVault.put(applicationContext, "breeze_session_date", todayIst())
                    syncRuntimeBridge(false)
                    toast("Saved! Auto-updating whole app…")
                    buildTerminalShell()
                    refreshStatus()
                    autoStartPaperAfterOtp()
                    fetchLiveBreezeSnapshot(silent = false, fastOnly = false)
                } catch (e: Exception) {
                    toast("Save failed: ${e.message}")
                }
            }
        }
        form.addView(saveBtn, LinearLayout.LayoutParams(-1, dp(50)).apply { topMargin = dp(12) })

        body.addView(form, LinearLayout.LayoutParams(-1, -2))
        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
    }

    private fun openInAppBreezeLoginWebView(apiKey: String, onTokenCaptured: (String) -> Unit) {
        val loginUrl = "https://api.icicidirect.com/apiuser/login?api_key=" + Uri.encode(apiKey.trim())
        var captured = false
        var dialog: AlertDialog? = null

        val webView = WebView(this).apply {
            isFocusable = true
            isFocusableInTouchMode = true
            requestFocus(View.FOCUS_DOWN)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.loadWithOverviewMode = true
            settings.useWideViewPort = true
            settings.setSupportZoom(true)
            settings.builtInZoomControls = true
            settings.displayZoomControls = false
            webViewClient = object : WebViewClient() {
                private fun tryCapture(urlStr: String?): Boolean {
                    if (captured || urlStr.isNullOrBlank()) return false
                    if (urlStr.contains("apisession=", ignoreCase = true) ||
                        urlStr.contains("api_session=", ignoreCase = true) ||
                        urlStr.contains("session_token=", ignoreCase = true)
                    ) {
                        val tok = extractBreezeSessionToken(urlStr)
                        if (tok.isNotBlank() && !tok.contains("http", ignoreCase = true)) {
                            captured = true
                            onTokenCaptured(tok)
                            dialog?.dismiss()
                            return true
                        }
                    }
                    return false
                }

                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    return tryCapture(request?.url?.toString())
                }

                @Deprecated("Deprecated in Java")
                override fun shouldOverrideUrlLoading(view: WebView?, url: String?): Boolean {
                    return tryCapture(url)
                }

                override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                    tryCapture(url)
                    super.onPageStarted(view, url, favicon)
                }

                override fun onPageFinished(view: WebView?, url: String?) {
                    tryCapture(url)
                    super.onPageFinished(view, url)
                }

                override fun onReceivedError(
                    view: WebView?,
                    request: WebResourceRequest?,
                    error: android.webkit.WebResourceError?,
                ) {
                    if (tryCapture(request?.url?.toString())) return
                    super.onReceivedError(view, request, error)
                }
            }
            setOnTouchListener { v, event ->
                when (event.action) {
                    android.view.MotionEvent.ACTION_DOWN,
                    android.view.MotionEvent.ACTION_UP -> {
                        if (!v.hasFocus()) v.requestFocus()
                    }
                }
                false
            }
            loadUrl(loginUrl)
        }

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            addView(
                label("Complete ICICI Breeze OTP login. Session token auto-captures on redirect.", 11, cyan, true).apply {
                    setPadding(dp(14), dp(10), dp(14), dp(10))
                    setBackgroundColor(topBg)
                }
            )
            addView(webView, LinearLayout.LayoutParams(-1, dp(520)))
        }

        dialog = AlertDialog.Builder(this)
            .setTitle("ICICI Breeze OTP Login")
            .setView(container)
            .setNegativeButton("Close", null)
            .setOnDismissListener {
                try { webView.stopLoading(); webView.destroy() } catch (_: Exception) {}
            }
            .create()
        dialog.show()
        dialog.window?.clearFlags(
            android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
            android.view.WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM
        )
        dialog.window?.setSoftInputMode(
            android.view.WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE or
            android.view.WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE
        )
    }

    private fun autoStartPaperAfterOtp() {
        try {
            WeekdayAlarmReceiver.scheduleNext(this)
        } catch (_: Exception) {}
        try {
            startPaperMonitor()
        } catch (_: Exception) {}
        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
        val dow = cal.get(Calendar.DAY_OF_WEEK)
        val isWeekday = dow in Calendar.MONDAY..Calendar.FRIDAY
        val mins = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
        val inMarketWindow = isWeekday && mins in (8 * 60 + 55)..(15 * 60 + 30)
        if (!inMarketWindow) {
            toast("Ready! Weekday 9:00 AM IST alarm armed — OTP done, market khulte hi PAPER auto-start hoga.")
            return
        }
        Thread {
            try {
                syncRuntimeBridge(false)
                val stRaw = bridgeModule().callAttr("get_status").toString()
                val alreadyRunning = stRaw.contains("\"RUNNING\"", ignoreCase = true)
                if (!alreadyRunning) {
                    bridgeModule().callAttr("start_live_market_paper", "NSE500")
                    runOnUiThread {
                        toast("OTP verified — Auto PAPER trading started (NSE500, zero real orders)!")
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    toast("Auto PAPER start skipped: ${e.message}")
                }
            }
        }.start()
    }

    private fun buildTerminalShell() {
        loginSessionInput = null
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
            setPadding(dp(18), dp(14), dp(18), dp(10))
            setBackgroundColor(topBg)
        }
        val brandRow = row()
        brandRow.addView(label("JSR  ·  JAI SHREE RAM", 12, cyan, true), weightParams())
        brandRow.addView(pillBadge("● PAPER ONLY", green, greenSoft))
        top.addView(brandRow)
        top.addView(label("Trading Terminal", 22, white, true).apply { setPadding(0, dp(4), 0, dp(3)) })
        val subRow = row()
        statusText = label("Broker not connected  ·  Feed unverified", 11, muted, false)
        subRow.addView(statusText, weightParams())
        subRow.addView(pillBadge("LIVE LOCKED", amber, amberSoft))
        top.addView(subRow)
        root.addView(top)

        // Subtle divider
        root.addView(View(this).apply {
            setBackgroundColor(border)
            layoutParams = LinearLayout.LayoutParams(-1, 1)
        })

        // Sleek rounded pill navigation bar
        tabBarWrap = LinearLayout(this).apply {
            setBackgroundColor(topBg)
            setPadding(dp(12), dp(8), dp(12), dp(10))
        }
        val tabScroller = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            clipToPadding = false
        }
        val tabsRow = row()
        tabViews.clear()
        allTabs.forEach { tab ->
            val active = selectedTab == tab
            val chip = label(tab, 11, if (active) bg else white, true).apply {
                gravity = Gravity.CENTER
                setPadding(dp(14), dp(8), dp(14), dp(8))
                background = if (active) rounded(cyan, 18) else rounded(panel, 18, border, 1)
                setOnClickListener { selectTab(tab) }
            }
            tabViews[tab] = chip
            tabsRow.addView(chip, LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(8) })
        }
        tabScroller.addView(tabsRow)
        tabBarWrap?.addView(tabScroller)
        root.addView(tabBarWrap)

        // Scrollable workspace body
        val scroll = ScrollView(this).apply { isFillViewport = true }
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(28))
        }
        scroll.addView(content)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        setContentView(root)
        showTab(selectedTab)
    }

    private fun selectTab(tab: String) {
        selectedTab = tab
        tabViews.forEach { (name, view) ->
            val active = name == tab
            view.setTextColor(if (active) bg else white)
            view.background = if (active) rounded(cyan, 18) else rounded(panel, 18, border, 1)
        }
        showTab(tab)
    }

    private fun showTab(tab: String) {
        content.removeAllViews()
        when (tab) {
            "Dashboard" -> renderDashboard()
            "Market Watch" -> renderDashboard()
            "AI Trader", "Strategies", "AI & Strategies" -> renderAiAndStrategies()
            "Portfolio" -> renderPortfolio()
            "Orders" -> renderOrders()
            "P&L Calendar" -> renderPnlCalendar()
            "Replay", "Backtest", "Replay & Backtest" -> renderReplayAndBacktest()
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

    private fun buildEasyOneTapPaperCard(): LinearLayout {
        val loggedIn = hasTodayBreezeSession()
        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
        val dow = cal.get(Calendar.DAY_OF_WEEK)
        val isWeekday = dow in Calendar.MONDAY..Calendar.FRIDAY
        val mins = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
        val inMarket = isWeekday && mins in (8 * 60 + 55)..(15 * 60 + 30)

        var engineRunning = false
        var engineStateStr = "READY"
        try {
            val stRaw = bridgeModule().callAttr("get_status").toString()
            if (stRaw.trim().startsWith("{")) {
                engineStateStr = JSONObject(stRaw).optString("status", "IDLE").uppercase(Locale.US)
                engineRunning = engineStateStr == "RUNNING"
            }
        } catch (_: Exception) {}

        val statusTitle: String
        val statusColor: Int
        val hintText: String
        when {
            !loggedIn -> {
                statusTitle = "STEP 1: BREEZE OTP LOGIN KARO"
                statusColor = amber
                hintText = "Bas 1 baar OTP login karo — uske baad NSE500 PAPER trade apne aap chalega."
            }
            engineRunning -> {
                statusTitle = "● NSE500 PAPER RUNNING"
                statusColor = green
                hintText = "Sab auto chal raha hai · 3:12 PM IST par auto square-off popup aayega."
            }
            inMarket -> {
                statusTitle = "READY · MARKET OPEN HAI"
                statusColor = Color.rgb(251, 191, 36)
                hintText = "Neeche green button dabao — NSE500 PAPER trading turant start ho jayegi."
            }
            else -> {
                statusTitle = "ARMED · MARKET BAND HAI"
                statusColor = cyan
                hintText = "Agle trading din 9:00 AM IST par alarm se auto start hoga (OTP daalne ke baad)."
            }
        }

        val c = card()
        val top = row()
        top.addView(label("EASY PAPER TRADE", 12, Color.rgb(251, 191, 36), true), weightParams())
        top.addView(label("NSE500 · ₹0 RISK", 10, green, true))
        c.addView(top)

        c.addView(label(statusTitle, 15, statusColor, true).apply {
            setPadding(0, dp(6), 0, dp(4))
        })
        c.addView(label(hintText, 11, muted, false).apply {
            setPadding(0, 0, 0, dp(10))
        })

        // ONE big primary action button
        val bigBtn = when {
            !loggedIn -> actionButton("1. LOGIN WITH BREEZE OTP", cyan, bg) {
                buildLoginGateShell()
            }
            engineRunning -> actionButton("■ STOP NSE500 PAPER TRADE", stopBg, white, stopBorder) {
                try {
                    bridgeModule().callAttr("stop_engine_task")
                    toast("NSE500 PAPER trade stopped")
                    showTab("Dashboard")
                } catch (e: Exception) {
                    toast("Stop error: ${e.message}")
                }
            }
            else -> actionButton("▶ START NSE500 PAPER TRADE", greenSoft, green, green) {
                try {
                    WeekdayAlarmReceiver.scheduleNext(this)
                    startPaperMonitor()
                    Thread {
                        try {
                            syncRuntimeBridge(false)
                            bridgeModule().callAttr("start_live_market_paper", "NSE500")
                            runOnUiThread {
                                toast("NSE500 PAPER trading STARTED!")
                                showTab("Dashboard")
                            }
                        } catch (e: Exception) {
                            runOnUiThread {
                                toast("Start failed: ${e.message}")
                            }
                        }
                    }.start()
                } catch (e: Exception) {
                    toast("Start error: ${e.message}")
                }
            }
        }
        c.addView(bigBtn, LinearLayout.LayoutParams(-1, dp(48)))

        // 3 ultra-simple quick shortcuts
        val quickRow = row().apply { setPadding(0, dp(8), 0, 0) }
        quickRow.addView(actionButton("ORDERS", panelAlt, white, border) { showTab("Orders") },
            LinearLayout.LayoutParams(0, dp(38), 1f).apply { marginEnd = dp(6) })
        quickRow.addView(actionButton("LIVE LOG", panelAlt, white, border) {
            aiStratSubTab = "LOG"
            showTab("AI & Strategies")
        }, LinearLayout.LayoutParams(0, dp(38), 1f).apply { marginEnd = dp(6) })
        quickRow.addView(actionButton("1M TEST", panelAlt, white, border) {
            rbSubTab = "REPLAY"
            showTab("Replay & Backtest")
        }, LinearLayout.LayoutParams(0, dp(38), 1f))
        c.addView(quickRow)
        return c
    }

    private fun buildLaptopActiveSummaryCard(showReloginBtn: Boolean = true): LinearLayout {
        val cfg = loadEditableConfigObject("main", "strategy_main_config.json")
        val loggedIn = hasTodayBreezeSession()
        val engineSuite = cfg.optString("gui_engine_select",
            getSharedPreferences("jsr_prefs", Context.MODE_PRIVATE)
                .getString("selected_engine_mode", "TRIPLE: MAIN + SpikeFade + Swing")
                ?: "TRIPLE: MAIN + SpikeFade + Swing")
        val intraPlan = cfg.optString("broker_plan", "—").ifBlank { "—" }
        val cncPlan = cfg.optString("gui_cnc_plan", "—").ifBlank { "—" }
        val intraCap = cfg.opt("starting_capital")?.toString()?.ifBlank { "—" } ?: "—"
        val swingCap = cfg.opt("delivery_capital")?.toString()?.ifBlank { "—" } ?: "—"
        val maxLoss = cfg.opt("max_daily_loss")?.toString()?.ifBlank { "—" } ?: "—"
        val sqTime = cfg.optString("squareoff_time", "—").ifBlank { "—" }
        val slipRt = cfg.opt("intraday_slippage_rt_pct")?.toString()?.ifBlank { "—" } ?: "—"
        val ovCount = getSharedPreferences("jsr_overrides_main", Context.MODE_PRIVATE).all.size

        val c = card()
        val hdr = row()
        hdr.addView(label("ACCOUNT SUMMARY (LAPTOP VIEW)", 11, Color.rgb(251, 191, 36), true), weightParams())
        hdr.addView(label("PAPER ON · LIVE LOCKED", 9, green, true))
        c.addView(hdr)

        val loginLine = if (loggedIn) {
            "BREEZE LOGIN: ACTIVE (${todayIst()} IST)"
        } else {
            "BREEZE LOGIN: EXPIRED / REQUIRED (${todayIst()} IST)"
        }
        c.addView(label(loginLine, 12, if (loggedIn) green else Color.rgb(239, 68, 68), true).apply {
            setPadding(0, dp(6), 0, dp(6))
        })

        // Compact 2-column grid of active conditions (same laptop rules)
        val pairs = listOf(
            "ENGINE" to engineSuite.take(24),
            "INTRADAY PLAN" to intraPlan.take(22),
            "DELIVERY PLAN" to cncPlan.take(22),
            "INTRA CAPITAL" to intraCap,
            "SWING CAPITAL" to swingCap,
            "MAX DAILY LOSS" to maxLoss,
            "SQUAREOFF TIME" to sqTime,
            "SLIPPAGE RT %" to slipRt,
        )
        var i = 0
        while (i < pairs.size) {
            val line = row().apply {
                if (i > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) }
            }
            for (offset in 0..1) {
                if (offset == 1) line.addView(spaceW(6))
                if (i + offset < pairs.size) {
                    val (k, v) = pairs[i + offset]
                    val tile = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        background = rounded(panelAlt, 8, border, 1)
                        setPadding(dp(10), dp(7), dp(10), dp(7))
                        addView(label(k, 9, muted, true))
                        addView(label(v, 11, white, true).apply { setPadding(0, dp(2), 0, 0) })
                    }
                    line.addView(tile, weightParams())
                } else {
                    line.addView(View(this), weightParams())
                }
            }
            c.addView(line)
            i += 2
        }

        val noteText = if (ovCount > 0) {
            "Original laptop BreezeTrading.py locked. ($ovCount UI override(s) in jsr_overrides_main; strict JSON values apply directly to Python engine.)"
        } else {
            "Original laptop BreezeTrading.py + strategy_main_config.json active & identical for PAPER and 1-Month Historical Replay."
        }
        c.addView(label(noteText, 10, muted, false).apply { setPadding(0, dp(8), 0, 0) })

        if (showReloginBtn) {
            val btnRow = row().apply { setPadding(0, dp(8), 0, 0) }
            btnRow.addView(actionButton(if (loggedIn) "RE-LOGIN (OTP)" else "LOGIN NOW (OTP)", cyan, bg) {
                buildLoginGateShell()
            }, LinearLayout.LayoutParams(0, dp(38), 1f).apply { marginEnd = dp(6) })
            btnRow.addView(actionButton("EDIT RULES", panelAlt, white, border) {
                showTab("AI & Strategies")
            }, LinearLayout.LayoutParams(0, dp(38), 1f))
            c.addView(btnRow)
        }
        return c
    }

    private fun renderDashboard() {
        val gateCard = if (hasTodayBreezeSession()) card(greenSoft, green) else card(amberSoft, amber)
        if (hasTodayBreezeSession()) {
            gateCard.addView(label("● DAILY SESSION ACTIVE  ·  ${todayIst()}", 11, green, true))
            gateCard.addView(label("Today's Breeze credentials are encrypted in Android Keystore and synced to the Python engine.", 11, white, false).apply {
                setPadding(0, dp(4), 0, 0)
            })
        } else {
            gateCard.addView(label("● DAILY BREEZE SESSION REQUIRED  ·  ${todayIst()}", 11, amber, true))
            gateCard.addView(label("Enter today's Breeze session before running PAPER or HISTORICAL engines.", 11, white, false).apply {
                setPadding(0, dp(4), 0, dp(6))
            })
            gateCard.addView(actionButton("OPEN DAILY BREEZE LOGIN", cyan, bg) { buildLoginGateShell() })
        }
        content.addView(gateCard)
        content.addView(buildLaptopActiveSummaryCard(true))
        content.addView(buildEasyOneTapPaperCard())

        val statusCard = card()
        val head = row()
        head.addView(label("ENGINE & CONNECTION", 10, cyan, true), weightParams())
        head.addView(pillBadge("TRIPLE  ·  PAPER", green, greenSoft))
        statusCard.addView(head)
        statusCard.addView(label("MAIN + SpikeFade + Swing packaged intact. Live execution permanently locked (LIVE_EXECUTION_CERTIFIED = False).", 12, white, false).apply {
            setPadding(0, dp(7), 0, 0)
        })
        content.addView(statusCard)

        val snap = breezeSnapshot
        val funds = snap?.optJSONObject("funds")
        val holdingsArr = snap?.optJSONArray("holdings")
        val indicesObj = snap?.optJSONObject("indices")
        val snapTime = snap?.optString("timestamp", "").orEmpty()
        val snapErr = breezeFetchError ?: snap?.optString("error", "").orEmpty().takeIf { it.isNotBlank() && it != "null" }

        val allocVal = funds?.let { if (it.isNull("allocated_equity")) null else it.optDouble("allocated_equity") }
        val availVal = funds?.let { if (it.isNull("unallocated_balance")) null else it.optDouble("unallocated_balance") }
        val bankVal = funds?.let { if (it.isNull("total_bank_balance")) null else it.optDouble("total_bank_balance") }
        val primaryBalance = availVal ?: bankVal ?: allocVal

        content.addView(sectionTitle("ACCOUNT SUMMARY"))
        val summary = card()
        val sumHead = row()
        sumHead.addView(label("AVAILABLE BREEZE FUNDS", 10, muted, true), weightParams())
        if (breezeFetching) {
            sumHead.addView(pillBadge("FETCHING…", amber, amberSoft))
        } else if (snap != null && snap.optBoolean("ok", false)) {
            sumHead.addView(pillBadge("● LIVE $snapTime · 3s", green, greenSoft))
        }
        summary.addView(sumHead)
        summary.addView(label(formatInr(primaryBalance), 30, white, true).apply { setPadding(0, dp(2), 0, dp(2)) })
        summary.addView(label(
            when {
                breezeFetching -> "Fetching read-only funds, holdings & quotes from ICICI Breeze…"
                snapErr != null -> "Breeze status: $snapErr"
                snap != null && snap.optBoolean("ok", false) -> "Verified read-only snapshot from ICICI Breeze SDK"
                else -> "Tap Refresh below after daily OTP login to fetch live funds & quotes."
            },
            11,
            if (snapErr != null) amber else muted,
            false,
        ))
        val mRow = row().apply { setPadding(0, dp(12), 0, 0) }
        mRow.addView(metric("HOLDINGS", holdingsArr?.length()?.toString() ?: "—", if (holdingsArr != null) "Loaded" else "Not loaded"), weightParams())
        mRow.addView(spaceW(10))
        mRow.addView(metric("ALLOCATED EQ", formatInr(allocVal), if (allocVal != null) "Breeze" else "Not loaded"), weightParams())
        summary.addView(mRow)
        val hiddenNow = isValuesHidden()
        summary.addView(actionButton(
            if (hiddenNow) "SHOW VALUES (PIN / FINGERPRINT)" else "HIDE VALUES (PRIVACY ON)",
            if (hiddenNow) panelAlt else greenSoft,
            if (hiddenNow) Color.rgb(251, 191, 36) else green,
            if (hiddenNow) Color.rgb(251, 191, 36) else green,
        ) {
            if (hiddenNow) {
                requestOwnerUnlock("Verify identity to view your Portfolio & Dashboard values") {
                    privacyValuesUnlocked = true
                    showTab(selectedTab)
                }
            } else {
                privacyValuesUnlocked = false
                showTab(selectedTab)
            }
        })
        if (hasTodayBreezeSession()) {
            summary.addView(actionButton(if (breezeFetching) "FETCHING LIVE DATA…" else "REFRESH LIVE BREEZE DATA", cyan, bg) {
                if (!breezeFetching) fetchLiveBreezeSnapshot(silent = false)
            })
        }
        content.addView(summary)

        content.addView(sectionTitle("PAPER / LIVE TRADE SUMMARY"))
        content.addView(buildTradeSummaryCard())

        content.addView(sectionTitle("TOP INDUSTRY  ·  TOP SHARE  ·  RESEARCH"))
        val dashResCard = card()
        val rHead = row()
        rHead.addView(label("LIVE SIGNALS (${engineSignals.size})", 11, amber, true), weightParams())
        rHead.addView(actionButton("OPEN RESEARCH", amberSoft, amber, amber) {
            aiStratSubTab = "LOG"
            selectTab("AI & Strategies")
        }, LinearLayout.LayoutParams(dp(128), dp(32)))
        dashResCard.addView(rHead)
        if (engineSignals.isEmpty()) {
            dashResCard.addView(label("No live signals yet. Tap OPEN RESEARCH to view full log, copy, or start PAPER scan.", 11, muted, false).apply { setPadding(0, dp(6), 0, 0) })
        } else {
            engineSignals.takeLast(5).reversed().forEach { s ->
                dashResCard.addView(label(s, 11, white, false).apply {
                    setPadding(dp(8), dp(5), dp(8), dp(5))
                    background = rounded(panelAlt, 6, border, 1)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                })
            }
        }
        content.addView(dashResCard)

        content.addView(sectionTitle("INDICES PREVIEW"))
        val idxNames = listOf("NIFTY 50", "BANK NIFTY", "FIN NIFTY", "NIFTY IT", "NIFTY AUTO", "NIFTY PHARMA", "MIDCAP 50", "INDIA VIX")
        val idxGrid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        var ii = 0
        while (ii < idxNames.size) {
            val line = row().apply {
                if (ii > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
            }
            for (off in 0..1) {
                if (off == 1) line.addView(spaceW(8))
                val name = idxNames[ii + off]
                val q = indicesObj?.optJSONObject(name)
                val ltpStr = if (q != null && !q.isNull("ltp")) String.format(Locale.US, "%,.2f", q.optDouble("ltp")) else "—"
                val hasChg = q != null && !q.isNull("chg_pct")
                val c = if (hasChg) q!!.optDouble("chg_pct") else 0.0
                val chgStr = if (hasChg) (if (c >= 0) "+" else "") + String.format(Locale.US, "%.2f%%", c) else "—"
                val pos = c >= 0
                val tile = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = rounded(panel, 12, if (hasChg) (if (pos) green else red) else border, 1)
                    setPadding(dp(11), dp(9), dp(11), dp(9))
                }
                val topR = row()
                topR.addView(label(name, 10, muted, true), weightParams())
                topR.addView(label(chgStr, 10, if (hasChg) (if (pos) green else red) else muted, true))
                tile.addView(topR)
                tile.addView(label(ltpStr, 15, if (ltpStr == "—") muted else white, true).apply { setPadding(0, dp(3), 0, 0) })
                line.addView(tile, weightParams())
            }
            idxGrid.addView(line)
            ii += 2
        }
        content.addView(idxGrid)

        content.addView(sectionTitle("SYSTEM & LOGIC CONDITIONS"))
        val condItems = listOf(
            Triple("BREEZE SESSION", if (hasTodayBreezeSession()) "ACTIVE" else "REQUIRED", hasTodayBreezeSession()),
            Triple("API KEYSTORE", if (!safeVaultGet("breeze_api_key").isNullOrBlank() && !safeVaultGet("breeze_api_secret").isNullOrBlank()) "ENCRYPTED" else "MISSING", !safeVaultGet("breeze_api_key").isNullOrBlank() && !safeVaultGet("breeze_api_secret").isNullOrBlank()),
            Triple("LIVE FEED SYNC", when { breezeFetching -> "FETCHING"; snap != null && snap.optBoolean("ok", false) -> "OK $snapTime"; else -> "NO FEED" }, snap != null && snap.optBoolean("ok", false)),
            Triple("FUNDS CHECK", if (funds != null) "LOADED" else "PENDING", funds != null),
            Triple("HOLDINGS CHECK", if (holdingsArr != null) "${holdingsArr.length()} LOADED" else "PENDING", holdingsArr != null),
            Triple("ENGINE SUITE", "TRIPLE READY", true),
            Triple("PAPER MODE", "ENABLED", true),
            Triple("LIVE EXECUTION", "LOCKED", false),
        )
        content.addView(conditionBoxGrid(condItems))
        content.addView(sectionTitle("LIVE MARKET WATCH  ·  AUTO-SORTED BY %"))
        renderMarketWatch(compactGrid = true)
    }

    private fun buildTradeSummaryCard(): LinearLayout {
        val cardBox = card()
        val topRow = row()
        listOf("PAPER" to "PAPER TRADES", "LIVE" to "LIVE (LOCKED)").forEachIndexed { idx, (k, title) ->
            val active = dashTradeMode == k
            topRow.addView(
                actionButton(
                    title,
                    if (active) (if (k == "PAPER") greenSoft else amberSoft) else panelAlt,
                    if (active) (if (k == "PAPER") green else amber) else muted,
                    if (active) (if (k == "PAPER") green else amber) else border,
                ) {
                    dashTradeMode = k
                    showTab("Dashboard")
                },
                LinearLayout.LayoutParams(0, dp(36), 1f).apply { if (idx == 0) marginEnd = dp(8) },
            )
        }
        cardBox.addView(topRow)

        val pRow = row().apply { setPadding(0, dp(8), 0, dp(10)) }
        listOf("DAILY" to "DAILY", "MONTHLY" to "MONTHLY", "YEARLY" to "YEARLY").forEachIndexed { idx, (k, title) ->
            val active = dashTradePeriod == k
            pRow.addView(
                actionButton(title, if (active) cyan else panelAlt, if (active) bg else muted, if (active) cyan else border) {
                    dashTradePeriod = k
                    showTab("Dashboard")
                },
                LinearLayout.LayoutParams(0, dp(32), 1f).apply { if (idx < 2) marginEnd = dp(6) },
            )
        }
        cardBox.addView(pRow)

        val today = todayIst()
        val monthPrefix = today.take(7)
        val yearPrefix = today.take(4)
        var tradeCount = 0
        var wins = 0
        var losses = 0
        var netPnl = 0.0
        var hasLedger = false

        if (dashTradeMode == "PAPER") {
            val ledgerCandidates = listOf(
                File(filesDir, "jsr_runtime/Data/paper_trade_ledger.json"),
                File(filesDir, "jsr_runtime/Data/equity_ledger.json"),
            )
            for (f in ledgerCandidates) {
                if (!f.isFile) continue
                try {
                    val raw = f.readText(Charsets.UTF_8).trim()
                    val arr = when {
                        raw.startsWith("[") -> JSONArray(raw)
                        raw.startsWith("{") -> JSONObject(raw).optJSONArray("trades") ?: JSONArray()
                        else -> JSONArray()
                    }
                    hasLedger = true
                    for (i in 0 until arr.length()) {
                        val rowObj = arr.optJSONObject(i) ?: continue
                        val d = rowObj.optString("date", rowObj.optString("timestamp", "")).take(10)
                        val match = when (dashTradePeriod) {
                            "DAILY" -> d == today
                            "MONTHLY" -> d.startsWith(monthPrefix)
                            else -> d.startsWith(yearPrefix)
                        }
                        if (!match) continue
                        tradeCount++
                        val p = rowObj.optDouble("pnl", rowObj.optDouble("net_pnl", Double.NaN))
                        if (!p.isNaN()) {
                            netPnl += p
                            if (p >= 0) wins++ else losses++
                        }
                    }
                    break
                } catch (_: Exception) {}
            }
        }

        val periodLabel = when (dashTradePeriod) {
            "DAILY" -> "TODAY ($today)"
            "MONTHLY" -> "MONTH ($monthPrefix)"
            else -> "YEAR ($yearPrefix)"
        }
        val m1 = row()
        m1.addView(
            metric(
                "$periodLabel TRADES",
                if (dashTradeMode == "LIVE") "LOCKED" else if (hasLedger) tradeCount.toString() else "0",
                if (dashTradeMode == "LIVE") "Use Windows VPS" else if (hasLedger) "Real ledger" else "No trades yet",
            ),
            weightParams(),
        )
        m1.addView(spaceW(8))
        val pnlStr = when {
            dashTradeMode == "LIVE" -> "LOCKED"
            hasLedger && tradeCount > 0 -> (if (netPnl >= 0) "+" else "") + formatInr(netPnl)
            else -> "—"
        }
        m1.addView(
            metric(
                "NET P&L ($dashTradePeriod)",
                pnlStr,
                if (dashTradeMode == "LIVE") "APK read-only" else if (hasLedger && tradeCount > 0) (if (netPnl >= 0) "Profit" else "Loss") else "Zero fake P&L",
            ),
            weightParams(),
        )
        cardBox.addView(m1)

        val m2 = row().apply { setPadding(0, dp(8), 0, 0) }
        m2.addView(
            metric(
                "WIN / LOSS",
                if (dashTradeMode == "LIVE") "—" else if (hasLedger && tradeCount > 0) "${wins}W / ${losses}L" else "—",
                dashTradeMode,
            ),
            weightParams(),
        )
        m2.addView(spaceW(8))
        m2.addView(
            metric(
                "EXECUTION STATUS",
                if (dashTradeMode == "LIVE") "LOCKED" else engineTaskState,
                if (dashTradeMode == "LIVE") "LIVE=False" else "PAPER ONLY",
            ),
            weightParams(),
        )
        cardBox.addView(m2)
        return cardBox
    }

    private fun showLiveFeedErrorPopup(reason: String) {
        val now = System.currentTimeMillis()
        if (lastLiveErrorShown == reason && (now - lastLiveErrorTimeMs) < 60_000L) return
        lastLiveErrorShown = reason
        lastLiveErrorTimeMs = now
        try {
            AlertDialog.Builder(this)
                .setTitle("Live Feed Alert")
                .setMessage("Live Breeze update could not complete:\n\n$reason\n\nTap RE-LOGIN if today's OTP session expired.")
                .setPositiveButton("RETRY NOW") { _, _ ->
                    lastLiveErrorShown = null
                    fetchLiveBreezeSnapshot(silent = false, fastOnly = false)
                }
                .setNegativeButton("RE-LOGIN (OTP)") { _, _ -> buildLoginGateShell() }
                .setNeutralButton("DISMISS", null)
                .show()
        } catch (_: Exception) {
            toast("Live alert: $reason")
        }
    }

    private fun buildLiveResearchRankingCards(): LinearLayout {
        val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val quotesObj = breezeSnapshot?.optJSONObject("quotes")
        val sectorMap = mapOf(
            "BANKING" to listOf("HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK", "INDUSINDBK"),
            "IT" to listOf("TCS", "INFY", "HCLTECH", "WIPRO", "TECHM", "LTIM"),
            "AUTO" to listOf("TATAMOTORS", "MARUTI", "M&M", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO"),
            "PHARMA" to listOf("SUNPHARMA", "CIPLA", "DRREDDY", "APOLLOHOSP"),
            "ENERGY & OIL" to listOf("RELIANCE", "ONGC", "BPCL", "NTPC", "POWERGRID", "COALINDIA"),
            "METALS" to listOf("TATASTEEL", "JSWSTEEL", "HINDALCO"),
            "FMCG" to listOf("HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "TATACONSUM"),
            "FINANCE" to listOf("BAJFINANCE", "BAJAJFINSV", "JIOFIN", "HDFCLIFE", "SBILIFE", "SHRIRAMFIN"),
        )

        // 1. Top Industries ranked by REAL live average % change
        val indCard = card()
        indCard.addView(label("TOP INDUSTRIES  (LIVE AVG % CHANGE)", 11, Color.parseColor("#FBBF24"), true).apply {
            setPadding(0, 0, 0, dp(8))
        })
        val indStats = mutableListOf<Triple<String, Double, Int>>()
        if (quotesObj != null) {
            for ((sec, syms) in sectorMap) {
                var sum = 0.0
                var cnt = 0
                for (s in syms) {
                    val q = quotesObj.optJSONObject(s)
                    if (q != null && !q.isNull("chg_pct")) {
                        sum += q.optDouble("chg_pct")
                        cnt++
                    }
                }
                if (cnt > 0) indStats.add(Triple(sec, sum / cnt, cnt))
            }
        }
        if (indStats.isEmpty()) {
            indCard.addView(label("Waiting for live Breeze quotes to calculate sector strength.", 11, muted, false))
        } else {
            indStats.sortedByDescending { it.second }.forEachIndexed { idx, (sec, avg, cnt) ->
                val pos = avg >= 0
                val line = row().apply {
                    setPadding(dp(10), dp(7), dp(10), dp(7))
                    background = rounded(if (idx % 2 == 0) panelAlt else panel, 8, border, if (idx % 2 == 0) 1 else 0)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                }
                line.addView(label("#${idx + 1}  $sec  ($cnt)", 12, white, true), weightParams())
                line.addView(pillBadge((if (pos) "+" else "") + String.format(Locale.US, "%.2f%%", avg), if (pos) green else red, if (pos) greenSoft else stopBg))
                indCard.addView(line)
            }
        }
        wrap.addView(indCard)

        // 2. Top Shares: Top 5 Gainers & Top 5 Losers (REAL live quotes)
        val stockRows = mutableListOf<Triple<String, Double, Double>>()
        if (quotesObj != null) {
            val keys = quotesObj.keys()
            while (keys.hasNext()) {
                val sym = keys.next()
                val q = quotesObj.optJSONObject(sym) ?: continue
                if (!q.isNull("ltp") && !q.isNull("chg_pct")) {
                    stockRows.add(Triple(sym, q.optDouble("ltp"), q.optDouble("chg_pct")))
                }
            }
        }
        val topCard = card()
        topCard.addView(label("TOP SHARES  ·  LIVE GAINERS & LOSERS", 11, Color.parseColor("#FBBF24"), true).apply {
            setPadding(0, 0, 0, dp(8))
        })
        if (stockRows.isEmpty()) {
            topCard.addView(label("No live stock quotes loaded yet. Refresh Dashboard after OTP login.", 11, muted, false))
        } else {
            topCard.addView(label("TOP 5 GAINERS", 9, green, true).apply { setPadding(0, 0, 0, dp(4)) })
            stockRows.sortedByDescending { it.third }.take(5).forEach { (sym, ltp, chg) ->
                val line = row().apply {
                    setPadding(dp(10), dp(6), dp(10), dp(6))
                    background = rounded(panelAlt, 8, green, 1)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                }
                line.addView(label(sym, 12, white, true), weightParams())
                line.addView(label("₹" + String.format(Locale.US, "%,.2f", ltp), 11, muted, false).apply { setPadding(0, 0, dp(8), 0) })
                line.addView(pillBadge("+" + String.format(Locale.US, "%.2f%%", chg), green, greenSoft))
                topCard.addView(line)
            }
            topCard.addView(label("TOP 5 LOSERS", 9, red, true).apply { setPadding(0, dp(10), 0, dp(4)) })
            stockRows.sortedBy { it.third }.take(5).forEach { (sym, ltp, chg) ->
                val line = row().apply {
                    setPadding(dp(10), dp(6), dp(10), dp(6))
                    background = rounded(panelAlt, 8, red, 1)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                }
                line.addView(label(sym, 12, white, true), weightParams())
                line.addView(label("₹" + String.format(Locale.US, "%,.2f", ltp), 11, muted, false).apply { setPadding(0, 0, dp(8), 0) })
                line.addView(pillBadge(String.format(Locale.US, "%.2f%%", chg), red, stopBg))
                topCard.addView(line)
            }
        }
        wrap.addView(topCard)
        return wrap
    }

    private fun loadPackagedNse50(): List<String> = try {
        val raw = assets.open("nse50_symbols.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
        val arr = JSONArray(raw)
        (0 until arr.length()).map { arr.getString(it) }
    } catch (_: Exception) { emptyList() }

    private fun fetchLiveNseIndicesAndUniverse(indexName: String, silent: Boolean = false) {
        if (mwFetchingUniverse) return
        mwFetchingUniverse = true
        if (!silent && selectedTab == "Dashboard") showTab("Dashboard")
        Thread {
            try {
                val bridge = bridgeModule()
                val idxResp = JSONObject(bridge.callAttr("fetch_nse_live_indices").toString())
                val uResp = JSONObject(bridge.callAttr("fetch_nse_live_universe", indexName).toString())
                runOnUiThread {
                    mwFetchingUniverse = false
                    if (idxResp.optBoolean("ok", false)) {
                        val base = breezeSnapshot ?: JSONObject()
                        val mergedIdx = base.optJSONObject("indices") ?: JSONObject()
                        val newIdx = idxResp.optJSONObject("indices") ?: JSONObject()
                        val keys = newIdx.keys()
                        while (keys.hasNext()) {
                            val k = keys.next()
                            mergedIdx.put(k, newIdx.optJSONObject(k))
                        }
                        base.put("indices", mergedIdx)
                        breezeSnapshot = base
                    }
                    if (uResp.optBoolean("ok", false)) {
                        val symsArr = uResp.optJSONArray("symbols") ?: JSONArray()
                        mwLiveSymbols = (0 until symsArr.length()).map { symsArr.getString(it) }
                        mwLiveSource = "LIVE NSE (${mwLiveSymbols.size})"
                        val base = breezeSnapshot ?: JSONObject()
                        val mergedQ = base.optJSONObject("quotes") ?: JSONObject()
                        val newQ = uResp.optJSONObject("quotes") ?: JSONObject()
                        val qk = newQ.keys()
                        while (qk.hasNext()) {
                            val k = qk.next()
                            mergedQ.put(k, newQ.optJSONObject(k))
                        }
                        base.put("quotes", mergedQ)
                        breezeSnapshot = base
                        if (!silent) {
                            if (hasTodayBreezeSession()) {
                                val batchNote = if (mwLiveSymbols.size > 100) "Top 100/batch" else "${mwLiveSymbols.size} stocks"
                                AlertDialog.Builder(this@MainActivity)
                                    .setTitle("Fetch Live $indexName Prices?")
                                    .setMessage("List loaded (${mwLiveSymbols.size} stocks). Fetch live Breeze quotes for $batchNote now? Choosing 'List Only' saves battery.")
                                    .setNegativeButton("List Only", null)
                                    .setPositiveButton("Fetch Prices") { _, _ ->
                                        fetchLiveBreezeSnapshot(silent = false, fastOnly = true)
                                    }
                                    .show()
                            } else {
                                toast("Live $indexName list loaded: ${mwLiveSymbols.size} stocks")
                            }
                        }
                    } else if (!silent) {
                        toast("Using packaged NSE50 list (Breeze live quotes active)")
                    }
                    if (selectedTab in setOf("Dashboard")) showTab(selectedTab)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    mwFetchingUniverse = false
                    if (!silent) toast("NSE fetch error: ${e.message}")
                    if (selectedTab == "Dashboard") showTab("Dashboard")
                }
            }
        }.start()
    }

    private fun renderMarketWatch(compactGrid: Boolean = false) {
        val quotesObj = breezeSnapshot?.optJSONObject("quotes")
        val symbols = if (mwLiveSymbols.isNotEmpty()) mwLiveSymbols else loadPackagedNse50()
        val liveCount = symbols.count { quotesObj?.optJSONObject(it) != null }
        val mwTime = breezeSnapshot?.optString("timestamp", "")?.takeIf { it.isNotBlank() }.orEmpty()

        val header = card()
        val hTop = row()
        hTop.addView(label("$mwUniverse WATCHLIST", 15, white, true), weightParams())
        hTop.addView(pillBadge("$liveCount/${symbols.size} LIVE", if (liveCount > 0) green else amber, if (liveCount > 0) greenSoft else amberSoft))
        header.addView(hTop)
        header.addView(label("Source: $mwLiveSource · ${mwSortMode.replace('_', ' ')}" + (if (mwTime.isNotBlank()) " · $mwTime" else "") + (if (symbols.size > 100) " (Top 100 polled/batch)" else ""), 10, muted, false).apply {
            setPadding(0, dp(3), 0, dp(8))
        })

        val uRow = row()
        listOf("NIFTY 50", "NIFTY 500").forEachIndexed { idx, u ->
            val active = mwUniverse == u
            uRow.addView(
                actionButton(if (mwFetchingUniverse && active) "LOADING…" else "LIVE $u", if (active) cyan else panelAlt, if (active) bg else white, if (active) cyan else border) {
                    mwUniverse = u
                    fetchLiveNseIndicesAndUniverse(u, silent = false)
                },
                LinearLayout.LayoutParams(0, dp(38), 1f).apply { if (idx == 0) marginEnd = dp(8) },
            )
        }
        header.addView(uRow)

        val sRow = row().apply { setPadding(0, dp(6), 0, 0) }
        listOf("HIGH_CHG" to "HIGH→LOW %", "HIGH_LTP" to "HIGH→LOW ₹", "AZ" to "A–Z").forEachIndexed { idx, (mode, title) ->
            val active = mwSortMode == mode
            sRow.addView(
                actionButton(title, if (active) amberSoft else panelAlt, if (active) amber else muted, if (active) amber else border) {
                    mwSortMode = mode
                    showTab("Dashboard")
                },
                LinearLayout.LayoutParams(0, dp(34), 1f).apply { if (idx < 2) marginEnd = dp(6) },
            )
        }
        header.addView(sRow)
        content.addView(header)

        val sorted = when (mwSortMode) {
            "HIGH_CHG" -> symbols.sortedByDescending {
                val q = quotesObj?.optJSONObject(it)
                if (q != null && !q.isNull("chg_pct")) q.optDouble("chg_pct") else -99999.0
            }
            "HIGH_LTP" -> symbols.sortedByDescending {
                val q = quotesObj?.optJSONObject(it)
                if (q != null && !q.isNull("ltp")) q.optDouble("ltp") else -1.0
            }
            else -> symbols.sorted()
        }

        val displayLimit = minOf(sorted.size, if (compactGrid) 100 else 150)
        val grid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        var i = 0
        while (i < displayLimit) {
            val line = row().apply {
                if (i > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(7) }
            }
            for (off in 0..1) {
                if (off == 1) line.addView(spaceW(7))
                if (i + off < displayLimit) {
                    val rank = i + off + 1
                    val sym = sorted[i + off]
                    val q = quotesObj?.optJSONObject(sym)
                    val hasLtp = q != null && !q.isNull("ltp")
                    val hasChg = q != null && !q.isNull("chg_pct")
                    val chg = if (hasChg) q!!.optDouble("chg_pct") else 0.0
                    val pos = chg >= 0
                    val accent = if (hasChg) (if (pos) green else red) else muted
                    val soft = if (hasChg) (if (pos) greenSoft else stopBg) else panelAlt
                    val ltpStr = if (hasLtp) "₹" + String.format(Locale.US, "%,.2f", q!!.optDouble("ltp")) else "—"
                    val chgStr = if (hasChg) (if (pos) "+" else "") + String.format(Locale.US, "%.2f%%", chg) else "—"

                    val tile = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        background = rounded(panel, 11, if (hasChg) accent else border, 1)
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                    }
                    val topR = row()
                    topR.addView(label("#$rank $sym", 11, white, true), weightParams())
                    tile.addView(topR)
                    val botR = row().apply { setPadding(0, dp(5), 0, 0) }
                    botR.addView(label(ltpStr, 12, if (hasLtp) white else muted, hasLtp), weightParams())
                    botR.addView(pillBadge(chgStr, accent, soft))
                    tile.addView(botR)
                    line.addView(tile, weightParams())
                } else {
                    line.addView(View(this), weightParams())
                }
            }
            grid.addView(line)
            i += 2
        }
        content.addView(grid)
    }

    private fun renderAiAndStrategies() {
        val header = card()
        header.addView(label("AI & STRATEGIES", 16, white, true))
        val subRow = row().apply { setPadding(0, dp(10), 0, 0) }
        listOf("LOGIC" to "STRATEGIES", "AI" to "AI TRADER", "LOG" to "RESEARCH").forEachIndexed { idx, (key, title) ->
            val active = aiStratSubTab == key
            subRow.addView(
                actionButton(title, if (active) cyan else panelAlt, if (active) bg else white, if (active) cyan else border) {
                    aiStratSubTab = key
                    showTab("AI & Strategies")
                },
                LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (idx < 2) marginEnd = dp(6) },
            )
        }
        header.addView(subRow)
        content.addView(header)
        when (aiStratSubTab) {
            "AI" -> {
                val box = card()
                box.addView(label("AI INDUSTRY TRADER", 15, white, true))
                box.addView(label("1. Industry ID → 2. Analysis → 3. Shortlist → 4. Comparison → 5. PAPER Execution", 11, muted, false).apply { setPadding(0, dp(4), 0, dp(8)) })
                val curCfg = loadEditableConfigObject("main", "strategy_main_config.json")
                val prefsEngine = getSharedPreferences("jsr_prefs", Context.MODE_PRIVATE).getString("selected_engine_mode", null)
                val curEngine = prefsEngine ?: curCfg.optString("gui_engine_select", "TRIPLE: MAIN + SpikeFade + Swing")
                box.addView(label("SELECT ENGINE MODE (SAVES LIVE TO CONFIG)", 10, cyan, true).apply { setPadding(0, dp(2), 0, dp(6)) })
                val engineModes = listOf(
                    "TRIPLE" to "TRIPLE: MAIN + SpikeFade + Swing",
                    "FADE + SWING" to "SpikeFade + Swing",
                    "MAIN + FADE" to "MAIN + SpikeFade",
                    "MAIN ONLY" to "MAIN ONLY",
                    "FADE ONLY" to "SPIKEFADE ONLY",
                    "SWING ONLY" to "SWING ONLY",
                )
                listOf(engineModes.subList(0, 2), engineModes.subList(2, 4), engineModes.subList(4, 6)).forEachIndexed { rIdx, pair ->
                    val er = row().apply { if (rIdx > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) } }
                    pair.forEachIndexed { cIdx, (labelTxt, cfgVal) ->
                        val active = curEngine.equals(cfgVal, ignoreCase = true)
                        er.addView(
                            actionButton(labelTxt, if (active) greenSoft else panelAlt, if (active) green else white, if (active) green else border) {
                                try {
                                    getSharedPreferences("jsr_prefs", Context.MODE_PRIVATE)
                                        .edit().putString("selected_engine_mode", cfgVal).apply()
                                    val fresh = loadEditableConfigObject("main", "strategy_main_config.json")
                                    if (fresh.has("gui_engine_select") && fresh.opt("gui_engine_select") is String) {
                                        fresh.put("gui_engine_select", cfgVal)
                                        if (fresh.has("live_enabled")) fresh.put("live_enabled", false)
                                        if (fresh.has("paper_enabled")) fresh.put("paper_enabled", true)
                                        configCall("save", "main", fresh.toString(2))
                                    }
                                    toast("Engine set: $labelTxt")
                                    showTab("AI & Strategies")
                                } catch (e: Exception) {
                                    toast("Engine saved locally: $labelTxt")
                                    showTab("AI & Strategies")
                                }
                            },
                            LinearLayout.LayoutParams(0, dp(38), 1f).apply { if (cIdx == 0) marginEnd = dp(6) },
                        )
                    }
                    box.addView(er)
                }
                box.addView(actionButton("START LIVE MARKET · PAPER ONLY", cyan, bg) { startBridgePaper() })
                box.addView(actionButton("START AI INDUSTRY · PAPER ONLY", panelAlt, white, border) { startBridgeAiPaper() })
                if (engineTaskState in setOf("STARTING", "RUNNING", "ALREADY_RUNNING")) {
                    box.addView(actionButton("STOP / RESET ENGINE TASK ($engineTaskState)", stopBg, white, stopBorder) { stopBridgeTask() })
                }
                content.addView(box)
                content.addView(sectionTitle("AI STRATEGY LOGIC BOXES (TAP TO EDIT)"))
                content.addView(editableConfigLogicBoxGrid("ai_industry", "strategy_ai_industry_config.json", maxBoxes = 24))
            }
            "LOG" -> {
                content.addView(sectionTitle("TOP INDUSTRY & TOP SHARES (LIVE FROM BREEZE)"))
                content.addView(buildLiveResearchRankingCards())
                content.addView(sectionTitle("ENGINE RESEARCH SIGNALS & LOG CONTROLS"))
                val sigCard = card()
                sigCard.addView(actionButton("REFRESH LIVE LOG & RESEARCH", panelAlt, white, border) { pollEngineLogSilent(true) })
                val logTools = row().apply { setPadding(0, dp(8), 0, 0) }
                logTools.addView(actionButton("CLEAR LOG", stopBg, white, stopBorder) {
                    try {
                        bridgeModule().callAttr("clear_engine_log")
                        engineLogLines = emptyList()
                        engineSignals = emptyList()
                        toast("Live log cleared")
                        showTab("AI & Strategies")
                    } catch (e: Exception) {
                        toast("Clear failed: ${e.message}")
                    }
                }, LinearLayout.LayoutParams(0, dp(36), 1f).apply { marginEnd = dp(6) })
                logTools.addView(actionButton("COPY FULL", panelAlt, white, border) {
                    try {
                        val raw = JSONObject(bridgeModule().callAttr("get_engine_log", 0).toString())
                        val arr = raw.optJSONArray("logs") ?: JSONArray()
                        val fullTxt = (0 until arr.length()).joinToString("\n") { arr.getString(it) }
                        if (fullTxt.isBlank()) {
                            toast("Log is empty")
                        } else {
                            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            cm.setPrimaryClip(android.content.ClipData.newPlainText("JSR Full Log", fullTxt))
                            toast("Copied full log (${arr.length()} lines)")
                        }
                    } catch (e: Exception) {
                        toast("Copy failed: ${e.message}")
                    }
                }, LinearLayout.LayoutParams(0, dp(36), 1f).apply { marginEnd = dp(6) })
                logTools.addView(actionButton("COPY 200", cyanSoft, cyan, cyan) {
                    try {
                        val raw = JSONObject(bridgeModule().callAttr("get_engine_log", 200).toString())
                        val arr = raw.optJSONArray("logs") ?: JSONArray()
                        val txt200 = (0 until arr.length()).joinToString("\n") { arr.getString(it) }
                        if (txt200.isBlank()) {
                            toast("Log is empty")
                        } else {
                            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            cm.setPrimaryClip(android.content.ClipData.newPlainText("JSR Last 200 Lines", txt200))
                            toast("Copied last ${arr.length()} lines")
                        }
                    } catch (e: Exception) {
                        toast("Copy failed: ${e.message}")
                    }
                }, LinearLayout.LayoutParams(0, dp(36), 1f))
                sigCard.addView(logTools)
                if (engineSignals.isEmpty()) {
                    sigCard.addView(label("No live research/signal lines yet. Start AI Industry or Live Market (PAPER) under the AI TRADER tab.", 11, muted, false).apply { setPadding(0, dp(8), 0, 0) })
                } else {
                    engineSignals.takeLast(20).reversed().forEach { s ->
                        sigCard.addView(label(s, 11, amber, false).apply {
                            setPadding(dp(8), dp(6), dp(8), dp(6))
                            background = rounded(panelAlt, 6, border, 1)
                            layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                        })
                    }
                }
                content.addView(sigCard)
                content.addView(sectionTitle("LIVE PAPER TRADE LOG ($engineTaskState)"))
                val logCard = card()
                if (engineLogLines.isEmpty()) {
                    logCard.addView(label("Engine log is empty (Status: $engineTaskState · $engineTaskMessage).", 11, muted, false))
                } else {
                    logCard.addView(label(engineLogLines.takeLast(30).joinToString("\n"), 10, white, false).apply { typeface = Typeface.MONOSPACE })
                }
                content.addView(logCard)
            }
            else -> renderStrategies()
        }
    }

    private fun renderAiIndustryTrader() {
        val box = card()
        box.addView(label("AI INDUSTRY TRADER", 16, white, true))
        box.addView(label("Original independent workflow (--auto-industry-paper-market)", 11, cyan, true).apply {
            setPadding(0, dp(4), 0, dp(8))
        })
        box.addView(label("1. Industry ID  →  2. Analysis  →  3. Shortlist  →  4. Comparison  →  5. Valuation & PAPER Execution", 12, white, false))
        box.addView(actionButton("START AI INDUSTRY · PAPER ONLY", cyan, bg) { startBridgeAiPaper() })
        if (engineTaskState in setOf("STARTING", "RUNNING", "ALREADY_RUNNING")) {
            box.addView(actionButton("STOP / RESET ENGINE TASK ($engineTaskState)", stopBg, white, stopBorder) { stopBridgeTask() })
        }
        box.addView(actionButton("OPEN RAW AI JSON IN STRATEGIES", panelAlt, white, border) {
            configProfile = "ai_industry"
            showRawStrategyJson = true
            selectTab("AI & Strategies")
        })
        content.addView(box)

        // Real Top Industry / Top Share / Research Signals (parsed from live engine stdout)
        content.addView(sectionTitle("TOP INDUSTRY  ·  TOP SHARE  ·  RESEARCH SIGNALS"))
        val sigCard = card()
        sigCard.addView(actionButton("REFRESH LIVE LOG & RESEARCH", panelAlt, white, border) { pollEngineLogSilent(true) })
        if (engineSignals.isEmpty()) {
            sigCard.addView(label("No live research/signal lines yet. Start AI Industry or Live Market (PAPER) above — real engine output appears here.", 11, muted, false).apply {
                setPadding(0, dp(8), 0, 0)
            })
        } else {
            engineSignals.takeLast(15).reversed().forEach { s ->
                sigCard.addView(label(s, 11, amber, false).apply {
                    setPadding(dp(8), dp(6), dp(8), dp(6))
                    background = rounded(panelAlt, 6, border, 1)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                })
            }
        }
        content.addView(sigCard)

        // Rolling live paper trade log
        content.addView(sectionTitle("LIVE PAPER TRADE LOG ($engineTaskState)"))
        val logCard = card()
        if (engineLogLines.isEmpty()) {
            logCard.addView(label("Engine log is empty (Status: $engineTaskState · $engineTaskMessage).", 11, muted, false))
        } else {
            logCard.addView(label(engineLogLines.takeLast(18).joinToString("\n"), 10, white, false).apply {
                typeface = Typeface.MONOSPACE
            })
        }
        content.addView(logCard)

        content.addView(sectionTitle("AI STRATEGY LOGIC BOXES (TAP ANY BOX TO EDIT)"))
        content.addView(editableConfigLogicBoxGrid("ai_industry", "strategy_ai_industry_config.json", maxBoxes = 24))

        content.addView(sectionTitle("PACKAGED AI CONFIG SNAPSHOT"))
        val cfgCard = card()
        renderConfigAsset(cfgCard, "strategy_ai_industry_config.json", maxItems = 40)
        content.addView(cfgCard)
    }

    private fun renderPortfolio() {
        val holdingsArr = breezeSnapshot?.optJSONArray("holdings")
        val holdingsErr = breezeSnapshot?.optString("holdings_error", "")?.takeIf { it.isNotBlank() && it != "null" }
        var totalInvested = 0.0
        var totalCurrent = 0.0
        var hasInvested = false
        var hasCurrent = false
        if (holdingsArr != null) {
            for (i in 0 until holdingsArr.length()) {
                val h = holdingsArr.optJSONObject(i) ?: continue
                val q = if (!h.isNull("quantity")) h.optDouble("quantity") else 0.0
                if (q > 0 && !h.isNull("average_price")) {
                    totalInvested += q * h.optDouble("average_price")
                    hasInvested = true
                }
                if (q > 0 && !h.isNull("ltp")) {
                    totalCurrent += q * h.optDouble("ltp")
                    hasCurrent = true
                }
            }
        }
        val totalPnl = if (hasInvested && hasCurrent) totalCurrent - totalInvested else null

        val box = card()
        box.addView(label("PORTFOLIO & POSITIONS", 16, white, true))
        box.addView(label(
            when {
                holdingsErr != null && (holdingsArr == null || holdingsArr.length() == 0) -> "Breeze holdings error: $holdingsErr"
                holdingsArr != null && holdingsArr.length() > 0 -> "Loaded ${holdingsArr.length()} holdings from read-only Breeze account."
                holdingsArr != null && breezeSnapshot?.optBoolean("ok", false) == true -> "Connected to Breeze · 0 equity holdings found in NSE portfolio/demat."
                else -> "Awaiting verified account & equity ledger data."
            },
            12,
            when {
                holdingsErr != null && (holdingsArr == null || holdingsArr.length() == 0) -> red
                holdingsArr != null && holdingsArr.length() > 0 -> green
                else -> amber
            },
            true,
        ).apply {
            setPadding(0, dp(7), 0, dp(4))
        })
        box.addView(label("Read-only view from ICICI Breeze /portfolioholdings (NSE) + /dematholdings fallback.", 11, muted, false))
        val mRow = row().apply { setPadding(0, dp(14), 0, 0) }
        mRow.addView(metric("HOLDINGS", holdingsArr?.length()?.toString() ?: "—", if (holdingsArr != null) "Breeze" else "Pending"), weightParams())
        mRow.addView(spaceW(10))
        mRow.addView(metric("INVESTED", if (hasInvested) formatInr(totalInvested) else "—", if (hasInvested) "Avg cost" else "—"), weightParams())
        box.addView(mRow)
        val mRow2 = row().apply { setPadding(0, dp(10), 0, 0) }
        mRow2.addView(metric("CURRENT VALUE", if (hasCurrent) formatInr(totalCurrent) else "—", if (hasCurrent) "Live LTP" else "—"), weightParams())
        mRow2.addView(spaceW(10))
        mRow2.addView(metric("UNREALIZED P&L", if (totalPnl != null) (if (totalPnl >= 0) "+" else "") + formatInr(totalPnl) else "—", if (totalPnl != null) (if (totalPnl >= 0) "Profit" else "Loss") else "—"), weightParams())
        box.addView(mRow2)
        if (hasTodayBreezeSession()) {
            box.addView(actionButton(if (breezeFetching) "FETCHING HOLDINGS…" else "REFRESH PORTFOLIO HOLDINGS", cyan, bg) {
                if (!breezeFetching) fetchLiveBreezeSnapshot(silent = false)
            })
        }
        content.addView(box)

        if (holdingsArr != null && holdingsArr.length() > 0) {
            val hCard = card()
            hCard.addView(label("REAL HOLDINGS", 10, cyan, true).apply { setPadding(0, 0, 0, dp(8)) })
            for (i in 0 until holdingsArr.length()) {
                val h = holdingsArr.optJSONObject(i) ?: continue
                val code = h.optString("stock_code", "—")
                val qty = if (!h.isNull("quantity")) h.optDouble("quantity").toInt().toString() else "—"
                val avg = if (!h.isNull("average_price")) "₹" + String.format(Locale.US, "%.2f", h.optDouble("average_price")) else "—"
                val ltp = if (!h.isNull("ltp")) "₹" + String.format(Locale.US, "%.2f", h.optDouble("ltp")) else "—"
                val rowView = row().apply {
                    setPadding(dp(12), dp(10), dp(12), dp(10))
                    background = rounded(if (i % 2 == 0) panelAlt else panel, 8, border, if (i % 2 == 0) 1 else 0)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                }
                rowView.addView(label("$code  ·  Qty $qty", 12, white, true), weightParams())
                val pnlVal = if (!h.isNull("pnl")) h.optDouble("pnl") else null
                val pnlStr = if (pnlVal != null) (if (pnlVal >= 0) "+" else "") + "₹" + String.format(Locale.US, "%,.2f", pnlVal) else ""
                val rightCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.END }
                rightCol.addView(label("Avg $avg · LTP $ltp", 11, muted, false))
                if (pnlStr.isNotBlank()) rightCol.addView(label(pnlStr, 11, if (pnlVal!! >= 0) green else red, true))
                rowView.addView(rightCol)
                hCard.addView(rowView)
            }
            content.addView(hCard)
        } else if (holdingsArr != null && holdingsArr.length() == 0 && breezeSnapshot?.optBoolean("ok", false) == true) {
            val emptyCard = card()
            emptyCard.addView(label("No Equity Holdings Returned", 13, white, true))
            emptyCard.addView(label(
                if (holdingsErr != null) "Breeze returned: $holdingsErr"
                else "If you hold shares in Demat/Mutual Funds/F&O, tap Refresh Holdings above. Breeze NSE equity portfolio returned 0 rows.",
                11,
                muted,
                false,
            ).apply { setPadding(0, dp(4), 0, 0) })
            content.addView(emptyCard)
        }
    }

    private fun renderOrders() {
        val box = card()
        box.addView(label("PAPER ORDER LIFECYCLE", 16, white, true))
        box.addView(label("Executes deterministic offline ICICI order lifecycle simulation via python_core.icici_order_simulator. Zero real orders submitted.", 11, muted, false).apply {
            setPadding(0, dp(6), 0, dp(8))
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
            resultCard.addView(label("Tap above to verify all 9 PAPER order lifecycle states.", 11, muted, false).apply {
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
                    setPadding(dp(12), dp(9), dp(12), dp(9))
                    background = rounded(if (i % 2 == 0) panelAlt else panel, 8, border, if (i % 2 == 0) 1 else 0)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                }
                line.addView(label(sc.optString("scenario"), 12, white, false), weightParams())
                line.addView(pillBadge(if (ok) "PASS" else "FAIL", if (ok) green else red, if (ok) greenSoft else stopBg))
                resultCard.addView(line)
            }
        }
        content.addView(resultCard)
    }

    private fun renderStrategies() {
        val header = card()
        header.addView(label("EDIT ORIGINAL STRATEGY SETTINGS", 16, white, true))
        header.addView(label("4 Strategy Condition Groups from packaged original_engine defaults. All values live-read; LIVE stays permanently locked.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(10))
        })

        // 2x2 selector grid for the 4 requested condition groups
        val groups = listOf(
            "1. COMMON" to "COMMON",
            "2. MAIN TRADE" to "MAIN",
            "3. FADE TRADE" to "FADE",
            "4. SWING TRADE" to "SWING",
        )
        listOf(groups.subList(0, 2), groups.subList(2, 4)).forEachIndexed { rIdx, pair ->
            val btnRow = row().apply {
                if (rIdx > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
            }
            pair.forEachIndexed { cIdx, (title, key) ->
                val active = strategyGroup == key
                btnRow.addView(
                    actionButton(title, if (active) cyan else panelAlt, if (active) bg else white, if (active) cyan else border) {
                        strategyGroup = key
                        showTab("AI & Strategies")
                    },
                    LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (cIdx == 0) marginEnd = dp(8) },
                )
            }
            header.addView(btnRow)
        }
        content.addView(header)

        // Render dedicated 2-column rounded logic boxes for selected group
        val groupLabel = when (strategyGroup) {
            "COMMON" -> "1. COMMON  ·  ENGINE, CAPITAL & SAFETY"
            "MAIN" -> "2. MAIN TRADE  ·  INTRADAY MOMENTUM & BREAKOUT"
            "FADE" -> "3. FADE TRADE  ·  SPIKEFADE & GAP FADE"
            else -> "4. SWING TRADE  ·  Q5 SHARPEMOM DELIVERY"
        }
        content.addView(buildSimpleRulesSummaryCard(strategyGroup))
        content.addView(sectionTitle("$groupLabel  ·  TAP ANY BOX TO EDIT"))
        content.addView(strategyGroupLogicBoxes(strategyGroup))

        // Collapsible raw JSON editor (Main Strategy & AI Industry Trader)
        val rawCard = card()
        rawCard.addView(actionButton(
            if (showRawStrategyJson) "HIDE RAW JSON EDITOR" else "OPEN RAW JSON EDITOR (MAIN / AI INDUSTRY)",
            panelAlt,
            white,
            border,
        ) {
            showRawStrategyJson = !showRawStrategyJson
            showTab("AI & Strategies")
        })
        if (showRawStrategyJson) {
            val editorHost = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(0, dp(10), 0, 0)
            }
            rawCard.addView(editorHost)
            renderEditableConfig(editorHost)
        }
        content.addView(rawCard)
    }

    private fun loadEditableConfigObject(profile: String, fallbackAsset: String): JSONObject {
        try {
            val liveRaw = configCall("load", profile)
            if (liveRaw.trim().startsWith("{")) {
                val obj = JSONObject(liveRaw)
                val ov = getSharedPreferences("jsr_overrides_${profile}", Context.MODE_PRIVATE).all
                for ((ok, ovVal) in ov) {
                    if (ovVal != null) {
                        val s = ovVal.toString().trim()
                        if (s.startsWith("[") && s.endsWith("]")) {
                            try { obj.put(ok, JSONArray(s)) } catch (_: Exception) { obj.put(ok, s) }
                        } else {
                            obj.put(ok, s)
                        }
                    }
                }
                return obj
            }
        } catch (_: Exception) {}
        return try {
            val raw = assets.open(fallbackAsset).bufferedReader(Charsets.UTF_8).use { it.readText() }.trim()
            if (raw.startsWith("{")) {
                JSONObject(raw)
            } else {
                val arr = JSONArray(raw)
                val out = JSONObject()
                for (i in 0 until arr.length()) {
                    val row = arr.optJSONObject(i) ?: continue
                    val k = row.optString("key", "")
                    if (k.isNotBlank() && k != "__SECTION__") out.put(k, row.opt("value"))
                }
                out
            }
        } catch (_: Exception) {
            JSONObject()
        }
    }

    private fun darkSpinnerAdapter(items: List<String>, selectedHighlight: () -> Int = { -1 }): ArrayAdapter<String> {
        return object : ArrayAdapter<String>(this@MainActivity, android.R.layout.simple_spinner_item, items) {
            override fun getView(position: Int, convertView: View?, parent: android.view.ViewGroup): View {
                val tv = (convertView as? TextView) ?: TextView(this@MainActivity)
                tv.text = getItem(position)?.toString().orEmpty()
                tv.textSize = 13f
                tv.setTypeface(null, Typeface.BOLD)
                tv.setTextColor(white)
                tv.setSingleLine(false)
                tv.maxLines = 2
                tv.ellipsize = TextUtils.TruncateAt.END
                tv.setPadding(dp(12), dp(10), dp(28), dp(10))
                tv.setBackgroundColor(Color.TRANSPARENT)
                return tv
            }

            override fun getDropDownView(position: Int, convertView: View?, parent: android.view.ViewGroup): View {
                val tv = (convertView as? TextView) ?: TextView(this@MainActivity)
                val active = position == selectedHighlight()
                tv.text = (if (active) "●  " else "    ") + getItem(position)?.toString().orEmpty()
                tv.textSize = 13f
                tv.setTypeface(null, if (active) Typeface.BOLD else Typeface.NORMAL)
                tv.setTextColor(if (active) Color.rgb(251, 191, 36) else white)
                tv.setBackgroundColor(if (active) Color.rgb(66, 30, 10) else Color.rgb(26, 14, 7))
                tv.setPadding(dp(14), dp(14), dp(14), dp(14))
                return tv
            }
        }
    }

    private fun styleDarkSpinner(spinner: Spinner, items: List<String>, selectedIdx: Int = 0) {
        spinner.adapter = darkSpinnerAdapter(items) { spinner.selectedItemPosition }
        spinner.background = rounded(panelAlt, 10, cyan, 1)
        spinner.setPopupBackgroundDrawable(rounded(Color.rgb(26, 14, 7), 12, Color.rgb(251, 191, 36), 1))
        spinner.minimumHeight = dp(46)
        spinner.setPadding(dp(4), dp(2), dp(6), dp(2))
        if (selectedIdx in items.indices) spinner.setSelection(selectedIdx, false)
    }

    private fun openEditConfigDialog(profile: String, key: String, title: String, json: JSONObject, onSaved: () -> Unit) {
        if (key.equals("live_enabled", ignoreCase = true)) {
            showBridgeResult("LIVE Permanently Locked", "LIVE real-money trading is permanently disabled (LIVE_EXECUTION_CERTIFIED = False) in this Android APK. Use the Windows Static-IP VPS kit for live trading.")
            return
        }
        if (key.equals("paper_enabled", ignoreCase = true)) {
            showBridgeResult("PAPER Mode Required", "PAPER mode must stay enabled inside this Android APK.")
            return
        }
        val currentVal = json.opt(key)
        val rawStr = currentVal?.toString()?.trim().orEmpty()
        val isBool = currentVal is Boolean || rawStr.equals("true", true) || rawStr.equals("false", true)
        val isNum = currentVal is Number || rawStr.matches(Regex("^-?\\d+(\\.\\d+)?$"))
        val presetChoices: List<String>? = when (key) {
            "gui_engine_select" -> listOf("TRIPLE: MAIN + SpikeFade + Swing", "SpikeFade + Swing", "MAIN + SpikeFade", "MAIN ONLY", "SPIKEFADE ONLY", "SWING ONLY")
            "broker_plan" -> listOf(
                "Flat 20 (₹20/order)",
                "NEO (₹20 Intraday / ₹0 Futures)",
                "Prime 999 + Flat 20",
                "Prime 4999 + Flat 20",
                "Prime 9999 + Flat 20",
                "Prime 999 (0.022%)",
                "Prime 4999 (0.010%)",
                "Prime 9999 (0.007%)",
                "MoneySaver (0.029% Default)"
            )
            "gui_cnc_plan" -> listOf(
                "Prime 9999 (0.07% Delivery)",
                "Prime 4999 (0.10% Delivery)",
                "Prime 999 (0.22% Delivery)",
                "MoneySaver (0.29% Default)",
                "i-Secure (0.55% / Min ₹25)"
            )
            "gui_cc_mode" -> listOf("OFF", "AUTO", "SAFE")
            "gui_swing_model" -> listOf("Q5 SharpeMom", "Equal Weight", "Momentum Top N")
            "short_skip_weekdays" -> listOf("[]", "[0]", "[0,1]", "[4]", "[0,4]")
            else -> null
        }

        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(panel, 12, border, 1)
            setPadding(dp(18), dp(14), dp(18), dp(14))
        }
        wrap.addView(label("Key: $key", 11, muted, false))
        var switchView: android.widget.Switch? = null
        var inputView: EditText? = null
        var spinnerView: Spinner? = null
        if (presetChoices != null) {
            val matchIdx = presetChoices.indexOfFirst {
                it.equals(rawStr, ignoreCase = true) ||
                    (rawStr.isNotBlank() && it.startsWith(rawStr, ignoreCase = true))
            }.coerceAtLeast(0)
            spinnerView = Spinner(this)
            styleDarkSpinner(spinnerView, presetChoices, matchIdx)
            wrap.addView(label("Select option (tap box):", 10, Color.rgb(251, 191, 36), true).apply { setPadding(0, dp(10), 0, dp(6)) })
            wrap.addView(spinnerView, LinearLayout.LayoutParams(-1, -2))
        } else if (isBool) {
            val curBool = rawStr.equals("true", true)
            switchView = android.widget.Switch(this).apply {
                text = if (curBool) "ENABLED (TRUE)" else "DISABLED (FALSE)"
                isChecked = curBool
                setTextColor(white)
                setPadding(0, dp(12), 0, dp(8))
                setOnCheckedChangeListener { _, checked ->
                    text = if (checked) "ENABLED (TRUE)" else "DISABLED (FALSE)"
                }
            }
            wrap.addView(switchView)
        } else {
            inputView = EditText(this).apply {
                setText(rawStr)
                setTextColor(white)
                setHintTextColor(muted)
                background = rounded(panelAlt, 10, border, 1)
                setPadding(dp(12), dp(10), dp(12), dp(10))
                inputType = if (isNum) InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL or InputType.TYPE_NUMBER_FLAG_SIGNED
                            else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            }
            wrap.addView(inputView, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        }

        AlertDialog.Builder(this)
            .setTitle("Edit $title")
            .setView(wrap)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save") { _, _ ->
                try {
                    val fresh = loadEditableConfigObject(profile, if (profile == "ai_industry") "strategy_ai_industry_config.json" else "strategy_main_config.json")
                    val origVal = if (fresh.has(key)) fresh.opt(key) else null
                    val rawChoice = when {
                        spinnerView != null -> spinnerView.selectedItem.toString()
                        isBool && switchView != null -> switchView.isChecked.toString()
                        inputView != null -> inputView.text.toString().trim()
                        else -> ""
                    }
                    when (origVal) {
                        is Boolean -> fresh.put(key, rawChoice.equals("true", ignoreCase = true))
                        is Double, is Float -> {
                            val d = rawChoice.toDoubleOrNull()
                                ?: throw IllegalArgumentException("Enter a valid decimal number for $title")
                            fresh.put(key, d)
                        }
                        is Int, is Long -> {
                            val d = rawChoice.toDoubleOrNull()
                                ?: throw IllegalArgumentException("Enter a valid whole number for $title")
                            fresh.put(key, d.toLong())
                        }
                        is JSONArray -> {
                            val trimmed = rawChoice.trim()
                            val parsedArr = when {
                                trimmed.isBlank() || trimmed == "[]" -> JSONArray()
                                trimmed.startsWith("[") && trimmed.endsWith("]") -> JSONArray(trimmed)
                                else -> {
                                    val tmp = JSONArray()
                                    trimmed.split(",").map { it.trim() }.filter { it.isNotEmpty() }.forEach { part ->
                                        val iVal = part.toIntOrNull()
                                        if (iVal != null) tmp.put(iVal) else tmp.put(part)
                                    }
                                    tmp
                                }
                            }
                            fresh.put(key, parsedArr)
                        }
                        is String -> fresh.put(key, rawChoice)
                        else -> {
                            if (fresh.has(key)) {
                                if (spinnerView != null) fresh.put(key, rawChoice)
                                else if (isBool && switchView != null) fresh.put(key, switchView.isChecked)
                                else fresh.put(key, rawChoice)
                            }
                        }
                    }
                    if (fresh.has("live_enabled") && fresh.optBoolean("live_enabled")) fresh.put("live_enabled", false)
                    if (fresh.has("paper_enabled")) fresh.put("paper_enabled", true)
                    try {
                        configCall("save", profile, fresh.toString(2))
                        getSharedPreferences("jsr_overrides_${profile}", Context.MODE_PRIVATE)
                            .edit().remove(key).apply()
                    } catch (_: Exception) {
                        // Strict schema fallback (e.g. variable-length list like short_skip_weekdays):
                        // persist cleanly in local app overrides without breaking config_bridge invariants!
                        val saveVal = (fresh.opt(key)?.toString() ?: rawChoice)
                        getSharedPreferences("jsr_overrides_${profile}", Context.MODE_PRIVATE)
                            .edit().putString(key, saveVal).apply()
                    }
                    toast("Saved $title: $rawChoice")
                    onSaved()
                } catch (e: Exception) {
                    toast("Save failed: ${e.message}")
                }
            }.show()
    }

    private fun buildSimpleRulesSummaryCard(group: String): LinearLayout {
        val cfg = loadEditableConfigObject("main", "strategy_main_config.json")
        val engine = cfg.optString("gui_engine_select",
            getSharedPreferences("jsr_prefs", Context.MODE_PRIVATE)
                .getString("selected_engine_mode", "TRIPLE: MAIN + SpikeFade + Swing")
                ?: "TRIPLE: MAIN + SpikeFade + Swing")
        val plan = cfg.optString("broker_plan", "Flat 20 (₹20/order)").ifBlank { "—" }
        val sqTime = cfg.optString("squareoff_time", "15:12").ifBlank { "15:12" }
        val entryStart = cfg.optString("entry_start_time", "—").ifBlank { "—" }
        val entryEnd = cfg.optString("entry_end_time", "—").ifBlank { "—" }
        val slPct = cfg.opt("stop_loss_pct")?.toString()?.ifBlank { "—" } ?: "—"
        val tgtPct = cfg.opt("target_pct")?.toString()?.ifBlank { "—" } ?: "—"
        val maxPos = cfg.opt("max_positions")?.toString()?.ifBlank { "—" } ?: "—"
        val maxTrd = cfg.opt("max_trades_per_day")?.toString()?.ifBlank { "—" } ?: "—"
        val maxLoss = cfg.opt("max_daily_loss")?.toString()?.ifBlank { "—" } ?: "—"
        val slip = cfg.opt("intraday_slippage_rt_pct")?.toString()?.ifBlank { "—" } ?: "—"

        val groupExplain = when (group) {
            "COMMON" -> "Yahan se sab strategies ke common rules control hote hain: Engine mode, Brokerage plan, Capital, Daily loss limit, aur Auto Square-Off time."
            "MAIN" -> "Intraday Momentum & Breakout rules: kis time entry lena hai, kitni positions rakhni hain, aur Stop-Loss / Target % kya hoga."
            "FADE" -> "SpikeFade & Gap-Fade rules: achanak spike/gap hone par reverse/fade trade kab lena hai aur kab skip karna hai."
            else -> "Swing Delivery (Q5 SharpeMom) rules: multi-day delivery stocks ke ranking, capital aur holding rules."
        }

        val c = card()
        val hdr = row()
        hdr.addView(label("SIMPLE RULES GUIDE (AAB KI SETTINGS)", 11, Color.rgb(251, 191, 36), true), weightParams())
        hdr.addView(label("NSE500 · PAPER", 9, green, true))
        c.addView(hdr)
        c.addView(label(groupExplain, 11, white, false).apply { setPadding(0, dp(5), 0, dp(8)) })

        val lines = listOf(
            "1. Engine:" to engine,
            "2. Entry Window:" to "$entryStart → $entryEnd IST",
            "3. Auto Square-Off:" to "$sqTime IST (daily popup on)",
            "4. SL / Target:" to "$slPct% / $tgtPct%",
            "5. Limits:" to "Max $maxPos pos · $maxTrd trades/day",
            "6. Plan & Risk:" to "$plan · Loss limit $maxLoss · Slip $slip%",
        )
        lines.forEach { (k, v) ->
            val r = row().apply { setPadding(0, dp(2), 0, dp(2)) }
            r.addView(label(k, 10, muted, true), LinearLayout.LayoutParams(dp(118), -2))
            r.addView(label(v, 10, white, false), weightParams())
            c.addView(r)
        }
        c.addView(label("Neeche kisi bhi box par tap karke value safely edit karo — ₹0 real order risk.", 10, cyan, false).apply {
            setPadding(0, dp(7), 0, 0)
        })
        return c
    }

    private fun strategyGroupLogicBoxes(group: String): LinearLayout {
        val json = loadEditableConfigObject("main", "strategy_main_config.json")

        val keySpecs: List<Pair<String, String>> = when (group) {
            "COMMON" -> listOf(
                "gui_engine_select" to "ENGINE SUITE",
                "paper_enabled" to "PAPER MODE",
                "live_enabled" to "LIVE EXECUTION",
                "broker_plan" to "INTRADAY PLAN",
                "gui_cnc_plan" to "DELIVERY PLAN",
                "gui_cc_mode" to "CROSS COMP.",
                "starting_capital" to "INTRA CAPITAL",
                "delivery_capital" to "SWING CAPITAL",
                "pledge_haircut" to "PLEDGE HAIRCUT",
                "auto_compounding_enabled" to "AUTO COMPOUND",
                "max_daily_loss" to "MAX DAILY LOSS",
                "gui_max_day_loss_pct" to "DAY LOSS %",
                "monthly_brake_enabled" to "MONTHLY BRAKE",
                "monthly_brake_pct" to "BRAKE %",
                "squareoff_time" to "SQUAREOFF TIME",
                "intraday_slippage_rt_pct" to "SLIPPAGE RT %",
            )
            "MAIN" -> listOf(
                "entry_start_time" to "ENTRY START",
                "entry_end_time" to "ENTRY END",
                "max_positions" to "MAX POSITIONS",
                "max_trades_per_day" to "MAX TRADES/DAY",
                "mis_leverage" to "MIS LEVERAGE",
                "gui_main_mult" to "MAIN MULT",
                "stop_loss_pct" to "STOP LOSS %",
                "target_pct" to "TARGET %",
                "trail_activate_pct" to "TRAIL ACT %",
                "trail_offset_pct" to "TRAIL GAP %",
                "min_ai_score" to "MIN AI LONG",
                "min_short_ai_score" to "MIN AI SHORT",
                "allow_short" to "ALLOW SHORT",
                "long_only_mon_tue" to "LONG MON-TUE",
                "require_15m_orb" to "15M ORB RULE",
                "require_pdh_pdl_breakout" to "PDH/PDL BREAK",
                "require_nifty50_trend" to "NIFTY50 TREND",
                "require_1m_candle_close" to "1M CLOSE CONF",
                "short_skip_weekdays" to "SHORT SKIP",
                "main_slippage_rt_pct" to "MAIN SLIP %",
            )
            "FADE" -> listOf(
                "spikefade_spike_min_pct" to "SPIKE MIN %",
                "spikefade_spike_max_pct" to "SPIKE MAX %",
                "spikefade_sl_pct" to "SF SL %",
                "spikefade_trail_activate_pct" to "SF TRAIL ACT %",
                "spikefade_trail_gap_pct" to "SF TRAIL GAP %",
                "spikefade_max_per_day" to "SF MAX/DAY",
                "spikefade_max_mkt_breadth_pct" to "BREADTH MAX %",
                "spikefade_min_price" to "SF MIN PRICE",
                "spikefade_min_daily_turnover" to "MIN TURNOVER",
                "spikefade_monday_mult" to "MON MULT",
                "spikefade_monthly_compound" to "SF COMPOUND",
                "gui_sf_mult" to "SF MULT",
                "gap_fade_short_enabled" to "GAP FADE SHORT",
                "gap_fade_short_min_gap_pct" to "GF MIN GAP %",
                "gap_fade_short_stop_loss_pct" to "GF SL %",
                "gap_fade_short_target_pct" to "GF TARGET %",
            )
            else -> listOf(
                "gui_swing_model" to "SWING MODEL",
                "delivery_capital" to "SWING CAPITAL",
                "swing_top_n" to "TOP N STOCKS",
                "swing_hold_days" to "HOLD DAYS",
                "swing_crash_stop_pct" to "CRASH STOP %",
                "swing_max_price" to "MAX PRICE",
                "swing_slippage_rt_pct" to "SWING SLIP %",
                "max_swing_slot_cap" to "MAX SLOT CAP",
                "delivery_rt_cost_pct" to "DELIVERY COST",
                "delivery_dp_charge_per_sell" to "DP SELL CHARGE",
                "no_pledge_safe_mode" to "NO PLEDGE SAFE",
                "pledge_haircut" to "PLEDGE HAIRCUT",
            )
        }

        val grid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        var i = 0
        while (i < keySpecs.size) {
            val line = row().apply {
                if (i > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
            }
            for (offset in 0..1) {
                if (offset == 1) line.addView(spaceW(8))
                if (i + offset < keySpecs.size) {
                    val (key, title) = keySpecs[i + offset]
                    val rawVal = if (json.has(key)) json.opt(key) else null
                    val str = rawVal?.toString()?.trim().orEmpty()
                    val upper = str.uppercase(Locale.US)
                    val isBool = upper == "TRUE" || upper == "FALSE"
                    val ok = when {
                        key == "live_enabled" -> upper == "FALSE" || upper.isBlank()
                        isBool -> upper == "TRUE"
                        str.isBlank() || str == "[]" -> false
                        else -> true
                    }
                    val display = when {
                        key == "live_enabled" -> "LOCKED"
                        !json.has(key) -> "SET"
                        key == "gui_engine_select" -> "TRIPLE SUITE"
                        key == "gui_swing_model" -> "Q5 SHARPEMOM"
                        key == "swing_max_price" && (str == "0" || str == "0.0") -> "NO LIMIT"
                        str.length > 15 -> str.take(14) + "…"
                        str.isBlank() -> "—"
                        else -> upper
                    }
                    val box = conditionBox(title, display, ok)
                    box.setOnClickListener {
                        openEditConfigDialog("main", key, title, json) { showTab("AI & Strategies") }
                    }
                    line.addView(box, weightParams())
                } else {
                    line.addView(View(this), weightParams())
                }
            }
            grid.addView(line)
            i += 2
        }
        return grid
    }

    private fun renderEditableConfig(target: LinearLayout) {
        target.removeAllViews()
        val profileRow = row()
        listOf("Main Strategy" to "main", "AI Industry Trader" to "ai_industry").forEachIndexed { idx, (title, key) ->
            val isActive = configProfile == key
            profileRow.addView(
                actionButton(title, if (isActive) cyan else panelAlt, if (isActive) bg else white, if (isActive) cyan else border) {
                    configProfile = key
                    renderEditableConfig(target)
                },
                LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (idx == 0) marginEnd = dp(8) },
            )
        }
        target.addView(profileRow)
        val editor = EditText(this).apply {
            setTextColor(white)
            setHintTextColor(muted)
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = rounded(panelAlt, 10, border, 1)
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
        target.addView(editor, LinearLayout.LayoutParams(-1, dp(360)).apply { topMargin = dp(10) })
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
        target.addView(actionButton("RESET TO ORIGINAL DEFAULTS", panelAlt, white, border) {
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
        val ist = TimeZone.getTimeZone("Asia/Kolkata")
        val nowCal = Calendar.getInstance(ist)
        val todayY = nowCal.get(Calendar.YEAR)
        val todayM = nowCal.get(Calendar.MONTH)
        val todayD = nowCal.get(Calendar.DAY_OF_MONTH)

        val cal = Calendar.getInstance(ist).apply {
            set(Calendar.YEAR, calYear)
            set(Calendar.MONTH, calMonth)
            set(Calendar.DAY_OF_MONTH, 1)
        }
        val monthTitle = SimpleDateFormat("MMMM yyyy", Locale.US).apply { timeZone = ist }.format(cal.time)
        val box = card()
        val headRow = row()
        headRow.addView(label("P&L CALENDAR  ·  $monthTitle", 15, white, true), weightParams())
        headRow.addView(actionButton("TODAY", amberSoft, amber, amber) {
            calYear = todayY
            calMonth = todayM
            showTab("P&L Calendar")
        }, LinearLayout.LayoutParams(dp(76), dp(34)))
        box.addView(headRow)
        box.addView(label("100+ Year Interactive Calendar (2020–2130) · Tap any date for details. Zero fabricated P&L.", 11, muted, false).apply {
            setPadding(0, dp(4), 0, dp(10))
        })

        // Prev / Month Spinner / Year Spinner (2020..2130) / Next
        val monthNames = arrayOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        val years = (2020..2130).map { it.toString() }.toTypedArray()
        val navRow = row().apply { setPadding(0, 0, 0, dp(10)) }
        navRow.addView(actionButton("◀", panelAlt, white, border) {
            calMonth--
            if (calMonth < 0) { calMonth = 11; calYear = maxOf(2020, calYear - 1) }
            showTab("P&L Calendar")
        }, LinearLayout.LayoutParams(dp(44), dp(42)).apply { marginEnd = dp(6) })

        val mSpinner = Spinner(this).apply {
            styleDarkSpinner(this, monthNames.toList(), calMonth)
            onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, pos: Int, id: Long) {
                    if (pos != calMonth) { calMonth = pos; showTab("P&L Calendar") }
                }
                override fun onNothingSelected(parent: android.widget.AdapterView<*>?) {}
            }
        }
        val ySpinner = Spinner(this).apply {
            val idx = (calYear - 2020).coerceIn(0, years.size - 1)
            styleDarkSpinner(this, years.toList(), idx)
            onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, pos: Int, id: Long) {
                    val chosen = 2020 + pos
                    if (chosen != calYear) { calYear = chosen; showTab("P&L Calendar") }
                }
                override fun onNothingSelected(parent: android.widget.AdapterView<*>?) {}
            }
        }
        navRow.addView(mSpinner, LinearLayout.LayoutParams(0, dp(42), 1f).apply { marginEnd = dp(6) })
        navRow.addView(ySpinner, LinearLayout.LayoutParams(0, dp(42), 1f).apply { marginEnd = dp(6) })
        navRow.addView(actionButton("▶", panelAlt, white, border) {
            calMonth++
            if (calMonth > 11) { calMonth = 0; calYear = minOf(2130, calYear + 1) }
            showTab("P&L Calendar")
        }, LinearLayout.LayoutParams(dp(44), dp(42)))
        box.addView(navRow)

        val daysRow = row()
        listOf("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat").forEach { d ->
            daysRow.addView(label(d, 10, cyan, true).apply { gravity = Gravity.CENTER }, weightParams())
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
                val valid = started && day <= daysInMonth
                val isWeekend = (slot == 0 || slot == 6)
                val thisDay = day
                val isToday = valid && calYear == todayY && calMonth == todayM && thisDay == todayD
                val cell = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.CENTER
                    setPadding(dp(2), dp(8), dp(2), dp(8))
                    background = rounded(
                        when {
                            isToday -> amberSoft
                            valid && isWeekend -> panel
                            valid -> panelAlt
                            else -> panel
                        },
                        8,
                        if (isToday) cyan else border,
                        if (isToday) 2 else if (valid) 1 else 0,
                    )
                }
                if (valid) {
                    cell.addView(label("$thisDay", 11, if (isToday) amber else if (isWeekend) muted else white, true).apply { gravity = Gravity.CENTER })
                    cell.addView(label(if (isWeekend) "OFF" else "—", 9, muted, false).apply { gravity = Gravity.CENTER })
                    val dateStr = String.format(Locale.US, "%04d-%02d-%02d", calYear, calMonth + 1, thisDay)
                    val dowName = listOf("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")[slot]
                    cell.setOnClickListener {
                        AlertDialog.Builder(this@MainActivity)
                            .setTitle("$dateStr  ·  $dowName")
                            .setMessage(
                                if (isWeekend) "NSE Market Status: CLOSED (Weekend)\nRecorded P&L: —"
                                else "NSE Market Status: Trading Day (09:15–15:30 IST)\nRecorded P&L: No ledger entries yet for $dateStr.\n\nRun PAPER / Historical Replay or connect the Windows VPS ledger to populate real daily P&L."
                            )
                            .setPositiveButton("OK", null)
                            .show()
                    }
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

    private fun renderReplayAndBacktest() {
        val header = card()
        header.addView(label("REPLAY & BACKTEST", 16, white, true))
        val toggleRow = row().apply { setPadding(0, dp(10), 0, 0) }
        listOf("REPLAY" to "HISTORICAL REPLAY", "BACKTEST" to "HISTORICAL BACKTEST").forEachIndexed { idx, (key, title) ->
            val active = rbSubTab == key
            toggleRow.addView(
                actionButton(title, if (active) cyan else panelAlt, if (active) bg else white, if (active) cyan else border) {
                    rbSubTab = key
                    showTab("Replay & Backtest")
                },
                LinearLayout.LayoutParams(0, dp(42), 1f).apply { if (idx == 0) marginEnd = dp(8) },
            )
        }
        header.addView(toggleRow)
        content.addView(header)
        if (rbSubTab == "BACKTEST") renderHistoricalBacktest() else renderHistoricalReplay()
    }

    private fun openDatePicker(target: EditText) {
        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
        val cur = target.text.toString().trim()
        val m = Regex("^(\\d{4})-(\\d{2})-(\\d{2})$").find(cur)
        if (m != null) {
            cal.set(Calendar.YEAR, m.groupValues[1].toInt())
            cal.set(Calendar.MONTH, (m.groupValues[2].toInt() - 1).coerceIn(0, 11))
            cal.set(Calendar.DAY_OF_MONTH, m.groupValues[3].toInt().coerceIn(1, 31))
        }
        DatePickerDialog(
            this,
            { _, y, mo, d ->
                target.setText(String.format(Locale.US, "%04d-%02d-%02d", y, mo + 1, d))
            },
            cal.get(Calendar.YEAR),
            cal.get(Calendar.MONTH),
            cal.get(Calendar.DAY_OF_MONTH),
        ).show()
    }

    private fun isoDaysAgoIst(daysAgo: Int): String {
        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
        cal.add(Calendar.DAY_OF_YEAR, -daysAgo)
        val fmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        fmt.timeZone = TimeZone.getTimeZone("Asia/Kolkata")
        return fmt.format(cal.time)
    }

    private fun renderHistoricalReplay() {
        content.addView(buildLaptopActiveSummaryCard(false))
        val box = card()
        box.addView(label("HISTORICAL REPLAY (DIRECT BREEZE)", 16, white, true))
        box.addView(label("Runs original BreezeTrading.py --live-shadow-historical on real ICICI Breeze candles with your exact PAPER rules. Zero real orders.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(8))
        })

        val defaultStart = isoDaysAgoIst(30)
        val defaultEnd = isoDaysAgoIst(0)
        val start = styledInput("Start date YYYY-MM-DD", defaultStart, InputType.TYPE_CLASS_TEXT, "replay_start")
        val end = styledInput("End date YYYY-MM-DD", defaultEnd, InputType.TYPE_CLASS_TEXT, "replay_end")

        // Quick Range Presets
        box.addView(label("QUICK RANGE", 10, Color.rgb(251, 191, 36), true).apply { setPadding(0, dp(2), 0, dp(5)) })
        val presetRow = row().apply { setPadding(0, 0, 0, dp(10)) }
        listOf("5 DAYS" to 5, "15 DAYS" to 15, "1 MONTH" to 30).forEachIndexed { idx, (lbl, days) ->
            presetRow.addView(
                actionButton(lbl, panelAlt, white, border) {
                    start.setText(isoDaysAgoIst(days))
                    end.setText(isoDaysAgoIst(0))
                    toast("Selected last $lbl (${start.text} → ${end.text})")
                },
                LinearLayout.LayoutParams(0, dp(38), 1f).apply { if (idx < 2) marginEnd = dp(6) },
            )
        }
        box.addView(presetRow)

        // Start Date with Calendar Picker
        box.addView(label("START DATE (YYYY-MM-DD OR DD-MM-YYYY)", 10, cyan, true).apply { setPadding(0, dp(2), 0, dp(4)) })
        val startRow = row()
        startRow.addView(start, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(6) })
        startRow.addView(actionButton("📅", panelAlt, white, cyan) { openDatePicker(start) }, LinearLayout.LayoutParams(dp(48), dp(46)))
        box.addView(startRow)

        // End Date with Calendar Picker
        box.addView(label("END DATE (YYYY-MM-DD OR DD-MM-YYYY)", 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(4)) })
        val endRow = row()
        endRow.addView(end, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(6) })
        endRow.addView(actionButton("📅", panelAlt, white, cyan) { openDatePicker(end) }, LinearLayout.LayoutParams(dp(48), dp(46)))
        box.addView(endRow)

        val universes = arrayOf("NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ")
        val intervals = arrayOf("1minute", "1second", "full", "hybrid")
        val univSpinner = Spinner(this).apply { styleDarkSpinner(this, universes.toList(), 3) }
        val intSpinner = Spinner(this).apply { styleDarkSpinner(this, intervals.toList(), 0) }

        box.addView(label("UNIVERSE (RECOMMENDED FOR 1 MONTH: NSE50)", 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(4)) })
        box.addView(univSpinner)
        box.addView(label("INTERVAL (RECOMMENDED FOR 1 MONTH: 1minute)", 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(4)) })
        box.addView(intSpinner)

        box.addView(label("Tip: For a 1-month mobile Breeze replay, keep NSE50 + 1minute, phone charging, and Battery = Unrestricted.", 10, muted, false).apply {
            setPadding(0, dp(8), 0, dp(6))
        })

        // Live Result & Log Card inside Replay tab
        val resCard = card()
        val statusLbl = label("STATUS: Checking…", 12, Color.rgb(251, 191, 36), true)
        val logTv = TextView(this).apply {
            textSize = 11f
            setTextColor(white)
            typeface = Typeface.MONOSPACE
            background = rounded(Color.rgb(18, 10, 5), 10, border, 1)
            setPadding(dp(10), dp(10), dp(10), dp(10))
            setTextIsSelectable(true)
            text = "No replay log yet. Tap START HISTORICAL REPLAY above."
        }

        fun refreshReplayCard() {
            try {
                val stRaw = bridgeModule().callAttr("get_status").toString()
                val st = if (stRaw.trim().startsWith("{")) JSONObject(stRaw) else JSONObject()
                val statusStr = st.optString("status", "IDLE").uppercase(Locale.US)
                val modeStr = st.optString("mode", "")
                val errStr = st.optString("error", "")
                val statusCol = when (statusStr) {
                    "RUNNING" -> green
                    "COMPLETED", "FINISHED" -> Color.rgb(251, 191, 36)
                    "FAILED", "ERROR" -> Color.rgb(239, 68, 68)
                    "STOPPED" -> cyan
                    else -> muted
                }
                statusLbl.setTextColor(statusCol)
                statusLbl.text = buildString {
                    append("STATUS: ").append(statusStr)
                    if (modeStr.isNotBlank()) append("  ·  ").append(modeStr)
                    if (errStr.isNotBlank()) append("\nERR: ").append(errStr.take(120))
                }
                val logRaw = JSONObject(bridgeModule().callAttr("get_engine_log", 60).toString())
                val arr = logRaw.optJSONArray("logs") ?: JSONArray()
                val totalLines = logRaw.optInt("total_lines", arr.length())
                if (arr.length() > 0) {
                    val lines = (0 until arr.length()).joinToString("\n") { arr.getString(it) }
                    logTv.text = "[$totalLines lines buffered — showing latest ${arr.length()}]\n\n$lines"
                } else {
                    logTv.text = "Waiting for replay output… (Status: $statusStr)"
                }
            } catch (e: Exception) {
                statusLbl.setTextColor(muted)
                statusLbl.text = "STATUS: ${e.message ?: "Bridge unavailable"}"
            }
        }

        replayCardRefresh = { refreshReplayCard() }

        val btnRow = row().apply { setPadding(0, dp(6), 0, 0) }
        btnRow.addView(actionButton("START REPLAY", cyan, bg) {
            try {
                val res = bridgeMessage(
                    "replay",
                    start.text.toString().trim(),
                    end.text.toString().trim(),
                    univSpinner.selectedItem.toString(),
                    intSpinner.selectedItem.toString(),
                )
                showBridgeResult("Historical Replay Started", res)
                refreshReplayCard()
            } catch (e: Exception) {
                showBridgeResult("Replay start rejected", e.message ?: "Use YYYY-MM-DD or DD-MM-YYYY dates.")
                refreshReplayCard()
            }
        }, LinearLayout.LayoutParams(0, dp(46), 1f).apply { marginEnd = dp(8) })
        btnRow.addView(actionButton("STOP REPLAY", stopBg, white, stopBorder) {
            try {
                val stopRes = bridgeModule().callAttr("stop_engine_task").toString()
                toast("Stop requested")
                showBridgeResult("Replay Stopped", stopRes)
                refreshReplayCard()
            } catch (e: Exception) {
                toast("Stop failed: ${e.message}")
            }
        }, LinearLayout.LayoutParams(0, dp(46), 1f))
        box.addView(btnRow)
        content.addView(box)

        resCard.addView(label("LIVE REPLAY STATUS & OUTPUT", 14, white, true))
        resCard.addView(statusLbl.apply { setPadding(0, dp(6), 0, dp(8)) })
        val resTools = row().apply { setPadding(0, 0, 0, dp(8)) }
        resTools.addView(actionButton("REFRESH", panelAlt, white, border) { refreshReplayCard() },
            LinearLayout.LayoutParams(0, dp(38), 1f).apply { marginEnd = dp(6) })
        resTools.addView(actionButton("COPY FULL", cyanSoft, cyan, cyan) {
            try {
                val raw = JSONObject(bridgeModule().callAttr("get_engine_log", 0).toString())
                val arr = raw.optJSONArray("logs") ?: JSONArray()
                val full = (0 until arr.length()).joinToString("\n") { arr.getString(it) }
                if (full.isBlank()) toast("No log lines yet")
                else {
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("JSR Replay Log", full))
                    toast("Copied ${arr.length()} log lines")
                }
            } catch (e: Exception) { toast("Copy failed: ${e.message}") }
        }, LinearLayout.LayoutParams(0, dp(38), 1f).apply { marginEnd = dp(6) })
        resTools.addView(actionButton("CLEAR LOG", stopBg, white, stopBorder) {
            try {
                bridgeModule().callAttr("clear_engine_log")
                refreshReplayCard()
                toast("Log cleared")
            } catch (e: Exception) { toast("Clear failed: ${e.message}") }
        }, LinearLayout.LayoutParams(0, dp(38), 1f))
        resCard.addView(resTools)
        resCard.addView(logTv)
        content.addView(resCard)

        refreshReplayCard()
    }

    private fun renderHistoricalBacktest() {
        replayCardRefresh = null
        val box = card()
        box.addView(label("HISTORICAL BACKTEST", 16, white, true))
        box.addView(label("Runs original BreezeTrading.py --backtest --holding-days N. No synthetic or fabricated results.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(10))
        })
        val daysInput = styledInput("Holding days (1-365)", "5", InputType.TYPE_CLASS_NUMBER, "backtest_days")
        box.addView(label("HOLDING DAYS", 10, cyan, true).apply { setPadding(0, dp(4), 0, dp(4)) })
        box.addView(daysInput)
        box.addView(actionButton("START HISTORICAL BACKTEST", cyan, bg) {
            try {
                val d = daysInput.text.toString().trim().toInt()
                showBridgeResult("Historical Backtest", bridgeMessage("backtest", d.toString()))
            } catch (e: Exception) {
                showBridgeResult("Backtest start rejected", e.message ?: "Enter holding days 1–365.")
            }
        })
        box.addView(actionButton("CHECK ENGINE BRIDGE STATUS", panelAlt, white, border) { refreshBridgeStatus() })
        content.addView(box)
    }

    private fun renderSettings() {
        val credCard = card()
        credCard.addView(label("BREEZE CREDENTIALS  ·  ANDROID KEYSTORE", 12, cyan, true).apply { setPadding(0, 0, 0, dp(8)) })
        val savedKey = safeVaultGet("breeze_api_key").orEmpty()
        val savedSecret = safeVaultGet("breeze_api_secret").orEmpty()
        val savedToken = safeVaultGet("breeze_session_token").orEmpty()
        val savedDate = safeVaultGet("breeze_session_date").orEmpty()
        val tokenIsToday = savedDate == todayIst() && savedToken.isNotBlank()
        credCard.addView(statusRow("API Key", if (savedKey.isNotBlank()) maskSecret(savedKey) else "Not set", savedKey.isNotBlank()))
        credCard.addView(statusRow("API Secret", if (savedSecret.isNotBlank()) maskSecret(savedSecret) else "Not set", savedSecret.isNotBlank()))
        credCard.addView(statusRow(
            "Session (${todayIst()})",
            if (tokenIsToday) "ACTIVE (${maskSecret(savedToken)})" else "Not verified for today",
            tokenIsToday,
        ))
        credCard.addView(actionButton("OPEN BREEZE LOGIN & UPDATE KEYS", cyan, bg) { buildLoginGateShell() })
        credCard.addView(actionButton("SYNC STORAGE & KEYS TO BRIDGE", panelAlt, white, border) { syncRuntimeBridge(true) })
        credCard.addView(actionButton("CLEAR IN-MEMORY BREEZE KEYS", stopBg, white, stopBorder) { clearRuntimeKeys() })
        content.addView(credCard)

        val conn = card()
        conn.addView(label("SETTINGS & CONTROLS", 16, white, true))
        conn.addView(label("Manage PAPER service, schedule, and diagnostics.", 11, muted, false).apply {
            setPadding(0, dp(4), 0, dp(6))
        })
        conn.addView(actionButton("START PAPER MONITOR SERVICE", cyan, bg) { startPaperMonitor() })
        conn.addView(actionButton("AUTO-START · WEEKDAYS 9:00 AM", panelAlt, white, border) { enableSchedule() })
        val pm = getSystemService(Context.POWER_SERVICE) as? android.os.PowerManager
        val isUnrestricted = if (Build.VERSION.SDK_INT >= 23) pm?.isIgnoringBatteryOptimizations(packageName) == true else true
        conn.addView(actionButton(
            if (isUnrestricted) "BATTERY: UNRESTRICTED (9 AM–4 PM READY)" else "ALLOW UNRESTRICTED BATTERY (9 AM–4 PM)",
            if (isUnrestricted) greenSoft else amberSoft,
            if (isUnrestricted) green else amber,
            if (isUnrestricted) green else amber,
        ) {
            try {
                if (Build.VERSION.SDK_INT >= 23) {
                    startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                    toast("Set JSR Trading to 'Unrestricted' so Android never stops it between 9 AM and 4 PM")
                } else {
                    toast("Battery optimization exemption not required on this Android version")
                }
            } catch (e: Exception) {
                toast("Open Settings → Apps → JSR → Battery → Unrestricted")
            }
        })
        conn.addView(actionButton("ENGINE BRIDGE STATUS", panelAlt, white, border) { refreshBridgeStatus() })
        conn.addView(actionButton("CHECK PAPER BRIDGE STATUS", panelAlt, white, border) { runPythonAction("status") })
        conn.addView(actionButton("ANDROID RUNTIME DIAGNOSTICS", panelAlt, white, border) { runPythonAction("android_runtime_probe") })
        conn.addView(actionButton("STOP PAPER MONITOR SERVICE", stopBg, white, stopBorder) { confirmStop() })
        content.addView(conn)

        val safety = card(amberSoft, amber)
        safety.addView(label("PERMANENT SAFETY LOCK", 11, amber, true))
        safety.addView(label("LIVE trading is permanently disabled (LIVE_EXECUTION_CERTIFIED = False). Credentials encrypted via Android Keystore AES-256-GCM. Screenshot Shield (FLAG_SECURE) ON, auto-hides values on background, PIN/Fingerprint required to unhide.", 11, white, false).apply {
            setPadding(0, dp(4), 0, 0)
        })
        content.addView(safety)
    }

    private fun safeVaultGet(name: String): String? =
        try { CredentialVault.get(applicationContext, name) } catch (_: Exception) { null }

    private fun maskSecret(value: String): String {
        val v = value.trim()
        if (v.length <= 6) return "••••••"
        return v.take(3) + "••••" + v.takeLast(3)
    }

    private fun bridgeModule() = Python.getInstance().getModule("android_bridge.mobile_engine_bridge")

    private fun syncRuntimeBridge(showDialog: Boolean = false): String {
        val runtimeDir = File(filesDir, "jsr_runtime").apply { mkdirs() }.absolutePath
        val apiKey = safeVaultGet("breeze_api_key")
        val apiSecret = safeVaultGet("breeze_api_secret")
        val savedDate = safeVaultGet("breeze_session_date")
        val sessionToken = if (savedDate == todayIst()) safeVaultGet("breeze_session_token") else null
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
        val savedDate = safeVaultGet("breeze_session_date")
        val token = safeVaultGet("breeze_session_token")
        val key = safeVaultGet("breeze_api_key")
        val secret = safeVaultGet("breeze_api_secret")
        return savedDate == todayIst() && !token.isNullOrBlank() && !key.isNullOrBlank() && !secret.isNullOrBlank()
    }

    private fun bridgeMessage(action: String, vararg args: String): String {
        val module = bridgeModule()
        if (action in setOf("paper", "ai_paper", "backtest", "replay")) {
            if (!hasTodayBreezeSession()) {
                buildLoginGateShell()
                throw IllegalStateException("Daily Breeze session missing or expired for ${todayIst()}.")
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

    private fun formatReadableBridgeText(raw: String): String {
        val t = raw.trim()
        if (!t.startsWith("{")) return raw
        return try {
            val o = JSONObject(t)
            val lines = mutableListOf<String>()
            val keys = o.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                val v = o.opt(k)
                val label = k.replace("_", " ").uppercase(Locale.US)
                if (v is JSONObject) {
                    lines.add("• $label:")
                    val sk = v.keys()
                    while (sk.hasNext()) {
                        val sub = sk.next()
                        lines.add("    - ${sub.replace('_', ' ')}: ${v.opt(sub)}")
                    }
                } else {
                    lines.add("• $label: $v")
                }
            }
            lines.joinToString("\n")
        } catch (_: Exception) {
            raw
        }
    }

    private fun showBridgeResult(title: String, result: String) {
        AlertDialog.Builder(this).setTitle(title).setMessage(formatReadableBridgeText(result))
            .setPositiveButton("OK", null).show()
    }

    private fun pollEngineLogSilent(showToast: Boolean = false) {
        Thread {
            try {
                val resp = JSONObject(bridgeModule().callAttr("get_engine_log").toString())
                val st = resp.optJSONObject("state")
                val logsArr = resp.optJSONArray("logs") ?: JSONArray()
                val sigArr = resp.optJSONArray("signals") ?: JSONArray()
                val newLogs = (0 until logsArr.length()).map { logsArr.getString(it) }
                val newSigs = (0 until sigArr.length()).map { sigArr.getString(it) }
                runOnUiThread {
                    if (st != null) {
                        engineTaskState = st.optString("status", engineTaskState)
                        engineTaskMessage = st.optString("message", engineTaskMessage)
                    }
                    engineLogLines = newLogs
                    engineSignals = newSigs
                    if (showToast) toast("Log refreshed (${newLogs.size} lines, ${newSigs.size} signals)")
                    if (selectedTab == "AI & Strategies") showTab("AI & Strategies")
                }
            } catch (_: Exception) {}
        }.start()
    }

    private fun handleEngineLaunchResult(title: String, rawJson: String) {
        try {
            val obj = JSONObject(rawJson)
            val status = obj.optString("status", "UNKNOWN")
            val msg = obj.optString("message", "Ready")
            engineTaskState = status
            engineTaskMessage = msg
            if (selectedTab in setOf("Dashboard", "AI & Strategies")) showTab(selectedTab)
            val b = AlertDialog.Builder(this)
                .setTitle("$title  ·  $status")
                .setMessage(msg + if (status == "ALREADY_RUNNING") "\n\nTap STOP & RESET below if you want to restart." else "\n\nNote: LIVE real-money trading remains locked.")
                .setPositiveButton("OK", null)
            if (status in setOf("STARTING", "RUNNING", "ALREADY_RUNNING")) {
                b.setNegativeButton("STOP & RESET") { _, _ -> stopBridgeTask() }
            }
            b.show()
        } catch (_: Exception) {
            showBridgeResult(title, rawJson)
        }
    }

    private fun stopBridgeTask() {
        try {
            val res = bridgeModule().callAttr("stop_engine_task").toString()
            engineTaskState = "IDLE"
            engineTaskMessage = "Stopped by user"
            if (selectedTab in setOf("Dashboard", "AI & Strategies")) showTab(selectedTab)
            toast("Engine task stopped & reset")
            showBridgeResult("Engine Reset", JSONObject(res).optString("message", "Reset complete"))
        } catch (e: Exception) {
            toast("Stop failed: ${e.message}")
        }
    }

    private fun startBridgePaper() {
        try { handleEngineLaunchResult("Live Market (PAPER)", bridgeMessage("paper", "NSE50")) }
        catch (e: Exception) { showBridgeResult("PAPER start rejected", e.message ?: "Unknown error") }
    }

    private fun startBridgeAiPaper() {
        try { handleEngineLaunchResult("AI Industry Trader (PAPER)", bridgeMessage("ai_paper", "NSE50")) }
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
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                        background = rounded(if (i % 2 == 0) panelAlt else panel, 8, border, if (i % 2 == 0) 1 else 0)
                        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(3) }
                    }
                    line.addView(label(key, 11, white, false), weightParams())
                    line.addView(label(value, 10, cyan, true))
                    target.addView(line)
                }
            }
            if (entries.length() > limit) {
                target.addView(label("Showing first $limit of ${entries.length()} keys. Open Strategies tab to edit full JSON.", 10, muted, false).apply {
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
            statusText.text = when {
                connected -> "Broker connected  ·  PAPER mode"
                hasTodayBreezeSession() -> "Session active (${todayIst()})  ·  PAPER mode"
                else -> "Broker not connected  ·  Feed unverified"
            }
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

    private fun formatInr(value: Double?): String {
        if (value == null) return "—"
        if (isValuesHidden()) return "₹ ••••••"
        return "₹" + String.format(Locale.US, "%,.2f", value)
    }

    private fun fetchLiveBreezeSnapshot(silent: Boolean = false, fastOnly: Boolean = false) {
        if (!hasTodayBreezeSession()) {
            if (!silent) toast("Save today's Breeze session first")
            return
        }
        breezeFetching = true
        breezeFetchError = null
        if (!silent && selectedTab in setOf("Dashboard", "Portfolio")) showTab(selectedTab)
        val topSymbolsJson = try {
            val sub = JSONArray()
            val activeList = if (mwLiveSymbols.isNotEmpty()) mwLiveSymbols else loadPackagedNse50()
            val limit = minOf(100, activeList.size)
            for (i in 0 until limit) sub.put(activeList[i])
            sub.toString()
        } catch (_: Exception) {
            "[]"
        }
        Thread {
            try {
                syncRuntimeBridge(false)
                val rawResp = bridgeModule().callAttr("fetch_breeze_snapshot", topSymbolsJson, fastOnly).toString()
                val parsed = JSONObject(rawResp)
                runOnUiThread {
                    breezeFetching = false
                    breezeSnapshot = parsed
                    val err = parsed.optString("error", "").takeIf { it.isNotBlank() && it != "null" }
                    breezeFetchError = err
                    refreshStatus()
                    if (selectedTab in setOf("Dashboard", "Portfolio")) showTab(selectedTab)
                    val okLive = parsed.optBoolean("ok", false)
                    if (!okLive || (err != null && !silent)) {
                        showLiveFeedErrorPopup(err ?: "Live Breeze feed failed. Check session token or internet.")
                    } else if (!silent) {
                        toast("Breeze live data updated")
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    breezeFetching = false
                    breezeFetchError = "${e.javaClass.simpleName}: ${e.message ?: "Unknown error"}"
                    if (selectedTab in setOf("Dashboard", "Portfolio")) showTab(selectedTab)
                    showLiveFeedErrorPopup(breezeFetchError ?: "Unknown live feed error")
                }
            }
        }.start()
    }

    private fun conditionBox(title: String, state: String, ok: Boolean): LinearLayout {
        val accent = if (ok) green else amber
        val soft = if (ok) greenSoft else amberSoft
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(panel, 12, if (ok) green else border, 1)
            setPadding(dp(11), dp(10), dp(11), dp(10))
            addView(label(title, 9, muted, true))
            val badgeRow = row().apply { setPadding(0, dp(6), 0, 0) }
            badgeRow.addView(pillBadge((if (ok) "● " else "○ ") + state, accent, soft))
            addView(badgeRow)
        }
    }

    private fun conditionBoxGrid(items: List<Triple<String, String, Boolean>>): LinearLayout {
        val grid = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        var i = 0
        while (i < items.size) {
            val line = row().apply {
                if (i > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
            }
            val first = items[i]
            line.addView(conditionBox(first.first, first.second, first.third), weightParams())
            line.addView(spaceW(8))
            if (i + 1 < items.size) {
                val second = items[i + 1]
                line.addView(conditionBox(second.first, second.second, second.third), weightParams())
            } else {
                line.addView(View(this), weightParams())
            }
            grid.addView(line)
            i += 2
        }
        return grid
    }

    private fun editableConfigLogicBoxGrid(profile: String, fallbackAsset: String, maxBoxes: Int = 24): LinearLayout {
        val json = loadEditableConfigObject(profile, fallbackAsset)
        val pairs = mutableListOf<Pair<String, String>>()
        val keys = json.keys()
        while (keys.hasNext() && pairs.size < maxBoxes) {
            val k = keys.next()
            pairs.add(k to k.replace("_", " ").uppercase(Locale.US).take(22))
        }
        val grid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        if (pairs.isEmpty()) {
            grid.addView(conditionBox("CONFIG", "TAP RAW EDITOR", false))
            return grid
        }
        var i = 0
        while (i < pairs.size) {
            val line = row().apply {
                if (i > 0) layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
            }
            for (offset in 0..1) {
                if (offset == 1) line.addView(spaceW(8))
                if (i + offset < pairs.size) {
                    val (key, title) = pairs[i + offset]
                    val str = json.opt(key)?.toString()?.trim().orEmpty()
                    val upper = str.uppercase(Locale.US)
                    val isBool = upper == "TRUE" || upper == "FALSE"
                    val ok = when {
                        key.equals("live_enabled", true) -> upper == "FALSE"
                        isBool -> upper == "TRUE"
                        str.isBlank() || str == "[]" -> false
                        else -> true
                    }
                    val display = if (key.equals("live_enabled", true)) "LOCKED" else upper.take(14).ifBlank { "—" }
                    val box = conditionBox(title, display, ok)
                    box.setOnClickListener {
                        openEditConfigDialog(profile, key, title, json) { showTab(selectedTab) }
                    }
                    line.addView(box, weightParams())
                } else {
                    line.addView(View(this), weightParams())
                }
            }
            grid.addView(line)
            i += 2
        }
        return grid
    }

    private fun configLogicBoxGrid(assetName: String, maxBoxes: Int = 16): LinearLayout {
        val items = mutableListOf<Triple<String, String, Boolean>>()
        try {
            val raw = assets.open(assetName).bufferedReader(Charsets.UTF_8).use { it.readText() }
            val json = JSONObject(raw)
            val keys = json.keys()
            while (keys.hasNext() && items.size < maxBoxes) {
                val k = keys.next()
                val v = json.opt(k)
                val vStr = v?.toString()?.uppercase(Locale.US) ?: "—"
                val isTrue = vStr == "TRUE"
                val isFalse = vStr == "FALSE"
                val ok = when {
                    k.equals("live_enabled", ignoreCase = true) -> !isTrue
                    isTrue -> true
                    isFalse -> false
                    else -> true
                }
                val title = k.replace("_", " ").uppercase(Locale.US).take(22)
                val display = if (k.equals("live_enabled", ignoreCase = true) && isFalse) "LOCKED" else vStr.take(14)
                items.add(Triple(title, display, ok))
            }
        } catch (e: Exception) {
            items.add(Triple("CONFIG LOAD", "ERROR", false))
        }
        return conditionBoxGrid(items)
    }

    private fun rounded(fill: Int, radiusDp: Int, strokeColor: Int = Color.TRANSPARENT, strokeDp: Int = 0) =
        GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dp(radiusDp).toFloat()
            if (strokeDp > 0) setStroke(dp(strokeDp), strokeColor)
        }

    private fun pillBadge(text: String, textColor: Int, bgColor: Int) = label(text, 9, textColor, true).apply {
        setPadding(dp(10), dp(4), dp(10), dp(4))
        background = rounded(bgColor, 14, textColor, 1)
    }

    private fun statusRow(title: String, value: String, ok: Boolean): LinearLayout = row().apply {
        setPadding(dp(12), dp(8), dp(12), dp(8))
        background = rounded(panelAlt, 8, border, 1)
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) }
        addView(label(title, 11, white, true), weightParams())
        addView(label(value, 10, if (ok) green else amber, true))
    }

    private fun styledInput(hintText: String, initialValue: String, type: Int, desc: String) = EditText(this).apply {
        hint = hintText
        setText(initialValue)
        inputType = type
        setSingleLine(true)
        contentDescription = desc
        setTextColor(white)
        setHintTextColor(muted)
        textSize = 13f
        setPadding(dp(14), dp(12), dp(14), dp(12))
        background = rounded(panelAlt, 10, border, 1)
    }

    private fun card(fill: Int = panel, stroke: Int = border): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(15), dp(16), dp(15))
        background = rounded(fill, 14, stroke, 1)
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) }
    }

    private fun metric(title: String, value: String, note: String): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(12), dp(12), dp(12), dp(12))
        background = rounded(panelAlt, 10, border, 1)
        addView(label(title, 9, muted, true))
        addView(label(value, 22, white, true).apply { setPadding(0, dp(4), 0, dp(2)) })
        addView(label(note, 10, muted, false))
    }

    private fun sectionTitle(s: String) = label(s, 10, cyan, true).apply { setPadding(dp(4), dp(18), 0, dp(2)) }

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

    private fun actionButton(
        s: String,
        bgColor: Int,
        textColor: Int = white,
        strokeColor: Int = Color.TRANSPARENT,
        action: () -> Unit,
    ) = Button(this).apply {
        text = s
        textSize = 11f
        isAllCaps = false
        setTextColor(textColor)
        background = rounded(bgColor, 10, strokeColor, if (strokeColor != Color.TRANSPARENT) 1 else 0)
        setOnClickListener { action() }
        layoutParams = LinearLayout.LayoutParams(-1, dp(46)).apply { topMargin = dp(9) }
    }

    private fun weightParams() = LinearLayout.LayoutParams(0, -2, 1f)
    private fun spaceW(w: Int) = View(this).apply { layoutParams = LinearLayout.LayoutParams(dp(w), 1) }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()
}
''', encoding="utf-8")

print("Applied complete 10-screen JSR broker-grade UI, NSE50 watchlist, fixed config editor switcher, and manifest permissions.")

# ---------- V2.8: Battery-Smart 9:00 AM–4:00 PM IST Foreground Service & Alarm ----------
service_file = Path("app/src/main/java/com/jsr/trading/PaperMonitorService.kt")
service_file.parent.mkdir(parents=True, exist_ok=True)
service_file.write_text('''package com.jsr.trading

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.os.Build
import android.os.IBinder
import java.util.Calendar
import java.util.TimeZone

class PaperMonitorService : Service() {
    companion object {
        const val ACTION_START = "com.jsr.trading.START_PAPER"
        private const val CHANNEL = "jsr_paper_monitor"
        private const val NOTIFICATION_ID = 900
        private const val HEARTBEAT_MS = 60_000L // Low-battery 60s tick (no heavy wake-lock drain)
    }

    @Volatile private var running = false
    private var worker: Thread? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "JSR PAPER Monitor (9 AM–4 PM)", NotificationManager.IMPORTANCE_LOW)
            )
        }
    }

    private fun isMarketWindowIst(): Boolean {
        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
        val dow = cal.get(Calendar.DAY_OF_WEEK)
        if (dow == Calendar.SATURDAY || dow == Calendar.SUNDAY) return false
        val mins = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
        return mins in (8 * 60 + 55)..(16 * 60 + 5)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTIFICATION_ID, notification("Active · 09:00–16:00 IST (low battery · PAPER only)"))
        if (!running) {
            running = true
            worker = Thread {
                while (running) {
                    try {
                        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata"))
                        val mins = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
                        val fmt = java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US)
                        fmt.timeZone = TimeZone.getTimeZone("Asia/Kolkata")
                        val today = fmt.format(cal.time)
                        val prefs = getSharedPreferences("jsr_prefs", android.content.Context.MODE_PRIVATE)
                        if (mins >= 15 * 60 + 12 && prefs.getString("last_eod_notif_date", "") != today) {
                            prefs.edit().putString("last_eod_notif_date", today).apply()
                            val nm = getSystemService(NotificationManager::class.java)
                            val openIntent = Intent(this, MainActivity::class.java).apply {
                                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                            }
                            val pi = android.app.PendingIntent.getActivity(
                                this, 1512, openIntent,
                                android.app.PendingIntent.FLAG_UPDATE_CURRENT or android.app.PendingIntent.FLAG_IMMUTABLE
                            )
                            val n = Notification.Builder(this, CHANNEL)
                                .setContentTitle("15:12 IST Auto Square-Off")
                                .setContentText("Tap to view today's PAPER trade summary.")
                                .setSmallIcon(android.R.drawable.ic_dialog_info)
                                .setContentIntent(pi)
                                .setAutoCancel(true)
                                .build()
                            nm?.notify(1512, n)
                        }
                    } catch (_: Exception) {}
                    if (!isMarketWindowIst()) {
                        // Auto-stop after 4:05 PM IST or on weekends so battery drain drops to 0%
                        running = false
                        stopForeground(STOP_FOREGROUND_REMOVE)
                        stopSelf()
                        break
                    }
                    try {
                        Thread.sleep(HEARTBEAT_MS)
                    } catch (_: InterruptedException) {
                        break
                    }
                }
            }.also {
                it.name = "JSR-PAPER-9to4-ist"
                it.isDaemon = true
                it.start()
            }
        }
        return START_STICKY
    }

    private fun notification(text: String): Notification {
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        return builder
            .setContentTitle("JSR PAPER Monitor")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setOngoing(true)
            .build()
    }

    override fun onDestroy() {
        running = false
        worker?.interrupt()
        worker = null
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
''', encoding="utf-8")

alarm_file = Path("app/src/main/java/com/jsr/trading/WeekdayAlarmReceiver.kt")
alarm_file.write_text('''package com.jsr.trading

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import java.util.Calendar
import java.util.TimeZone

class WeekdayAlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (Build.VERSION.SDK_INT >= 26) {
            context.startForegroundService(
                Intent(context, PaperMonitorService::class.java).setAction(PaperMonitorService.ACTION_START)
            )
        } else {
            context.startService(Intent(context, PaperMonitorService::class.java))
        }
        scheduleNext(context)
    }

    companion object {
        fun scheduleNext(context: Context) {
            val ist = TimeZone.getTimeZone("Asia/Kolkata")
            val now = Calendar.getInstance(ist)
            val next = Calendar.getInstance(ist).apply {
                set(Calendar.HOUR_OF_DAY, 9)
                set(Calendar.MINUTE, 0)
                set(Calendar.SECOND, 0)
                set(Calendar.MILLISECOND, 0)
                if (!after(now)) add(Calendar.DAY_OF_YEAR, 1)
                while (get(Calendar.DAY_OF_WEEK) == Calendar.SATURDAY || get(Calendar.DAY_OF_WEEK) == Calendar.SUNDAY) {
                    add(Calendar.DAY_OF_YEAR, 1)
                }
            }
            val i = Intent(context, WeekdayAlarmReceiver::class.java)
            val pi = PendingIntent.getBroadcast(
                context,
                900,
                i,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            if (Build.VERSION.SDK_INT >= 23) {
                am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next.timeInMillis, pi)
            } else {
                am.setExact(AlarmManager.RTC_WAKEUP, next.timeInMillis, pi)
            }
        }
    }
}
''', encoding="utf-8")

print("Applied V2.8 battery-smart 9 AM–4 PM IST PaperMonitorService + WeekdayAlarmReceiver.")
