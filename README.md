# JSR Android Trading

Android 16 port workspace for the JSR trading application.

## Current status

This repository is being prepared as a **PAPER-mode Android port**. The original Python trading engine is retained as source material, but its complete Android runtime integration has not yet been validated. No APK is published by this initial commit.

- Original live-execution certification remains disabled (`LIVE_EXECUTION_CERTIFIED = False`).
- Do not enable live orders or add broker credentials to source control.
- Android foreground services and weekday scheduling are best-effort; Android may stop an app after force-stop, shutdown, permission changes, or system restrictions.
- Low slippage cannot be guaranteed; broker/network conditions and market liquidity affect execution.

## Validation boundary

Previously run offline checks cover only the local PAPER/test adapters. They do not prove broker connectivity, Android device compatibility, or live trading correctness. The next steps are to add the consolidated port source, run CI, resolve Android build/runtime issues, and test PAPER mode on the target device before considering any further stage.

## Target

- Android 16 / API 36
- Phone-only operation
- Weekday 09:00 local-time start attempt
- Persistent foreground notification while active
- Explicit stop confirmation

Never commit API keys, secrets, session tokens, or keystore material.