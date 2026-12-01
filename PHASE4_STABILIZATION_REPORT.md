# C-Mitra Phase 4 Stabilization & End-to-End Validation Report

**Date:** 2026-11-28  
**Phase 5/6:** Not started  
**Phase 3 RFI download/upload:** Still **DEFERRED / incomplete**

**Phase 4 full sign-off:** **Not claimed** — new Rasa model training remains blocked by Windows Code Integrity; existing model preserved and exercised for all flows that do not require the new packaged intent.

---

## 1. Rasa training failure — root cause

| Item | Value |
| --- | --- |
| Python | 3.10.11 |
| Executable | `C:\Users\Hp\OneDrive\Desktop\cmitra_project_download\.venv\Scripts\python.exe` |
| venv | Project `.venv` only |
| Rasa | 3.6.21 |
| Rasa SDK | 3.6.2 |
| scikit-learn | 1.1.3 |
| numpy / scipy | 1.23.5 / 1.10.1 |

**Complete error (latest train attempt):**

```text
ImportError: DLL load failed while importing _hashing_fast:
An Application Control policy has blocked this file.
```

Import chain: `rasa train` → `CountVectorizer` → `sklearn.feature_extraction._hash` → `_hashing_fast`.

**Exact blocked DLL path:**

```text
C:\Users\Hp\OneDrive\Desktop\cmitra_project_download\.venv\Lib\site-packages\sklearn\feature_extraction\_hashing_fast.cp310-win_amd64.pyd
```

Earlier failure also blocked:

```text
...\sklearn\utils\_weight_vector.cp310-win_amd64.pyd
```

**Windows Code Integrity (Operational) evidence:**

- Policy ID: `{0283ac0f-fff1-49ae-ada1-8a933130cad6}`
- Message: process `...\Python310\python.exe` attempted to load the `.pyd` that **did not meet the Enterprise signing level requirements** / violated code integrity policy.

**Classification:** Enforced **WDAC / Application Control (Enterprise signing)** policy — **not** a corrupted venv and **not** an incompatible Rasa/sklearn pin for Rasa 3.6.21. Simple imports sometimes succeed after caching; `rasa train` still hits blocked loads.

**Not done (per instructions):** No Defender/Smart App Control/WDAC disable; no security bypass.

### Administrator action required

Allowlist (WDAC FilePath / publisher exception) for project `.venv` sklearn native extensions, at minimum:

- `...\sklearn\feature_extraction\_hashing_fast.cp310-win_amd64.pyd`
- `...\sklearn\utils\_weight_vector.cp310-win_amd64.pyd`
- Preferably the whole folder:  
  `...\cmitra_project_download\.venv\Lib\site-packages\sklearn\**\*.pyd`

Then re-run:

```text
.venv\Scripts\python.exe -m rasa data validate
.venv\Scripts\python.exe -m rasa train --fixed-model-name cmitra-model
```

---

## 2. Model training status

| Step | Result |
| --- | --- |
| Backup existing model | **Done** → `models/backup/cmitra-model-backup-20261128-204931.tar.gz` |
| `rasa data validate` | **PASS** (warnings only for unused legacy intents/utterances) |
| `rasa train --fixed-model-name cmitra-model` | **FAIL** (WDAC) |
| New model generated | **No** |
| `download_officer_draft` inside loaded model | **False** (inspected archive) |
| Loaded runtime model | Existing `models/cmitra-model.tar.gz` (preserved) |

**Mitigation without new model:** Frontend intercepts **Download Officer Draft** and uses the already-issued `secure_document/<token>` link via the document gateway (works with current model). Action `action_download_officer_draft` is registered on the action server when/if the intent is recognized after a future retrain.

---

## 3. Four-service health

| Service | Port | Result |
| --- | --- | --- |
| Rasa API | 5005 | PASS — `Hello from Rasa: 3.6.21` |
| Action server | 5055 | PASS — `{"status":"ok"}` (includes `action_download_officer_draft`) |
| Frontend (`serve_frontend.py`) | 8080 | PASS — UI 200 |
| Document gateway | 5056 | PASS — health JSON ok |
| `GET /draft_archive/` | 8080 | **403** (blocked; documents preserved if present — folder currently has README only) |

Frontend is served from `frontend/` only. Credentials, `.env`, SQLite, and `secure_storage/` are outside that root.

---

## 4. Document gateway security audit

| Control | Status |
| --- | --- |
| Cryptographic tokens (`secrets.token_urlsafe(32)`) | Yes |
| Token + **sender session id (`sid`)** required | Yes |
| Expiry enforced server-side | Yes (401) |
| Revoke on Start New Session (`POST /revoke`) | Yes |
| Cross-session / cross-complaint rejection | Yes (403 `session_mismatch`) |
| Path restricted to `secure_storage/officer_drafts/` | Yes |
| Path traversal rejected | Yes |
| Non-Drive URLs rejected | Yes |
| Drive: 302 redirect only; permissions unchanged | Yes — **redirect ≠ confirmed file download** |
| No credential / document body logging | Yes (path-only access logs) |
| `frontend/draft_archive` public HTTP | Blocked by `serve_frontend.py` |

---

## 5. Live draft metadata inconsistencies (no citizen PII)

| Observation | Count / note |
| --- | --- |
| Sheet rows | 25 |
| Unique NCRP | 23 |
| `DRAFT_GENERATED=YES` | 3 |
| `LAST_UPDATED` blank | 25 / 25 |
| Drive URL location | 1 (Inward NO) — retrievable via redirect |
| Bare filename / non-file label locations | 2 — inaccessible until officers place files under secure storage or fix Sheets |
| Duplicate NCRPs | `33704260015478`, `23704260025549` (still blocked) |

No automatic metadata fixes applied.

---

## 6. Test results

### Executed (API / gateway / unit / browser)

| ID | Result | Notes |
| --- | --- | --- |
| TC01 | **PASS** | Auto greeting + portal question (browser + API) |
| TC02 | **PASS** | Three buttons (browser + API) |
| TC03 | **PASS** | Live Sheets NCRP → mobile prompt |
| TC04 | **PASS** | Invalid / missing NCRP handling |
| TC05 | **PASS** | Correct mobile → summary |
| TC06 | **PASS** | Wrong mobile (valid 10-digit) → mismatch + attempts |
| TC07 | **PASS** | Summary + confirm path |
| TC08 | **PASS** | Deny summary → officer/helpdesk wording |
| TC09 | **PASS** | `RFI sent` → helpdesk text; no RFI download UI |
| TC10 | **PASS** | Draft not generated message |
| TC11 | **PASS** | Download Officer Draft button returned by actions |
| TC12 | **PASS** | Fixture local PDF via gateway + sid |
| TC13 | **PASS** | Drive offer issues `secure_document/` (redirect path) |
| TC15 | **PASS** | Inward YES → status messaging; no force download |
| TC16 | **PASS** | Bad token 404 |
| TC17 | **PASS** | Expired token 401 |
| TC18 | **PASS** | Wrong sid 403 |
| TC20 | **PASS** | Revoke after “new session” semantics |
| TC23 | **PASS** | Duplicate NCRP blocked |
| TC25 | **PASS** | Auto PDF generation disabled |
| Unit suite | **PASS** | Phase1 + Phase4 tests |

### Browser screenshots captured this session

- Greeting + Connected + Session Timer  
- Three buttons + Yes selection + NCRP prompt  
- Timer observed decreasing (10:00 → ~08:xx) without reset on interaction  

### Not fully executed / not marked PASS

| ID | Status |
| --- | --- |
| TC14 | **Partial** — resolver unit coverage; no dedicated live UI run on blank YES location |
| TC19 | **Not fully executed** — UI 10‑min wait not run end-to-end; token TTL + interactive gate implemented |
| TC21 | **Not fully executed** — Continue Session not click-tested in browser this run |
| TC22 | **Partial** — timer countdown observed; not instrumented against every message |
| TC24 | **Partial** — fallback duplicate safety covered in prior unit/simulation; not re-broken live Sheets |
| TC26 | **PASS (observation)** — no Sheets write APIs used by chatbot; not a formal Sheets audit log pull |

---

## 7. Modified / created files (this stabilization)

- `officer_draft_access.py` — session-bound tokens, revoke  
- `document_gateway.py` — `sid` required; `/revoke`  
- `serve_frontend.py` — safe frontend server; blocks `/draft_archive`  
- `frontend/app.js` — sid on downloads; revoke on Start New Session; draft button fallback  
- `frontend/draft_archive/README.txt`  
- `README.txt` — four-service startup  
- `PHASE4_STABILIZATION_REPORT.md` (this file)  
- `models/backup/cmitra-model-backup-*.tar.gz`

---

## 8. Startup commands (authoritative)

From project root, four terminals, project `.venv`:

```text
.venv\Scripts\python.exe -m rasa run actions
.venv\Scripts\python.exe -m rasa run --enable-api --cors "*" --port 5005 --model models\cmitra-model.tar.gz
.venv\Scripts\python.exe serve_frontend.py
.venv\Scripts\python.exe document_gateway.py
```

Open `http://127.0.0.1:8080` — never serve from project root.

---

## 9. Remaining blockers

1. **WDAC allowlist** required before a new model containing `download_officer_draft` can be trained.  
2. Phase 3 RFI template still missing.  
3. Some live `DRAFT_LOCATION` values are not real files (officer data cleanup).  
4. Duplicate NCRP rows still in Sheets.  
5. Full browser coverage of Continue Session / full 10‑minute expiry UI still pending a dedicated timer soak test.

---

## 10. Verdict

Services are up; Google Sheets live verification and Phase 4 routing work with the **existing** model. Document gateway security hardened. **Phase 4 is not marked fully complete** until WDAC allows retrain and the new model is loaded and re-validated.
