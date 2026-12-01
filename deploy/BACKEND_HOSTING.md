# C-Mitra backend hosting (not Vercel)

Vercel hosts only the static `frontend/` UI. The Rasa stack is long-running and must
run on an authorized departmental server, VM, container host, or **Render Web Service**.

For Render Docker packaging, see `deploy/render/` and `RENDER_BACKEND_DEPLOYMENT_REPORT.md`.

## Services

| Service | Default port | Command (from project root, Python 3.10 venv) |
|---------|--------------|-----------------------------------------------|
| Rasa REST | 5005 | `.venv\Scripts\python.exe -m rasa run --enable-api --cors "<vercel-origin>,http://127.0.0.1:8080" --model models` |
| Action server | 5055 | `.venv\Scripts\python.exe -m rasa run actions` |
| Document gateway | 5056 | `.venv\Scripts\python.exe document_gateway.py` |
| Local frontend (optional) | 8080 | `.venv\Scripts\python.exe serve_frontend.py` |

Use the existing trained model under `models/` (do not retrain for deployment).

## Reverse proxy (required for public use)

Expose **only**:

- `POST /webhooks/rest/webhook` → Rasa `:5005`
- `GET /` (health) → Rasa `:5005` (optional)
- `GET /documents/*` and `POST /revoke` → gateway `:5056`
- `GET /health` → gateway `:5056` (optional)

Do **not** publish unrestricted Rasa admin/training endpoints, the action-server
webhook (`:5055`), SQLite files, `.env`, or `config/google_service_account.json`.

Terminate TLS at the reverse proxy. Point `frontend/config.js` at the HTTPS public
origins (see `frontend/config.example.js`).

## Environment (names only)

See `.env.example`. Required for live Sheets/Drive:

- `GOOGLE_SHEETS_ENABLED=true`
- `GOOGLE_SHEETS_SPREADSHEET_ID` (existing spreadsheet — do not replace)
- `GOOGLE_SHEETS_SHEET_NAME=Data`
- `GOOGLE_SERVICE_ACCOUNT_FILE`
- `DOCUMENT_GATEWAY_CORS_ORIGINS` (deployed Vercel origin(s), not `*` in production)
- `RFAI_TEMPLATE_URL` (approved form URL)

## Windows helper

`deploy/start_backend.ps1` starts Rasa, actions, and the document gateway for local
or VM smoke tests. It does not deploy to Vercel.
