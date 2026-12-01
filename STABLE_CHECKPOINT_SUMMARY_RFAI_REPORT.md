# C-Mitra — Stable Checkpoint (Complaint Summary + RFAI Corrections)

**Date:** 1 December 2026  
**Project folder:** `c:\Users\Hp\OneDrive\Desktop\cmitra_project_download` only  
**Business logic changed this pass:** **No** (freeze / checkpoint / service verify only)  
**Status:** New stable checkpoint created. Waiting for further approval.

---

## 1. Checkpoint location

```
C:\Users\Hp\OneDrive\Desktop\cmitra_checkpoints\cmitra_summary_rfai_stable_20261201_205554
```

- Local only; files marked read-only after verification.
- **Prior checkpoint preserved (not overwritten):**  
  `C:\Users\Hp\OneDrive\Desktop\cmitra_checkpoints\cmitra_inward_workflow_stable_20261129_010218`
- No upload to external repositories or services.
- Manifest: `CHECKPOINT_MANIFEST.txt`

---

## 2. Frozen corrections included

| Item | Status |
|------|--------|
| Paragraph-based complaint summary | Frozen |
| Header mappings: `Name of the Complainant`, `Type of Fraud`, `Date of Reporting` → DD Month YYYY | Frozen |
| Confirmation buttons Yes, Proceed / No, Information is Incorrect | Frozen |
| Case-insensitive RFI/RFAI contiguous substring matching | Frozen |
| FIR vs RFI distinction (`0-FIR Filed…` does not match) | Frozen |
| Updated RFAI message + buttons Download RFAI/RFI Template / Contact C-Mitra | Frozen |
| Approved JotForm RFI/RFAI form URL `https://form.jotform.com/253550784367062` | Frozen in `RFAI_TEMPLATE_URL` |
| Authoritative Inward-first routing and all other approved workflows | Frozen |

---

## 3. Backup contents / exclusions

**Included:** source, frontend, tests, reports (including `COMPLAINT_SUMMARY_AND_RFAI_MATCHING_REPORT.md`), working `models/cmitra-model.tar.gz`, config structure + `.env.example`, fixture sample draft, `secure_storage/officer_drafts/rfai/README.txt`.

**Excluded:** `.env`, `config/google_service_account.json`, `complaints.db` / token DBs, `.venv`, logs, private officer drafts, RFI uploads, citizen documents.

Original project credentials and `complaints.db` remain intact outside the checkpoint.

Approximate size: **~24.9 MB** (72 files).

---

## 4. Service health (verified at checkpoint time)

| Service | Port | Result |
|---------|------|--------|
| Rasa | 5005 | **Healthy** (`/status` 200, model `cmitra-model.tar.gz`) |
| Action server | 5055 | **Healthy** |
| Document gateway | 5056 | **Healthy** |
| Frontend | 8080 | **Healthy** |

Rasa / gateway / frontend were restarted during this pass because they were down; action server was already up. No new services introduced.

---

## 5. Unit test results

| Suite | Result |
|-------|--------|
| `tests.test_final_routing` + `tests.test_phase4_drafts` + `tests.test_phase5_inward` | **31/31 PASS** |

Note: Acceptance previously cited **30/30** before the JotForm delivery unit was added. Current freeze suite is **31/31**. No assertion changes were made merely to force a green suite beyond the approved JotForm wiring already in tree.

---

## 6. Blockers and unexecuted items (recorded, not changed)

1. **Local `RFAI_Template.pdf` still absent** under `secure_storage/officer_drafts/rfai/` — optional PDF fallback only. **Approved JotForm URL is configured and used for Download RFAI/RFI Template.**  
2. **Live RFI-sent rows with blank Inward Receipt Status** — Inward-first correctly blocks RFAI self-service until officers set Inward (Sheets not modified).  
3. **Browser RFI click-path** — still **unexecuted** against live data for the reason above; covered by fixtures/unit.  
4. **Loaded model contact utterance** — source `domain.yml` updated earlier; no retrain (WDAC).  
5. Prior Phase 1 seed-count failures outside this freeze suite — unchanged / out of scope.

---

## 7. Confirmations

| Confirmation | Status |
|--------------|--------|
| No Google Sheets / citizen record modification | **Confirmed** |
| No PDF generation | **Confirmed** |
| No Rasa retrain | **Confirmed** |
| No UI / business-logic changes this pass | **Confirmed** |
| No SMS integration | **Confirmed** |
| Previous checkpoint not overwritten | **Confirmed** |

---

## Stop

Updated checkpoint verified. Waiting for further approval.
