# C-Mitra — Vercel Deployment Correction and Preparation Report

**Date:** 2026-12-01  
**Workspace:** `cmitra_project_download` only  
**Scope:** Deployment preparation only — approved citizen workflow logic unchanged.

---

## 1. Actual cause of the Vercel build failure

Vercel imported the **repository root**, saw `requirements.txt` plus many Python modules (`actions.py`, `serve_frontend.py`, etc.), and selected the **Python** framework preset.

The Python runtime then required a WSGI/ASGI entrypoint (`app.py` / `tool.vercel.entrypoint`, etc.). C-Mitra is **not** a Vercel Python serverless app — it is:

- a **static** browser UI under `frontend/`, and  
- a **long-running** Rasa + action server + document gateway stack.

Hence:

> No python entrypoint found. Set tool.vercel.entrypoint in pyproject.toml or define an entrypoint.

**No dummy `app.py` was added.** The fix is to force a **static / Other** deployment that publishes only `frontend/`.

---

## 2. Repository structure (relevant)

```
cmitra_project_download/
  frontend/           ← static UI (Vercel output)
    index.html
    app.js
    config.js         ← runtime API bases (new)
    config.example.js
    styles.css
  actions.py          ← Rasa actions (VM/server only)
  document_gateway.py ← :5056 (VM/server only)
  google_sheets_data.py / officer_draft_access.py
  models/             ← trained model (local/server; gitignored tar)
  requirements.txt    ← caused Python detection on Vercel
  vercel.json         ← static override (new)
  .vercelignore       ← exclude backend/secrets from upload (new)
  deploy/             ← backend hosting notes (new)
```

There was **no** prior `vercel.json` or `pyproject.toml`.

---

## 3. Correct Vercel settings

### Dashboard (authoritative)

| Setting | Value |
|---------|--------|
| Framework Preset | **Other** |
| Root Directory | Repository root (or `frontend` — see note) |
| Build Command | Empty (overridden by `vercel.json`) |
| Install Command | Empty (overridden by `vercel.json`) |
| Output Directory | `frontend` (from `vercel.json`) |

### `vercel.json` (committed)

- `framework: null` — disables Python auto-detection  
- `installCommand` / `buildCommand`: `""` — no build  
- `outputDirectory`: `frontend`  
- Security headers on all paths  
- `draft_archive` paths rewritten away from static file serving  

### `.vercelignore`

Excludes Python app, `requirements.txt`, `.env`, service-account JSON, DBs, models, secure storage, evidence files, etc., so they are not part of the Vercel upload.

**Note:** If the project was already saved with Framework = Python, re-import or manually set Framework to **Other** after this `vercel.json` is on `main`, then Redeploy.

**Alternate:** Set Root Directory to `frontend` only. That also avoids Python detection; keep root `vercel.json` for teams that deploy from repo root.

---

## 4. Files modified / added

| File | Purpose |
|------|---------|
| `vercel.json` | Static frontend deployment override |
| `.vercelignore` | Keep backend/secrets out of Vercel upload |
| `frontend/config.js` | Configurable bot + document gateway bases |
| `frontend/config.example.js` | Production example (empty placeholders) |
| `frontend/index.html` | Load `config.js` before `app.js` |
| `frontend/app.js` | Localhost defaults locally; no guessed remote URL; clear message if unconfigured |
| `document_gateway.py` | `DOCUMENT_GATEWAY_CORS_ORIGINS` (default `*` for local) |
| `.env.example` | Document CORS + public URL placeholders (no secrets) |
| `.gitignore` | Evidence/temp artifacts, `.vercel/` |
| `deploy/BACKEND_HOSTING.md` | Backend hosting / reverse-proxy requirements |
| `deploy/start_backend.ps1` | Local/VM startup helper |
| `VERCEL_DEPLOYMENT_CORRECTION_REPORT.md` | This report |

**Not modified:** NCRP/mobile verification, summary, Inward routing, draft eligibility rules, smart-chip resolution logic, session timer UI design, Rasa model, Google Sheet ID/worksheet.

---

## 5. Backend hosting requirements

Vercel **cannot** run the existing Rasa 3.6 + action server + document gateway architecture as ordinary serverless functions without a full rewrite (out of scope; compatibility not demonstrated).

**Required:** authorized departmental server / VM / container host.

| Service | Port | Role |
|---------|------|------|
| Rasa | 5005 | Citizen REST webhook only (public via reverse proxy) |
| Action server | 5055 | **Private** — Rasa calls it; do not expose publicly |
| Document gateway | 5056 | Tokenized `/documents` + `/revoke` only (public via reverse proxy) |
| Frontend | 8080 or Vercel | Static UI |

Preserve existing trained model under `models/` — **do not retrain**.

See `deploy/BACKEND_HOSTING.md` and `deploy/start_backend.ps1`.

---

## 6. Environment variable requirements (names only — no secret values)

### Backend host

- `GOOGLE_SHEETS_ENABLED`
- `GOOGLE_SHEETS_SPREADSHEET_ID` (existing permanent sheet — unchanged)
- `GOOGLE_SHEETS_SHEET_NAME` (`Data`)
- `GOOGLE_SERVICE_ACCOUNT_FILE`
- `GOOGLE_SHEETS_CACHE_TTL_SECONDS`
- `DOCUMENT_GATEWAY_HOST` / `DOCUMENT_GATEWAY_PORT`
- `DOCUMENT_GATEWAY_CORS_ORIGINS` (production: Vercel HTTPS origin(s), not `*`)
- `RFAI_TEMPLATE_URL`
- Optional: `RASA_URL`, `ACTION_ENDPOINT_URL`, SMS placeholders (remain disabled)

### Frontend (not Vercel env secrets — static file)

In `frontend/config.js` after backend exists:

- `botBaseUrl` — HTTPS origin proxying Rasa REST  
- `documentGatewayBase` — HTTPS origin proxying document gateway  

**No fictional backend URL was hardcoded.** Until these are set, a deployed Vercel UI loads but reports backend unconfigured / Disconnected.

---

## 7. Frontend ↔ backend connectivity

| Mode | Behavior |
|------|----------|
| `localhost` / `127.0.0.1` | `http://<host>:5005` and `:5056` (unchanged local behavior) |
| Deployed host | Uses `window.__CMITRA_CONFIG__` HTTPS bases only |
| Deployed + empty config | UI loads; greeting explains backend not configured; no localhost probing |

HTTPS required for production browser → API calls.

Reverse proxy must **not** expose Rasa admin/train APIs or action-server `:5055`.

---

## 8. Frontend deployment status

| Check | Status |
|-------|--------|
| Cause of Python entrypoint error identified | **Done** |
| `vercel.json` + `.vercelignore` prepared | **Done** |
| Frontend config / localhost configurability | **Done** |
| Local `vercel.json` JSON validation | **Pass** |
| Remote Vercel build via CLI | **Not completed** — CLI token/login not available in this environment (`The specified token is not valid`) |
| Live Vercel production URL after fix | **Pending** user push + Redeploy |

**Frontend-only success** ≠ complete application success.

---

## 9. Backend deployment status

| Check | Status |
|-------|--------|
| Backend packaging for departmental VM | **Documented** (`deploy/`) |
| Public HTTPS API host address | **BLOCKER — not provided** |
| Complete E2E on Vercel + live Sheets/Drive | **Blocked** until backend host exists |

Local services (5005/5055/5056/8080) remain the supported full-stack path until a departmental host is assigned.

---

## 10. Security audit findings

### Tracked in Git (current tree)

| Item | Finding |
|------|---------|
| `.env` | **Not tracked** |
| `config/google_service_account.json` | Present **locally**; **not tracked**; listed in `.gitignore` |
| `complaints.db` | Local only; **not tracked** |
| Citizen Excel | `excel_sample/` gitignored |
| Officer draft PDFs | Ignored except fixture `sample_officer_draft.pdf` (test sample) |
| `credentials.yml` | Tracked; contains only `rest:` (no secrets) |
| `.env.example` | Contains spreadsheet ID + public JotForm URL (configuration identifiers, not private keys) |
| Evidence/token files (`_evidence_*`, `_tmp_browser_creds.json`) | **Untracked**; now gitignored |

### Git history

- No `google_service_account.json`, `.env`, or `complaints.db` commits found in history search for those paths.  
- Fixture sample PDF is present in history by design.  

**If** a service-account JSON was ever force-added in another clone/fork: adding it to `.gitignore` does **not** remove it from history — authorized remediation would be key rotation + coordinated history cleanup (not performed automatically here).

### Vercel upload

`.vercelignore` prevents shipping Python backends, DBs, credentials, models, and secure storage to Vercel.

### Google Drive

No automatic public sharing. Officers must share specific draft **files** with the service account.

---

## 11. Remaining blockers

1. **User must push** these deployment files to GitHub and **Redeploy** on Vercel (Framework = Other).  
2. **No authorized public backend HTTPS URL** — complete app cannot go live from Vercel UI alone.  
3. Vercel CLI login/token unavailable here — dashboard redeploy is the validation path.  
4. Production CORS must be set to the real Vercel origin(s) on the document gateway (and Rasa `--cors`).  
5. Previously reported draft download folder-reference blocker for NCRP `33704260015851` remains an **officer DRAFT_LOCATION** issue (documented earlier); not a Vercel issue.

---

## 12. Validation results (this session)

| # | Check | Result |
|---|--------|--------|
| 1 | Vercel frontend build succeeds | **Prepared**; remote redeploy pending push/login |
| 2–4 | Static site files / no private backend on Vercel | **Configured** via `outputDirectory` + `.vercelignore` |
| 5–13 | Backend-connected citizen flows on Vercel | **Not claimable** — backend public host missing |
| Local | Unit tests (`test_final_routing`, `test_row_number_preservation`) | **OK** |
| Local | Gateway CORS helper / vercel.json parse | **OK** |
| Local | Deployed-unconfigured mode does not invent a backend URL | **OK** |

**Distinction:** Frontend-only deployment can succeed on Vercel after redeploy. **Complete application deployment is not achieved** until the departmental backend is hosted and `frontend/config.js` points at it.

---

## 13. Exact next steps required from the user

1. **Approve** committing/pushing deployment preparation files to `https://github.com/sruti1234/CMITRA.git`.  
2. In Vercel project settings: Framework **Other**; confirm Output **frontend**; Redeploy from `main`.  
3. Confirm the Vercel URL loads HTML/CSS/JS (frontend-only).  
4. Provide an **authorized HTTPS backend** host (or approve a departmental VM) for Rasa + gateway.  
5. Set `frontend/config.js` `botBaseUrl` / `documentGatewayBase` to those HTTPS origins.  
6. Set `DOCUMENT_GATEWAY_CORS_ORIGINS` (and Rasa `--cors`) to the Vercel origin.  
7. Place service-account JSON on the **backend host only** (never on Vercel).  
8. Re-run full citizen E2E against live Sheet/Drive.  
9. **Do not** expose the portal to the public until backend + security checks pass.

---

## Confirmations

- Existing Google Sheet / worksheet unchanged; no new spreadsheet; no citizen record writes.  
- No complaint PDF generation; no SMS; no WDAC bypass; no Rasa retrain.  
- Business routing/summary/verification/draft logic not redesigned.  
- Waiting for approval before public exposure and before push (unless separately requested).
