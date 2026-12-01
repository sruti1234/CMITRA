C-Mitra – Hyderabad City Police
Self-service cybercrime complaint assistance portal

Authoritative project folder: this directory only (cmitra_project_download).

==================================================
CONTACT
==================================================
C-Mitra Helpline: 040-4189-3111
Service timings:  08:00 AM – 08:00 PM

==================================================
REQUIREMENTS
==================================================
- Python 3.10
- Dependencies: see requirements.txt (rasa 3.6.21, rasa-sdk 3.6.2, reportlab)
- Project virtual environment: .venv (do not use global site-packages)

  python -m venv .venv
  .venv\Scripts\python.exe -m pip install -r requirements.txt

Copy .env.example to .env if needed. Keep GOOGLE_SHEETS_ENABLED=true when
credentials are installed at config/google_service_account.json.

==================================================
TRAIN (when Windows Code Integrity allows sklearn .pyd loads)
==================================================
  .venv\Scripts\python.exe -m rasa data validate
  .venv\Scripts\python.exe -m rasa train --fixed-model-name cmitra-model

Back up models\cmitra-model.tar.gz before replacing.
If training fails with Application Control / Code Integrity blocking
sklearn\...\*.pyd, ask IT to allowlist those files (see PHASE4_STABILIZATION_REPORT.md).
Preserve the last working model until a new one is validated.

==================================================
RUN — FOUR SERVICES (project .venv only)
==================================================
Open four terminals. Working directory = project root unless noted.

1) Action server (port 5055):

  .venv\Scripts\python.exe -m rasa run actions

2) Rasa API (port 5005):

  .venv\Scripts\python.exe -m rasa run --enable-api --cors "*" --port 5005 --model models\cmitra-model.tar.gz

3) Frontend (port 8080) — use the safe server (blocks /draft_archive):

  .venv\Scripts\python.exe serve_frontend.py

   Equivalent restricted alternative (cwd must be frontend):
   cd frontend
   ..\.venv\Scripts\python.exe -m http.server 8080
   (prefer serve_frontend.py)

4) Document gateway (port 5056):

  .venv\Scripts\python.exe document_gateway.py

Open: http://127.0.0.1:8080

NEVER run http.server from the project root (exposes config/, .env, complaints.db).

==================================================
VERIFY STARTUP
==================================================
- GET  http://127.0.0.1:5005/          → Hello from Rasa
- GET  http://127.0.0.1:5055/health    → {"status":"ok"}
- GET  http://127.0.0.1:8080/          → UI loads
- GET  http://127.0.0.1:5056/health    → {"status":"ok","service":"cmitra-document-gateway"}
- GET  http://127.0.0.1:8080/draft_archive/ → 403 when using serve_frontend.py

==================================================
GOOGLE SHEETS
==================================================
Spreadsheet: 1p4Jor3EuYiYvdxoeZ_tROxHK-vbnjr0RYuPJy3lTygg / worksheet Data
Credentials: config/google_service_account.json (gitignored)

  .venv\Scripts\python.exe sync_google_sheet.py --dry-run
  .venv\Scripts\python.exe sync_google_sheet.py

==================================================
PHASE STATUS
==================================================
- Phase 3 RFI download/upload: DEFERRED (template missing)
- Phase 4 officer-draft retrieval: implemented; full sign-off needs model retrain allowlist + browser validation
- Do not start Phase 5/6 until approved

==================================================
NOTES
==================================================
- endpoints.yml → http://localhost:5055/webhook
- Session timer: fixed 10 minutes (UI) + Rasa session_expiration_time 10
- Officer drafts: secure_storage/officer_drafts/ via document gateway only
