"""Serve only the frontend/ directory on port 8080 with path safeguards.

Blocks access to draft_archive documents over plain HTTP so legacy reference
PDFs (if present) are not anonymously downloadable. Officer drafts use the
document gateway on port 5056 instead.
"""

from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


FRONTEND_ROOT = Path(__file__).resolve().parent / "frontend"
BLOCKED_PREFIXES = (
    "/draft_archive/",
    "/../",
)


class SafeFrontendHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_ROOT), **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        print("%s - %s" % (self.address_string(), self.path.split("?", 1)[0]))

    def do_GET(self) -> None:  # noqa: N802
        path = (self.path or "/").split("?", 1)[0]
        lowered = path.lower()
        if lowered.startswith("/draft_archive/") or lowered == "/draft_archive":
            body = b'{"ok":false,"error":"draft_archive_blocked","message":"Complaint documents are not publicly accessible."}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if ".." in path.replace("\\", "/").split("/"):
            self.send_error(400, "Invalid path")
            return
        return super().do_GET()


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve C-Mitra frontend safely")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if not FRONTEND_ROOT.is_dir():
        raise SystemExit(f"frontend directory missing: {FRONTEND_ROOT}")
    server = ThreadingHTTPServer((args.host, args.port), SafeFrontendHandler)
    print(f"C-Mitra frontend on http://{args.host}:{args.port} (root={FRONTEND_ROOT})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutdown.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
