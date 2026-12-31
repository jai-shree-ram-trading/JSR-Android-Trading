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
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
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
    private var calYear: Int = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata")).get(Calendar.YEAR)
    private var calMonth: Int = Calendar.getInstance(TimeZone.getTimeZone("Asia/Kolkata")).get(Calendar.MONTH)
    private val autoRefreshHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private var isResumed = false
    private val autoRefreshRunnable = object : Runnable {
        override fun run() {
            if (isResumed && hasTodayBreezeSession() && !breezeFetching &&
                selectedTab in setOf("Dashboard", "Market Watch", "Portfolio")) {
                fetchLiveBreezeSnapshot(silent = true, fastOnly = (selectedTab != "Portfolio"))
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
        val isDebuggable = (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0
        ciSkipLoginGate = isDebuggable && intent?.getBooleanExtra("ci_skip_login_gate", false) == true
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

    override fun onResume() {
        super.onResume()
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
            setPadding(dp(18), dp(22), dp(18), dp(30))
        }

        // Brand Header
        val brandRow = row()
        brandRow.addView(pillBadge("JSR  ·  JAI SHREE RAM", cyan, cyanSoft), LinearLayout.LayoutParams(-2, -2))
        brandRow.addView(View(this), weightParams())
        brandRow.addView(pillBadge("● PAPER ONLY", green, greenSoft))
        body.addView(brandRow)

        body.addView(label("Daily Breeze Login", 26, white, true).apply { setPadding(0, dp(16), 0, dp(4)) })
        body.addView(label(
            "One-time login required for ${todayIst()} (IST). Trading terminal unlocks only after all 3 credentials and today's session are verified & encrypted locally.",
            12,
            muted,
            false,
        ).apply { setPadding(0, 0, 0, dp(14)) })

        val savedKey = safeVaultGet("breeze_api_key").orEmpty()
        val savedSecret = safeVaultGet("breeze_api_secret").orEmpty()
        val savedToken = safeVaultGet("breeze_session_token").orEmpty()
        val savedDate = safeVaultGet("breeze_session_date").orEmpty()
        val tokenIsToday = savedDate == todayIst() && savedToken.isNotBlank()

        // Status Overview Card (shows ALL 3 credentials status)
        val statusCard = card()
        statusCard.addView(label("CREDENTIAL STATUS  ·  ANDROID KEYSTORE", 10, cyan, true).apply { setPadding(0, 0, 0, dp(8)) })
        statusCard.addView(statusRow("API Key", if (savedKey.isNotBlank()) maskSecret(savedKey) else "Not set", savedKey.isNotBlank()))
        statusCard.addView(statusRow("API Secret", if (savedSecret.isNotBlank()) maskSecret(savedSecret) else "Not set", savedSecret.isNotBlank()))
        statusCard.addView(statusRow(
            "Session (${todayIst()})",
            if (tokenIsToday) "ACTIVE  (${maskSecret(savedToken)})" else if (savedToken.isNotBlank()) "EXPIRED ($savedDate)" else "Required for today",
            tokenIsToday,
        ))
        body.addView(statusCard)

        // Form Card
        val form = card()
        val fieldType = if (showSecretsOnGate) {
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        } else {
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }

        val keyInput = styledInput("Breeze API Key", savedKey, fieldType, "breeze_api_key_input")
        val secretInput = styledInput("Breeze API Secret", savedSecret, fieldType, "breeze_api_secret_input")
        val sessionInput = styledInput(
            "Today's Session Token or Redirect URL (?apisession=...)",
            if (tokenIsToday) savedToken else "",
            fieldType,
            "breeze_session_token_input",
        )

        val headRow = row()
        headRow.addView(label("ENTER / UPDATE CREDENTIALS", 11, white, true), weightParams())
        val toggleBtn = label(if (showSecretsOnGate) "HIDE" else "SHOW", 10, cyan, true)
        toggleBtn.apply {
            setPadding(dp(12), dp(6), dp(12), dp(6))
            background = rounded(cyanSoft, 12, cyan, 1)
            setOnClickListener {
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
        }
        headRow.addView(toggleBtn)
        form.addView(headRow)
        loginSessionInput = sessionInput

        form.addView(label("BREEZE API KEY", 10, cyan, true).apply { setPadding(0, dp(14), 0, dp(4)) })
        form.addView(keyInput)
        form.addView(label("BREEZE API SECRET", 10, cyan, true).apply { setPadding(0, dp(12), 0, dp(4)) })
        form.addView(secretInput)

        val sessHeader = row().apply { setPadding(0, dp(12), 0, dp(4)) }
        sessHeader.addView(label("DAILY SESSION TOKEN", 10, cyan, true), weightParams())
        sessHeader.addView(label("PASTE CLIPBOARD", 9, white, true).apply {
            setPadding(dp(10), dp(4), dp(10), dp(4))
            background = rounded(panelAlt, 8, border, 1)
            setOnClickListener {
                val clip = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                val raw = clip?.primaryClip?.getItemAt(0)?.coerceToText(this@MainActivity)?.toString()?.trim().orEmpty()
                if (raw.isBlank()) {
                    toast("Clipboard is empty")
                } else {
                    sessionInput.setText(extractBreezeSessionToken(raw))
                    toast("Session pasted & extracted")
                }
            }
        })
        form.addView(sessHeader)
        form.addView(sessionInput)

        // 1-Click In-App Breeze WebView Auto-Capture
        form.addView(actionButton("1-CLICK BREEZE OTP LOGIN (AUTO-CAPTURE)", cyan, bg) {
            val k = keyInput.text.toString().trim()
            val s = secretInput.text.toString().trim()
            if (k.isBlank()) {
                toast("Enter your Breeze API Key first")
                return@actionButton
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
                            toast("Session captured! Enter API Secret and tap Unlock Terminal.")
                        } else {
                            toast("OTP Done! Session auto-captured & synced.")
                            buildTerminalShell()
                            refreshStatus()
                        }
                    }
                }
            } catch (e: Exception) {
                toast("Login launch failed: ${e.message}")
            }
        })

        // Fallback external browser button
        form.addView(actionButton("OPEN IN EXTERNAL BROWSER (FALLBACK)", panelAlt, white, border) {
            val k = keyInput.text.toString().trim()
            if (k.isBlank()) {
                toast("Enter your Breeze API Key first")
                return@actionButton
            }
            try {
                CredentialVault.put(applicationContext, "breeze_api_key", k)
                val s = secretInput.text.toString().trim()
                if (s.isNotBlank()) CredentialVault.put(applicationContext, "breeze_api_secret", s)
                val loginUrl = "https://api.icicidirect.com/apiuser/login?api_key=" + Uri.encode(k)
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(loginUrl)))
                toast("Complete OTP, copy redirect URL, and return to app for auto-paste")
            } catch (e: Exception) {
                toast("Browser error: ${e.message}")
            }
        })

        // Final Unlock Button
        form.addView(actionButton("SAVE & UNLOCK TRADING TERMINAL", green, bg) {
            val k = keyInput.text.toString().trim()
            val s = secretInput.text.toString().trim()
            val tok = extractBreezeSessionToken(sessionInput.text.toString())
            if (k.isBlank() || s.isBlank() || tok.isBlank()) {
                AlertDialog.Builder(this)
                    .setTitle("Credentials Incomplete")
                    .setMessage("All 3 fields (API Key, API Secret, and today's Session Token) are required before opening the trading terminal.")
                    .setPositiveButton("OK", null)
                    .show()
                return@actionButton
            }
            try {
                CredentialVault.put(applicationContext, "breeze_api_key", k)
                CredentialVault.put(applicationContext, "breeze_api_secret", s)
                CredentialVault.put(applicationContext, "breeze_session_token", tok)
                CredentialVault.put(applicationContext, "breeze_session_date", todayIst())
                syncRuntimeBridge(false)
                toast("Encrypted & unlocked for ${todayIst()}!")
                buildTerminalShell()
                refreshStatus()
            } catch (e: Exception) {
                toast("Save failed: ${e.message}")
            }
        })
        body.addView(form)

        // Safety card
        val safety = card(amberSoft, amber)
        safety.addView(label("PERMANENT SAFETY LOCK  ·  LIVE DISABLED", 10, amber, true))
        safety.addView(label("Credentials are encrypted with Android Keystore AES-256-GCM. LIVE real-money trading is permanently locked (LIVE_EXECUTION_CERTIFIED = False).", 11, white, false).apply {
            setPadding(0, dp(4), 0, 0)
        })
        body.addView(safety)

        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
    }

    @SuppressLint("SetJavaScriptEnabled")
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
        if (hasTodayBreezeSession()) {
            summary.addView(actionButton(if (breezeFetching) "FETCHING LIVE DATA…" else "REFRESH LIVE BREEZE DATA", cyan, bg) {
                if (!breezeFetching) fetchLiveBreezeSnapshot(silent = false)
            })
        }
        content.addView(summary)

        content.addView(sectionTitle("INDICES PREVIEW"))
        val idx = card()
        listOf("NIFTY 50", "BANK NIFTY").forEachIndexed { i, name ->
            val q = indicesObj?.optJSONObject(name)
            val ltpStr = if (q != null && !q.isNull("ltp")) "₹" + String.format(Locale.US, "%,.2f", q.optDouble("ltp")) else "—"
            val chgStr = if (q != null && !q.isNull("chg_pct")) {
                val c = q.optDouble("chg_pct")
                (if (c >= 0) "+" else "") + String.format(Locale.US, "%.2f%%", c)
            } else ""
            val chgColor = if (q != null && q.optDouble("chg_pct", 0.0) >= 0) green else red
            val line = row().apply {
                setPadding(dp(12), dp(10), dp(12), dp(10))
                background = rounded(panelAlt, 10, border, 1)
                if (i > 0) {
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
                }
            }
            line.addView(label(name, 13, white, true), weightParams())
            if (chgStr.isNotBlank()) {
                line.addView(label(chgStr, 11, chgColor, true).apply { setPadding(0, 0, dp(8), 0) })
            }
            line.addView(label(ltpStr, 15, if (ltpStr == "—") muted else white, true))
            idx.addView(line)
        }
        content.addView(idx)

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

        content.addView(sectionTitle("QUICK ACTIONS"))
        val actions = card()
        actions.addView(actionButton("OPEN MARKET WATCH (NSE50)", panelAlt, white, border) { selectTab("Market Watch") })
        actions.addView(actionButton("RUN OFFLINE PAPER ORDER SIMULATION", cyan, bg) {
            runOrderSimulation()
            selectTab("Orders")
        })
        actions.addView(actionButton("START LIVE MARKET · PAPER ONLY", panelAlt, white, border) { startBridgePaper() })
        if (engineTaskState in setOf("STARTING", "RUNNING", "ALREADY_RUNNING")) {
            actions.addView(actionButton("STOP / RESET ENGINE TASK ($engineTaskState)", stopBg, white, stopBorder) { stopBridgeTask() })
        }
        actions.addView(actionButton("HISTORICAL REPLAY", panelAlt, white, border) { selectTab("Replay") })
        actions.addView(actionButton("HISTORICAL BACKTEST", panelAlt, white, border) { selectTab("Backtest") })
        actions.addView(actionButton("CHECK ENGINE BRIDGE STATUS", panelAlt, white, border) { refreshBridgeStatus() })
        content.addView(actions)
    }

    private fun renderMarketWatch() {
        val quotesObj = breezeSnapshot?.optJSONObject("quotes")
        val header = card()
        header.addView(label("NSE 50 WATCHLIST", 16, white, true))
        val mwTime = breezeSnapshot?.optString("timestamp", "")?.takeIf { it.isNotBlank() }.orEmpty()
        val mwCount = quotesObj?.length() ?: 0
        header.addView(label("Top 20 NSE50 quotes auto-refresh every 3s via parallel Breeze REST v1 (mapped stock codes) · Live loaded: $mwCount" + (if (mwTime.isNotBlank()) " · $mwTime" else ""), 11, if (mwCount > 0) green else muted, false).apply {
            setPadding(0, dp(5), 0, 0)
        })
        if (hasTodayBreezeSession()) {
            header.addView(actionButton(if (breezeFetching) "FETCHING QUOTES…" else "REFRESH LIVE QUOTES", cyan, bg) {
                if (!breezeFetching) fetchLiveBreezeSnapshot(silent = false)
            })
        }
        content.addView(header)

        val listCard = card()
        try {
            val raw = assets.open("nse50_symbols.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val symbols = JSONArray(raw)
            listCard.addView(label("${symbols.length()} NSE50 CONSTITUENTS", 10, cyan, true).apply {
                setPadding(0, 0, 0, dp(8))
            })
            for (i in 0 until symbols.length()) {
                val sym = symbols.getString(i)
                val q = quotesObj?.optJSONObject(sym)
                val ltpStr = if (q != null && !q.isNull("ltp")) "₹" + String.format(Locale.US, "%,.2f", q.optDouble("ltp")) else "—  (no feed)"
                val chgStr = if (q != null && !q.isNull("chg_pct")) {
                    val c = q.optDouble("chg_pct")
                    (if (c >= 0) "+" else "") + String.format(Locale.US, "%.2f%%", c)
                } else ""
                val chgColor = if (q != null && q.optDouble("chg_pct", 0.0) >= 0) green else red
                val line = row().apply {
                    setPadding(dp(12), dp(10), dp(12), dp(10))
                    background = rounded(if (i % 2 == 0) panelAlt else panel, 8, border, if (i % 2 == 0) 1 else 0)
                    layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                }
                line.addView(label(sym, 13, white, true), weightParams())
                if (chgStr.isNotBlank()) {
                    line.addView(label(chgStr, 10, chgColor, true).apply { setPadding(0, 0, dp(8), 0) })
                }
                line.addView(label(ltpStr, 12, if (q != null) white else muted, q != null))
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
            selectTab("Strategies")
        })
        content.addView(box)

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
                        showTab("Strategies")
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
            showTab("Strategies")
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
            if (liveRaw.trim().startsWith("{")) return JSONObject(liveRaw)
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

        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(14), dp(20), dp(6))
        }
        wrap.addView(label("Key: $key", 11, muted, false))
        var switchView: android.widget.Switch? = null
        var inputView: EditText? = null
        if (isBool) {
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
                    if (isBool && switchView != null) {
                        fresh.put(key, switchView.isChecked)
                    } else if (inputView != null) {
                        val v = inputView.text.toString().trim()
                        when {
                            v.equals("true", true) -> fresh.put(key, true)
                            v.equals("false", true) -> fresh.put(key, false)
                            v.matches(Regex("^-?\\d+$")) -> fresh.put(key, v.toLong())
                            v.matches(Regex("^-?\\d+\\.\\d+$")) -> fresh.put(key, v.toDouble())
                            else -> fresh.put(key, v)
                        }
                    }
                    if (fresh.has("live_enabled") && fresh.optBoolean("live_enabled")) fresh.put("live_enabled", false)
                    if (fresh.has("paper_enabled")) fresh.put("paper_enabled", true)
                    configCall("save", profile, fresh.toString(2))
                    toast("Saved $title")
                    onSaved()
                } catch (e: Exception) {
                    toast("Save failed: ${e.message}")
                }
            }.show()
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
                        openEditConfigDialog("main", key, title, json) { showTab("Strategies") }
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
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, monthNames)
            background = rounded(panelAlt, 8, border, 1)
            setSelection(calMonth, false)
            onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, pos: Int, id: Long) {
                    if (pos != calMonth) { calMonth = pos; showTab("P&L Calendar") }
                }
                override fun onNothingSelected(parent: android.widget.AdapterView<*>?) {}
            }
        }
        val ySpinner = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, years)
            background = rounded(panelAlt, 8, border, 1)
            val idx = (calYear - 2020).coerceIn(0, years.size - 1)
            setSelection(idx, false)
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

    private fun renderHistoricalReplay() {
        val box = card()
        box.addView(label("HISTORICAL REPLAY", 16, white, true))
        box.addView(label("Runs original BreezeTrading.py --live-shadow-historical with zero broker orders.", 11, muted, false).apply {
            setPadding(0, dp(5), 0, dp(10))
        })
        val start = styledInput("Start date YYYY-MM-DD", "2025-01-01", InputType.TYPE_CLASS_TEXT, "replay_start")
        val end = styledInput("End date YYYY-MM-DD", "2025-01-31", InputType.TYPE_CLASS_TEXT, "replay_end")
        val universes = arrayOf("NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ")
        val intervals = arrayOf("1minute", "1second", "full", "hybrid")
        val univSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, universes)
            background = rounded(panelAlt, 10, border, 1)
            setPadding(dp(8), dp(4), dp(8), dp(4))
        }
        val intSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, intervals)
            background = rounded(panelAlt, 10, border, 1)
            setPadding(dp(8), dp(4), dp(8), dp(4))
        }
        box.addView(label("START DATE", 10, cyan, true).apply { setPadding(0, dp(4), 0, dp(4)) })
        box.addView(start)
        box.addView(label("END DATE", 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(4)) })
        box.addView(end)
        box.addView(label("UNIVERSE", 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(4)) })
        box.addView(univSpinner)
        box.addView(label("INTERVAL", 10, cyan, true).apply { setPadding(0, dp(10), 0, dp(4)) })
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
        safety.addView(label("LIVE trading is permanently disabled in this build (LIVE_EXECUTION_CERTIFIED = False). Credentials are encrypted locally using Android Keystore AES-256-GCM.", 11, white, false).apply {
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

    private fun showBridgeResult(title: String, result: String) {
        AlertDialog.Builder(this).setTitle(title).setMessage(result)
            .setPositiveButton("OK", null).show()
    }

    private fun handleEngineLaunchResult(title: String, rawJson: String) {
        try {
            val obj = JSONObject(rawJson)
            val status = obj.optString("status", "UNKNOWN")
            val msg = obj.optString("message", "Ready")
            engineTaskState = status
            engineTaskMessage = msg
            if (selectedTab in setOf("Dashboard", "AI Trader")) showTab(selectedTab)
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
            if (selectedTab in setOf("Dashboard", "AI Trader")) showTab(selectedTab)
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
        return "₹" + String.format(Locale.US, "%,.2f", value)
    }

    private fun fetchLiveBreezeSnapshot(silent: Boolean = false, fastOnly: Boolean = false) {
        if (!hasTodayBreezeSession()) {
            if (!silent) toast("Save today's Breeze session first")
            return
        }
        breezeFetching = true
        breezeFetchError = null
        if (!silent && selectedTab in setOf("Dashboard", "Market Watch", "Portfolio")) showTab(selectedTab)
        val topSymbolsJson = try {
            val raw = assets.open("nse50_symbols.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val all = JSONArray(raw)
            val sub = JSONArray()
            val limit = minOf(20, all.length())
            for (i in 0 until limit) sub.put(all.getString(i))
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
                    if (selectedTab in setOf("Dashboard", "Market Watch", "Portfolio")) showTab(selectedTab)
                    if (!silent) {
                        if (parsed.optBoolean("ok", false)) toast("Breeze live data updated")
                        else toast("Breeze fetch failed: ${err ?: "Check session/IP"}")
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    breezeFetching = false
                    breezeFetchError = "${e.javaClass.simpleName}: ${e.message ?: "Unknown error"}"
                    if (selectedTab in setOf("Dashboard", "Market Watch", "Portfolio")) showTab(selectedTab)
                    if (!silent) toast("Breeze fetch error: $breezeFetchError")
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
