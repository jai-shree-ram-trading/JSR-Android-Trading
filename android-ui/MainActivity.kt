package com.jsr.trading

import android.Manifest
import android.app.Activity
import android.app.AlarmManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject

class MainActivity : Activity() {
    private lateinit var statusText: TextView
    private lateinit var content: LinearLayout
    private var selectedTab = "Portfolio"
    private val bg = Color.rgb(10, 16, 27)
    private val panel = Color.rgb(20, 29, 44)
    private val muted = Color.rgb(151, 165, 184)
    private val white = Color.rgb(239, 244, 250)
    private val cyan = Color.rgb(53, 211, 211)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!Python.isStarted()) Python.start(AndroidPlatform(this))
        Python.getInstance().getModule("android_bridge.android_keystore").callAttr("set_context", applicationContext)
        buildDashboard()
        refreshStatus()
    }

    private fun buildDashboard() {
        val page = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(18), dp(18), dp(18), dp(24)); setBackgroundColor(bg) }
        page.addView(label("JAI SHREE RAM", 12, cyan, true))
        page.addView(label("Trading Dashboard", 27, white, true).apply { setPadding(0, dp(4), 0, dp(3)) })
        page.addView(label("ANDROID EDITION  •  PAPER ENVIRONMENT", 10, muted, true))
        val statusCard = card()
        val statusRow = row()
        statusRow.addView(label("●  PAPER MODE", 12, cyan, true), LinearLayout.LayoutParams(0, -2, 1f))
        statusRow.addView(label("LIVE ORDERS DISABLED", 10, Color.rgb(255,190,95), true))
        statusCard.addView(statusRow)
        statusText = label("Broker: Not connected  •  Market feed: Not verified", 12, muted, false)
        statusCard.addView(statusText)
        page.addView(statusCard)

        page.addView(sectionTitle("ACCOUNT OVERVIEW"))
        val metrics = row()
        metrics.addView(metric("PORTFOLIO VALUE", "—", "Awaiting broker data"), weightParams())
        metrics.addView(spaceW(10))
        metrics.addView(metric("DAY P&L", "—", "No live feed"), weightParams())
        page.addView(metrics)
        val metrics2 = row().apply { setPadding(0, dp(10), 0, 0) }
        metrics2.addView(metric("AVAILABLE CASH", "—", "Not connected"), weightParams())
        metrics2.addView(spaceW(10))
        metrics2.addView(metric("OPEN POSITIONS", "—", "Not loaded"), weightParams())
        page.addView(metrics2)

        page.addView(sectionTitle("MARKET WATCH"))
        val market = card()
        market.addView(label("NIFTY 50     —", 17, white, true))
        market.addView(label("BANK NIFTY   —", 15, white, true).apply { setPadding(0, dp(10), 0, 0) })
        market.addView(label("Quotes and charts appear after a verified market-data connection.", 11, muted, false).apply { setPadding(0, dp(12), 0, 0) })
        page.addView(market)

        page.addView(sectionTitle("TRADING WORKSPACE"))
        val tabs = row()
        listOf("Portfolio", "Watchlist", "Orders").forEach { tab ->
            tabs.addView(Button(this).apply {
                text = tab; textSize = 11f; isAllCaps = false
                setTextColor(if (selectedTab == tab) bg else white)
                setBackgroundColor(if (selectedTab == tab) cyan else panel)
                setOnClickListener { selectedTab = tab; showTab(tab) }
            }, LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (tab != "Portfolio") marginStart = dp(7) })
        }
        page.addView(tabs)
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        page.addView(content)
        showTab(selectedTab)

        page.addView(sectionTitle("PAPER CONTROLS"))
        page.addView(actionButton("START PAPER MONITOR", cyan) { startPaperMonitor() })
        page.addView(actionButton("SCHEDULE WEEKDAYS · 9:00 AM", panel) { enableSchedule() })
        page.addView(actionButton("BREEZE CONNECTION / CREDENTIALS", panel) { showCredentialDialog() })
        page.addView(actionButton("RUN OFFLINE ORDER SIMULATION", panel) { runPythonAction("offline_order_simulation") })
        page.addView(actionButton("CHECK APP & BRIDGE STATUS", panel) { runPythonAction("status") })
        page.addView(actionButton("CHECK ORIGINAL ENGINE READINESS", panel) { runPythonAction("original_engine_preflight") })
        page.addView(actionButton("ANDROID DEPENDENCY DIAGNOSTICS", panel) { runPythonAction("android_runtime_probe") })
        page.addView(actionButton("STOP PAPER MONITOR", Color.rgb(91, 43, 52)) { confirmStop() })
        page.addView(label("Safety: PAPER only. No broker order can be submitted from this build. Account figures are blank until a verified data adapter is connected.", 11, muted, false).apply { setPadding(dp(2), dp(16), dp(2), 0) })
        setContentView(ScrollView(this).apply { isFillViewport = true; addView(page) })
    }

    private fun showTab(tab: String) {
        content.removeAllViews()
        val box = card()
        when (tab) {
            "Portfolio" -> { box.addView(label("No portfolio data loaded", 16, white, true)); box.addView(label("Connect and validate the Breeze account-data adapter before showing holdings, positions or P&L.", 12, muted, false)) }
            "Watchlist" -> { box.addView(label("Watchlist waiting for market data", 16, white, true)); box.addView(label("Live prices are not fabricated. Original strategy watchlist integration is still pending.", 12, muted, false)) }
            else -> { box.addView(label("No orders in this session", 16, white, true)); box.addView(label("PAPER simulation results will appear here. Live broker order placement remains locked.", 12, muted, false)) }
        }
        content.addView(box)
    }

    private fun refreshStatus() {
        try {
            val response = Python.getInstance().getModule("android_bridge.paper_bridge").callAttr("handle_json", JSONObject().put("action", "status").toString()).toString()
            val data = JSONObject(response).optJSONObject("data")
            val connected = data?.optBoolean("broker_connected", false) ?: false
            statusText.text = if (connected) "Broker: Connected  •  PAPER mode" else "Broker: Not connected  •  Market feed: Not verified"
        } catch (_: Exception) { statusText.text = "Bridge status unavailable" }
    }

    private fun startPaperMonitor() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 10)
        val intent = Intent(this, PaperMonitorService::class.java).setAction(PaperMonitorService.ACTION_START)
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(intent) else startService(intent)
        toast("PAPER monitor start requested")
    }

    private fun enableSchedule() {
        if (Build.VERSION.SDK_INT >= 31) {
            val am = getSystemService(Context.ALARM_SERVICE) as AlarmManager
            if (!am.canScheduleExactAlarms()) { startActivity(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM)); toast("Allow exact alarms, then return and tap schedule again"); return }
        }
        WeekdayAlarmReceiver.scheduleNext(this)
        toast("Weekday 9:00 AM alarm scheduled")
    }

    private fun confirmStop() {
        android.app.AlertDialog.Builder(this).setTitle("Confirm stop").setMessage("Stop the PAPER monitor?")
            .setNegativeButton("Cancel", null).setPositiveButton("Stop") { _, _ -> stopService(Intent(this, PaperMonitorService::class.java)); toast("PAPER monitor stop requested") }.show()
    }

    private fun showCredentialDialog() {
        val fields = listOf("breeze_api_key" to "Breeze API Key", "breeze_api_secret" to "Breeze API Secret", "breeze_session_token" to "Breeze Session Token")
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        val inputs = fields.map { (key, hint) ->
            val input = EditText(this).apply { this.hint = hint; inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD; setSingleLine(true); contentDescription = key }
            box.addView(input); key to input
        }
        android.app.AlertDialog.Builder(this).setTitle("Secure Breeze credentials")
            .setMessage("Stored locally using Android Keystore. Saving does not connect the broker or enable live orders.")
            .setView(box).setNegativeButton("Cancel", null).setPositiveButton("Encrypt and save") { _, _ ->
                try { inputs.forEach { (key, input) -> if (input.text.isNotBlank()) CredentialVault.put(applicationContext, key, input.text.toString()) }; toast("Credentials saved locally") }
                catch (e: Exception) { toast("Save failed: ${e.message}") }
                finally { inputs.forEach { it.second.text?.clear() } }
            }.show()
    }

    private fun runPythonAction(action: String) {
        try {
            val response = Python.getInstance().getModule("android_bridge.paper_bridge").callAttr("handle_json", JSONObject().put("action", action).toString()).toString()
            android.app.AlertDialog.Builder(this).setTitle("$action result").setMessage(response).setPositiveButton("OK", null).show()
            refreshStatus()
        } catch (e: Exception) { toast("Bridge error: ${e.javaClass.simpleName}: ${e.message}") }
    }

    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; setPadding(dp(15), dp(15), dp(15), dp(15)); setBackgroundColor(panel)
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
    }
    private fun metric(title: String, value: String, note: String) = card().apply {
        addView(label(title, 9, muted, true)); addView(label(value, 24, white, true).apply { setPadding(0, dp(5), 0, dp(2)) }); addView(label(note, 10, muted, false))
    }
    private fun sectionTitle(s: String) = label(s, 11, cyan, true).apply { setPadding(dp(2), dp(22), 0, dp(3)) }
    private fun label(s: String, size: Int, color: Int, bold: Boolean) = TextView(this).apply {
        text = s; textSize = size.toFloat(); setTextColor(color); if (bold) setTypeface(typeface, Typeface.BOLD)
    }
    private fun row() = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
    private fun actionButton(s: String, color: Int, action: () -> Unit) = Button(this).apply {
        text = s; textSize = 12f; isAllCaps = false; setTextColor(white); setBackgroundColor(color); setOnClickListener { action() }
        layoutParams = LinearLayout.LayoutParams(-1, dp(49)).apply { topMargin = dp(8) }
    }
    private fun weightParams() = LinearLayout.LayoutParams(0, -2, 1f)
    private fun spaceW(w: Int) = View(this).apply { layoutParams = LinearLayout.LayoutParams(dp(w), 1) }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun toast(s: String) { Toast.makeText(this, s, Toast.LENGTH_LONG).show() }
}
