# C-Mitra — Render Backend Deployment Report

**Date:** 2026-12-01  
**Workspace:** `cmitra_project_download` only  
**Frontend:** already on Vercel (static)  
**Backend target:** Render Web Service (Docker)  
**Status:** Configuration prepared — **not pushed / not deployed** (awaiting approval)

---

## 1. Inspection summary

| Item | Finding |
|------|---------|
| Existing Dockerfile / compose | **None** (created now) |
| Local Docker CLI | **Not installed** in this environment — image build not executed here |
| Rasa / Python | `rasa==3.6.21`, Python **3.10** (matches `requirements.txt`) |
| Trained model | `models/cmitra-model.tar.gz` (~21 MB) present locally; **gitignored** (`models/*.tar.gz`) |
| Google Sheet | Existing ID / worksheet `Data` unchanged — still the only master |
| Business logic | Unchanged (routing, verification, summary, drafts, timer) |

---

## 2. Architecture (Render)

```
Internet (Vercel UI)
        |
        | HTTPS
        v
Render $PORT ── nginx (0.0.0.0)
        |-- POST /webhooks/rest/webhook  → 127.0.0.1:5005 (Rasa)
        |-- GET  /documents/*            → 127.0.0.1:5056 (gateway)
        |-- POST /revoke                 → 127.0.0.1:5056
        |-- GET  /health                 → 127.0.0.1:5099 (aggregator)
        +-- all other paths              → 404 (incl. /model, /conversations, /status)

Private only (not published by Render):
  127.0.0.1:5055  Action server (Rasa → endpoints.yml)
  127.0.0.1:5005  Rasa (loopback bind via -i 127.0.0.1)
  127.0.0.1:5056  Document gateway
```

Process supervision: **supervisord** (`deploy/render/supervisord.conf`).

---

## 3. Files added / updated

| Path | Role |
|------|------|
| `Dockerfile` | Python 3.10 + nginx + supervisor + app |
| `.dockerignore` | Exclude secrets, DBs, excel, evidence, local venv |
| `deploy/render/start.sh` | Entrypoint: volumes, nginx `PORT`, supervisord |
| `deploy/render/run_rasa.sh` | Rasa with existing model + CORS |
| `deploy/render/nginx.conf.template` | Approved routes only |
| `deploy/render/supervisord.conf` | Rasa / actions / gateway / health / nginx |
| `deploy/render/healthcheck.py` | `/health` aggregator |
| `deploy/render/render.yaml` | Optional Blueprint sketch |
| `deploy/render/README.md` | Short pointer |
| `frontend/config.example.js` | Same Render origin for bot + docs |
| `.env.example` | Render-oriented variable names (no secrets) |
| `RENDER_BACKEND_DEPLOYMENT_REPORT.md` | This report |

---

## 4. Exact Render dashboard settings

| Setting | Value |
|---------|--------|
| Service type | **Web Service** |
| Language / runtime | **Docker** |
| Branch | `main` |
| Root directory | `.` (repository root) |
| Dockerfile path | `./Dockerfile` |
| Docker build context | `.` (repo root) |
| Docker command | *(leave empty — image `CMD` runs `deploy/render/start.sh`)* |
| Health check path | `/health` |
| Health check grace | **≥ 300–600 seconds** (Rasa model load is slow) |
| Persistent disk | **Required** — mount `/var/cmitra` (≥ 5 GB) |
| Region | Choose departmental-approved region |

### Recommended instance type

| Estimate | Notes |
|----------|--------|
| Rasa 3.6 + model | ~1.5–3.0 GB RSS after load |
| Action server | ~0.2–0.6 GB |
| Document gateway + nginx + supervisor | ~0.1–0.2 GB |
| Peak during model load | spikes above steady state |

**Recommendation:** Render **Standard** (2 GB) is the **minimum** that may work; prefer **Pro / 4 GB** for reliable Rasa + Sheets/Drive concurrency.  
**Do not** use Free/Starter (512 MB) — expect OOM.

---

## 5. Required environment variables (names only)

Set in Render → Environment (no secret values in Git):

| Variable | Purpose |
|----------|---------|
| `GOOGLE_SHEETS_ENABLED` | `true` |
| `GOOGLE_SHEETS_SPREADSHEET_ID` | Existing spreadsheet ID (unchanged) |
| `GOOGLE_SHEETS_SHEET_NAME` | `Data` |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | `/etc/secrets/google_service_account.json` |
| `CMITRA_FRONTEND_ORIGIN` | Exact Vercel HTTPS origin, e.g. `https://<app>.vercel.app` |
| `DOCUMENT_GATEWAY_CORS_ORIGINS` | Same Vercel origin (no `*` in production) |
| `CMITRA_RASA_CORS` | Optional override; defaults include `CMITRA_FRONTEND_ORIGIN` |
| `RFAI_TEMPLATE_URL` | Approved JotForm URL |
| `CMITRA_DATA_DIR` | `/var/cmitra/data` |
| `CMITRA_MODEL_DIR` | `/var/cmitra/models` |
| `PORT` | Injected by Render — do not override |

Live Sheets refresh, smart-chip metadata, and Drive retrieval continue to use the existing code paths when credentials and Sheet settings are present.

---

## 6. Required secret files

| Secret file | Mount / path | Notes |
|-------------|--------------|-------|
| Google service account JSON | `/etc/secrets/google_service_account.json` | Render Secret File; never commit |
| Trained model `cmitra-model.tar.gz` | `/var/cmitra/models/cmitra-model.tar.gz` | **Not in GitHub** (gitignored). Upload to persistent disk after first deploy, or bake via authorized private build context |

`start.sh` also accepts `/etc/secrets/credentials.json` or `/var/cmitra/secrets/google_service_account.json`.

---

## 7. Persistent storage

| Path | Contents |
|------|----------|
| `/var/cmitra/data/complaints.db` | Document download tokens / session-linked SQLite |
| `/var/cmitra/data/secure_storage/officer_drafts/` | Local draft tree (fixtures + runtime) |
| `/var/cmitra/models/` | Trained Rasa model tar (required) |

Without a disk, container restarts lose SQLite tokens and any uploaded model (unless baked into the image).

---

## 8. Frontend API configuration after Render URL exists

Preserve `frontend/config.js` mechanism. After the Render service HTTPS URL is known (example shape only):

```js
window.__CMITRA_CONFIG__ = {
  botBaseUrl: "https://<render-service>.onrender.com",
  documentGatewayBase: "https://<render-service>.onrender.com",
};
```

Both values use the **same** origin because nginx routes chatbot and documents together.  
Then commit/push the filled `config.js` **only when authorized**, or inject at build time without exposing backend admin APIs.

Until that update, the Vercel UI remains in “backend unconfigured / disconnected” mode by design.

---

## 9. Security controls

- Public surface limited by nginx allowlist.
- Action server not proxied.
- Rasa admin-ish paths (`/model`, `/conversations`, `/domain`, `/status`, `/socket.io`) return 404 via nginx.
- `.dockerignore` excludes `.env`, service-account JSON, DBs, excel samples, evidence files, local venv.
- CORS restricted via `CMITRA_FRONTEND_ORIGIN` / `DOCUMENT_GATEWAY_CORS_ORIGINS`.
- No SMS; no complaint PDF generation; no new spreadsheet; no citizen record writes from deploy config.
- No unauthorized public tunnel from this preparation.

---

## 10. Model / GitHub blocker (important)

The approved trained model is **local and gitignored**. A pure GitHub → Render build **will not** contain `cmitra-model.tar.gz` unless you:

1. Upload it to the Render disk at `/var/cmitra/models/` after the service exists, **or**
2. Perform an authorized image build that includes the model in context (not from a public leak of credentials), **or**
3. Separately approve committing the model artifact to the private workflow (not done here).

`run_rasa.sh` exits with a clear error if no model file is found (does **not** retrain).

---

## 11. Local Docker validation

| Check | Result |
|-------|--------|
| Docker CLI available | **No** — `docker` not recognized on this machine |
| Image build | **Not run** |
| Config files created | **Yes** |
| `rasa run -i` flag confirmed | **Yes** (`--interface`) |

On a Docker-capable authorized workstation:

```bash
docker build -t cmitra-backend .
# Model must be present in build context or mounted at runtime:
docker run --rm -e PORT=10000 -e CMITRA_FRONTEND_ORIGIN=https://example.vercel.app \
  -v /secure/path/cmitra-model.tar.gz:/var/cmitra/models/cmitra-model.tar.gz:ro \
  -p 10000:10000 cmitra-backend
curl -s http://127.0.0.1:10000/health
```

---

## 12. Deployment status

| Layer | Status |
|-------|--------|
| Vercel frontend | Already deployed (per user) |
| Render backend config in workspace | **Prepared** |
| GitHub push of Render files | **Not done** — waiting for approval |
| Render service live | **Not deployed** |
| End-to-end citizen flow on Vercel→Render | **Not claimed** |

Frontend load ≠ full application deployment.

---

## 13. Exact next steps (after approval)

1. Approve **commit + push** of Docker/Render files (no credentials, no citizen DB, no model unless separately authorized).  
2. Create Render Web Service from `sruti1234/CMITRA` `main` with settings in §4.  
3. Attach disk at `/var/cmitra`; upload `cmitra-model.tar.gz` to `/var/cmitra/models/`.  
4. Add Secret File for Google service account; set env vars in §5.  
5. Set `CMITRA_FRONTEND_ORIGIN` to the real Vercel domain.  
6. Wait for `/health` → `status: ok`.  
7. Update Vercel `frontend/config.js` with the Render HTTPS origin (both bases).  
8. Restricted demo E2E only; no public citizen exposure until security validation sign-off.

---

## Confirmations

- Existing Google Sheet / worksheet preserved; no second spreadsheet.  
- No Rasa retrain; no SMS; no complaint PDF generation.  
- UI / verification / routing / timer / document security logic preserved.  
- Stopped before push/deploy pending approval.
