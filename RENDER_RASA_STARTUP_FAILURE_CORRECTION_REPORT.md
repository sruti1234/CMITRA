# C-Mitra — Render Rasa Startup Failure Correction

**Date:** 2026-12-01  
**Backend URL:** `https://cmitra-backend.onrender.com`  
**Workspace:** `cmitra_project_download` only  

---

## 1. Actual root cause

### Primary — missing trained model in the Render image (exit status 1)

| Fact | Detail |
|------|--------|
| Local model | `models/cmitra-model.tar.gz` (~21 MB) exists and is valid |
| GitHub | File was **gitignored** (`models/*.tar.gz`) so it never reached Render’s build context |
| Startup | `deploy/render/run_rasa.sh` correctly refused to start without a model → **exit 1** |
| Supervisor | Rasa retried then entered **FATAL**; nginx still **RUNNING** |

This matches the Render symptoms (Rasa FATAL, nginx RUNNING, “service live”).

**Not evidenced as primary:** memory OOM (no OOM killer message provided), Python/Rasa version mismatch, or bad startup flag syntax. The explicit “model not found” path is the definitive exit-1 cause for the GitHub-based image.

### Secondary — Render detected open HTTP port **5055**

| Fact | Detail |
|------|--------|
| Action server | `rasa-sdk` binds `SANIC_HOST` default **`0.0.0.0:5055`** |
| Effect | Render’s port scanner can treat **5055** as the public HTTP port instead of nginx on `$PORT` |
| Impact | Public surface confusion; health/routing may not hit nginx allowlist |

Rasa itself was already bound with `-i 127.0.0.1`. Gateway already used `127.0.0.1`.

---

## 2. Corrections applied

1. **Ship approved model with Git/Docker**  
   - `.gitignore` exception: `!models/cmitra-model.tar.gz`  
   - `Dockerfile` **fails the build** if the model is missing; bakes copy under `/var/cmitra/models`  
   - `start.sh` restores model onto persistent disk if a volume mount hid `/var/cmitra`  

2. **Keep action server private**  
   - `deploy/render/run_actions.sh` sets `SANIC_HOST=127.0.0.1`  
   - Supervisor env exports `SANIC_HOST=127.0.0.1`  

3. **Supervisor logging to Render**  
   - Program stdout/stderr → `/dev/stdout` and `/dev/stderr` (no secrets intended; model path basename only)  

4. **Readiness**  
   - `/health` still requires Rasa + gateway + actions TCP; nginx alone is not “ready”  
   - Longer `startsecs` for Rasa model load  

5. **No retrain**, no dummy model, no spreadsheet changes, no SMS, no PDF generation.

---

## 3. Resource guidance

| Item | Guidance |
|------|----------|
| Model load | Can take minutes; set Render health grace **≥ 5–10 minutes** |
| Memory | Prefer **≥ 2 GB**, ideally **4 GB** for Rasa 3.6 + model |
| Evidence | Prior crash pattern matches missing model, not proven OOM |

---

## 4. Validation after redeploy

```text
curl -s https://cmitra-backend.onrender.com/health
# expect: {"status":"ok","rasa":true,"gateway":true,"actions":true}

curl -s -X POST https://cmitra-backend.onrender.com/webhooks/rest/webhook \
  -H "Content-Type: application/json" \
  -d "{\"sender\":\"healthcheck\",\"message\":\"/greet\"}"
```

Render logs should show Rasa **RUNNING** (not FATAL) and should **not** advertise 5055 as the public port.

Then set Vercel `frontend/config.js`:

```js
botBaseUrl: "https://cmitra-backend.onrender.com",
documentGatewayBase: "https://cmitra-backend.onrender.com",
```

---

## 5. Files touched

- `.gitignore`, `Dockerfile`
- `deploy/render/run_rasa.sh`, `run_actions.sh`, `start.sh`, `supervisord.conf`
- `models/cmitra-model.tar.gz` (tracked for deploy)
- This report
