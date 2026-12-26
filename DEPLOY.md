# Deploying Gecko Trade Backend (Free Hosting Only)

This guide explains how to host the **Gecko Trade Phase 2 FastAPI backend** for free so your **Android phone, tablet, Windows laptop, and Linux laptop** can all fetch live Yahoo, NSE, RSS, Binance Vision, and Global Indices data with **zero browser CORS blocks** and **server-side secret protection**.

---

## Honest Free-Tier Limits (Read First)

| Free Host | Sleep / Idle | Cold Start | Disk / SQLite | Notes |
| --- | --- | --- | --- | --- |
| **Render Free** (recommended easiest) | Sleeps after ~15 min of no traffic | ~30–60 sec | **Ephemeral disk** — SQLite DB resets on every restart/redeploy | 750 free hours/month. No credit card needed. Good for on-demand use; NOT 24/7 uninterrupted storage by itself. |
| **Oracle Cloud Always Free** | Never sleeps | None | Persistent SSD | Best for true 24/7 + SQLite later, requires card verification + Linux VM setup. |
| **Local PC / Laptop** | Sleeps when PC sleeps | None | Persistent | Great for testing free on Windows/Linux (`uvicorn main:app --host 0.0.0.0 --port 8000`). |

> **Angel One SmartAPI region note:** Unauthenticated probes from US cloud VMs timed out connecting to `apiconnect.angelone.in`. For Angel One live NSE/F&O quotes, deploy in an **India-reachable region** (such as Render Singapore/Mumbai-routed or an Indian VPS/Oracle Mumbai region) and install optional `pyotp` (`pip install pyotp`).

---

## Option A: Deploy on Render Free (Phone or Laptop, ~5 minutes)

1. Go to [render.com](https://render.com) and sign in with your GitHub account.
2. Tap **New + → Blueprint** (or **Web Service**).
3. Select your repo: `8souldee/gecko-trade`.
4. Render automatically reads `render.yaml`:
   - Root Directory: `backend`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - Health Check Path: `/api/health`
   - `GECKO_ENV=production`
   - `GECKO_API_KEY` (auto-generated secret token — **copy it privately from Render Environment settings; never paste it in chat or Git**).
5. Add optional environment variables in **Render → Environment**:
   - `ALLOWED_ORIGINS` — e.g. `https://your-site.example` (leave blank if only calling from Android APK / same-origin dashboard).
   - `GEMINI_API_KEY` — optional free AI Studio key (kept strictly on server).
   - `ANGEL_API_KEY`, `ANGEL_CLIENT_CODE`, `ANGEL_PIN`, `ANGEL_TOTP_SECRET` — optional free Angel One SmartAPI credentials.
6. Wait ~2–3 minutes for deploy. Open:
   - `https://<your-app>.onrender.com/health` (OLED-black visual Health Dashboard — public, zero secrets shown)
   - `https://<your-app>.onrender.com/api/health` (JSON health check — public)

### Connecting Your Devices (Once Deployed)

- Every `/api/*` endpoint (except `/api/health`) and `/ws/live` requires `GECKO_API_KEY` when `GECKO_ENV=production`.
  - HTTP header: `X-API-Key: <your GECKO_API_KEY>` (or `Authorization: Bearer <your GECKO_API_KEY>`)
  - WebSocket: `wss://<your-app>.onrender.com/ws/live?token=<your GECKO_API_KEY>` (or header)
- Note: The standalone APK (`v9.3.0-phase1`) already allows `*.onrender.com`, `*.up.railway.app`, `*.fly.dev`, `*.run.app`, and `localhost` in its CSP/allowlist. Full multi-device UI wiring for `X-API-Key` and `/api/proxy/*` arrives in **Phase 6**.

### Free-Tier Caveats to Remember

- **Sleeping:** If nobody opens the app for 15 minutes on Render Free, the next request waits ~30–60s to wake up.
- **Lost storage:** SQLite (`gecko_trade.db`) resets whenever Render restarts or redeploys the free container. Phase 5/6 will handle export/import and external free DB options if you need permanent cloud trade history.
- **Not investment advice:** All paper trading and signals are simulations/educational tooling and never promise profit.

---

## Option B: Run Locally on Windows or Linux Laptop

```bash
cd backend
cp .env.example .env
# Edit .env and set a random GECKO_API_KEY (keep GECKO_ENV=dev for local testing)
python3 -m pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Then open:
- `http://localhost:8000/health` (Health Dashboard)
- `http://localhost:8000/docs` (Interactive API Docs — automatically disabled in `production`)

## Security Checklist

- Never commit `.env`, `.keystore`, `*.db`, API keys, PINs, or TOTP secrets to Git.
- Rotate `GEMINI_API_KEY` immediately if it was ever pasted in a chat.
- Rotate `GECKO_API_KEY` on Render if you share a screenshot of your Environment tab.
