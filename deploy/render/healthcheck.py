#!/usr/bin/env python3
"""Aggregate readiness for Render.

Requires Rasa HTTP response (model-serving process up), gateway /health, and an
HTTP-speaking action server — not merely open TCP sockets / nginx alone.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _http_json_or_text(url: str, timeout: float = 5.0, data: bytes | None = None, method: str | None = None):
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            return int(resp.status), body
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp else b""
        return int(exc.code), body
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None, b""


def _rasa_ready() -> bool:
    """True when Rasa responds on loopback (server + loaded model process)."""
    status, body = _http_json_or_text("http://127.0.0.1:5005/", timeout=8.0)
    if status is None or status >= 500:
        return False
    # Rasa root usually returns JSON with version / status when the API is up.
    text = body.decode("utf-8", errors="ignore").lower()
    if "version" in text or "status" in text or "rasa" in text or body.startswith(b"{"):
        return True
    return 200 <= status < 500


def _gateway_ready() -> bool:
    status, body = _http_json_or_text("http://127.0.0.1:5056/health", timeout=5.0)
    if status != 200:
        return False
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        return False
    return str(payload.get("status") or "").lower() == "ok"


def _actions_ready() -> bool:
    """POST an empty payload; any HTTP response means the SDK server is serving."""
    status, _body = _http_json_or_text(
        "http://127.0.0.1:5055/webhook",
        timeout=5.0,
        data=b"{}",
        method="POST",
    )
    # Connection failure → None. 4xx/5xx still proves the process accepted HTTP.
    return status is not None


def _model_file_present() -> bool:
    candidates = [
        Path("/app/models/cmitra-model.tar.gz"),
        Path(os.getenv("CMITRA_MODEL_DIR", "/var/cmitra/models")) / "cmitra-model.tar.gz",
    ]
    return any(p.is_file() and p.stat().st_size > 0 for p in candidates)


class Handler(BaseHTTPRequestHandler):
    server_version = "CMitraHealth/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/health":
            self.send_response(404)
            self.end_headers()
            return
        model_ok = _model_file_present()
        rasa_ok = _rasa_ready() if model_ok else False
        gateway_ok = _gateway_ready()
        actions_ok = _actions_ready()
        ready = model_ok and rasa_ok and gateway_ok and actions_ok
        payload = {
            "status": "ok" if ready else "starting",
            "model": model_ok,
            "rasa": rasa_ok,
            "gateway": gateway_ok,
            "actions": actions_ok,
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200 if ready else 503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 5099), Handler)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
