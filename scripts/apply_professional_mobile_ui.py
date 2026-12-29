from pathlib import Path
import re

p = Path("app/src/main/java/com/jsr/trading/MainActivity.kt")
s = p.read_text()

if "import android.widget.HorizontalScrollView" not in s:
    s = s.replace("import android.widget.ScrollView", "import android.widget.ScrollView\nimport android.widget.HorizontalScrollView")

dashboard = r'''    private fun buildDashboard() {
        root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(bg) }
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(18), dp(20), dp(14))
            setBackgroundColor(Color.rgb(14, 24, 39))
        }
        top.addView(label("JAI SHREE RAM  ·  JSR TRADING", 12, cyan, true))
        top.addView(label("Markets & Portfolio", 25, white, true).apply { setPadding(0, dp(5), 0, dp(3)) })
        top.addView(label("ANDROID EDITION  /  PAPER ACCOUNT", 10, muted, true))
        val mode = row().apply { setPadding(0, dp(13), 0, 0) }
        mode.addView(label("● PAPER MODE", 11, cyan, true), LinearLayout.LayoutParams(0, -2, 1f))
        mode.addView(label("LIVE ORDERS LOCKED", 10, Color.rgb(255, 190, 95), true))
        top.addView(mode)
        root.addView(top)

        val scroll = ScrollView(this).apply { isFillViewport = true }
        val page = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(12), dp(16), dp(26)) }
        val statusCard = card()
        statusCard.addView(label("CONNECTION STATUS", 10, cyan, true))
        statusText = label("Broker: Not connected  ·  Market feed: Not verified", 12, muted, false).apply { setPadding(0, dp(7), 0, 0) }
        statusCard.addView(statusText)
        page.addView(statusCard)

        page.addView(sectionTitle("ACCOUNT SUMMARY"))
        val metrics = row()
        metrics.addView(metric("PORTFOLIO VALUE", "—", "Awaiting verified data"), weightParams())
        metrics.addView(spaceW(9))
        metrics.addView(metric("DAY P&L", "—", "Awaiting verified data"), weightParams())
        page.addView(metrics)
        val metrics2 = row().apply { setPadding(0, dp(8), 0, 0) }
        metrics2.addView(metric("AVAILABLE CASH", "—", "Not connected"), weightParams())
        metrics2.addView(spaceW(9))
        metrics2.addView(metric("OPEN POSITIONS", "—", "Not loaded"), weightParams())
        page.addView(metrics2)

        page.addView(sectionTitle("INDICES · MARKET WATCH"))
        val market = card()
        val nifty = row()
        nifty.addView(label("NIFTY 50", 15, white, true), LinearLayout.LayoutParams(0, -2, 1f))
        nifty.addView(label("—", 17, muted, true))
        market.addView(nifty)
        val bank = row().apply { setPadding(0, dp(13), 0, 0) }
        bank.addView(label("BANK NIFTY", 15, white, true), LinearLayout.LayoutParams(0, -2, 1f))
        bank.addView(label("—", 17, muted, true))
        market.addView(bank)
        market.addView(label("Live quotes appear only after a verified market-data connection.", 10, muted, false).apply { setPadding(0, dp(12), 0, 0) })
        page.addView(market)

        page.addView(sectionTitle("TRADING"))
        val tabScroller = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        val tabs = row()
        listOf("Portfolio", "Watchlist", "Orders", "AI Trader", "Research", "Strategy", "P&L").forEach { tab ->
            val b = Button(this).apply {
                text = tab; textSize = 10f; isAllCaps = false
                setTextColor(if (selectedTab == tab) bg else white)
                setBackgroundColor(if (selectedTab == tab) cyan else panel)
                setOnClickListener { selectedTab = tab; showTab(tab); buildDashboard() }
            }
            tabs.addView(b, LinearLayout.LayoutParams(dp(112), dp(46)).apply { marginEnd = dp(7) })
        }
        tabScroller.addView(tabs)
        page.addView(tabScroller)
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        page.addView(content)
        showTab(selectedTab)

        page.addView(sectionTitle("PAPER ENGINE CONTROLS"))
        page.addView(actionButton("START PAPER MONITOR", cyan) { startPaperMonitor() })
        page.addView(actionButton("WEEKDAY AUTO-START · 9:00 AM", panel) { enableSchedule() })
        page.addView(actionButton("BREEZE DATA CONNECTION / SECURE CREDENTIALS", panel) { showCredentialDialog() })
        page.addView(actionButton("RUN OFFLINE ORDER SIMULATION", panel) { runPythonAction("offline_order_simulation") })
        page.addView(actionButton("CHECK ENGINE & BRIDGE STATUS", panel) { runPythonAction("status") })
        page.addView(actionButton("ANDROID DEPENDENCY DIAGNOSTICS", panel) { runPythonAction("android_runtime_probe") })
        page.addView(actionButton("STOP PAPER MONITOR", Color.rgb(91, 43, 52)) { confirmStop() })
        page.addView(label("Data integrity: no sample prices, fabricated holdings or estimated P&L are displayed. Existing Python engine remains the source of trading logic. Live order execution is disabled in this build.", 11, muted, false).apply { setPadding(dp(2), dp(16), dp(2), 0) })
        scroll.addView(page)
        root.addView(scroll)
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
                box.addView(label("STRATEGY & RISK CONTROLS", 16, white, true))
                box.addView(label("Historical / Live / Paper mode · Universe · Swing · Main Multiplier · Max Loss · Haircut · CNC Plan · Strategy Conditions", 12, cyan, true).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Controls are shown as mobile navigation targets only. Existing strategy values must be read from the original configuration and validated before editable controls are enabled.", 12, muted, false).apply { setPadding(0, dp(8), 0, 0) })
                box.addView(label("Integration status: NOT YET VERIFIED", 10, Color.rgb(255, 190, 95), true).apply { setPadding(0, dp(12), 0, 0) })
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
