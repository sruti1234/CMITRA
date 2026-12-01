# C-Mitra Phase 3 — RFI Inspection Result (STOPPED for template)

**Date:** 2026-11-28  
**Decision:** Phase 1 safety fixes completed. **Phase 3 RFI download/upload remains DEFERRED / INCOMPLETE** pending the approved RFI template file. No invented template was created. Phase 4 proceeded separately with temporary RFI helpdesk messaging only.

---

## 1. Phase 1 safety regression results

| Check | Result |
| --- | --- |
| Live Sheets enabled + chatbot uses live source | **PASS** (`source=google_sheets`, `live=true`, freshness=`live`) |
| TTL auto-refetch without restart / manual sync | **PASS** (expiry forces live refetch; in-window cache hit) |
| Authorized cell-write visibility test | **Not performed** — master sheet was not modified without an explicit write authorization |
| Duplicate NCRPs blocked on live path | **PASS** (`duplicate_inconsistent`, no record returned) |
| Duplicate NCRPs blocked on SQLite fallback | **PASS** after fix (known-duplicate list + multi-row cache collision) |
| Sync silent overwrite of conflicting duplicates | **Fixed** — conflicting duplicate NCRPs are **skipped** on upsert; listed in `known_duplicate_ncrps` |
| Worksheet rows vs unique NCRP | **25 rows / 23 unique NCRP IDs** |
| Credentials outside frontend HTTP root | **PASS** (`config/` not under `frontend/`); README warns never to serve from project root |
| Credential contents not logged | **PASS** |
| Existing 25 records preserved | **PASS** (no truncate) |
| Unit tests `tests.test_phase1_sheets` | **OK** (5 passed, 1 skipped) |

Known duplicates (unchanged in Google Sheets; not deleted/merged):

- `33704260015478`
- `23704260025549`

---

## 2. Actual RFI-related headers and status values

### Headers (live `Data` sheet — 29 columns)

No dedicated column named RFI / RFIA / RFAI.

Relevant existing columns:

| Header | Role for RFI detection |
| --- | --- |
| **C-Mitra Status** | **Primary RFI signal** |
| Admin Status | Numeric (`1` for all current rows) — not used as RFI flag |
| Remarks of C-Mitra Officer | Scanned for RFI tokens; current values are mostly draft notes |
| Inward Receipt Status / FIR fields / DRAFT_* | Used only **after** RFI branch is cleared |

### Observed `C-Mitra Status` values (live)

| Value | Count |
| --- | --- |
| `0-FIR Filed by C-Mitra` | 16 |
| **`RFI sent`** | **2** |
| `draft sent` | 2 |
| `NRV sent` | 1 |
| `Call not lifting` / `call not lifting` | 2 |

### Rows currently matching pending RFI

| NCRP ID | C-Mitra Status |
| --- | --- |
| `33704260015298` | `RFI sent` |
| `33704260015890` | `RFI sent` |

`detect_explicit_rfi()` already returns **True** for these (token `rfi` inside `RFI sent`). Empty unrelated fields do **not** trigger RFI.

No current live values of `RFIA` or `RFAI` were observed. Alias support remains token-based (`rfi` / `rfia` / `rfai` / “request for information”) on status/remarks fields.

---

## 3. RFI field mapping (proposed — uses existing data only)

| Concept | Mapping |
| --- | --- |
| Pending RFI / RFIA / RFAI | `C-Mitra Status` (or Remarks) contains token `rfi` / `rfia` / `rfai` or phrase “request for information” |
| Current pending value | **`RFI sent`** |
| Not RFI | e.g. `draft sent`, `0-FIR Filed by C-Mitra`, empty fields |

**No new Google Sheets column is required** for detection of current pending RFI rows.

If officers later introduce a dedicated column, approve that schema change before code changes.

---

## 4. Approved template availability — BLOCKER

| Item | Status |
| --- | --- |
| Approved RFI template (`.docx` / `.pdf`) in project | **MISSING** |
| `frontend/draft_archive` officer drafts | Not an RFI template |
| Existing download helper in `frontend/app.js` | Present for `draft_archive/` / `generated_pdfs/` links only |
| Existing upload control in chatbot UI | **Not present** |

Per authorization: **do not invent a replacement template**.

---

## 5. Phase 3 work intentionally not completed

Stopped before implementing:

- Download RFI Form button + personalized template copy
- Prefill NCRP / Complaint Type into template
- Upload control, storage, validation pipeline
- Officer notification of uploaded RFI forms
- Full TC05–TC19 download/upload test battery

Existing post-confirmation path still routes explicit RFI to helpdesk text (no false draft/FIR progress). Full citizen download/upload flow awaits the template.

---

## 6. Files modified in this safety pass (not full Phase 3)

| File | Change |
| --- | --- |
| `actions.py` | Duplicate-safe SQLite fallback; do not return records for `duplicate_inconsistent` |
| `sync_google_sheet.py` | Skip conflicting duplicate NCRP upserts; persist `known_duplicate_ncrps` |
| `README.txt` | Warn against serving HTTP from project root (credential exposure) |
| `PHASE3_RFI_STATUS_AND_BLOCKER.md` | This report |

---

## 7. Requested from project administrator (to resume Phase 3)

Please supply **one** of the following and confirm placement path:

1. **Approved RFI template file** (preferred: `.docx` or `.pdf`), and  
2. Confirmation of allowed upload formats/size (if not already standardized), and  
3. Optional: whether `C-Mitra Status = "RFI sent"` is the sole official pending-RFI value, or list any other approved values (e.g. `RFIA sent`, `RFAI pending`).

Suggested template path once supplied:

`templates/rfi/CMitra_RFI_Form.docx`  
(or another approved path you specify)

After the file is placed, Phase 3 can complete: download button, verified-session upload, protected storage, and mandatory tests TC01–TC23.

---

## 8. Screenshots

Not captured — RFI UI workflow was not implemented in this stop-point. Screenshots will be provided when Phase 3 download/upload UI is completed after the template arrives.
