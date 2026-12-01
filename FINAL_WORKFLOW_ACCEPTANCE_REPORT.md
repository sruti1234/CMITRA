# C-Mitra — Final Workflow Acceptance Report

**Date:** 29 November 2026  
**Project folder used:** `c:\Users\Hp\OneDrive\Desktop\cmitra_project_download` only  
**Scope:** Authoritative Inward-first status-routing acceptance validation  
**Code changes in this pass:** None (validation and reporting only)  
**Status:** Validation complete. Waiting for approval.

---

## Verdict

The frozen Inward-first workflow remains unchanged and is **accepted for continued development** based on unit, fixture, live API, gateway, and browser/session behavioral evidence below.  
**Remaining blocker:** approved `RFAI_Template.pdf` is still absent (expected path documented; missing-template message preserved).

---

## 1. Authoritative workflow freeze (unchanged)

Preserved sequence:

**NCRP verification → Registered mobile verification → Complaint summary → Confirmation → Inward Receipt Status**

| Branch | Condition | Outcome |
|--------|-----------|---------|
| Inward YES | PS FIR Date available | FIR sent to respective police station |
| Inward YES | PS FIR Date empty + ZERO FIR | Zero FIR number |
| Inward YES | PS FIR Date empty + PMS | PMS number |
| Inward YES | PS FIR Date empty + FIR or Petty? empty | Signed complaint received + **Download Draft Again** + **Contact C-Mitra** |
| Inward NO | Pending RFI/RFAI | **Download RFAI Template** + **Contact C-Mitra Helpdesk** |
| Inward NO | No RFI/RFAI + officer draft available | Signed draft not received + **Download Draft Again** |
| Inward NO | No RFI/RFAI + Case B | Screen 10 Contact Officer |
| Blank / unknown Inward | — | Existing safe status-unavailable handling |

**Confirmed not introduced:** extra routing conditions; blank Inward treated as NO; RFI checked before Inward; live Sheets edits.

---

## 2. Google Sheets data preservation

| Check | Result |
|-------|--------|
| Live RFI-sent rows with blank Inward left unmodified | **PASS** (read-only validation) |
| Blank Inward not auto-interpreted as NO | **PASS** (fixture + live blank) |
| RFI/RFAI not evaluated before Inward | **PASS** (code path + blank live row → unavailable, not RFAI buttons) |
| No unauthorized Sheets writes during validation | **PASS** (`actions.py` routing has no sheet write/update/append calls) |

RFI/RFAI branch validated with **isolated fixtures** only for pending-Inward-NO cases.

---

## 3. RFAI template requirements

| Item | Value |
|------|-------|
| Expected filename | `RFAI_Template.pdf` |
| Supported format | PDF |
| Required storage location | `secure_storage/officer_drafts/rfai/` |
| Present now | **No** (directory exists; PDF absent) |
| Replacement generated | **No** |
| User-facing behavior | Existing unavailable message preserved |

**Exact missing-template message observed (fixture `/speak_yes` with `CTX_RFAI_TEMPLATE`):**

> We are currently unable to provide the RFAI form through the self-service portal.  
> Please contact the C-Mitra Helpdesk for assistance in obtaining and completing the required form.

### Directory protection

| Check | Result |
|-------|--------|
| Path under `SECURE_DRAFT_ROOT` (`secure_storage/officer_drafts`) | **PASS** |
| HTTP direct `/secure_storage/...` via frontend `:8080` | **404** (not served) |
| `/draft_archive/` via frontend | **403** |
| Document access only via gateway token + matching `sid` | **PASS** |

`secure_storage/officer_drafts/rfai/README.txt` instructs placing only the officer-approved original; do not invent a template.

---

## 4. Actual browser test results

Frontend: `http://127.0.0.1:8080/` with loaded Rasa model (no retrain).  
Safe live CRN used for UI: `33704260015237` (read-only; no Sheets writes).

| # | Scenario | Method | Result | Notes |
|---|----------|--------|--------|-------|
| B1 | Greeting + session timer visible | Browser | **PASS** | Timer shown; Connected |
| B2 | Inward YES pending UI (Download Draft Again + Contact C-Mitra) | Browser | **PASS** | Screenshot `acceptance-yes-pending-buttons.png` |
| B3 | Download Draft Again (YES) — no signed-complaint resubmission text | Browser | **PASS** | No `PO BOX #501`; retrieval unavailable message for this live draft location |
| B4 | Session 10-minute duration | Browser CDP `__cmitraSessionTest` | **PASS** | `SESSION_DURATION_MS = 600000` |
| B5 | Timer does not reset on ordinary advance | Browser CDP | **PASS** | `startedAt` unchanged; remaining decreases |
| B6 | Two-minute expiry warning | Browser CDP + screenshot | **PASS** | Gate: Continue Session; message includes “2 minutes”; timer ~01:58 |
| B7 | Continue Session | Browser CDP | **PASS** | Returns to active; gate hidden |
| B8 | Start New Session | Browser CDP | **PASS** | New `senderId`; phase active |
| B9 | Full click-path for PS FIR / Zero / PMS / RFI / Screen 10 | Browser | **UNEXECUTED** | Covered by live REST API + fixtures (below); UI not re-driven for every branch to avoid long live soaks |
| B10 | Contact C-Mitra button click in YES UI | Browser | **UNEXECUTED** | Covered by live API `/contact_direct_officer` on YES pending session |

Screenshots (safe UI / session / YES pending):

- `docs/acceptance_screenshots/acceptance-session-ui.png`
- `docs/acceptance_screenshots/acceptance-session-warning.png`
- `docs/acceptance_screenshots/acceptance-yes-pending-buttons.png`
- `docs/acceptance_screenshots/acceptance-yes-download-no-resubmit.png`
- `docs/acceptance_screenshots/greeting-timer.png`

---

## 5. Actual API test results (REST `:5005`)

Live records used **read-only**. No citizen row updates.

| Key | Result | Evidence |
|-----|--------|----------|
| `LIVE_PS_FIR` | **PASS** | FIR sent to respective police station + PS name |
| `LIVE_ZERO` | **PASS** | Zero FIR registration message + number |
| `LIVE_YES_PENDING` | **PASS** | Signed complaint received; buttons exactly `Download Draft Again`, `Contact C-Mitra` |
| `LIVE_YES_CONTACT` | **PASS** | `/contact_direct_officer` → Helpdesk/Helpline; no NCRP re-prompt |
| `LIVE_YES_CONTACT_NO_VERIFY` | **PASS** | Did not restart verification |
| `LIVE_YES_DOWNLOAD` | **PASS** | `/speak_yes` → `secure_document/` **or** unable-to-retrieve; **no** `PO BOX #501` |
| `LIVE_NO_CASEA` | **PASS** | Signed draft not received; button `Download Draft Again` |
| `LIVE_NO_DOWNLOAD` | **PASS** | `/speak_yes` → `secure_document/` **with** resubmission (`PO BOX #501`) |
| `LIVE_SCREEN10` | **PASS** | “An officer will generate your complaint draft…” |
| `LIVE_BLANK_SAFE` | **PASS** | Blank Inward (`33704260015298`) → status unavailable / Helpdesk |
| `LIVE_BLANK_NOT_RFI` | **PASS** | No Download RFAI Template |

### Fixture / action-level (isolated; not live Sheets)

| Key | Result |
|-----|--------|
| PMS branch (`route_inward_yes`) | **PASS** — PMS category + PMS number |
| RFI/RFAI pending (`route_inward_no`) | **PASS** — buttons `Download RFAI Template`, `Contact C-Mitra Helpdesk` |
| RFAI missing template (`CTX_RFAI_TEMPLATE` + `/speak_yes`) | **PASS** — unavailable form message |
| Blank Inward (`route_after_summary_confirmation`) | **PASS** — unavailable; not treated as NO |
| YES Download Draft Again no-resubmit (`CTX_DRAFT_AGAIN_NO_RESUBMIT`) | **PASS** — `secure_document/` present; no `PO BOX #501` |

---

## 6. Unit test results

| Suite | Result |
|-------|--------|
| `tests.test_final_routing` + `tests.test_phase4_drafts` + `tests.test_phase5_inward` | **29/29 PASS** |
| Full `tests/` discover | **33 PASS, 1 skipped, 2 FAIL** |

The 2 failures are **pre-existing Phase 1 SQLite seed count assertions** (`25` expected vs `26` present) and are **out of scope** for this Inward workflow acceptance. They are not regressions of the frozen routing.

---

## 7. PMS branch validation

| Layer | Result |
|-------|--------|
| Unit (`test_inward_yes_pms`) | **PASS** |
| Fixture `route_inward_yes` with `FIR or Petty?=PMS` + valid PMS number | **PASS** |
| Live PMS end-to-end via REST | **UNEXECUTED** this pass (live PMS row may not meet empty PS FIR Date + valid number simultaneously; fixture + unit cover branch) |

---

## 8. All four context-specific button results

Reuse of trained intents `/speak_yes` and `/contact_direct_officer` with context in `saved_draft_pdf_path`:

| Button | Context | Intent | Result |
|--------|---------|--------|--------|
| Download Draft Again | Inward YES (`CTX_DRAFT_AGAIN_NO_RESUBMIT`) | `/speak_yes` | **PASS** — no resubmission instructions |
| Contact C-Mitra | Inward YES | `/contact_direct_officer` | **PASS** — Helpdesk; no verification restart |
| Download Draft Again | Inward NO Case A (`CTX_DRAFT_AGAIN`) | `/speak_yes` | **PASS** — includes resubmission instructions |
| Download RFAI Template | Inward NO RFI (`CTX_RFAI_TEMPLATE`) | `/speak_yes` | **PASS** — missing-template handling |
| Contact C-Mitra Helpdesk | Inward NO RFI | `/contact_direct_officer` | **PASS** (button payload + intent active; Helpdesk content) |

No accidental restart of initial greeting/verification from these intents in API checks.

---

## 9. Session timer behavioral test results

Executed via `window.__cmitraSessionTest` on the live mock UI (not code inspection alone).

| Test | Result |
|------|--------|
| Fixed 10-minute session | **PASS** (`600000` ms) |
| Timer does not reset on ordinary messages / clock advance | **PASS** |
| Warning at ≥8 minutes (2 minutes remaining) | **PASS** |
| Continue Session | **PASS** |
| Start New Session | **PASS** |

---

## 10. Document security test results

Gateway `:5056` path `/documents/<token>?sid=...`

| Test | Result |
|------|--------|
| Authorized local file retrieval | **PASS** (HTTP 200 PDF, fixture) |
| Unauthorized / wrong `sid` | **PASS** (403 `session_mismatch`) |
| Missing `sid` | **PASS** (403) |
| Expired token | **PASS** (401 `token_expired`) |
| Revoke after new session (`revoke_tokens_for_sender`) | **PASS** (401 `token_revoked`) |
| Token bound to specific NCRP id | **PASS** (record embeds `ncrp_id`) |
| Cross-session access with mismatched sender | **PASS** (403) |
| Authorized Google Drive retrieval (live Case A offer) | **PASS** (API issued `secure_document/` for Drive Case A `33704260015851`) |
| Frontend blocks `/draft_archive/` | **PASS** (403) |

Security mechanisms were not weakened.

---

## 11. Rasa compatibility

| Item | Status |
|------|--------|
| Existing working model preserved | **Yes** (no `rasa train`; WDAC not bypassed) |
| New buttons via existing intents | **Yes** (`/speak_yes`, `/contact_direct_officer`) |

### Source-only / inactive in loaded model

Present in **source** `domain.yml` / NLU / rules but **absent or inactive** in packaged model `components/domain_provider/domain.yml`:

| Item | In loaded model |
|------|-----------------|
| Intent `download_officer_draft` | **Inactive / absent** |
| Action `action_download_officer_draft` | **Inactive / absent** |
| Slot `awaiting_draft_download_choice` | **Inactive / absent** (runtime uses `saved_draft_pdf_path` sentinels) |

Still present in loaded model (not newly required for this freeze):

| Item | In loaded model |
|------|-----------------|
| `action_generate_pdf` | Present, but runtime refuses auto PDF generation |
| `speak_yes` / `action_handle_yes` | Active |
| `contact_direct_officer` | Active |
| `confirm_summary` | Active |

No unnecessary retraining performed.

---

## 12. Confirmations required by acceptance

| Confirmation | Status |
|--------------|--------|
| Approved business logic unchanged this pass | **Confirmed** (validation only; no routing edits) |
| No automatic PDF generation in workflow | **Confirmed** (`ActionGeneratePdf` disabled path; workflow does not call generation). Legacy `generate_pdf_for_record` helper remains in source but is not used by the frozen Inward flow |
| No unauthorized Google Sheets writes | **Confirmed** |
| Blank Inward safe handling retained | **Confirmed** |
| Live RFI blank-Inward rows not modified | **Confirmed** |

---

## 13. Remaining blockers

1. **Approved RFAI template file missing** — place officer-approved `RFAI_Template.pdf` at `secure_storage/officer_drafts/rfai/`. Until then, Download RFAI Template correctly shows the unavailable message.  
2. **Optional follow-up (not a logic blocker):** some live YES-pending rows are marked draft-generated without a resolvable `DRAFT_LOCATION` → “unable to retrieve” (safe); officers should correct locations separately.  
3. **WDAC / retrain:** still blocked if/when new dedicated intents are desired; current buttons work without retrain.  
4. **Pre-existing Phase 1 unit failures** (seed count 26≠25) — unrelated to Inward freeze.

---

## 14. Test status legend summary

| Category | Passed | Failed | Blocked | Unexecuted |
|----------|--------|--------|---------|------------|
| Unit (routing/phase4/5) | 29 | 0 | 0 | 0 |
| Live REST branch/button | 11 | 0 | 0 | 0 |
| Fixture PMS/RFI/blank/RFAI-missing | 5 | 0 | 0 | 0 |
| Gateway / token security | 8 | 0 | 0 | 0 |
| Browser session timer | 5 | 0 | 0 | 0 |
| Browser YES pending + YES download no-resubmit | 2 | 0 | 0 | 0 |
| Browser every remaining branch click-path | — | — | — | Listed in §4 B9–B10 (API-covered) |
| RFAI template download success | — | — | **1** (file absent) | — |
| SMS / UI redesign / extra features | — | — | — | Out of scope (not run) |

---

## 15. Services used during validation

| Service | Port | Role |
|---------|------|------|
| Rasa REST | 5005 | Conversation API |
| Rasa actions | 5055 | Custom actions |
| Document gateway | 5056 | Tokenized draft access |
| Frontend | 8080 | Mock UI + session timer |

---

## Stop

Validation and this report are complete. **No further implementation** until approval.
