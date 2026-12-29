from pathlib import Path
import re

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

tab = r'''    private fun showTab(tab: String) {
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
                heading("TRADING MODE & ENGINE")
                setting("Engine enabled", "OFF (manual start)")
                setting("PAPER mode", "ENABLED")
                setting("LIVE mode", "DISABLED / LOCKED")
                setting("Industry universe", "NSE500")
                setting("Industry trader mode", "HISTORICAL")
                setting("Engine selection", "TRIPLE: MAIN + SpikeFade + Swing")
                setting("Swing model", "Q5: SharpeMom · Hold-20 · No SMA100")
                setting("Capital compounding", "ON")
                setting("Maximum open positions", "2")
                setting("Max positions / industry", "1")
                heading("CAPITAL & ALLOCATION")
                setting("Starting capital", "₹7,70,000")
                setting("Long allocation", "₹2,00,000")
                setting("Short allocation", "₹2,00,000")
                setting("CNC / delivery capital", "₹7,00,000")
                setting("Haircut", "70%")
                setting("CNC plan", "Prime 4999 (0.10%)")
                setting("Capital switching", "Two-Way (SW ↔ MAIN)")
                heading("ENTRY WINDOW & FILTERS")
                setting("Long observe from", "09:31")
                setting("Short observe from", "10:00")
                setting("Entry window", "10:26 – 10:35")
                setting("Square-off time", "15:12")
                setting("Minimum stock move", "1.0%")
                setting("Minimum short stock move", "1.0%")
                setting("Long minimum daily ATR", "2.0%")
                setting("Maximum VWAP extension", "3.0%")
                setting("Maximum stock extension", "8.0%")
                setting("Entry scan interval", "5 minutes")
                setting("Long market above VWAP", "At least 50%")
                setting("Short industry relative strength", "Maximum −0.5%")
                heading("STOP, TARGET & LOSS LIMITS")
                setting("Long / main stop loss", "5.0%")
                setting("Long / main target", "15.0%")
                setting("Short stop loss", "2.5%")
                setting("Short target", "3.5%")
                setting("Maximum daily loss", "₹22,000")
                setting("Maximum daily loss (GUI)", "2.0%")
                setting("Daily profit-lock trigger", "₹20,000")
                setting("Profit giveback limit", "30%")
                setting("Profit-lock square-off", "ON")
                setting("Monthly brake", "ON · 3.0%")
                setting("Monthly brake stop amount", "₹61,600")
                heading("SAFETY & OPTIONAL RULES")
                setting("Smart trailing", "OFF")
                setting("Smart VWAP exit", "OFF")
                setting("Smart position sizing", "OFF")
                setting("Partial take-profit", "OFF")
                setting("Time stop", "OFF · 60 min configured")
                setting("Gap-fade short", "OFF")
                setting("Top-5 booster", "OFF")
                setting("Stop-loss cooldown", "180 sec")
                setting("Target cooldown", "60 sec")
                setting("Max losses / symbol / day", "2")
                setting("Consecutive symbol loss limit", "3")
                setting("Consecutive industry loss limit", "4")
                setting("Symbol loss cooldown", "30 min")
                setting("Industry loss cooldown", "20 min")
                box.addView(label("AI INDUSTRY TRADER CONFIGURATION", 13, white, true).apply { setPadding(0, dp(18), 0, dp(5)) })
                box.addView(label("Separate source: original_engine/Data/AI_Industry_Trader/Config.json. Its starting capital and loss limits differ from the main user defaults; they are not merged.", 10, muted, false).apply { setPadding(0, 0, 0, dp(8)) })
                setting("AI trader starting capital", "₹1,00,000")
                setting("AI trader maximum daily loss", "₹25,000")
                setting("AI trader monthly brake stop", "₹8,000")
                setting("AI trader swing crash stop", "15.0%")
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
p.write_text(s)
print("Applied JSR professional dashboard UI while preserving bridge, credentials, monitor and scheduling functions.")
