# C-Mitra — Stable Workflow Checkpoint Report

**Date:** 29 November 2026  
**Project folder used:** `c:\Users\Hp\OneDrive\Desktop\cmitra_project_download` only  
**Status:** Authoritative Inward-first workflow approved and frozen; stable local checkpoint created  
**Business logic changed this pass:** **No**

---

## 1. Checkpoint location

```
C:\Users\Hp\OneDrive\Desktop\cmitra_checkpoints\cmitra_inward_workflow_stable_20261129_010218
```

- Local filesystem only (Desktop `cmitra_checkpoints`).
- Files marked **read-only** after verification.
- Original project files were **not** deleted or modified for this checkpoint (source `actions.py` hash matches backup).
- No upload to any external repository or service.

Manifest inside backup: `CHECKPOINT_MANIFEST.txt`

---

## 2. Backup contents

| Category | Included |
|----------|----------|
| Source code | `actions.py`, `document_gateway.py`, `officer_draft_access.py`, `serve_frontend.py`, `google_sheets_data.py`, `ncrp_utils.py`, `sync_google_sheet.py`, `create_db.py`, `domain.yml`, `data/`, Rasa yml configs |
| Working Rasa model | `models/cmitra-model.tar.gz` (~21,071,157 bytes) |
| Configuration structure | `config.yml`, `credentials.yml`, `endpoints.yml`, `.env.example`, `config/README.txt`, credentials **placeholder** |
| Frontend | `frontend/` (no citizen draft PDFs) |
| Tests | `tests/` |
| Reports | Phase 1/3/4/5, FINAL Inward routing, FINAL acceptance |
| Startup instructions | `README.txt` |
| Dependencies | `requirements.txt` |
| Secure storage skeleton | `secure_storage/officer_drafts/README.txt`, `rfai/README.txt`, fixture `sample_officer_draft.pdf` |
| Docs / screenshots | `docs/`, `reports/` |

Approximate backup size: **~24.7 MB** (66 files), dominated by the working model.

---

## 3. Excluded sensitive files

| Exclusion | Reason |
|-----------|--------|
| `.env` | Environment secrets |
| `config/google_service_account.json` | Google service account credentials |
| `complaints.db` and other `*.db` / SQLite | Citizen complaint / token databases |
| `.venv/` | Local virtualenv (reinstall via `requirements.txt`) |
| `logs/` | May contain citizen session information |
| `.rasa/`, `.tmp*`, `__pycache__` | Runtime caches |
| Non-fixture officer drafts under `secure_storage/officer_drafts/` | Private complaint documents |
| `secure_storage/rfi_uploads/` | Citizen uploads |
| `frontend/draft_archive/*.pdf` | Draft archives |
| Document access tokens | Stored in excluded DB; not packaged |
| `excel_sample/`, `models/backup/`, `models/_broken/` | Non-essential / prior artifacts |

Original project retains `.env`, service account JSON, `complaints.db`, and the live model **unchanged**.

---

## 4. Current service health

Verified at checkpoint time (no new services introduced):

| Service | Port | Check | Result |
|---------|------|-------|--------|
| Rasa REST | 5005 | `GET /status` | **200** — model `cmitra-model.tar.gz`, model_id `277fe694cfd144fca7e8bd7994f75df6` |
| Action server | 5055 | `GET /health` | **200** `{"status":"ok"}` |
| Document gateway | 5056 | `GET /health` | **200** `{"status":"ok","service":"cmitra-document-gateway"}` |
| Frontend | 8080 | `GET /` | **200** |

---

## 5. Current working model

| Item | Value |
|------|-------|
| File | `models/cmitra-model.tar.gz` |
| Retrained this pass | **No** |
| WDAC bypass | **Not attempted** |
| Active intents used by frozen buttons | `/speak_yes`, `/contact_direct_officer` |

Source-only / inactive in loaded model (documented, not changed):

- Intent `download_officer_draft`
- Action `action_download_officer_draft`
- Slot `awaiting_draft_download_choice`

---

## 6. Existing test results (from acceptance; not re-run to force green)

| Suite / area | Result |
|--------------|--------|
| `test_final_routing` + `test_phase4_drafts` + `test_phase5_inward` | **29/29 PASS** (prior acceptance) |
| Live REST Inward branches / context buttons | **PASS** (see `FINAL_WORKFLOW_ACCEPTANCE_REPORT.md`) |
| Gateway token security | **PASS** |
| Session timer via `__cmitraSessionTest` | **PASS** |
| Full `tests/` discover | 2 **pre-existing** Phase 1 failures (seed count 25 vs 26) — **not** altered |

Assertions were **not** changed merely to make the suite pass.

---

## 7. Outstanding items (documented only; implementation unchanged)

1. **Approved `RFAI_Template.pdf` missing** — expected at `secure_storage/officer_drafts/rfai/RFAI_Template.pdf` (PDF); unavailable message retained.  
2. **RFI records with blank Inward Receipt Status** — must not be auto-treated as NO; officers correct separately; live Sheets not modified.  
3. **Unresolvable officer draft locations** — some YES-pending rows mark draft generated without a retrievable path → safe unable-to-retrieve.  
4. **Phase 1 seed-count assertions** — expect 25 records; environment has 26.  
5. **WDAC retraining restriction** — cannot retrain on this Windows host without IT allowlist; working model preserved.  
6. **Source-only inactive Rasa intent/action/slot** — `download_officer_draft` / `action_download_officer_draft` / `awaiting_draft_download_choice`.  
7. **Remaining browser click-path tests** — not every branch was clicked end-to-end in UI (API/fixture covered).  
8. **Live PMS validation** — unit + fixture PASS; live REST PMS soak not completed this freeze.  
9. **Actual authorized Google Drive document opening** — token/redirect path issued for live Case A; full browser “open file” confirmation still outstanding.  
10. **Real elapsed-time session timer validation** — behavioral tests used `__cmitraSessionTest` clock control; multi-minute wall-clock soak not required for this checkpoint.

---

## 8. Frozen workflow (approved — do not change)

Preserve without message/button/routing/UI redesign:

- NCRP + mobile verification  
- Complaint summary + confirmation  
- Inward-first routing  
- PS FIR Date / ZERO FIR / PMS / YES processing-pending  
- Inward NO RFI/RFAI / NO draft submission / Screen 10  
- Secure document retrieval  
- Existing session timer  

---

## 9. Confirmations

| Confirmation | Status |
|--------------|--------|
| No business logic changed | **Confirmed** |
| No complaint PDF generation | **Confirmed** |
| No Google Sheets / citizen record modification | **Confirmed** |
| No Rasa retrain | **Confirmed** |
| No SMS / UI redesign / extra services | **Confirmed** |
| Sensitive data excluded from portable backup | **Confirmed** |
| Original project intact | **Confirmed** |

---

## Stop

Stable checkpoint created and verified. Waiting for further approval.
