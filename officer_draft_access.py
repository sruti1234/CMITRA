"""Officer-generated complaint draft resolution and authorized download tokens.

The chatbot never generates drafts. It only retrieves locations recorded by
officers in DRAFT_LOCATION after identity verification.
"""

from __future__ import annotations

import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from ncrp_utils import normalize_ncrp_id


PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = PROJECT_ROOT / "complaints.db"
SECURE_DRAFT_ROOT = PROJECT_ROOT / "secure_storage" / "officer_drafts"
TOKEN_TTL_SECONDS = 10 * 60
TOKENS_TABLE = "draft_download_tokens"

DRIVE_HOSTS = {
    "drive.google.com",
    "docs.google.com",
    "drive.usercontent.google.com",
}


@dataclass
class DraftResolution:
    status: str  # ready_local | ready_drive | missing | invalid | inaccessible
    kind: str = ""  # local | drive
    local_path: Optional[Path] = None
    drive_url: str = ""
    display_name: str = ""
    message: str = ""


def ensure_secure_draft_dirs() -> None:
    SECURE_DRAFT_ROOT.mkdir(parents=True, exist_ok=True)
    readme = SECURE_DRAFT_ROOT / "README.txt"
    if not readme.exists():
        readme.write_text(
            "Officer-generated complaint drafts (Phase 4)\n"
            "===========================================\n"
            "Place authorized local draft files here, optionally under a subfolder\n"
            "named with the 14-digit NCRP ID.\n\n"
            "This directory is outside the public frontend/ tree.\n",
            encoding="utf-8",
        )


def ensure_tokens_table() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {TOKENS_TABLE} (
                token TEXT PRIMARY KEY,
                ncrp_id TEXT NOT NULL,
                sender_id TEXT,
                source_kind TEXT NOT NULL,
                local_path TEXT,
                drive_url TEXT,
                display_name TEXT,
                expires_at REAL NOT NULL,
                created_at TEXT NOT NULL,
                used_at TEXT,
                revoked_at TEXT
            )
            """
        )
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({TOKENS_TABLE})").fetchall()}
        if "revoked_at" not in columns:
            conn.execute(f"ALTER TABLE {TOKENS_TABLE} ADD COLUMN revoked_at TEXT")
        conn.commit()


def _is_drive_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host in DRIVE_HOSTS or host.endswith(".google.com")


def classify_draft_location(raw_location: str) -> str:
    text = (raw_location or "").strip()
    if not text:
        return "blank"
    if text.lower().startswith(("http://", "https://")):
        return "drive_url" if _is_drive_url(text) else "url_other"
    return "local_ref"


def _safe_under_root(path: Path, root: Path) -> bool:
    try:
        resolved = path.resolve()
        root_resolved = root.resolve()
        return root_resolved in resolved.parents or resolved == root_resolved
    except Exception:
        return False


def resolve_local_draft(ncrp_id: str, location: str) -> DraftResolution:
    ensure_secure_draft_dirs()
    ncrp = normalize_ncrp_id(ncrp_id) or ""
    raw = (location or "").strip().replace("\\", "/")
    if not raw or ".." in raw.split("/"):
        return DraftResolution(status="invalid", message="Draft location is invalid.")

    candidates: list[Path] = []
    path_obj = Path(raw)
    if path_obj.is_absolute():
        candidates.append(path_obj)
    else:
        name = Path(raw).name
        if ncrp:
            candidates.append(SECURE_DRAFT_ROOT / ncrp / name)
            candidates.append(SECURE_DRAFT_ROOT / ncrp / raw)
        candidates.append(SECURE_DRAFT_ROOT / name)
        candidates.append(SECURE_DRAFT_ROOT / raw)

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            continue
        if not _safe_under_root(resolved, SECURE_DRAFT_ROOT):
            continue
        if resolved.is_file():
            return DraftResolution(
                status="ready_local",
                kind="local",
                local_path=resolved,
                display_name=resolved.name,
                message="Local officer draft located.",
            )

    return DraftResolution(
        status="inaccessible",
        kind="local",
        display_name=Path(raw).name,
        message="Officer draft file is not available in protected storage.",
    )


def resolve_officer_draft(ncrp_id: str, draft_location: str) -> DraftResolution:
    location = (draft_location or "").strip()
    if not location:
        return DraftResolution(status="missing", message="DRAFT_LOCATION is blank.")

    kind = classify_draft_location(location)
    if kind == "drive_url":
        return DraftResolution(
            status="ready_drive",
            kind="drive",
            drive_url=location,
            display_name="Google Drive document",
            message="Officer draft is recorded as a Google Drive link.",
        )
    if kind == "url_other":
        return DraftResolution(
            status="invalid",
            kind="url",
            message="Draft location URL is not an approved Google Drive document link.",
        )
    return resolve_local_draft(ncrp_id, location)


def issue_download_token(
    *,
    ncrp_id: str,
    sender_id: str,
    resolution: DraftResolution,
    ttl_seconds: int = TOKEN_TTL_SECONDS,
) -> Optional[str]:
    ncrp = normalize_ncrp_id(ncrp_id)
    if not ncrp or not (sender_id or "").strip():
        return None
    if resolution.status not in {"ready_local", "ready_drive"}:
        return None
    ensure_tokens_table()
    token = secrets.token_urlsafe(32)
    expires_at = time.time() + max(60, int(ttl_seconds))
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"""
            INSERT INTO {TOKENS_TABLE}
            (token, ncrp_id, sender_id, source_kind, local_path, drive_url, display_name, expires_at, created_at, used_at, revoked_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
            """,
            (
                token,
                ncrp,
                str(sender_id).strip(),
                resolution.kind,
                str(resolution.local_path) if resolution.local_path else "",
                resolution.drive_url or "",
                resolution.display_name or "",
                expires_at,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
    return token


def get_token_record(token: str) -> Optional[Dict[str, Any]]:
    ensure_tokens_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f"SELECT * FROM {TOKENS_TABLE} WHERE token = ?",
            (token,),
        ).fetchone()
        if not row:
            return None
        return {key: row[key] for key in row.keys()}


def validate_token_access(token: str, sender_id: str) -> Dict[str, Any]:
    """Server-side authorization: token + matching active sender session."""
    record = get_token_record(token)
    if not record:
        return {"ok": False, "error": "unknown_token", "http_status": 404}
    if record.get("revoked_at"):
        return {"ok": False, "error": "token_revoked", "http_status": 401}
    if float(record.get("expires_at") or 0) < time.time():
        return {"ok": False, "error": "token_expired", "http_status": 401}
    expected = (record.get("sender_id") or "").strip()
    provided = (sender_id or "").strip()
    if not expected or not provided or provided != expected:
        return {"ok": False, "error": "session_mismatch", "http_status": 403}
    return {"ok": True, "record": record, "http_status": 200}


def revoke_tokens_for_sender(sender_id: str) -> int:
    ensure_tokens_table()
    sid = (sender_id or "").strip()
    if not sid:
        return 0
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            f"""
            UPDATE {TOKENS_TABLE}
            SET revoked_at = ?
            WHERE sender_id = ? AND revoked_at IS NULL
            """,
            (datetime.now().isoformat(timespec="seconds"), sid),
        )
        conn.commit()
        return int(cur.rowcount or 0)


def mark_token_used(token: str) -> None:
    ensure_tokens_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"UPDATE {TOKENS_TABLE} SET used_at = ? WHERE token = ?",
            (datetime.now().isoformat(timespec="seconds"), token),
        )
        conn.commit()


def secure_document_ref(token: str) -> str:
    """Frontend-recognized protected document reference (not a filesystem path)."""
    return f"secure_document/{token}"
