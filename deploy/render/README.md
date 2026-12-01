# Render backend packaging

Files in this folder support a **single Render Web Service** that runs:

1. nginx on `0.0.0.0:$PORT` (public)
2. Rasa on `127.0.0.1:5005` (private)
3. Action server on `127.0.0.1:5055` (private)
4. Document gateway on `127.0.0.1:5056` (private)

Public routes only: `/health`, `/webhooks/rest/webhook`, `/documents/*`, `/revoke`.

See `RENDER_BACKEND_DEPLOYMENT_REPORT.md` at the repository root for dashboard settings,
secrets, disk, memory, and frontend `config.js` wiring.
