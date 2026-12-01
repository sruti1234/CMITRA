# C-Mitra Phase 1 — Google Sheets Integration Report

**Status:** Live Google Sheets authentication, retrieval, dry-run, and SQLite sync **succeeded** on 2026-11-28.

## Connection status

| Check | Result |
| --- | --- |
| Credential file present | YES (`config/google_service_account.json`, 2398 bytes) — contents not logged |
| `.env` `GOOGLE_SHEETS_ENABLED` | `true` |
| Spreadsheet ID | `1p4Jor3EuYiYvdxoeZ_tROxHK-vbnjr0RYuPJy3lTygg` |
| Worksheet | `Data` |
| Service account | `cmitra-sheets@gen-lang-client-0467408991.iam.gserviceaccount.com` |
| Authentication | PASS |
| Spreadsheet permission (read) | PASS |
| Dry-run sync | PASS — 25 rows, 25 upsert candidates, 0 skipped |
| Live SQLite sync | PASS — 0 inserted, 25 updated, total rows **25** (no truncate) |
| Live NCRP lookup `33704260023457` | PASS (`found`, `live=true`) |
| Authoritative miss `99999999999999` | PASS (`not_found`, `live=true`) |
| 30s TTL cache hit | PASS (cached fetch ~0.0s) |
| TTL expiry refetch | PASS (forced age >30s → live refetch ~1.9s) |
| Credential gitignore | Listed in `.gitignore` and `package_exclude.txt` |
| Git repo | Project folder is **not** currently a git repository; ignore rules are ready when git is initialized |

## Live worksheet headers (29)

1. Sl No  
2. Date of Reporting  
3. Type of Fraud  
4. NCRP id  
5. Name of the Complainant  
6. Phone Number  
7. HCP Jurisdiction  
8. CCPS YES/No  
9. Allocated officer names  
10. Date of Assignment  
11. Admin Status  
12. C-Mitra Status  
13. Status Updated Date  
14. If different jurisdiction/which  
15. Remarks of C-Mitra Officer  
16. Awareness - Yes/No  
17. Type of Awareness  
18. Fraud Type  
19. ID/Number/Link  
20. Inward Receipt Status  
21. Date of Receipt  
22. FIR or Petty?  
23. FIR/PMS Number  
24. PS Name @ FIR  
25. PS FIR Date  
26. Zero FIR Serial No  
27. DRAFT_GENERATED  
28. DRAFT_LOCATION  
29. LAST_UPDATED  

Officer draft attributes present: **DRAFT_GENERATED**, **DRAFT_LOCATION**, **LAST_UPDATED** (indices 26–28 / letters AA–AC). Chatbot does not modify them.

## Record counts

| Source | Count |
| --- | --- |
| Google Sheets `Data` rows | **25** |
| Unique normalized NCRP IDs in Sheets | **23** |
| SQLite `complaint_records` after sync | **25** |
| Duplicate NCRP groups in SQLite | **0** (unique index enforced) |

## Automated tests

`python -m unittest tests.test_phase1_sheets -v` → **OK** (5 passed, 1 skipped — credentials-gate skip is expected now that JSON exists).

## Remaining blockers / data issues (not code failures)

1. **Duplicate NCRP rows in Google Sheets** (officer data cleanup needed):
   - `33704260015478` appears **twice** → lookup status `duplicate_inconsistent`
   - `23704260025549` appears **twice** → lookup status `duplicate_inconsistent`
   - Self-service correctly refuses automated continue for these IDs and directs to helpdesk.
2. Because of those duplicates, 2 older SQLite rows remain without a populated `ncrp_id` column while preserving history (no truncate). JSON still contains the NCRP values. Resolve by deduplicating/correcting the master sheet, then re-run `sync_google_sheet.py`.
3. No dedicated RFI / Zero-FIR-forwarding / Final-FIR columns in live headers (same as seed). Later phases must use only real headers.

## Preserved (unchanged by this validation)

- UI / frontend design  
- Fixed 10-minute session timer  
- Greeting + three buttons + NCRP/mobile/summary workflow  
- No automatic complaint draft or reference PDF generation  
- No Phase 2+ workflow work started  

## Admin re-sync commands

```text
.venv\Scripts\python.exe sync_google_sheet.py --dry-run
.venv\Scripts\python.exe sync_google_sheet.py
.venv\Scripts\python.exe -m unittest tests.test_phase1_sheets -v
```
