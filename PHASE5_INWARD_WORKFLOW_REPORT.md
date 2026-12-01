# Phase 5 — Inward Receipt Status Workflow Report

**Project folder:** `cmitra_project_download` only  
**Date:** 28 November 2026  
**Status:** Phase 5 implementation complete for approval. Phase 3 remains deferred. Phase 4 remains conditionally accepted (not fully signed off).

---

## 1. Actual inward status field mapping

| Item | Live value |
|------|------------|
| Exact header | `Inward Receipt Status` (header-based lookup; aliases also accepted: `Inward Status`, `Inward`) |
| Related headers | `C-Mitra Status`, `DRAFT_GENERATED`, `DRAFT_LOCATION` |
| Mapping method | Header name (case-insensitive), not fixed column index |
| Sheets writes | None performed |

Normalization used by chatbot:

- **YES:** `yes`, `y`, `true`, `1`, `received`
- **NO:** `no`, `n`, `false`, `0`, `pending`
- **Unavailable / inconsistent:** blank, or any other value (e.g. `Maybe`) → status-unavailable path (no YES/NO assumption)

---

## 2. Actual observed inward status values

Live Google Sheets snapshot (same master dataset used by the running services):

| Raw value | Count |
|-----------|------:|
| `Yes` | 14 |
| `yes` | 1 |
| `No` | 6 |
| `NO` | 2 |
| blank / `None` | 2 |

**Relationship notes (observed):**

- RFI (`C-Mitra Status` = `RFI sent`) takes priority and never reaches inward messaging.
- `DRAFT_GENERATED` = `YES` is required before inward YES/NO branching.
- Live fixture used for Inward **NO** + draft available: NCRP `33704260015851` (`DRAFT_GENERATED=YES`, Drive `DRAFT_LOCATION`, `Inward Receipt Status=No`).
- Live fixture used for Inward **YES**: NCRP `33704260015238` (`Inward Receipt Status=Yes`, draft metadata present).

Google Sheets was **not** modified.

---

## 3. Exact Inward NO conversation

After greeting → self-service → NCRP → mobile → summary → `/confirm_summary`:

1. `Your complaint draft has been prepared by the C-Mitra officer. However, your signed complaint has not yet been received by the C-Mitra Helpdesk.`
2. `Would you like to download your complaint draft?`
   - **Yes – Download Draft** → `/speak_yes`
   - **No** → `/exit`

Context flag (no new trained slot): `saved_draft_pdf_path = __AWAITING_DRAFT_CHOICE__` so Yes/No cannot fall through to the initial greeting self-service start.

---

## 4. Exact Inward YES conversation

Observed for NCRP `33704260015238`:

1. `Your signed complaint has been received by the C-Mitra Helpdesk.`
2. Latest recorded registration status (NCRP, case category, Zero FIR / FIR-PMS fields, PS, recorded status as present on the row).
3. Investigation guidance (no fabricated recovery/refund claims).
4. Approved thank-you message.

No draft download offer. No courier / drop-box resubmission instructions. Phase 6 FIR/PMS decision tree **not** implemented.

---

## 5. Draft download and decline behavior

### Yes – Download Draft (`/speak_yes` while awaiting choice)

- Re-checks verified session (`crn` + `verification_value` + `record_json`).
- Re-checks RFI / draft / inward NO eligibility.
- Retrieves **existing** officer draft only via `resolve_officer_draft` + secure document gateway token.
- Does **not** generate a complaint draft or reference PDF.
- Does **not** claim the file was downloaded to the citizen device.
- Then displays signed-complaint submission instructions, helpline, timings, thank-you, and ends the workflow.

### No (`/exit` while awaiting choice)

- `No document download was started.`
- Citizen may use an officer-provided draft already in hand; otherwise contact an officer.
- Same submission instructions + helpline + timings + thank-you.
- No document generation or download.

### Missing / inaccessible draft (DRAFT_GENERATED=YES, Inward NO, resolve fails)

- `Your complaint draft has been marked as generated, but we are currently unable to retrieve the document...`
- Helpline + timings; submission instructions still provided if citizen already has a draft.

---

## 6. Submission instructions

Displayed after Inward NO Yes/No resolution (approved text):

- Review draft, print, sign by hand or left thumb impression.
- **Option 1 — Courier / Post:** Cyber-Mitra Helpdesk, Station House Office, Cybercrime Police Station, PO BOX #501, C/O Hyderabad GPO, Hyderabad – 500001.
- **Option 2 — Drop-box:** Cybercrime Police Station, Office of Commissioner of Police, Alimineti Madhava Reddy Flyover, Avanti Nagar, Basheer Bagh, Hyderabad, Telangana – 500029.
- Google Maps: `https://maps.app.goo.gl/7ecGc6X8tCwV8pcw7`
- Envelope: mention 14-digit NCRP in **bold and underlined** format.
- Helpline: `040-4189-3111`
- Service timings: `08:00 AM – 08:00 PM, all days.`

No additional addresses invented. Inward status is never auto-updated.

---

## 7. Modified and newly created files

### Modified (Phase 5)

| File | Change |
|------|--------|
| `actions.py` | Inward YES/NO/blank routing; offer/deliver/decline draft choice; submission instructions; `/speak_yes` and `/exit` context branches; phone validation allows Indian `6–9` mobiles; awaiting-choice sentinel in trained slot `saved_draft_pdf_path` |
| `domain.yml` | Slot `awaiting_draft_download_choice` prepared for future retrain (not loaded by current model) |
| `frontend/app.js` | Existing session/document helpers preserved (no redesign) |
| `tests/test_phase5_inward.py` | Fixture/unit coverage for inward helpers and routing |

### Supporting (from prior phases, still in use)

| File | Role |
|------|------|
| `officer_draft_access.py` | Officer draft resolve + token issue/validate/revoke |
| `document_gateway.py` | Secure document gateway `:5056` |
| `serve_frontend.py` | Frontend `:8080`; `/draft_archive` blocked |

### Created this phase

| File | Role |
|------|------|
| `PHASE5_INWARD_WORKFLOW_REPORT.md` | This report |
| `docs/phase5_screenshots/` | Browser screenshots (greeting / self-service) |
| `tests/test_phase5_inward.py` | Phase 5 unit tests |

---

## 8. Actual test results

| ID | Case | Method | Result |
|----|------|--------|--------|
| TC01 | Automatic greeting + three initial options | API + browser | **PASS** |
| TC02 | Live NCRP verification | API (live Sheets) | **PASS** |
| TC03 | Registered mobile verification | API (live Sheets) | **PASS** (also fixed rejection of valid mobiles starting with `6`) |
| TC04 | Complaint summary confirmation | API | **PASS** |
| TC05 | RFI priority over inward | API (live RFI row) | **PASS** |
| TC06 | Draft not generated | API (live non-YES draft row) | **PASS** |
| TC07 | Draft YES + Inward NO | API (`33704260015851`) | **PASS** |
| TC08 | Yes – Download Draft | API | **PASS** (`secure_document/<token>` issued; no download-success claim) |
| TC09 | No – download declined | API | **PASS** |
| TC10 | Courier address | API | **PASS** (`PO BOX #501`) |
| TC11 | Drop-box address | API | **PASS** (Basheer Bagh) |
| TC12 | Google Maps link | API | **PASS** |
| TC13 | NCRP envelope instructions | API | **PASS** |
| TC14 | Missing / inaccessible draft | Fixture (`offer_officer_draft_download`) | **PASS** |
| TC15 | Inward YES | API (`33704260015238`) | **PASS** |
| TC16 | Inward YES does not force resubmission | API | **PASS** |
| TC17 | Missing inward status | Fixture route | **PASS** |
| TC18 | Inconsistent inward status | Fixture route | **PASS** |
| TC19 | Unauthorized document access rejected | Gateway API (`sid` mismatch → 403) | **PASS** |
| TC20 | Expired session document access rejected | Gateway API (expired token → 401) | **PASS** |
| TC21 | Start New Session invalidates previous access | Token revoke API | **PASS** (revoke path; browser soak of full UI gate **not** re-run this phase) |
| TC22 | Continue Session preserves conversation | Code regression (`frontend/app.js`) | **PASS** (logic present; full UI soak remains Phase 4 open item) |
| TC23 | Fixed 10-minute session timer | Code regression (`SESSION_DURATION_MS = 10 * 60 * 1000`) | **PASS** (logic present; timed soak remains Phase 4 open item) |
| TC24 | Duplicate NCRP protection | API (`33704260015478`) | **PASS** |
| TC25 | No automatic complaint draft generation | API + code path | **PASS** |
| TC26 | No new complaint reference PDF generation | `ActionGeneratePdf` disabled message | **PASS** |
| TC27 | No unauthorized Google Sheets modifications | Code path / no write calls in Phase 5 | **PASS** (observation; Sheets not written) |
| TC28 | Four-service architecture | Health checks `:5005` `:5055` `:5056` `:8080` | **PASS** |

Unit tests: `python -m unittest tests.test_phase5_inward -v` → **6/6 OK**.

Real citizen rows were read only; no master-dataset updates for testing.

---

## 9. Browser screenshots

Saved under `docs/phase5_screenshots/`:

- `phase5-tc01-greeting.png` — automatic greeting, Connected, Session Timer
- `phase5-tc01-self-service.png` / `phase5-browser-self-service.png` — three initial options + Yes – Use Self-Service Portal

Inward YES/NO download branches were validated primarily via authenticated REST API against live Sheets (avoids embedding citizen PII in additional screenshot sets). Frontend design/layout unchanged.

---

## 10. Rasa retraining dependencies

**Do not retrain until WDAC / Code Integrity allowlisting is resolved. Existing working model preserved.**

| Item | State |
|------|--------|
| Current model | `models/cmitra-model.tar.gz` (unchanged; still operational) |
| Phase 5 Yes/No | Uses **existing** trained intents `/speak_yes` and `/exit` with action-server context check |
| Workaround | Awaiting-choice flag stored in trained slot `saved_draft_pdf_path` sentinel `__AWAITING_DRAFT_CHOICE__` because `awaiting_draft_download_choice` is **not** in the packaged model domain (SlotSet would be dropped) |
| Source-only (needs retrain to activate cleanly) | `domain.yml` slot `awaiting_draft_download_choice`; optional dedicated download-choice intent (not required for current Phase 5 operation) |
| `download_officer_draft` intent | Already in source NLU/rules; remains available after prior Phase 4 work; Phase 5 primary path uses `/speak_yes` / `/exit` buttons |

Untrained domain-only slot changes are **not** claimed as loaded by the running model.

---

## 11. Existing functionality regression results

Preserved and verified where exercised:

- Website design / logos / colors / layout (browser)
- Automatic greeting + three buttons
- NCRP + registered mobile verification + summary confirmation
- Live Sheets + 30s cache TTL + SQLite fallback (unchanged architecture)
- Duplicate NCRP protection
- Temporary RFI helpdesk routing (Phase 3 download/upload still deferred)
- Officer draft retrieval via secure gateway (token + `sid`)
- `/draft_archive` remains protected
- Four-service startup (`5005` / `5055` / `5056` / `8080`)
- Session timer + Continue / Start New Session code paths intact

---

## 12. Remaining blockers

### Phase 4 (still open — not fully signed off)

- Successful Rasa retraining (WDAC / Windows Code Integrity)
- New model validation after allowlisted retrain
- Complete TC19/TC21 session soak in browser (timer warning → Continue / Start New Session end-to-end)
- Completion notes from prior report: TC14/TC22/TC24 soak items as applicable to long-running UI validation
- Final officer document accessibility validation for all production Drive ACL cases

### Phase 5 residual / environment

- WDAC still blocks sklearn DLL load during `rasa train` — **do not bypass security policy**
- Clean domain slot for draft-choice remains deferred until authorized retrain
- Phase 6 Zero FIR / Final FIR / PMS decision tree **not started** (await approval)
- Phase 3 RFI document download/upload **still deferred** (no template)

### Explicit non-actions (honored)

- No WDAC disable / broad writable-directory allowlisting
- No automatic inward status update
- No automatic FIR registration
- No SMS
- No frontend redesign
- No credential exposure in logs/report

---

## Decision order (implemented)

Automatic greeting → three options → Yes self-service → 14-digit NCRP → registered mobile → summary → citizen confirmation → refresh latest record → **Pending RFI** → officer draft availability → **Inward Receipt Status** → next steps.

---

## Approval gate

Phase 5 Inward Receipt Status workflow is ready for review.

**Waiting for approval before starting Phase 6.**
