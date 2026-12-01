"""Synchronize Google Sheets master data into the local SQLite cache.

Rules:
- Google Sheets is authoritative when available.
- Never truncate complaint_records / complaint_metadata.
- Upsert by normalized 14-digit NCRP ID.
- Preserve last valid snapshot metadata on failure.
- Do not invent credentials; refuse live sync when JSON is missing.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from google_sheets_data import (
    OFFICER_DRAFT_HEADERS,
    SheetSnapshot,
    credentials_setup_instructions,
    fetch_sheet_values,
    load_sheets_config,
)
from ncrp_utils import normalize_ncrp_id


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_DB_PATH = PROJECT_ROOT / "complaints.db"

PRIMARY_ALIASES = (
    "ncrp id",
    "ncrpid",
    "crn",
    "complaint reference number",
    "complaint id",
    "reference number",
    "case id",
)
SECONDARY_ALIASES = (
    "phone number",
    "mobile number",
    "contact number",
    "dob",
    "date of birth",
    "name of the complainant",
    "complainant name",
    "victim name",
)
SUMMARY_HINTS = (
    "name",
    "phone",
    "date",
    "status",
    "fraud",
    "incident",
    "jurisdiction",
    "remarks",
    "fir",
    "number",
)


def _normalize_key(value: object) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def _match_header(headers: List[str], aliases: Tuple[str, ...]) -> Optional[str]:
    by_key = {_normalize_key(h): h for h in headers}
    for alias in aliases:
        hit = by_key.get(_normalize_key(alias))
        if hit:
            return hit
    return None


def _infer_roles(headers: List[str]) -> Dict[str, Any]:
    primary = _match_header(headers, PRIMARY_ALIASES)
    secondary = _match_header(headers, SECONDARY_ALIASES)
    if secondary == primary:
        secondary = None
    used = {f for f in (primary, secondary) if f}
    summary: List[str] = []
    for hint in SUMMARY_HINTS:
        for header in headers:
            if header in used or header in summary:
                continue
            if hint in _normalize_key(header):
                summary.append(header)
    for header in headers:
        if header not in used and header not in summary:
            summary.append(header)
    return {
        "primary_field": primary or (headers[0] if headers else None),
        "secondary_field": secondary,
        "summary_fields": summary[:10],
    }


def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS complaint_metadata (
            meta_key TEXT PRIMARY KEY,
            meta_value TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS complaint_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            row_number INTEGER,
            record_json TEXT NOT NULL
        )
        """
    )
    # Additive only — never DROP existing tables.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(complaint_records)").fetchall()}
    if "ncrp_id" not in columns:
        conn.execute("ALTER TABLE complaint_records ADD COLUMN ncrp_id TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_complaint_records_ncrp_id "
        "ON complaint_records(ncrp_id) WHERE ncrp_id IS NOT NULL AND ncrp_id != ''"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sheet_sync_meta (
            meta_key TEXT PRIMARY KEY,
            meta_value TEXT NOT NULL
        )
        """
    )


def _record_ncrp(record: Dict[str, Any], primary_field: Optional[str]) -> Optional[str]:
    if record.get("__ncrp_id__"):
        return normalize_ncrp_id(record.get("__ncrp_id__"))
    if primary_field and primary_field in record:
        return normalize_ncrp_id(record.get(primary_field))
    for key, value in record.items():
        if str(key).startswith("__"):
            continue
        if "ncrp" in _normalize_key(key):
            normalized = normalize_ncrp_id(value)
            if normalized:
                return normalized
    return None


def _load_existing_by_ncrp(conn: sqlite3.Connection, primary_field: Optional[str]) -> Dict[str, int]:
    mapping: Dict[str, int] = {}
    rows = conn.execute("SELECT id, ncrp_id, record_json FROM complaint_records").fetchall()
    for row_id, ncrp_id, record_json in rows:
        if ncrp_id:
            normalized = normalize_ncrp_id(ncrp_id)
            if normalized and normalized not in mapping:
                mapping[normalized] = int(row_id)
            continue
        try:
            payload = json.loads(record_json)
        except json.JSONDecodeError:
            continue
        normalized = _record_ncrp(payload, primary_field)
        if normalized and normalized not in mapping:
            mapping[normalized] = int(row_id)
    return mapping


def _set_metadata(conn: sqlite3.Connection, metadata: Dict[str, str]) -> None:
    conn.executemany(
        """
        INSERT INTO complaint_metadata (meta_key, meta_value)
        VALUES (?, ?)
        ON CONFLICT(meta_key) DO UPDATE SET meta_value = excluded.meta_value
        """,
        list(metadata.items()),
    )


def _set_sync_meta(conn: sqlite3.Connection, metadata: Dict[str, str]) -> None:
    conn.executemany(
        """
        INSERT INTO sheet_sync_meta (meta_key, meta_value)
        VALUES (?, ?)
        ON CONFLICT(meta_key) DO UPDATE SET meta_value = excluded.meta_value
        """,
        list(metadata.items()),
    )


def upsert_snapshot_into_sqlite(
    snapshot: SheetSnapshot,
    db_path: Path = DEFAULT_DB_PATH,
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Upsert sheet records into SQLite without truncating existing data."""
    roles = _infer_roles(snapshot.headers)
    primary_field = snapshot.primary_field or roles["primary_field"]

    prepared: List[Tuple[Optional[str], int, Dict[str, Any]]] = []
    skipped_no_ncrp = 0
    for record in snapshot.records:
        clean = {k: v for k, v in record.items() if not str(k).startswith("__")}
        ncrp = _record_ncrp(record, primary_field)
        if not ncrp:
            skipped_no_ncrp += 1
            continue
        if primary_field:
            clean[primary_field] = ncrp
        row_number = int(record.get("__row_number__") or 0)
        prepared.append((ncrp, row_number, clean))

    # Detect conflicting duplicates in the master sheet. Do NOT last-write-wins
    # overwrite the SQLite cache for those NCRP IDs — preserve detection on fallback.
    by_ncrp: Dict[str, List[Dict[str, Any]]] = {}
    for ncrp, _row_number, clean in prepared:
        by_ncrp.setdefault(ncrp or "", []).append(clean)
    conflicting_duplicates: List[str] = []
    for ncrp, cleans in by_ncrp.items():
        if not ncrp or len(cleans) < 2:
            continue
        payloads = {json.dumps(item, sort_keys=True, ensure_ascii=True) for item in cleans}
        if len(payloads) > 1:
            conflicting_duplicates.append(ncrp)
    conflicting_set = set(conflicting_duplicates)
    prepared_safe = [item for item in prepared if item[0] not in conflicting_set]

    stats = {
        "fetched_rows": len(snapshot.records),
        "upsert_candidates": len(prepared_safe),
        "skipped_no_ncrp": skipped_no_ncrp,
        "skipped_duplicate_ncrps": sorted(conflicting_duplicates),
        "skipped_duplicate_rows": len(prepared) - len(prepared_safe),
        "unique_ncrp_ids": len(by_ncrp),
        "inserted": 0,
        "updated": 0,
        "unchanged": 0,
        "dry_run": dry_run,
        "db_path": str(db_path),
        "headers": snapshot.headers,
        "officer_draft_headers_present": [h for h in OFFICER_DRAFT_HEADERS if h in snapshot.headers],
        "primary_field": primary_field,
    }

    if dry_run:
        return stats

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            _ensure_tables(conn)
            existing = _load_existing_by_ncrp(conn, primary_field)

            for ncrp, row_number, clean in prepared_safe:
                payload = json.dumps(clean, ensure_ascii=True)
                if ncrp in existing:
                    row_id = existing[ncrp]
                    current = conn.execute(
                        "SELECT record_json FROM complaint_records WHERE id = ?",
                        (row_id,),
                    ).fetchone()
                    if current and current[0] == payload:
                        stats["unchanged"] += 1
                    else:
                        conn.execute(
                            """
                            UPDATE complaint_records
                            SET row_number = ?, record_json = ?, ncrp_id = ?
                            WHERE id = ?
                            """,
                            (row_number, payload, ncrp, row_id),
                        )
                        stats["updated"] += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO complaint_records (row_number, record_json, ncrp_id)
                        VALUES (?, ?, ?)
                        """,
                        (row_number, payload, ncrp),
                    )
                    stats["inserted"] += 1

            total = conn.execute("SELECT COUNT(*) FROM complaint_records").fetchone()[0]
            dup_json = json.dumps(sorted(conflicting_duplicates))
            metadata = {
                "headers": json.dumps(snapshot.headers),
                "primary_field": primary_field or "",
                "secondary_field": roles["secondary_field"] or "",
                "summary_fields": json.dumps(roles["summary_fields"]),
                "total_rows": str(total),
                "sheet_name": snapshot.sheet_name or "",
                "source_file": f"google_sheets:{snapshot.spreadsheet_id}",
                "last_sheets_sync_at": datetime.now().isoformat(timespec="seconds"),
                "data_master": "google_sheets",
                "known_duplicate_ncrps": dup_json,
                "sheet_row_count": str(len(snapshot.records)),
                "unique_ncrp_count": str(len(by_ncrp)),
            }
            _set_metadata(conn, metadata)
            _set_sync_meta(
                conn,
                {
                    "last_success_at": datetime.now().isoformat(timespec="seconds"),
                    "last_status": "success",
                    "last_inserted": str(stats["inserted"]),
                    "last_updated": str(stats["updated"]),
                    "last_unchanged": str(stats["unchanged"]),
                    "spreadsheet_id": snapshot.spreadsheet_id,
                    "sheet_name": snapshot.sheet_name,
                    "record_count_fetched": str(stats["fetched_rows"]),
                    "unique_ncrp_count": str(len(by_ncrp)),
                    "known_duplicate_ncrps": dup_json,
                    "skipped_duplicate_rows": str(stats["skipped_duplicate_rows"]),
                },
            )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            try:
                _set_sync_meta(
                    conn,
                    {
                        "last_failure_at": datetime.now().isoformat(timespec="seconds"),
                        "last_status": "failed",
                        "last_error_type": type(exc).__name__,
                    },
                )
                conn.commit()
            except Exception:
                pass
            raise

    stats["total_rows_after"] = total
    return stats


def sync_from_google_sheets(
    db_path: Path = DEFAULT_DB_PATH,
    *,
    dry_run: bool = False,
    force_refresh: bool = True,
) -> Dict[str, Any]:
    config = load_sheets_config()
    if not config.can_use_live:
        raise RuntimeError(credentials_setup_instructions())
    snapshot = fetch_sheet_values(config=config, force_refresh=force_refresh)
    return upsert_snapshot_into_sqlite(snapshot, db_path=db_path, dry_run=dry_run)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Google Sheets master data into SQLite cache.")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite database path.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch/parse only; do not write SQLite.")
    parser.add_argument("--from-fixture", default=None, help="Load JSON fixture instead of live Sheets.")
    args = parser.parse_args()

    db_path = Path(args.db)
    if args.from_fixture:
        fixture_path = Path(args.from_fixture)
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        snapshot = SheetSnapshot(
            headers=list(payload.get("headers") or []),
            records=list(payload.get("records") or []),
            primary_field=payload.get("primary_field"),
            sheet_name=str(payload.get("sheet_name") or "Data"),
            spreadsheet_id=str(payload.get("spreadsheet_id") or "fixture"),
            fetched_at=0.0,
            source="fixture",
            live=False,
        )
        if not snapshot.primary_field:
            roles = _infer_roles(snapshot.headers)
            snapshot.primary_field = roles["primary_field"]
        stats = upsert_snapshot_into_sqlite(snapshot, db_path=db_path, dry_run=args.dry_run)
        print(json.dumps(stats, indent=2))
        return 0

    try:
        stats = sync_from_google_sheets(db_path=db_path, dry_run=args.dry_run)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
