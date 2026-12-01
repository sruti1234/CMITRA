C-Mitra Google Sheets credentials (Phase 1)

Place the authorized Google Cloud service-account JSON file here as:

  config/google_service_account.json

Do NOT invent or commit credentials.

Administrator steps:
1. Create/use a Google Cloud service account with Sheets API enabled.
2. Download the JSON key and save it as google_service_account.json in this folder.
3. Open spreadsheet
   https://docs.google.com/spreadsheets/d/1p4Jor3EuYiYvdxoeZ_tROxHK-vbnjr0RYuPJy3lTygg/
   and share it with the service-account client_email (Viewer is sufficient for chatbot reads).
4. Copy .env.example to .env (if needed) and set:
     GOOGLE_SHEETS_ENABLED=true
     GOOGLE_SHEETS_SPREADSHEET_ID=1p4Jor3EuYiYvdxoeZ_tROxHK-vbnjr0RYuPJy3lTygg
     GOOGLE_SHEETS_SHEET_NAME=Data
     GOOGLE_SERVICE_ACCOUNT_FILE=config/google_service_account.json
     GOOGLE_SHEETS_CACHE_TTL_SECONDS=30
5. Install API packages:
     .venv\Scripts\python.exe -m pip install google-api-python-client google-auth google-auth-httplib2
6. Test:
     .venv\Scripts\python.exe sync_google_sheet.py --dry-run
     .venv\Scripts\python.exe sync_google_sheet.py

The chatbot must never modify DRAFT_GENERATED, DRAFT_LOCATION, or LAST_UPDATED.
Those columns are updated only by C-Mitra officers in Google Sheets.
