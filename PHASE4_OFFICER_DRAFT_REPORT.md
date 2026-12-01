# C-Mitra Phase 4 — Officer-Generated Draft Retrieval

**Status:** Phase 4 implemented.  
**Phase 3 RFI download/upload:** **DEFERRED (incomplete)** — approved template still unavailable; temporary helpdesk RFI message only.

---

## 1. Live draft attribute mapping (no citizen PII)

Header-based fields (not column letters):

| Attribute | Live observations (25 rows) |
| --- | --- |
| `DRAFT_GENERATED` | blank ×22, `YES` ×3 |
| `DRAFT_LOCATION` | blank ×22; Google Drive folder URL ×1; bare filename ×1; workbook name ×1 |
| `LAST_UPDATED` | blank ×25 |
| `Inward Receipt Status` | Yes/yes ×15, No/NO ×8, blank ×2 |

`DRAFT_GENERATED = YES` rows (NCRP only):

| NCRP | Location kind | Inward |
| --- | --- | --- |
| `33704260015851` | Google Drive URL | No |
| `33704260015478` | bare filename | Yes — **also duplicate NCRP (blocked)** |
| `33704260015238` | non-file label | Yes |

Inward mapping: header `Inward Receipt Status` → yes/no via existing `is_inward_yes()`.

---

## 2. Conversation flow (implemented)

1. Greeting + three buttons  
2. Self-service → NCRP → mobile → summary → confirm  
3. Refresh live record  
4. **RFI first** (`C-Mitra Status` = `RFI sent`) → temporary helpdesk message + thank-you → end  
5. Else **draft availability**:
   - Case A: `DRAFT_GENERATED` NO/blank (no conflicting metadata) → not-generated message + thank-you  
   - Case B: `YES` + Inward **NO** → offer officer draft (`secure_document/<token>` + Download button)  
   - Case B: `YES` + Inward **YES** → existing inward/status messaging (Phase 5/6 not expanded)  
   - Inward missing/inconsistent → officer assistance  
6. Missing/invalid/inaccessible `DRAFT_LOCATION` when YES → cannot-retrieve message (no generation)

---

## 3. Files created / modified

**Created**

- `officer_draft_access.py` — resolve Drive/local locations; issue timed tokens  
- `document_gateway.py` — authorized download gateway (`127.0.0.1:5056`)  
- `secure_storage/officer_drafts/` (+ fixture PDF)  
- `tests/test_phase4_drafts.py`  
- `PHASE4_OFFICER_DRAFT_REPORT.md`

**Modified**

- `actions.py` — RFI temp message; Case A/B routing; `action_download_officer_draft`; disable auto draft/PDF generation  
- `domain.yml`, `data/nlu.yml`, `data/rules.yml` — `download_officer_draft`  
- `frontend/app.js` — `secure_document/` link handling via gateway  
- `.env` / `.env.example`, `README.txt`, `.gitignore`, `package_exclude.txt`

---

## 4. Draft retrieval mechanism

| Source | Behaviour |
| --- | --- |
| Google Drive URL | Validated host; tokenized gateway **302** to officer-shared URL (permissions unchanged) |
| Local reference | Resolved only under `secure_storage/officer_drafts/`; streamed by gateway |
| `frontend/draft_archive/` | **Not** treated as officer drafts |

Frontend recognizes `secure_document/<token>` and downloads via `http://<host>:5056/documents/<token>` only while the UI session is interactive.

---

## 5. Security / authorization

- Requires verified NCRP + registered mobile slots before download action  
- Duplicate NCRP → blocked (live + fallback)  
- Tokens expire (~10 minutes); unknown/expired tokens rejected  
- Path traversal blocked; files must remain under secure draft root  
- Credentials remain outside `frontend/`  
- No Google Sheets metadata writes from chatbot  
- Auto draft/PDF generation actions refuse to create documents  

**Officer review of citizen RFI uploads:** not applicable in Phase 4 (Phase 3 deferred). Officer drafts remain officer-managed in Drive/`secure_storage`.

---

## 6. Test results

| Area | Result |
| --- | --- |
| `tests.test_phase4_drafts` | **PASS** (10) |
| `tests.test_phase1_sheets` | **PASS** (5 + 1 skip) |
| Gateway health + local fixture download | **PASS** |
| Bad token | **404** |
| Expired token | **401** |
| RFI priority blocks draft offer | **PASS** (fixture) |
| Case A not generated | **PASS** (fixture) |
| Case B YES + Inward NO + Drive | **PASS** (fixture; issues `secure_document/` link) |
| No auto PDF generation | **PASS** |

Live end-to-end UI screenshots: not captured in this agent run (requires full Rasa + UI session). After retrain/restart, use NCRP `33704260015851` only with administrator authorization for live Drive link checks.

**Retrain required** for the `download_officer_draft` button intent/rule:

```text
.venv\Scripts\python.exe -m rasa train --fixed-model-name cmitra-model
```

Attempted during this session: **failed** — Windows Application Control blocked `sklearn` DLL load (`ImportError: DLL load failed while importing _weight_vector`). Domain/NLU/rules are updated; retrain when App Control allows.

**Without retrain:** the authorized `secure_document/<token>` link in the Case B offer message still works (frontend → document gateway). The **Download Officer Draft** button needs the retrained model.

**Runtime processes:** actions (5055), rasa (5005), frontend (8080 from `frontend/`), **document gateway (5056)**.

---

## 7. Remaining blockers

1. **Phase 3 deferred** — approved RFI template missing; download/upload incomplete.  
2. Some `DRAFT_LOCATION` values are not resolvable files (bare names / labels) → citizen sees cannot-retrieve guidance until officers store files under `secure_storage/officer_drafts/` or valid Drive URLs.  
3. Duplicate NCRPs still present in Sheets (officer cleanup).  
4. Drive accessibility depends on officer sharing settings (C-Mitra does not alter permissions).  
5. Document gateway process must be running for UI downloads.  
6. Rasa model retrain blocked by host Application Control (sklearn DLL); button intent pending successful train.

---

## 8. Phase 3 status

**Incomplete / deferred.** Temporary RFI handling uses helpdesk contact only. No RFI download/upload controls are shown.
