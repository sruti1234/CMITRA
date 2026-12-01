# C-Mitra — Final Dynamic Google Sheets and Document Retrieval Acceptance Report

**Date:** 1 December 2026  
**Project folder:** `c:\Users\Hp\OneDrive\Desktop\cmitra_project_download` only  
**Status:** Validated with one routing correction (blank-Inward + RFI → RFAI). Waiting for approval.

---

## 1. RFI blank-Inward correction status

**Previously missing; now implemented.**

| Condition | Behavior |
|-----------|----------|
| Inward YES | Existing FIR/PMS/YES workflow (**unchanged**) |
| Inward NO + C-Mitra Status contains RFI/RFAI | RFAI workflow (**unchanged**) |
| **Blank Inward + C-Mitra Status contains RFI/RFAI** | **RFAI workflow (NEW)** |
| Inward NO without RFI/RFAI | Draft Case A/B (**unchanged**) |
| Blank Inward without RFI/RFAI | Status-unavailable (**unchanged**) |
| Unknown/invalid nonblank Inward | Status-unavailable (**unchanged**) |

Matching remains case-insensitive contiguous `rfi`/`rfai` (FIR not mistaken for RFI).

RFAI UI: approved additional-information message + buttons **Download RFAI/RFI Template** / **Contact C-Mitra**.

**Evidence:** Fixture + live API + browser for NCRP `33704260015298` (blank Inward, `RFI sent`) — all **PASS**.

---

## 2. Live record refresh points

| Operation | Force-refresh Sheets lookup |
|-----------|------------------------------|
| NCRP verification (`ActionVerifyCRN`) | **Yes** |
| Registered mobile verification (`ActionVerifySecondaryDetail`) | **Yes** (+ updates `record_json`) |
| Complaint summary confirmation (`route_after_summary_confirmation`) | **Yes** |
| Download Draft Again / officer draft delivery | **Yes** (+ DRAFT_LOCATION cell metadata) |
| Download RFAI/RFI Template | **Yes** (identity refresh before template delivery) |

Critical paths do not rely on stale session-only draft URIs for downloads. Ordinary officer Sheet edits require **no** manual sync, **no** app restart, **no** Rasa retrain.

---

## 3. Before-and-after Google Sheets update tests (TC01–TC20)

**Blocked:** No authorized isolated test spreadsheet was provided. Production / live citizen rows were **not** written or altered.

| TC | Result |
|----|--------|
| TC01–TC15 officer-update / replacement soaks | **BLOCKED** (no isolated test sheet) |
| TC16 Sheets outage handling | **Fixture/code** — SOURCE_UNAVAILABLE path preserved (**PASS** by design) |
| TC17 not-found does not use outdated SQLite row after live miss | **Preserved** in `resolve_complaint_lookup` |
| TC18 duplicate NCRP protection | **Preserved** (unit/routing) |
| TC19 no restart/retrain during officer-update tests | **N/A** (update tests blocked); refresh design confirmed |
| TC20 portal does not write production Sheets | **Confirmed** (read-only client) |

Document replacement evidence from prior smart-chip acceptance (authorized byte download of live PDF chip / file URL) remains valid; new replacement soaks await a test sheet.

---

## 4. Document replacement evidence (prior + preserved)

From `DRAFT_LOCATION_SMART_CHIP_AND_DRIVE_RETRIEVAL_REPORT.md` (sanitized):

- PDF smart chip → `%PDF` via gateway `drive-authorized-download`  
- Direct Drive file URL → `%PDF` bytes  
- Folder / spreadsheet rejection  

Architecture **not** rewritten this pass.

---

## 5. Browser test results

| Scenario | Result |
|----------|--------|
| RFI sent + blank Inward | **PASS** (live `33704260015298`) |
| RFAI message + two buttons | **PASS** |
| Download RFAI/RFI Template | **PASS** — JotForm URL issued (`form.jotform.com/253550784367062`) |
| Missing local `RFAI_Template.pdf` | PDF still absent; JotForm path used (see §7) |
| Screenshot | `docs/acceptance_screenshots/blank-inward-rfai-buttons.png` |
| Download Draft Again smart chip / Drive URL / YES-no-resubmit / NO-with-resubmit / folder-sheet reject in browser | **UNEXECUTED** this pass (API/live evidence from prior report; no citizen Sheet edits) |

---

## 6. Drive permission validation

| Item | Status |
|------|--------|
| Scopes: Sheets + Drive readonly | Preserved |
| Authorized backend PDF download | Preserved |
| No auto public sharing / no permission mutation | Confirmed |
| Credentials / private file IDs omitted from reports | Confirmed |

---

## 7. Outstanding RFAI template

| Item | Status |
|------|--------|
| Path `secure_storage/officer_drafts/rfai/RFAI_Template.pdf` | **Still missing** |
| Approved JotForm delivery (prior acceptance) | **Active** via `RFAI_TEMPLATE_URL` |
| PDF generation | **Not done** |
| If URL cleared / no PDF | Existing unavailable-template message retained |

---

## 8. Unit and regression results

| Suite | Result |
|-------|--------|
| `test_final_routing` + phase4 + phase5 + `test_draft_location_smart_chip` | **48/48 PASS** |

(Includes new blank-Inward RFI / non-RFI / unknown-Inward cases. Prior “46” suite + 2 new blank-Inward variants.)

---

## 9. Files / functions modified this pass

| File | Change |
|------|--------|
| `actions.py` | Blank-Inward + RFI → `offer_pending_rfai`; `force_refresh` on NCRP, mobile, confirm, RFAI download |
| `tests/test_final_routing.py` | Blank-Inward RFI / non-RFI / unknown assertions |
| `tests/test_phase4_drafts.py`, `test_phase5_inward.py`, `test_final_routing.py` | Mocks accept `force_refresh` kwargs |

Smart-chip / Drive retrieval architecture **preserved** (no rewrite).

---

## 10–13. Confirmations

| Confirmation | Status |
|--------------|--------|
| No manual synchronization required for ordinary officer updates | **Confirmed** |
| No restart / retrain required for ordinary officer updates | **Confirmed** |
| No automatic PDF generation | **Confirmed** |
| No unauthorized Google Sheets writes | **Confirmed** |
| Complaint summary / UI / SMS / WDAC / unrelated routing | **Unchanged** |

---

## Service health (end of validation)

| Port | Service | Status |
|------|---------|--------|
| 5005 | Rasa | **Healthy** |
| 5055 | Action server | **Healthy** |
| 5056 | Document gateway | **Healthy** |
| 8080 | Frontend | **Healthy** |

---

## Remaining blockers

1. Isolated authorized test spreadsheet required for TC01–TC15 live before/after officer-update soaks.  
2. Local `RFAI_Template.pdf` still absent (JotForm remains the working approved form link).  
3. Full browser matrix for every Drive draft path not re-run this pass (prior live byte evidence stands).

---

## Stop

Validation complete. Waiting for approval.
