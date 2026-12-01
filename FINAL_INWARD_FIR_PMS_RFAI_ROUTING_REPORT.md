# Final Authoritative Inward, FIR/PMS and RFI/RFAI Status Routing Report

**Date:** 29 November 2026  
**Project folder used:** `cmitra_project_download` only  
**Status:** Implementation complete for approval. No additional phase started.

---

## 1. Project folder used

`c:\Users\Hp\OneDrive\Desktop\cmitra_project_download`

No other project version was used or merged.

---

## 2. Initial audit findings

| Area | Finding |
|------|---------|
| Previous routing | Draft availability / Final FIR / Zero FIR checked **before** Inward in places; RFI was global-first |
| Phase 5 Inward | Inward YES/NO draft messaging existed but conflicted with new authoritative order |
| Mandatory correction (prior) | Final FIR → Zero FIR → Inward (now **superseded**) |
| PDF generation | `ActionGeneratePdf` / `ActionGenerateDraft` already refused generation; helpers unused in workflow |
| Sheets writes | No portal writes to `DRAFT_*` |
| RFAI template | `templates/rfi/` **missing**; no approved file under `secure_storage/officer_drafts/rfai/` |
| Loaded Rasa model | Has `/speak_yes`, `/contact_direct_officer`, `/exit`; does **not** include `download_officer_draft` action in packaged domain |
| Live RFI rows | `C-Mitra Status=RFI sent` rows currently have **blank** Inward Receipt Status |

---

## 3. Previous incorrect status-routing order

1. (Older Phase 4/5) RFI globally → draft availability → Inward  
2. (Mandatory correction) Draft Case A → Final FIR → Zero FIR → Inward  

Both conflicted with this document’s **Inward-first** rule.

---

## 4. Corrected authoritative status-routing order

After NCRP + mobile verification + summary confirmation + live refresh:

1. **Inward Receipt Status FIRST**
2. **If YES:** PS FIR Date → (if empty) FIR or Petty? (ZERO FIR / PMS / empty)  
3. **If NO:** C-Mitra Status pending RFI/RFAI → else draft Case A / Case B / inconsistent  
4. **If blank/unknown Inward:** safe status-unavailable handling  

RFI/RFAI is **not** checked inside Inward YES.  
Draft availability is **not** checked before Inward YES FIR/PMS messaging.

---

## 5. Exact Google Sheets header mapping

| Header | Role |
|--------|------|
| `NCRP id` | Identity |
| `Inward Receipt Status` | First status decision |
| `PS FIR Date` | FIR sent to PS |
| `PS Name @ FIR` | Concerned PS name |
| `FIR or Petty?` | ZERO FIR / PMS |
| `FIR/PMS Number` | Registration number |
| `C-Mitra Status` | Pending RFI/RFAI (Inward NO only) |
| `DRAFT_GENERATED` | Officer draft flag |
| `DRAFT_LOCATION` | Officer draft location |
| `LAST_UPDATED` | Draft metadata (Case B) |

All headers confirmed present in live Sheets. Mapping is header-based only.

---

## 6. Actual observed status values (live snapshot)

| Field | Observed |
|-------|----------|
| Inward Receipt Status | `Yes`×14, `yes`×1, `No`×5, `NO`×2, blank×3 |
| FIR or Petty? | `Zero FIR`×17, blank×7, `PMS`×1 |
| PS FIR Date | placeholder `0`×16, blank×4, real dates (`7/9/2026`, `8/9/2026`, `9/9/2026`) |
| FIR/PMS Number | mix of `0`, blank, and values like `0-812/2026`, `811`, `0-120/2026` |
| C-Mitra Status | `0-FIR Filed by C-Mitra`×16, `RFI sent`×2, `draft sent`×2, blank×2, other operational notes |
| DRAFT_GENERATED | mostly blank; `YES` on a few rows |

**Normalization rules implemented:**

- Inward YES/NO: case-insensitive; whitespace trimmed  
- PS FIR Date `0` / NA placeholders → treated as **empty** (not a calendar date)  
- Non-date nonempty junk → **invalid** → status unavailable  
- Registration number `0` → **not** displayed as genuine  
- RFI pending tokens only (`rfi`, `rfai`, `rfi sent`, …) — **no** false match on `0-FIR Filed…`

---

## 7. Exact implemented decision tree

Implemented in `route_after_summary_confirmation` → `route_inward_yes` / `route_inward_no` (`actions.py`).

Matches the authoritative pseudocode in the instruction (Inward first; YES → PS date → FIR/Petty; NO → RFI → draft).

---

## 8–10. Exact chatbot messages, buttons, and behavior

### Inward YES + valid PS FIR Date

**Message:** FIR sent to respective PS + Police Station + Date + contact PS  
**Buttons:** none  
**End:** thank-you  

### Inward YES + empty PS date + ZERO FIR + valid number

**Message:** registered as Zero FIR + Zero FIR Number  
**End:** thank-you  

### Inward YES + empty PS date + PMS + valid number

**Message:** PMS category + PMS Number  
**End:** thank-you  

### Inward YES + empty PS date + empty FIR or Petty?

**Message:** signed complaint draft received + processing pending + helpline  
**Buttons:** `Download Draft Again` (`/speak_yes`) · `Contact C-Mitra` (`/contact_direct_officer`)  
**Download:** officer draft via gateway; **no** resubmission instructions  
**Contact:** domain/helpdesk contact path  

### Inward NO + pending RFI/RFAI

**Message:** additional information / RFAI form  
**Buttons:** `Download RFAI Template` (`/speak_yes`) · `Contact C-Mitra Helpdesk` (`/contact_direct_officer`)  
**Template missing:** explicit unavailable message (no broken link)  

### Inward NO + no RFI + Case A draft

**Message:** draft generated but signed draft not received  
**Button:** `Download Draft Again` only  
**After download:** approved submission instructions (courier, drop-box, maps, envelope) + helpline + thank-you  

### Inward NO + Case B

**Screen 10** Contact Officer + officer-will-generate message + thank-you  

### Blank/unknown Inward

Status unavailable + helpdesk + thank-you  

---

## 11–13. Files modified / updated / created

### Modified

| File | Change |
|------|--------|
| `actions.py` | Full Inward-first routing; RFI token-safe classifier; PS date / FIR-Petty / Case A-B; Download Draft Again / RFAI context via trained `/speak_yes`; no PDF generation |
| `frontend/app.js` | Recognize Download Draft Again for secure_document open helper |
| `tests/test_phase4_drafts.py` | Assertions aligned to new messages/buttons |
| `tests/test_phase5_inward.py` | Aligned to Inward-first |

### Created

| File | Role |
|------|------|
| `tests/test_final_routing.py` | Fixture coverage for authoritative tree |
| `FINAL_INWARD_FIR_PMS_RFAI_ROUTING_REPORT.md` | This report |
| `docs/final_routing_screenshots/` | Browser screenshots |
| `secure_storage/officer_drafts/rfai/README.txt` | Placement note for approved RFAI template |

### Functions removed / replaced

- Removed active use of Final-FIR-before-Inward routing (`route_case_a_status_checks` path superseded)  
- Replaced Yes/No draft choice with **Download Draft Again** single-button flows  
- Kept `generate_pdf_for_record` unused; `ActionGeneratePdf` / `ActionGenerateDraft` still refuse  

---

## 14. RFI/RFAI status recognition

Pending (case-insensitive, token-safe):

- `RFI`, `RFAI`, `RFI sent`, `RFAI sent` (+ normalized compact forms)

Not pending:

- `0-FIR Filed by C-Mitra` (previously false-positive risk fixed)  
- Values containing RFI + closed/resolved/completed/done/received  

Ambiguous other RFI-like tokens → status unavailable (reported for officer review).

Live observed pending value: **`RFI sent`** only.

---

## 15. Approved RFAI template availability

**Blocker:** approved template file **not present**.

Expected secure path once provided:

`secure_storage/officer_drafts/rfai/RFAI_Template.pdf`

Download RFAI Template currently shows the approved **unavailable** message (no broken link). **TC45 not marked passed.**

---

## 16–17. Officer draft retrieval

| Path | Result |
|------|--------|
| Local fixture (`fixtures/sample_officer_draft.pdf`) | Gateway authorized download works (unit/gateway) |
| Live Drive Case A (`33704260015851`) | Live API: `secure_document/<token>` issued after Download Draft Again |

---

## 18. Complete test results

### Unit / fixture (`tests.test_final_routing` + phase4/5)

**29/29 PASS**

### Live API (read-only Sheets)

| ID | Result | Method |
|----|--------|--------|
| TC01 greeting buttons | PASS | Live API |
| TC03/TC04/TC05 mobile+summary (prefix 6) | PASS | Live API |
| TC11–14,16 PS FIR branch | PASS | Live `33704260023457` |
| TC18–19 Zero FIR | PASS | Live `33704260015226` |
| TC28,30 Inward YES pending buttons | PASS | Live `33704260015237` |
| TC54,56,58,60 Inward NO Case A + Drive download + submission text | PASS | Live `33704260015851` |
| TC66 Screen 10 | PASS | Live Inward NO empty draft |
| TC45 RFAI template present | **FAIL / blocked** | Missing file |
| TC46 missing template handling | PASS | Code + action path |
| Live RFI with blank Inward | PASS (status unavailable per Inward-first rule) | Live `33704260015890` |
| TC81/83/84 gateway security | PASS | Gateway API |
| TC88/89 no PDF generation | PASS | Unit/action |
| TC92 four services | PASS | Health checks |

### Fixture-only (not live)

TC20–27, TC31–35, TC36–53 (RFI with Inward NO), TC57, TC59, TC72–80 — covered in `tests/test_final_routing.py` and/or code inspection as applicable.  
**No live row currently has Inward=NO + RFI sent**; live RFI rows have blank Inward → status-unavailable (correct per this document).

### Browser

| Item | Result |
|------|--------|
| Greeting + 3 buttons + Session Timer 10:00 + Connected | Captured (`docs/final_routing_screenshots/`) |
| Full branch browser E2E with PII | Not expanded (live API used for branch proof) |

### Unexecuted / code inspection

| Item | Notes |
|------|-------|
| TC10/85–87 session soak | Timer/Continue/Start New Session code preserved; full timed browser soak not re-run |
| TC45 template download success | Blocked — template missing |
| TC50 completed RFI statuses | No such live values; classifier unit-tested |
| Retrain-dependent `/download_officer_draft` | Source rules exist; **running model uses `/speak_yes` context** |

---

## 19. Browser screenshots

`docs/final_routing_screenshots/tc01-greeting-session-timer.png` — automatic greeting, Connected, Session Timer 10:00, existing UI preserved.

---

## 20. Existing functionality regression

Preserved and spot-checked:

- Greeting + three options  
- NCRP + mobile (incl. prefix 6) + summary  
- Sheets live refresh + 30s TTL architecture  
- Duplicate NCRP protection (unchanged lookup)  
- Session timer UI + four-service architecture  
- Secure document gateway  
- No frontend redesign  

---

## 21–22. Rasa model compatibility / retrain dependencies

| Item | State |
|------|--------|
| Working model | Preserved (`models/cmitra-model.tar.gz`) |
| Button intents used | `/speak_yes` (Download Draft Again / Download RFAI Template via context sentinel in `saved_draft_pdf_path`), `/contact_direct_officer` (Contact buttons via trained domain utter) |
| Context workaround | Still required while WDAC blocks retrain |
| Source-only pending retrain | Optional dedicated intents/slots; `action_download_officer_draft` rule already in source |

**Do not retrain until WDAC allowlisting is authorized.**

---

## 23. Remaining blockers

1. **Approved RFAI template file missing** — place under `secure_storage/officer_drafts/rfai/RFAI_Template.pdf`  
2. **WDAC / Code Integrity** still blocks Rasa retrain  
3. **Live data:** RFI rows lack Inward=NO — officers should set Inward consistently for RFI citizens to reach RFAI buttons in production  
4. Phase 4 soak items (long session Continue/Start New) remain open from prior conditional acceptance  

---

## 24. Confirmation — no automatic PDF generation remains active

`ActionGeneratePdf` and `ActionGenerateDraft` refuse generation. No workflow path calls `generate_pdf_for_record`. Download paths only issue tokens for existing officer/Drive/local files.

---

## 25. Confirmation — no unauthorized Google Sheets writes

Portal remains read-only for Sheets. No code path writes `DRAFT_GENERATED`, `DRAFT_LOCATION`, or `LAST_UPDATED`. Citizen records were not modified for testing.

---

## 26. Confirmation — no unrelated workflow changed

Unchanged by design: greeting UI, verification, summary, Sheets sync/cache, SQLite fallback, session timer architecture, document gateway security model, four-service ports.

---

## Acceptance mapping

| Requirement | Status |
|-------------|--------|
| Inward checked first | **Done** |
| YES → PS FIR Date → FIR/Petty → pending received | **Done** |
| NO → RFI/RFAI → draft Case A/B | **Done** |
| Never generate draft/reference PDF | **Done** |
| Download Draft Again uses DRAFT_LOCATION | **Done** |
| Download RFAI Template uses approved template only | **Done (unavailable path)** — template file blocker |
| Wait for approval before next phase | **Stopping here** |
