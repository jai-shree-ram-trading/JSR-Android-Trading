# JSR Static-IP Windows VPS Deployment Kit

Yeh kit aapke **original `BreezeTrading.py`** ko ek **Static-IP Windows VPS** par cleanly setup aur roz **08:55 AM – 04:00 PM IST** chalane ke liye banayi gayi hai, jise aap apne **Android phone se RDP / AnyDesk / Chrome Remote Desktop** ke through kahin se bhi control kar sakte hain.

## 1. VPS Specs (Kharidte Waqt Dhyan Rakhein)
- **Region:** India (Mumbai / Hyderabad / Pune preferred — low latency to NSE/ICICI)
- **OS:** Windows Server 2022 (64-bit)
- **Minimum Specs:** 2 vCPU · 4 GB RAM · 50 GB SSD
- **Network:** **1 Dedicated Static IPv4** (confirm with provider before buying)

## 2. One-Time VPS Setup (5 Minutes)
1. Apne VPS ka timezone set karein: **`(UTC+05:30) Chennai, Kolkata, Mumbai, New Delhi`**.
2. **Python 3.10 ya 3.11 (64-bit)** install karein (*"Add Python to PATH"* tick karein).
3. Apne laptop ka original **JSR folder** (`BreezeTrading.py`, `spikefade_engine.py`, `swing_auto_engine.py`, `equity_ledger.py`, `Config/`, `app_modules/`) aur is ZIP ki sabhi files **ek hi folder** (e.g. `C:\JSR_Trading\`) mein copy karein.
4. **`01_SETUP_VPS.bat`** par double-click karein (`.venv`, packages, folders aur High Performance no-sleep power plan set ho jayega).
5. **`02_CHECK_STATIC_IP_AND_PREFLIGHT.bat`** chalayein:
   - Screen par dikhne wala **`Public IPv4`** copy karein.
   - [api.icicidirect.com/apiuser/home](https://api.icicidirect.com/apiuser/home) → apni app par jakar wahi **Static IPv4** whitelist karein.
6. *(Optional)* **`04_SCHEDULE_9AM_IST.bat`** ko *Run as Administrator* karke Mon–Fri **08:55 AM IST** auto-start schedule kar dein.

## 3. Android Phone Se Live Control (Zero Battery Drain)
1. Play Store se **Windows App / Microsoft RD Client** (ya **AnyDesk** / **Chrome Remote Desktop**) install karein.
2. VPS ka **IP + Username + Password** add karke connect karein.
3. Roz subah bas **`03_RUN_JSR_DAILY.bat`** chalayein aur daily Breeze OTP complete karein.
4. Phone lock kar dein ya network change karein — **VPS par engine bina ruke chalta rahega.**

## 4. Safety & Go-Live Checklist
- Kisi bhi real-money live run se pehle **Static IP whitelisting**, **hard daily max-loss cutoff**, **broker SL-L order behavior**, **duplicate-order guard**, aur **chhoti quantity / PAPER shadow parity** zaroor verify karein.
- Apne `BREEZE_API_KEY` / `BREEZE_API_SECRET` / `BREEZE_SESSION_TOKEN` kabhi chat ya public GitHub repo mein save mat karein.
