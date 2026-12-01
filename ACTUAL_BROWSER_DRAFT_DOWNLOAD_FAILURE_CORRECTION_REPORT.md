# C-Mitra — Actual Browser Draft Download Failure Correction Report

**Date:** 2026-12-01  
**Workspace:** `cmitra_project_download` only  
**Status:** Code defect corrected; live download-eligible Case A complaint remains blocked by an invalid DRAFT_LOCATION (Drive folder). Valid PDF smart-chip retrieval succeeds on the exact Download Draft Again action path after the fix.

---

## 1. Actual root cause of the reported browser failure

Two distinct causes were identified.

### A. Code defect (fixed) — smart-chip PDF retrieval broken on the live lookup path

`actions.coerce_record()` **stripped `__row_number__`** from every complaint record returned by `find_record_lookup` / `resolve_complaint_lookup`.

Download Draft Again always force-refreshes via `find_record_lookup(..., force_refresh=True)`, then calls `resolve_draft_location_reference`. That resolver **requires `__row_number__`** to read Sheets cell metadata (`chipRuns` / Drive URI). Without the row number it fell back to the values-API **display filename** (e.g. `….pdf`) and treated it as a **local file path**, which failed → citizen message:

> “Your complaint draft has been marked as generated, but we are currently unable to retrieve the document…”

**Reproduction (before fix):**

| Step | Result |
|------|--------|
| Live snapshot record `__row_number__` | Present (e.g. row 4) |
| `find_record_lookup` record `__row_number__` | **Missing** |
| `resolve_draft_location_reference` source | `record_text_local_or_label` |
| `resolve_officer_draft` | `inaccessible` / `local_draft_not_found` |

Standalone Drive/chip tests passed because they used snapshot rows that still contained `__row_number__`. Unit tests did not exercise the coerce+lookup+download chain, which is why 48/48 could pass while the browser failed.

### B. Live complaint that currently offers Download Draft Again (external blocker)

Session/token diagnostics and live routing show the **only Inward-path Case A complaint that currently offers Download Draft Again** is:

| Field | Value (sanitized) |
|-------|-------------------|
| NCRP | `33704260015851` |
| Inward Receipt Status | No |
| C-Mitra Status | `0-FIR Filed by C-Mitra` |
| DRAFT_GENERATED | YES |
| DRAFT_LOCATION type | **Google Drive folder URL** (hyperlink) |
| LAST_UPDATED | Present on live sheet |
| Drive resolution | `invalid` / `drive_folder_requires_specific_file_link` |

Actual browser click on **Download Draft Again** for this NCRP still yields the unable-to-retrieve message **after** the code fix — because a folder is not an authorized complaint PDF. That is correct product behavior, not a remaining resolver bug.

The only live Case A row with an authorized PDF smart chip is `33704260015478` (Inward YES + valid PS FIR Date). Routing correctly ends at FIR-to-PS and **does not** offer Download Draft Again for that row.

---

## 2. Live spreadsheet and worksheet confirmation

| Item | Value |
|------|--------|
| Spreadsheet | Existing configured ID `1p4Jor3E…` (unchanged) |
| Worksheet | `Data` |
| Live enabled | Yes (`can_use_live=True`) |
| Action/gateway modules | Loaded from `cmitra_project_download` |
| New spreadsheet created | **No** |

Running services (verified listening):

| Service | Port |
|---------|------|
| Rasa | 5005 |
| Action server | 5055 (restarted after fix) |
| Document gateway | 5056 |
| Frontend | 8080 |

---

## 3. Reference type in the failed download-eligible complaint

For `33704260015851`:

- **Type:** Direct Google Drive **folder** URL (values/hyperlink path).
- **Not:** PDF smart chip, file URL, HYPERLINK-to-file, or approved local path.
- Extraction source when metadata is available: `hyperlink`.
- Officer action required: replace DRAFT_LOCATION with a **specific PDF file** smart chip or Drive file URL shared to the service account. Do **not** make the document public.

---

## 4. Actual browser button execution path

Confirmed path for both Inward YES and Inward NO Download Draft Again buttons:

1. Frontend button title **Download Draft Again** → payload `/speak_yes`  
2. Trained intent handled by `ActionHandleYes`  
3. Context sentinel in `saved_draft_pdf_path` (`__AWAITING_DRAFT_AGAIN__` or `__AWAITING_DRAFT_AGAIN_NO_RESUBMIT__`)  
4. `session_is_verified_for_draft`  
5. `find_record_lookup(crn, force_refresh=True)` — live Google Sheet  
6. Case A re-check (`DRAFT_GENERATED` + `DRAFT_LOCATION`)  
7. `deliver_authorized_officer_draft`  
8. `resolve_draft_location_reference(..., force_cell_metadata=True)`  
9. `resolve_officer_draft` → Drive file ID authorization  
10. `issue_download_token` → `secure_document/<token>`  
11. Document gateway `:5056/documents/<token>?sid=…` → PDF bytes  

No legacy local-only resolver is used when a Drive URI is resolved. Inward YES uses `include_submission_instructions=False`; Inward NO keeps submission instructions.

---

## 5. Smart-chip extraction result

| NCRP | Source | URI recovered | MIME | Outcome |
|------|--------|---------------|------|---------|
| `33704260015478` | `chipRuns` | Yes (Drive file) | `application/pdf` | `ready_drive` / `drive_file_authorized` **after fix** |
| `33704260015851` | `hyperlink` | Yes (folder) | folder | Rejected (folder) |
| `33704260015238` | `chipRuns` | Yes (spreadsheet) | spreadsheet | Rejected (not a draft PDF) |

After fix, `find_record_lookup` preserves `__row_number__`, so chipRuns URI survives the citizen download path.

---

## 6. Drive API authorization result

| Check | `33704260015478` (PDF chip) | `33704260015851` (folder) |
|-------|-----------------------------|---------------------------|
| File exists | Yes | N/A (folder) |
| Not trashed | Yes | N/A |
| Approved MIME | `application/pdf` | Rejected folder type |
| Service account access | Authorized | Folder not served |
| PDF bytes retrieved | **Yes — 127,119 bytes, `%PDF-1.5`** | No |

No new credentials were created. No Drive permissions were changed automatically.

---

## 7. Document gateway result

For the authorized PDF chip (exact `ActionHandleYes` / Download Draft Again delivery path after fix):

| Check | Result |
|-------|--------|
| Token issued | Yes (`drive_file`) |
| Gateway HTTP | 200 |
| Content-Type | `application/pdf` |
| Body | `%PDF-` magic; 127,119 bytes |
| Evidence file | `_evidence_officer_draft.pdf` (local validation copy) |

---

## 8. Files and functions modified

| File | Change |
|------|--------|
| `actions.py` — `coerce_record` | **Preserve** `__row_number__` / internal keys (no longer strip row number) |
| `google_sheets_data.py` — `resolve_draft_location_reference` | If row number missing, recover it from live sheet via NCRP before cell metadata read |
| `tests/test_row_number_preservation.py` | Regression: coerce + lookup keep `__row_number__` |

**Not modified:** NCRP/mobile verification, summary paragraph, Inward YES/NO routing, FIR/PMS/RFAI logic, Screen 10, session timer, frontend design, gateway auth model, Rasa model, SMS.

---

## 9. Actual browser download result for the reported failure path

**Browser portal test (live Sheet):**

1. Opened `http://127.0.0.1:8080/`  
2. Started self-service  
3. Entered NCRP `33704260015851`  
4. Completed registered mobile verification  
5. Confirmed complaint summary  
6. Reached Inward NO + Case A branch with **Download Draft Again**  
7. Clicked **Download Draft Again**  
8. Received **unable to retrieve the document** (no `secure_document` link)  
9. Inward NO submission instructions still shown  

**Verdict for this complaint:** Browser failure reproduces; **external blocker** = DRAFT_LOCATION is a Drive **folder**, not a PDF file.

**Valid PDF chip on the exact button handler** (`ActionHandleYes` awaiting draft context, same function the button invokes): secure link issued; gateway returned the officer PDF (`%PDF-1.5`, 127,119 bytes). That complaint (`33704260015478`) does not currently expose the Download Draft Again button because Inward YES + valid PS FIR Date routes to FIR-to-PS.

---

## 10. Evidence that the correct PDF was retrieved

| Evidence | Detail |
|----------|--------|
| Display name from Drive | Matches live chip label for the PDF-chip complaint |
| Token `source_kind` | `drive_file` |
| Drive file authorized | `drive_file_authorized` |
| Bytes | 127,119 |
| Header | `%PDF-1.5` |
| Local evidence | `_evidence_officer_draft.pdf` |

No replacement PDF was generated by C-Mitra.

---

## 11. Sanitized screenshots / evidence

| Artifact | Notes |
|----------|--------|
| `browser_evidence_folder_case_sanitized.txt` | DOM evidence of browser Download Draft Again → unable-to-retrieve for folder Case A |
| `_evidence_officer_draft.pdf` | Retrieved officer PDF bytes (not a generated draft) |
| Pixel screenshots | **Blocked** in this session: Grok Build browser window was hidden/minimized (`Page.captureScreenshot` / take_screenshot refused). DOM + PDF byte evidence captured instead. |

Citizen names, phones, and raw Drive URIs are omitted from this report.

---

## 12. Regression test results

```
tests.test_row_number_preservation  OK (2)
tests.test_final_routing            OK
tests.test_phase5_inward            OK
Total                               25 tests OK
```

Also verified post-fix:

- `find_record_lookup` retains `__row_number__`
- Chip metadata source `chipRuns` on PDF row
- NCRP recovery fallback when row number stripped
- Folder Case A still correctly refuses delivery

---

## 13. Remaining permission or document-location blockers

| NCRP | Branch | Blocker | Officer action |
|------|--------|---------|----------------|
| `33704260015851` | Inward NO + Download Draft Again | DRAFT_LOCATION is a **Drive folder** | Replace with specific PDF file chip/URL; share that **file** with the configured service account |
| `33704260015238` | Case A but Zero FIR completed (no download button) | Spreadsheet smart chip | Not a citizen draft; use a PDF file reference if a draft is intended |
| `33704260015237` | Inward YES offers Download Draft Again | `DRAFT_GENERATED` not YES (Case A false at click) | Set DRAFT_GENERATED=YES and a valid PDF file reference if download should succeed |

Ordinary officer Sheet updates do **not** require service restart or Rasa retrain.

---

## 14–17. Confirmations

| Requirement | Confirmed |
|-------------|-----------|
| 14. No separate spreadsheet created | **Yes** |
| 15. No unauthorized Google Sheets writes | **Yes** (read-only live testing) |
| 16. No automatic PDF generation | **Yes** |
| 17. No unrelated business logic changed | **Yes** (coerce/row recovery only + regression test) |

---

## Resolution statement

- **Code defect** that broke smart-chip / Drive file retrieval on the real Download Draft Again path is **fixed** and validated on the exact `ActionHandleYes` → `deliver_authorized_officer_draft` path with live Sheet + Drive + gateway PDF bytes.  
- **Reported citizen browser failure** on the live download-eligible Case A complaint (`33704260015851`) is **conclusively an external DRAFT_LOCATION blocker** (Drive folder). Browser click still correctly shows the unable-to-retrieve message until an officer places an authorized PDF file reference.  
- Waiting for approval before further changes (including any authorized test-row Sheet edits).
