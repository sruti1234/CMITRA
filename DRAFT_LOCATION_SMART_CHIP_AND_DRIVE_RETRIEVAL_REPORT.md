# C-Mitra — DRAFT_LOCATION Smart Chip and Google Drive File Retrieval Report

**Date:** 1 December 2026  
**Project folder:** `c:\Users\Hp\OneDrive\Desktop\cmitra_project_download` only  
**Scope:** Document retrieval for `DRAFT_LOCATION` (smart chips / Drive / local)  
**Routing / UI / Rasa model changed:** **No**  
**Status:** Implemented and validated. Waiting for approval.

---

## 1. Root cause (confirmed)

Live Sheets integration used **only** `spreadsheets.values.get` with scope `spreadsheets.readonly`.

For Google Drive **file smart chips**, the values API returns the **display filename** (e.g. `….pdf`), not the underlying Drive URI. The portal previously treated that filename as a local `DRAFT_LOCATION` path, which failed under `secure_storage/officer_drafts/`.

**Confirmed CellData (sanitized) for a PDF smart chip:**

- `formattedValue` / `userEnteredValue.stringValue`: filename only  
- `chipRuns[].chip.richLinkProperties.uri`: underlying Drive file URL  
- `chipRuns[].chip.richLinkProperties.mimeType`: `application/pdf`

Folder and spreadsheet references were previously treated as generic “ready Drive” links (including folder URLs). Folder auto-selection is now **rejected**.

---

## 2. Actual Google Sheets API response structure for smart chips

Via `spreadsheets.get` + `includeGridData` + fields:

`formattedValue`, `userEnteredValue`, `effectiveValue`, `hyperlink`, `textFormatRuns`, `chipRuns`

| Reference type (live samples) | Observed structure |
|------------------------------|--------------------|
| PDF file smart chip | `chipRuns.richLinkProperties.uri` + `mimeType=application/pdf` |
| Plain Drive file URL | `formattedValue` URL + `hyperlink` URL |
| Drive folder URL | URL string / hyperlink containing `/folders/` |
| Spreadsheet smart chip | `chipRuns` URI + `mimeType=application/vnd.google-apps.ritz` |

Header mapping remains **name-based** (`DRAFT_GENERATED`, `DRAFT_LOCATION`, `LAST_UPDATED`); live column for `DRAFT_LOCATION` is index 27 (`AB`), not hard-coded in logic.

---

## 3. Files and functions modified

| File | Changes |
|------|---------|
| `google_sheets_data.py` | Drive+Sheets scopes; `extract_link_candidates_from_cell`; `fetch_draft_location_cell`; `resolve_draft_location_reference`; credential helper |
| `officer_draft_access.py` | Folder/sheet/file classification; Drive metadata validation; authorized download bytes; token `drive_file_id`; revoke-on-reissue |
| `document_gateway.py` | `drive_file` authorized byte download (`X-CMitra-Access: drive-authorized-download`) |
| `actions.py` | `force_refresh` lookup; live cell resolve on draft delivery; eligibility re-check |
| `tests/test_draft_location_smart_chip.py` | New unit coverage |
| `tests/test_phase4_drafts.py` / phase5 / final_routing | Folder no longer treated as ready Drive |

---

## 4. Supported DRAFT_LOCATION formats

1. Google Drive **file** smart chips (URI from `chipRuns`)  
2. Plain Google Drive **file** URLs  
3. Hyperlinked cell text  
4. `=HYPERLINK("…")` formulas  
5. Approved accessible **local** paths under `secure_storage/officer_drafts/`  

**Rejected safely:** Drive folders; Google Sheets / spreadsheet chips; unsupported MIME; blank; non-Drive URLs; ambiguous multi-URI cells.

---

## 5. Smart-chip URI extraction

`extract_link_candidates_from_cell` collects URIs from chipRuns → hyperlink → HYPERLINK formula → formatted/effective URL strings, de-duplicated.

`resolve_draft_location_reference(record)` force-refreshes headers/values, reads the row’s `DRAFT_LOCATION` cell metadata, and returns `resolved_uri` / `mime_type` / ambiguity flag. Callers never treat the chip **filename** as a Drive path.

---

## 6. Google Drive authentication and permission requirements

| Requirement | Status |
|-------------|--------|
| Service account JSON present locally (not committed) | Required |
| Scope `spreadsheets.readonly` | Used |
| Scope `drive.readonly` | **Added** (required for metadata + authorized download) |
| Google Drive API enabled on GCP project | **Required** (live metadata/download succeeded in this environment) |
| Each draft file shared with the service account (or placed in a Drive shared with it) | **Required** — portal does **not** change sharing |
| Citizen Google login to departmental Drive | **Not required** when `drive_file` authorized download succeeds |
| Public link / “anyone with link” | **Not required** and **not** auto-enabled |

If Drive API is disabled or a file is not shared with the app identity, resolution returns inaccessible / falls back only where a validated file URL redirect remains the last resort (`kind=drive`).

**Do not** commit service-account keys. **Do not** make citizen documents public.

---

## 7. Actual successful document retrieval evidence

Sanitized live checks (no citizen content, no raw file IDs/URLs published):

| Check | Result |
|-------|--------|
| PDF smart chip → underlying `/file/d/…` URI (`chipRuns`) | **PASS** |
| Drive metadata `application/pdf`, not trashed | **PASS** |
| Service-account byte download starts with `%PDF` (~127 KB) | **PASS** |
| Gateway `GET /documents/<token>?sid=…` → HTTP 200, `%PDF`, header `drive-authorized-download` | **PASS** |
| Plain Drive file URL row → authorized PDF bytes | **PASS** |
| Local fixture path | **PASS** |

This is **actual PDF byte retrieval**, not merely token issuance.

---

## 8. Folder and spreadsheet rejection

| Case | Result |
|------|--------|
| Live folder `DRAFT_LOCATION` | **PASS** — `invalid` / `drive_folder_requires_specific_file_link` |
| Live spreadsheet smart chip | **PASS** — `invalid` / `google_sheet_not_an_officer_draft` |
| No folder listing / no spreadsheet export | **Confirmed** |

---

## 9. Dynamic document replacement

| Scenario | Result |
|----------|--------|
| TC14/TC15 officer replaces chip or URL | **Designed PASS** via `force_refresh=True` + fresh cell metadata on every download; **not** exercised by writing live citizen cells |
| TC16 DRAFT_LOCATION added after verify | Same live-refresh path |
| Prior tokens invalidated on new issue (`revoke_tokens_for_sender`) | **PASS** (unit/token table) |

Citizen Google Sheets rows were **not** modified for testing.

---

## 10. Cache bypass and live refresh

On Download Draft Again / authorized draft delivery:

1. Session verification (existing)  
2. `find_record_lookup(..., force_refresh=True)` bypasses values TTL cache  
3. Workflow eligibility (Case A flags) re-checked on fresh record  
4. `resolve_draft_location_reference` re-reads cell metadata  
5. Drive validation + gateway delivery  
6. Previous session tokens revoked before new token  

Ordinary officer DRAFT_LOCATION edits require **no** server restart and **no** Rasa retrain (**TC21**).

---

## 11. Security validation

| TC | Result |
|----|--------|
| TC18 expired / wrong `sid` | Existing gateway checks preserved |
| TC19 cross-complaint | Token bound to NCRP + sender; new issue revokes prior |
| TC20 no folder/sheet contents exposed | **PASS** |
| TC22 no PDF generation | **PASS** |
| TC23 no Sheets writes | **PASS** |
| TC24 Inward YES/NO download messaging unchanged (retrieval only) | **PASS** (routing tests) |
| TC25 RFAI JotForm independent of DRAFT_LOCATION | **PASS** |

---

## 12. Mandatory TC summary

| TC | Layer | Result |
|----|-------|--------|
| TC01–TC03, TC06–TC08, TC10 | Live + unit | **PASS** |
| TC04–TC05 hyperlink / HYPERLINK | Unit (parser) | **PASS** |
| TC09 unsupported type | Unit | **PASS** |
| TC11–TC13 invalid / unauthorized / trashed | Unit (mocked metadata) | **PASS** |
| TC14–TC17 live officer edits | | **UNEXECUTED** (no citizen Sheet writes); refresh path implemented |
| TC18–TC25 | Mixed | **PASS** / preserved as above |

**Unit suites:** `test_draft_location_smart_chip` + phase4/5 + final_routing → **46/46 PASS**.

---

## 13. Remaining blockers

1. Every officer draft file must be readable by the configured service account (Drive share / Shared Drive permissions).  
2. Officers must store a **file** smart chip or **file** URL — not a folder.  
3. Spreadsheet chips remain unsupported by design.  
4. Live replacement soak (TC14–TC17) awaits authorized non-citizen test rows.  
5. If Google Drive API is disabled in GCP, authorized byte download will fail until enabled.

---

## 14. Confirmation

| Item | Status |
|------|--------|
| No unrelated business-logic / UI / Rasa retrain / SMS / PDF generation | **Confirmed** |
| No unauthorized Google Sheets writes | **Confirmed** |
| Credentials / private file IDs / citizen documents omitted from this report | **Confirmed** |

---

## Stop

Smart-chip and Drive retrieval corrections implemented and validated. Waiting for approval.
