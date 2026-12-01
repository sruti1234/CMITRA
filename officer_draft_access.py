"""Officer-generated complaint draft resolution and authorized download tokens.

The chatbot never generates drafts. It only retrieves locations recorded by
officers in DRAFT_LOCATION after identity verification.
"""

from __future__ import annotations

import io
import logging
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from ncrp_utils import normalize_ncrp_id


PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = PROJECT_ROOT / "complaints.db"
SECURE_DRAFT_ROOT = PROJECT_ROOT / "secure_storage" / "officer_drafts"
TOKEN_TTL_SECONDS = 10 * 60
TOKENS_TABLE = "draft_download_tokens"

logger = logging.getLogger("cmitra.officer_draft_access")

DRIVE_HOSTS = {
    "drive.google.com",
    "docs.google.com",
    "drive.usercontent.google.com",
}

# Explicitly approved complaint document MIME types for citizen delivery.
APPROVED_DRIVE_MIME_TYPES = {
    "application/pdf",
}

# MIME types that must never be served as complaint drafts.
REJECTED_DRIVE_MIME_TYPES = {
    "application/vnd.google-apps.folder",
    "application/vnd.google-apps.spreadsheet",
    "application/vnd.google-apps.ritz",  # Sheets smart-chip mime observed live
}


@dataclass
class DraftResolution:
    status: str  # ready_local | ready_drive | missing | invalid | inaccessible | ambiguous
    kind: str = ""  # local | drive | drive_file
    local_path: Optional[Path] = None
    drive_url: str = ""
    drive_file_id: str = ""
    display_name: str = ""
    mime_type: str = ""
    message: str = ""
    diagnostic: str = ""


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
        if "drive_file_id" not in columns:
            conn.execute(f"ALTER TABLE {TOKENS_TABLE} ADD COLUMN drive_file_id TEXT")
        if "mime_type" not in columns:
            conn.execute(f"ALTER TABLE {TOKENS_TABLE} ADD COLUMN mime_type TEXT")
        conn.commit()


def _is_drive_host(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host in DRIVE_HOSTS or host.endswith(".google.com")


def extract_drive_file_id(url: str) -> Optional[str]:
    """Extract a Drive file ID from common Google Drive / Docs URL shapes."""
    text = (url or "").strip()
    if not text:
        return None
    patterns = [
        r"/file/d/([a-zA-Z0-9_-]+)",
        r"/document/d/([a-zA-Z0-9_-]+)",
        r"/presentation/d/([a-zA-Z0-9_-]+)",
        r"/spreadsheets/d/([a-zA-Z0-9_-]+)",
        r"[?&]id=([a-zA-Z0-9_-]+)",
        r"/uc\?.*?id=([a-zA-Z0-9_-]+)",
        r"/open\?.*?id=([a-zA-Z0-9_-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    # Folder IDs are extracted separately.
    return None


def extract_drive_folder_id(url: str) -> Optional[str]:
    text = (url or "").strip()
    match = re.search(r"/folders/([a-zA-Z0-9_-]+)", text)
    return match.group(1) if match else None


def classify_draft_location(raw_location: str) -> str:
    """Classify a DRAFT_LOCATION string without contacting Google APIs."""
    text = (raw_location or "").strip()
    if not text:
        return "blank"
    if text.lower().startswith(("http://", "https://")):
        if not _is_drive_host(text):
            return "url_other"
        lower = text.lower()
        if "/folders/" in lower or "drive.google.com/drive/folders" in lower:
            return "drive_folder"
        if "docs.google.com/spreadsheets" in lower or "/spreadsheets/d/" in lower:
            return "drive_spreadsheet"
        if "/file/d/" in lower or "open?id=" in lower or "uc?id=" in lower or "/document/d/" in lower:
            return "drive_file"
        # Ambiguous Google URL (e.g. opaque share link) — treat as drive_file candidate
        # and let Drive metadata decide.
        if extract_drive_file_id(text):
            # Spreadsheet IDs also match /spreadsheets/ already handled.
            if "spreadsheet" in lower:
                return "drive_spreadsheet"
            return "drive_file"
        return "drive_unknown"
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

    # Bare smart-chip filenames (e.g. "report.pdf") are not valid unless the file
    # actually exists under protected storage for this complaint.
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
        # Fixture relative paths used in tests.
        if raw.startswith("fixtures/"):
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
                mime_type="application/pdf" if resolved.suffix.lower() == ".pdf" else "",
                message="Local officer draft located.",
            )

    return DraftResolution(
        status="inaccessible",
        kind="local",
        display_name=Path(raw).name,
        message="Officer draft file is not available in protected storage.",
        diagnostic="local_draft_not_found",
    )


def _drive_file_metadata(file_id: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Return (metadata, error_code). Never logs credentials."""
    try:
        from google_sheets_data import _build_drive_service, load_sheets_config

        config = load_sheets_config()
        if not config.credentials_available:
            return None, "credentials_missing"
        service = _build_drive_service(config.credentials_path)
        meta = (
            service.files()
            .get(
                fileId=file_id,
                fields="id,name,mimeType,trashed,size,driveId",
                supportsAllDrives=True,
            )
            .execute()
        )
        return meta, ""
    except Exception as exc:
        name = type(exc).__name__
        text = str(exc).lower()
        if "404" in text or "notfound" in text.replace(" ", ""):
            return None, "not_found"
        if "403" in text or "forbidden" in text or "insufficient" in text:
            return None, "unauthorized"
        logger.info("Drive metadata lookup failed (%s)", name)
        return None, f"drive_error:{name}"


def resolve_drive_file_reference(
    *,
    uri: str,
    mime_hint: str = "",
    ncrp_id: str = "",
) -> DraftResolution:
    """Validate a Drive file URI and prepare authorized gateway delivery."""
    _ = ncrp_id
    kind = classify_draft_location(uri)
    if kind == "drive_folder":
        logger.info("DRAFT_LOCATION points to a Drive folder; refusing auto-selection.")
        return DraftResolution(
            status="invalid",
            kind="drive_folder",
            drive_url=uri,
            message="Officer draft file is not available in protected storage.",
            diagnostic="drive_folder_requires_specific_file_link",
        )
    if kind == "drive_spreadsheet":
        return DraftResolution(
            status="invalid",
            kind="drive_spreadsheet",
            drive_url=uri,
            message="Officer draft file is not available in protected storage.",
            diagnostic="google_sheet_not_an_officer_draft",
        )

    file_id = extract_drive_file_id(uri)
    if not file_id:
        if kind == "drive_folder" or extract_drive_folder_id(uri):
            return DraftResolution(
                status="invalid",
                kind="drive_folder",
                drive_url=uri,
                message="Officer draft file is not available in protected storage.",
                diagnostic="drive_folder_requires_specific_file_link",
            )
        return DraftResolution(
            status="invalid",
            kind="drive",
            drive_url=uri,
            message="Draft location URL is not a valid Google Drive file reference.",
            diagnostic="drive_file_id_missing",
        )

    meta, err = _drive_file_metadata(file_id)
    if err == "not_found":
        return DraftResolution(
            status="inaccessible",
            kind="drive_file",
            drive_url=uri,
            drive_file_id=file_id,
            message="Officer draft file is not available in protected storage.",
            diagnostic="drive_file_not_found_or_trashed",
        )
    if err == "unauthorized":
        return DraftResolution(
            status="inaccessible",
            kind="drive_file",
            drive_url=uri,
            drive_file_id=file_id,
            message="Officer draft file is not available in protected storage.",
            diagnostic="drive_file_unauthorized_for_service_account",
        )
    if err or not meta:
        # Fall back to session-bound redirect only for plausible file URLs when
        # metadata cannot be confirmed (API disabled / transient error).
        if kind == "drive_file":
            return DraftResolution(
                status="ready_drive",
                kind="drive",
                drive_url=uri,
                drive_file_id=file_id,
                display_name="Google Drive document",
                mime_type=mime_hint or "",
                message="Officer draft is recorded as a Google Drive link.",
                diagnostic=err or "drive_metadata_unavailable_redirect",
            )
        return DraftResolution(
            status="inaccessible",
            kind="drive",
            drive_url=uri,
            drive_file_id=file_id,
            message="Officer draft file is not available in protected storage.",
            diagnostic=err or "drive_metadata_unavailable",
        )

    mime = str(meta.get("mimeType") or mime_hint or "").strip()
    if meta.get("trashed"):
        return DraftResolution(
            status="inaccessible",
            kind="drive_file",
            drive_url=uri,
            drive_file_id=file_id,
            mime_type=mime,
            message="Officer draft file is not available in protected storage.",
            diagnostic="drive_file_trashed",
        )
    if mime in REJECTED_DRIVE_MIME_TYPES or mime.startswith("application/vnd.google-apps.folder"):
        diagnostic = "google_sheet_not_an_officer_draft" if "ritz" in mime or "spreadsheet" in mime else "unsupported_drive_mime"
        if "folder" in mime:
            diagnostic = "drive_folder_requires_specific_file_link"
        return DraftResolution(
            status="invalid",
            kind="drive_spreadsheet" if "spreadsheet" in mime or "ritz" in mime else "drive",
            drive_url=uri,
            drive_file_id=file_id,
            mime_type=mime,
            display_name=str(meta.get("name") or ""),
            message="Officer draft file is not available in protected storage.",
            diagnostic=diagnostic,
        )
    if mime and mime not in APPROVED_DRIVE_MIME_TYPES:
        # Google Docs native types are not approved complaint PDFs.
        if mime.startswith("application/vnd.google-apps."):
            return DraftResolution(
                status="invalid",
                kind="drive",
                drive_url=uri,
                drive_file_id=file_id,
                mime_type=mime,
                display_name=str(meta.get("name") or ""),
                message="Officer draft file is not available in protected storage.",
                diagnostic="unsupported_google_workspace_type",
            )
        return DraftResolution(
            status="invalid",
            kind="drive",
            drive_url=uri,
            drive_file_id=file_id,
            mime_type=mime,
            display_name=str(meta.get("name") or ""),
            message="Officer draft file is not available in protected storage.",
            diagnostic="unsupported_document_mime",
        )

    return DraftResolution(
        status="ready_drive",
        kind="drive_file",
        drive_url=uri,
        drive_file_id=file_id,
        display_name=str(meta.get("name") or "officer_draft.pdf"),
        mime_type=mime or "application/pdf",
        message="Authorized Google Drive officer draft validated.",
        diagnostic="drive_file_authorized",
    )


def resolve_officer_draft(
    ncrp_id: str,
    draft_location: str,
    *,
    resolved_uri: str = "",
    mime_hint: str = "",
    ambiguous: bool = False,
) -> DraftResolution:
    if ambiguous:
        return DraftResolution(
            status="ambiguous",
            message="Officer draft file is not available in protected storage.",
            diagnostic="multiple_conflicting_draft_location_uris",
        )

    location = (resolved_uri or draft_location or "").strip()
    if not location:
        return DraftResolution(status="missing", message="DRAFT_LOCATION is blank.")

    kind = classify_draft_location(location)
    if kind == "blank":
        return DraftResolution(status="missing", message="DRAFT_LOCATION is blank.")
    if kind == "drive_folder":
        logger.info("Rejecting Drive folder DRAFT_LOCATION (specific file required).")
        return DraftResolution(
            status="invalid",
            kind="drive_folder",
            drive_url=location,
            message="Officer draft file is not available in protected storage.",
            diagnostic="drive_folder_requires_specific_file_link",
        )
    if kind == "drive_spreadsheet":
        return DraftResolution(
            status="invalid",
            kind="drive_spreadsheet",
            drive_url=location,
            message="Officer draft file is not available in protected storage.",
            diagnostic="google_sheet_not_an_officer_draft",
        )
    if kind in {"drive_file", "drive_unknown"}:
        return resolve_drive_file_reference(uri=location, mime_hint=mime_hint, ncrp_id=ncrp_id)
    if kind == "url_other":
        return DraftResolution(
            status="invalid",
            kind="url",
            message="Draft location URL is not an approved Google Drive document link.",
            diagnostic="non_drive_url",
        )
    return resolve_local_draft(ncrp_id, location)


def download_drive_file_bytes(file_id: str) -> Tuple[Optional[bytes], str, str]:
    """Download a Drive file via the service account. Returns (bytes, mime, error)."""
    try:
        from googleapiclient.http import MediaIoBaseDownload

        from google_sheets_data import _build_drive_service, load_sheets_config

        config = load_sheets_config()
        service = _build_drive_service(config.credentials_path)
        meta = (
            service.files()
            .get(fileId=file_id, fields="mimeType,trashed,name", supportsAllDrives=True)
            .execute()
        )
        mime = str(meta.get("mimeType") or "").strip()
        if meta.get("trashed"):
            return None, mime, "trashed"
        if mime not in APPROVED_DRIVE_MIME_TYPES:
            return None, mime, "unsupported_mime"
        request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _status, done = downloader.next_chunk()
        return buffer.getvalue(), mime, ""
    except Exception as exc:
        return None, "", f"download_failed:{type(exc).__name__}"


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
    # Invalidate prior tokens for this session so superseded drafts cannot be reused.
    revoke_tokens_for_sender(str(sender_id).strip())
    token = secrets.token_urlsafe(32)
    expires_at = time.time() + max(60, int(ttl_seconds))
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"""
            INSERT INTO {TOKENS_TABLE}
            (token, ncrp_id, sender_id, source_kind, local_path, drive_url, display_name,
             expires_at, created_at, used_at, revoked_at, drive_file_id, mime_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)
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
                resolution.drive_file_id or "",
                resolution.mime_type or "",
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
