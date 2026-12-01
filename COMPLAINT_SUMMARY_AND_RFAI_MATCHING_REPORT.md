# C-Mitra — Complaint Summary and RFI/RFAI Matching Report

**Date:** 29 November 2026  
**Project folder:** `c:\Users\Hp\OneDrive\Desktop\cmitra_project_download` only  
**Stable checkpoint preserved:** `cmitra_checkpoints\cmitra_inward_workflow_stable_20261129_010218` (not modified)  
**Scope:** Complaint summary display + Inward NO RFI/RFAI matching/messages only  
**Status:** Implemented and validated. Waiting for further approval.

---

## 1. Files modified

| File | Change |
|------|--------|
| `actions.py` | Summary paragraph (retained/confirmed); RFI/RFAI substring matcher; RFAI offer message/buttons; template download success text |
| `domain.yml` | `utter_direct_officer_contact` text aligned with approved Contact C-Mitra wording (source; loaded model not retrained) |
| `tests/test_final_routing.py` | Summary + expanded RFI matching + button title assertions |
| `tests/test_phase4_drafts.py` | RFI message assertion update |
| `tests/test_phase5_inward.py` | RFI message assertion update |

**Not modified:** NCRP/mobile verification, Sheets/SQLite clients, Inward-first order, FIR/PMS, draft retrieval, session timer, frontend design, document gateway, Rasa model binary, Google Sheets records, stable checkpoint archive.

---

## 2. Functions updated

| Function | Role |
|----------|------|
| `format_reporting_date_for_display` | DD Month YYYY from D/M/YYYY source |
| `build_citizen_summary_text` | Paragraph summary only |
| `present_complaint_summary` | Summary + confirmation buttons (same payloads) |
| `classify_pending_rfi_or_rfai` | Case-insensitive contiguous `rfi`/`rfai` substring |
| `detect_explicit_rfi` | Uses updated classifier |
| `offer_pending_rfai` | New message + button labels |
| `deliver_rfai_template` | Success copy when PDF available; missing-template path unchanged |

---

## 3. Complaint summary header mappings

| Display field | Google Sheets header |
|---------------|----------------------|
| Complainant name | `Name of the Complainant` |
| Complaint type | `Type of Fraud` (fallback aliases: `Fraud Type`, `Complaint Type`) |
| Date of reporting | `Date of Reporting` (day-first D/M/YYYY → `DD Month YYYY`) |

---

## 4. Updated complaint summary format

```
Dear {complainant_name}, you have reported a {complaint_type} complaint on {date_of_reporting}.

Please confirm whether these details are correct.
```

Buttons preserved: **Yes, Proceed** (`/confirm_summary`), **No, Information is Incorrect** (`/deny_summary`).

Removed from display only: heading, NCRP CRN, C-Mitra Status, cached labels, bullets.

**Live example (safe):**  
`Dear Ashritha, you have reported a Financial complaint on 04 September 2026.`

---

## 5. Previous vs corrected RFI/RFAI matching

| Previous | Corrected |
|----------|-----------|
| Exact/near-exact lists + token rules | Contiguous substring on `str(...).strip().casefold()` |
| Excluded `completed` / `closed` / `resolved` | **No** completed/closed exclusions |
| `RFI pending review` → ambiguous | Now **pending** |
| `RFI completed` → none | Now **pending** |
| `0-FIR Filed by C-Mitra` → none | Still **none** (spaces/hyphens prevent contiguous `rfi` inside `FIR`) |

Conceptual logic implemented in `classify_pending_rfi_or_rfai`:

```python
status = str(value or "").strip().casefold()
is_rfi_or_rfai = ("rfi" in status or "rfai" in status)
```

Inward NO: if pending → RFAI workflow; else existing Case A / Case B draft checks. Inward decision placement unchanged.

---

## 6. Status matching test results (fixture)

| TC | Case | Result |
|----|------|--------|
| TC07 | RFI | **PASS** |
| TC08 | RFAI | **PASS** |
| TC09 | RFI sent | **PASS** |
| TC10 | RFAI sent to victim | **PASS** |
| TC11 | Pending RFI | **PASS** |
| TC12 | lowercase / mixed case | **PASS** |
| TC13 | preceding/succeeding words | **PASS** |
| TC14 | RFI completed | **PASS** |
| TC15 | 0-FIR Filed by C-Mitra | **PASS** (no match) |
| TC16 | ZERO FIR | **PASS** (no match) |
| TC17 | PMS | **PASS** (no match) |
| TC18 | Blank status | **PASS** (no match) |

---

## 7. Button behavior

| Context | Buttons | Payloads |
|---------|---------|----------|
| Complaint summary | Yes, Proceed / No, Information is Incorrect | `/confirm_summary` / `/deny_summary` |
| RFI/RFAI (Inward NO) | Download RFAI/RFI Template / Contact C-Mitra | `/speak_yes` (`CTX_RFAI_TEMPLATE`) / `/contact_direct_officer` |

Download uses `secure_storage/officer_drafts/rfai/RFAI_Template.pdf` via existing gateway tokens when present.  
**Template currently absent** → existing unavailable message (**TC22 PASS**). **TC21** blocked until approved PDF is placed.

Contact: custom helper `utter_helpdesk_contact_and_end` matches required Helpdesk Number / Available Hours / NCRP ready / thank-you. Live `/contact_direct_officer` still serves the **loaded model** utterance (Helpdesk/Helpline + thank-you present). Source `domain.yml` updated for future retrain; **no retrain / no WDAC bypass**.

---

## 8. Browser screenshots (safe test data)

| Screenshot | Content |
|------------|---------|
| `docs/acceptance_screenshots/summary-and-rfai-correction-summary.png` | Paragraph summary for Ashritha + confirmation buttons |
| `docs/acceptance_screenshots/summary-paragraph-correction.png` | Prior summary capture (same format) |

**Browser RFI branch:** **UNEXECUTED** — live rows with `C-Mitra Status` containing RFI currently have **blank Inward Receipt Status**, so authoritative Inward-first routing correctly shows status-unavailable (not RFAI). RFI UI covered by fixtures, not live Sheets edits.

---

## 9. Regression / mandatory TC matrix

| TC | Description | Layer | Result |
|----|-------------|-------|--------|
| TC01–TC05 | Summary name/type/date/paragraph/no NCRP-status | Live API + browser + unit | **PASS** |
| TC06 | Confirmation → Inward | Live API | **PASS** (PS FIR unchanged) |
| TC07–TC18 | Matching matrix | Fixture/unit | **PASS** |
| TC19–TC20 | RFAI message + two buttons | Fixture | **PASS** |
| TC21 | Download approved PDF | — | **BLOCKED** (file missing) |
| TC22 | Missing template safe | Fixture | **PASS** |
| TC23 | Contact helpdesk + thank-you | Fixture helper **PASS**; live intent **PASS** (model utter) |
| TC24 | No signed-complaint submission on RFI | Fixture | **PASS** |
| TC25 | RFI priority over draft in Inward NO | Fixture | **PASS** |
| TC26 | Inward YES unchanged | Fixture + live confirm | **PASS** |
| TC27 | Inward NO non-RFI Case A unchanged | Fixture | **PASS** |
| TC28 | Blank Inward safe (even with RFI status) | Fixture | **PASS** |
| TC29 | No automatic PDF generation | Confirmed | **PASS** |
| TC30 | No unauthorized Sheets writes | Confirmed | **PASS** |

**Unit:** `tests.test_final_routing` + phase4 + phase5 → **30/30 PASS**.

---

## 10. Remaining blockers

1. Approved `RFAI_Template.pdf` still missing at `secure_storage/officer_drafts/rfai/`.  
2. Live RFI-sent rows still have blank Inward — officers must set Inward Receipt Status before RFAI self-service can appear for those citizens (by design: Inward-first).  
3. Loaded Rasa model contact utterance not refreshed (WDAC); source `domain.yml` updated only.  
4. Browser click-path for RFI branch deferred until a safe Inward=NO + RFI fixture/live pair exists without editing Sheets.

---

## 11. Confirmation

| Item | Status |
|------|--------|
| No other business logic changed beyond summary display + RFI match/messages/buttons | **Confirmed** |
| Authoritative Inward-first order preserved | **Confirmed** |
| No PDF generation / no Sheets writes / no SMS / no UI redesign / no model retrain | **Confirmed** |
| Stable checkpoint untouched | **Confirmed** |

---

## Stop

Corrections implemented and validated. Waiting for further approval.
