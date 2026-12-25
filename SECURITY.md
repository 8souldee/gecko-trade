# Gecko Trade — Security Policy & Architecture

Gecko Trade follows a **defense-in-depth** layered security model across both the Android app and the optional Python backend.

## Security Layers Implemented

### 1. Android APK Hardening (`MainActivity.java`, `GeckoNetBridge.java`, `AndroidManifest.xml`)
- **HTTPS-Only Network:** `android:usesCleartextTraffic="false"` — unencrypted HTTP traffic is blocked at the OS level.
- **Strict Host Allowlist (Anti-SSRF):** `GeckoNetBridge` (async thread pool) only allows outbound HTTPS calls to explicitly trusted market/news/AI domains:
  - `query1.finance.yahoo.com`
  - `generativelanguage.googleapis.com`
  - `api.binance.com`
  - `nsearchives.nseindia.com`
  - `economictimes.indiatimes.com`
  - `feeds.finance.yahoo.com`
  - `news.google.com`
- **Anti-Redirect & Port Lock:** Disables HTTP redirects and blocks userinfo (`@`) and non-443 ports.
- **Response Size Cap (Anti-DoS):** Caps responses at `2 MB` to prevent memory exhaustion.
- **Backup Protection:** `android:allowBackup="false"` and `android:fullBackupContent="false"` prevent ADB/cloud backup extraction of local keys/portfolio.
- **Locked-Down WebView:** Disables `allowFileAccess`, `allowFileAccessFromFileURLs`, `allowUniversalAccessFromFileURLs`, geolocation, form data, mixed content, and WebView remote debugging.
- **Content Security Policy (CSP):** Restricts script/connect/image/object/base-uri origins inside `index.html`.
- **In-App PIN Lock:** Optional 4–6 digit PIN hashed locally with salted **SHA-256** (`crypto.subtle.digest`, with a deterministic fallback on non-secure `file://` contexts) plus a 30-second lockout after 5 wrong attempts — never stored in plaintext.

### 2. Python Backend Hardening (`backend/security.py`, `backend/main.py`)
- **Constant-Time API Key Auth (`GECKO_API_KEY`):** All mutating endpoints (`POST /api/*`) enforce `X-API-Key` / `Authorization: Bearer` using `hmac.compare_digest` whenever `GECKO_API_KEY` is set (required when `GECKO_ENV=production`).
- **Sliding-Window Rate Limiter:** Per-IP limits (`90 req/min` reads, `20 req/min` writes/AI) returning `429 Too Many Requests` + `Retry-After`.
- **Payload Size Guard:** Rejects request bodies larger than `1 MB` with `413`.
- **Strict CORS:** Controlled via `ALLOWED_ORIGINS` (no wide-open `*` default).
- **Security Headers Middleware:** Sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cache-Control: no-store` on `/api/*`, and `Strict-Transport-Security` (HSTS) in production.
- **Input Validation:** Strict regex checks on symbols, length caps on AI/news prompts, Pydantic type checks.
- **Production Swagger Lock:** Disables `/docs`, `/redoc`, and `/openapi.json` when `GECKO_ENV=production`.

### 3. Secrets & Data Safety
- **Zero secrets in Git.** `.gitignore` blocks `.env*`, `*.db`, `*.keystore`, `*.jks`, and runtime learning state.
- **Never commit or paste** Gemini API keys, Angel One PIN/TOTP secrets, or Groww passwords anywhere.
- Groww portfolio import works **100% offline** on your device via Excel (`.xlsx`) or `.csv` — no broker password ever leaves your phone.

## Honest Security Note
No client-side software is unhackable. On a rooted/compromised phone, local app storage can still be inspected by an attacker with physical/root access. Only store **free or read-only/restricted API keys** on mobile devices, and keep any live broker order execution strictly behind a secured backend server with environment variables.

## Reporting a Vulnerability
Please open a GitHub Security Advisory or private issue on [`8souldee/gecko-trade`](https://github.com/8souldee/gecko-trade/security).
