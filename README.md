# JSR Android Trading

Android 16 PAPER-first port workspace for the JSR trading application.

## Latest CI evidence

The latest observed workflow run at the time of this update is **run #124**:
- Android debug APK build and APK-content verification: passed.
- Python bridge unit tests and static original-engine readiness gate: passed.
- Emulator cold-launch Daily Breeze Login gate screenshot: passed.
- CI-only debug navigation launch and emulator smoke check: passed.

See [GitHub Actions](https://github.com/jai-shree-ram-trading/JSR-Android-Trading/actions) for current runs and artifacts. A CI pass is not a production-release certification.

## Important validation boundaries

The original Python engine bundle is packaged and a mobile bridge exposes allowlisted Historical and PAPER entry points. Current bridge unit tests verify argument construction, validation, and LIVE-argument rejection using intercepted calls. The static readiness gate checks bundle presence and safety invariants.

These checks **do not yet prove** that the original engine completes a real end-to-end PAPER signal-to-order lifecycle on Android, that a reproducible historical backtest has completed against a documented market dataset, or that broker authentication / live market data works.

No market balances, P&L, signals, or fills should be fabricated. When credentials or market data are absent, show an explicit unavailable / unverified state.

## Safety

- PAPER is the default operating mode.
- LIVE execution remains locked (`LIVE_EXECUTION_CERTIFIED = False`); do not enable it or place real orders.
- Never commit API keys, API secrets, session tokens, or keystore material.
- Credentials must not be logged or written to strategy configuration files.
- Android background execution and weekday scheduling are best-effort and subject to OS restrictions; force-stop, shutdown, permission changes, and battery policies can stop the app.
- Low slippage cannot be guaranteed; broker/network conditions and market liquidity affect execution.

## Target

- Android 16 / API 36
- Phone-first UI
- Weekday 09:00 local-time start attempt, subject to Android restrictions
- Foreground notification while active
- Explicit stop confirmation

## Next verification milestones

1. Run the original engine on Android with a documented, non-live test dataset and capture actual output.
2. Verify the PAPER signal → risk checks → simulated order → log → P&L lifecycle end-to-end.
3. Run historical backtests against a trustworthy dataset and record source, symbols, date range, timeframe, missing-data policy, and reproducible metrics.
4. Test Breeze authentication only with user-controlled credentials entered securely on device; do not request secrets in chat.
5. Perform physical-device validation before claiming device compatibility.