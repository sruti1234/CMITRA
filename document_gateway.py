"""Authorized document gateway for officer-generated drafts (Phase 4).

  .venv\\Scripts\\python.exe document_gateway.py

Requires token + matching sender session id (sid). A token alone after session
expiry / Start New Session / revoke is rejected.

Drive responses use HTTP 302 to the officer-shared URL — that is a redirect to
the external location, not a confirmation that the citizen successfully obtained
file bytes.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from officer_draft_access import (
    SECURE_DRAFT_ROOT,
    download_drive_file_bytes,
    ensure_secure_draft_dirs,
    mark_token_used,
    revoke_tokens_for_sender,
    validate_token_access,
)


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5056


def _cors_allowed_origins() -> list[str]:
    """Comma-separated DOCUMENT_GATEWAY_CORS_ORIGINS; default * for local/dev."""
    raw = (os.getenv("DOCUMENT_GATEWAY_CORS_ORIGINS") or "*").strip()
    if not raw:
        return ["*"]
    return [part.strip() for part in raw.split(",") if part.strip()]


def _cors_origin_for_request(handler: BaseHTTPRequestHandler) -> str:
    allowed = _cors_allowed_origins()
    if "*" in allowed:
        return "*"
    request_origin = (handler.headers.get("Origin") or "").strip()
    if request_origin and request_origin in allowed:
        return request_origin
    # Non-browser or disallowed origin: omit wildcard; echo first configured origin only when matched.
    return ""


def _apply_cors_headers(handler: BaseHTTPRequestHandler) -> None:
    origin = _cors_origin_for_request(handler)
    if origin:
        handler.send_header("Access-Control-Allow-Origin", origin)
        handler.send_header("Vary", "Origin")


class DocumentGatewayHandler(BaseHTTPRequestHandler):
    server_version = "CMitraDocumentGateway/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        path = urlparse(self.path).path
        print("%s - %s" % (self.address_string(), path), file=__import__("sys").stderr)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        _apply_cors_headers(self)
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        _apply_cors_headers(self)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/revoke":
            self._send_json(404, {"ok": False, "error": "not_found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            payload = {}
        sid = str(payload.get("sid") or "").strip()
        count = revoke_tokens_for_sender(sid)
        self._send_json(200, {"ok": True, "revoked": count})

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/health"}:
            self._send_json(200, {"status": "ok", "service": "cmitra-document-gateway"})
            return

        query = parse_qs(parsed.query)
        sid = (query.get("sid") or [""])[0].strip()

        token = None
        if parsed.path.startswith("/documents/"):
            token = parsed.path[len("/documents/") :].strip("/")
        elif parsed.path == "/download":
            token = (query.get("token") or [""])[0]

        if not token or "/" in token or "\\" in token or ".." in token:
            self._send_json(400, {"ok": False, "error": "invalid_token"})
            return

        check = validate_token_access(token, sid)
        if not check.get("ok"):
            self._send_json(int(check.get("http_status") or 403), {"ok": False, "error": check.get("error")})
            return

        record = check["record"]
        kind = record.get("source_kind") or ""

        # Authorized backend Drive download (service account) — preferred for file smart chips.
        if kind == "drive_file":
            file_id = (record.get("drive_file_id") or "").strip()
            if not file_id:
                self._send_json(404, {"ok": False, "error": "drive_file_id_missing"})
                return
            data, mime, err = download_drive_file_bytes(file_id)
            if err or data is None:
                self._send_json(404, {"ok": False, "error": err or "drive_download_failed"})
                return
            filename = record.get("display_name") or "officer_draft.pdf"
            mark_token_used(token)
            self.send_response(200)
            self.send_header("Content-Type", mime or record.get("mime_type") or "application/pdf")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Cache-Control", "no-store")
            _apply_cors_headers(self)
            self.send_header("X-CMitra-Access", "drive-authorized-download")
            self.end_headers()
            self.wfile.write(data)
            return

        if kind == "drive":
            drive_url = (record.get("drive_url") or "").strip()
            if not drive_url:
                self._send_json(404, {"ok": False, "error": "drive_url_missing"})
                return
            mark_token_used(token)
            self.send_response(302)
            self.send_header("Location", drive_url)
            self.send_header("Cache-Control", "no-store")
            _apply_cors_headers(self)
            self.send_header("X-CMitra-Access", "drive-redirect")
            self.end_headers()
            return

        if kind == "local":
            local_path = Path(record.get("local_path") or "")
            try:
                resolved = local_path.resolve()
            except Exception:
                self._send_json(404, {"ok": False, "error": "file_unavailable"})
                return
            root = SECURE_DRAFT_ROOT.resolve()
            if root not in resolved.parents and resolved != root:
                self._send_json(403, {"ok": False, "error": "path_not_allowed"})
                return
            if not resolved.is_file():
                self._send_json(404, {"ok": False, "error": "file_missing"})
                return

            data = resolved.read_bytes()
            mime, _ = mimetypes.guess_type(str(resolved))
            filename = record.get("display_name") or resolved.name
            mark_token_used(token)
            self.send_response(200)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Cache-Control", "no-store")
            _apply_cors_headers(self)
            self.send_header("X-CMitra-Access", "local-download")
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_json(400, {"ok": False, "error": "unsupported_source"})


def main() -> int:
    parser = argparse.ArgumentParser(description="C-Mitra authorized document gateway")
    parser.add_argument("--host", default=os.getenv("DOCUMENT_GATEWAY_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.getenv("DOCUMENT_GATEWAY_PORT", DEFAULT_PORT)))
    args = parser.parse_args()
    ensure_secure_draft_dirs()
    server = ThreadingHTTPServer((args.host, args.port), DocumentGatewayHandler)
    print(f"C-Mitra document gateway listening on http://{args.host}:{args.port}")
    print(f"Secure draft root: {SECURE_DRAFT_ROOT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutdown.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
