from __future__ import annotations
from collections import OrderedDict
from datetime import datetime
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Text, Tuple

from rasa_sdk import Action, Tracker
from rasa_sdk.events import AllSlotsReset, ConversationPaused, SlotSet
from rasa_sdk.executor import CollectingDispatcher

from google_sheets_data import (
    LookupStatus,
    fetch_sheet_values,
    load_sheets_config,
    lookup_ncrp_in_snapshot,
    resolve_draft_location_reference,
)
from ncrp_utils import normalize_ncrp_id as normalize_ncrp_id_optional
from officer_draft_access import (
    issue_download_token,
    resolve_officer_draft,
    revoke_tokens_for_sender,
    secure_document_ref,
)


DB_PATH = Path(os.path.dirname(__file__)) / "complaints.db"
DRAFT_OUTPUT_DIR = Path(__file__).resolve().parent / "frontend" / "draft_archive"
GENERATED_DRAFTS_TABLE = "generated_drafts"
MAX_VERIFY_ATTEMPTS = 3
# In-process TTL so complaint lookups cannot stick forever on a stale snapshot.
DATASET_CACHE_TTL_SECONDS = 30
THANK_YOU_MESSAGE = (
    "Thank you for connecting with C-Mitra Self Service Portal. We appreciate your time.\n"
    "Have a safe day.\n"
    "Regards C-Mitra"
)
HELPLINE_BLOCK = (
    "Helpline: 040-4189-3111\n"
    "Service timings: 08:00 AM – 08:00 PM, all days."
)
HELPDESK_CONTACT_BLOCK = (
    "Helpdesk Number: 040-4189-3111\n"
    "Available Hours: 08:00 AM – 08:00 PM, all days."
)
STATUS_UNAVAILABLE_MESSAGE = (
    "We are currently unable to confirm the latest status of your complaint. "
    "Please contact the C-Mitra Helpdesk for assistance.\n\n"
    f"{HELPDESK_CONTACT_BLOCK}"
)
# Context sentinels in trained slot saved_draft_pdf_path (WDAC blocks domain retrain).
CTX_DRAFT_AGAIN = "__AWAITING_DRAFT_AGAIN__"
CTX_DRAFT_AGAIN_NO_RESUBMIT = "__AWAITING_DRAFT_AGAIN_NO_RESUBMIT__"
CTX_RFAI_TEMPLATE = "__AWAITING_RFAI_TEMPLATE__"
# Officer-approved RFI/RFAI form (JotForm). Override with RFAI_TEMPLATE_URL in .env if needed.
RFAI_TEMPLATE_URL = (
    (os.getenv("RFAI_TEMPLATE_URL") or "").strip()
    or "https://form.jotform.com/253550784367062"
)
RFAI_TEMPLATE_CANDIDATES = (
    Path("secure_storage") / "officer_drafts" / "rfai" / "RFAI_Template.pdf",
    Path("secure_storage") / "officer_drafts" / "rfai" / "rfai_template.pdf",
    Path("templates") / "rfi" / "RFAI_Template.pdf",
    Path("templates") / "rfi" / "rfai_template.pdf",
    Path("templates") / "rfai" / "RFAI_Template.pdf",
)

PRIMARY_FIELD_ALIASES = [
    "crn",
    "ncrp id",
    "complaint reference number",
    "complaint id",
    "reference number",
    "case id",
    "fir number",
    "fir/pms number",
    "zero fir serial no",
]

SECONDARY_FIELD_ALIASES = [
    "phone number",
    "mobile number",
    "contact number",
    "dob",
    "date of birth",
    "name of the complainant",
    "complainant name",
    "victim name",
]

PHONE_FIELD_ALIASES = [
    "phone number",
    "mobile number",
    "contact number",
    "phone",
    "mobile",
]

SUMMARY_FIELD_HINTS = [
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
]

CONFIRMATION_FIELD_ALIASES = {
    "name": [
        "Name of the Complainant",
        "Name of Complainant",
        "Name of complainant",
        "Victim Name",
        "Complainant Name",
        "Complainant name",
        "Complainant's Name",
        "Name",
    ],
    "date": [
        "Date of Reporting",
        "Incident Date",
        "Date of Receipt",
        "Date of Assignment",
    ],
    "fraud": [
        "Type of Fraud",
        "Fraud Type",
        "Complaint Type",
    ],
}


def normalize_text(value: object) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def only_digits(value: object) -> str:
    return re.sub(r"\D+", "", str(value or ""))


def normalize_ncrp_id(value: object) -> str:
    """Return exact 14-digit NCRP string, or empty string if not a valid NCRP id."""
    return normalize_ncrp_id_optional(value) or ""


def is_valid_phone_number(value: str) -> bool:
    # Indian mobile numbers start with 6–9 (including series beginning with 6).
    return bool(re.fullmatch(r"[6-9]\d{9}", value or ""))


def normalize_header(value: object) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"\s+", " ", text)


def display_value(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text or text.lower() in {"none", "null"}:
        return ""
    return text


def alias_match(header: str, aliases: Iterable[str]) -> bool:
    normalized_header = normalize_text(header)
    for alias in aliases:
        if normalize_text(alias) == normalized_header:
            return True
    return False


def infer_roles(headers: List[str]) -> Dict[str, object]:
    primary_field = next((header for header in headers if alias_match(header, PRIMARY_FIELD_ALIASES)), None)
    secondary_field = next((header for header in headers if alias_match(header, SECONDARY_FIELD_ALIASES)), None)

    if secondary_field == primary_field:
        secondary_field = None

    used = {field for field in (primary_field, secondary_field) if field}
    summary_fields: List[str] = []

    for hint in SUMMARY_FIELD_HINTS:
        for header in headers:
            if header in used or header in summary_fields:
                continue
            if hint in normalize_text(header):
                summary_fields.append(header)

    for header in headers:
        if header not in used and header not in summary_fields:
            summary_fields.append(header)

    return {
        "primary_field": primary_field or (headers[0] if headers else None),
        "secondary_field": secondary_field,
        "summary_fields": summary_fields[:10],
    }


def field_label(field_name: Optional[str]) -> str:
    if not field_name:
        return "verification value"
    return field_name.replace("_", " ").strip() or "verification value"


def field_candidates(field_name: Optional[str]) -> List[str]:
    if not field_name:
        return []
    normalized = normalize_text(field_name)
    if not normalized:
        return []
    return [normalized]


def select_verification_field(snapshot: Dict[str, Any], record: Optional[Dict[str, Any]] = None) -> Optional[str]:
    headers = snapshot.get("headers", []) or []
    for header in headers:
        if alias_match(header, PHONE_FIELD_ALIASES):
            return header
    if record:
        for header in record.keys():
            if header.startswith("__"):
                continue
            if alias_match(header, PHONE_FIELD_ALIASES):
                return header
    return snapshot.get("secondary_field")


def coerce_record(record: Dict[str, Any]) -> OrderedDict[str, Any]:
    """Normalize a complaint record while preserving live-sheet internal keys.

    ``__row_number__`` must survive lookup/coercion: Download Draft Again uses it to
    re-read DRAFT_LOCATION cell metadata (smart-chip URIs). Stripping it caused the
    values-API filename fallback and the citizen-facing missing-document failure.
    """
    ordered = OrderedDict()
    for key, value in record.items():
        ordered[key] = value
    return ordered


def record_matches(value: object, candidate: str) -> bool:
    candidate_ncrp = normalize_ncrp_id(candidate)
    value_ncrp = normalize_ncrp_id(value)
    if candidate_ncrp and value_ncrp:
        return candidate_ncrp == value_ncrp

    normalized_candidate = normalize_text(candidate)
    normalized_value = normalize_text(value)
    if not normalized_candidate or not normalized_value:
        return False
    if normalized_candidate == normalized_value:
        return True
    if normalized_candidate.isdigit() and normalized_value.isdigit():
        return normalized_candidate.lstrip("0") == normalized_value.lstrip("0")
    return False


def value_matches_field(record: Dict[str, Any], field_name: Optional[str], user_value: str) -> bool:
    if not field_name or field_name not in record:
        return False
    return record_matches(record.get(field_name), user_value)


_sqlite_snapshot_cache: Dict[str, Any] = {"snapshot": None, "fetched_at": 0.0}


def _read_sqlite_snapshot() -> Dict[str, Any]:
    snapshot: Dict[str, Any] = {
        "source": "empty",
        "headers": [],
        "primary_field": None,
        "secondary_field": None,
        "summary_fields": [],
        "records": [],
        "live": False,
        "data_freshness": "cached",
    }

    if not DB_PATH.exists():
        return snapshot

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        table_rows = cursor.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        tables = {row["name"] for row in table_rows}

        if "complaint_records" in tables:
            meta_rows = cursor.execute("SELECT meta_key, meta_value FROM complaint_metadata").fetchall()
            metadata = {row["meta_key"]: row["meta_value"] for row in meta_rows}
            headers = json.loads(metadata.get("headers", "[]"))
            records = []
            for row in cursor.execute("SELECT row_number, record_json FROM complaint_records ORDER BY row_number"):
                record = json.loads(row["record_json"])
                record["__row_number__"] = row["row_number"]
                records.append(coerce_record(record))

            inferred = infer_roles(headers)
            master = metadata.get("data_master") or ""
            source_label = "sqlite_cache" if master == "google_sheets" else "structured"
            snapshot.update(
                {
                    "source": source_label,
                    "headers": headers,
                    "primary_field": metadata.get("primary_field") or inferred["primary_field"],
                    "secondary_field": metadata.get("secondary_field") or inferred["secondary_field"],
                    "summary_fields": json.loads(metadata.get("summary_fields", "[]")) or inferred["summary_fields"],
                    "records": records,
                    "sheet_name": metadata.get("sheet_name", ""),
                    "source_file": metadata.get("source_file", ""),
                    "live": False,
                    "data_freshness": "cached",
                    "last_sheets_sync_at": metadata.get("last_sheets_sync_at", ""),
                }
            )
            return snapshot

        if "complaints" in tables:
            columns = [row["name"] for row in cursor.execute("PRAGMA table_info(complaints)").fetchall()]
            rows = cursor.execute(f"SELECT {', '.join(columns)} FROM complaints").fetchall()
            records = [coerce_record(dict(row)) for row in rows]
            inferred = infer_roles(columns)
            snapshot.update(
                {
                    "source": "legacy",
                    "headers": columns,
                    "primary_field": inferred["primary_field"],
                    "secondary_field": inferred["secondary_field"],
                    "summary_fields": inferred["summary_fields"],
                    "records": records,
                    "live": False,
                    "data_freshness": "cached",
                }
            )
            return snapshot

        if GENERATED_DRAFTS_TABLE in tables:
            snapshot["generated_drafts"] = True

    return snapshot


def load_dataset_snapshot(*, force_refresh: bool = False) -> Dict[str, Any]:
    """Load the local SQLite complaint snapshot with a short in-process TTL.

    Replaces the previous unbounded @lru_cache so officers' Google Sheets
    updates (after sync) become visible without restarting the action server.
    """
    now = time.time()
    cached = _sqlite_snapshot_cache.get("snapshot")
    fetched_at = float(_sqlite_snapshot_cache.get("fetched_at") or 0.0)
    if not force_refresh and cached is not None and (now - fetched_at) < DATASET_CACHE_TTL_SECONDS:
        return cached

    snapshot = _read_sqlite_snapshot()
    _sqlite_snapshot_cache["snapshot"] = snapshot
    _sqlite_snapshot_cache["fetched_at"] = now
    return snapshot


def clear_dataset_snapshot_cache() -> None:
    _sqlite_snapshot_cache["snapshot"] = None
    _sqlite_snapshot_cache["fetched_at"] = 0.0


def _maybe_sync_sheet_into_sqlite(sheet_snapshot) -> None:
    """Best-effort cache refresh after a successful live Sheets fetch."""
    try:
        from sync_google_sheet import upsert_snapshot_into_sqlite

        upsert_snapshot_into_sqlite(sheet_snapshot, db_path=DB_PATH, dry_run=False)
        clear_dataset_snapshot_cache()
    except Exception:
        # Live verification must not fail because cache write failed.
        pass


def _known_duplicate_ncrps_from_db() -> set:
    """NCRP IDs previously observed as conflicting duplicates in Google Sheets."""
    if not DB_PATH.exists():
        return set()
    try:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute(
                "SELECT meta_value FROM sheet_sync_meta WHERE meta_key = 'known_duplicate_ncrps'"
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT meta_value FROM complaint_metadata WHERE meta_key = 'known_duplicate_ncrps'"
                ).fetchone()
            if not row:
                return set()
            raw = json.loads(row[0])
            return {normalize_ncrp_id(item) for item in raw if normalize_ncrp_id(item)}
    except Exception:
        return set()


def _sqlite_matches_for_ncrp(snapshot: Dict[str, Any], identifier: str) -> List[OrderedDict[str, Any]]:
    primary_field = snapshot.get("primary_field")
    matches: List[OrderedDict[str, Any]] = []
    for record in snapshot.get("records", []):
        if value_matches_field(record, primary_field, identifier):
            matches.append(record)
            continue
        # Also match on any NCRP-like field so collapsed cache rows still collide.
        for field_name, field_value in record.items():
            if str(field_name).startswith("__"):
                continue
            if "ncrp" in normalize_text(field_name) and record_matches(field_value, identifier):
                matches.append(record)
                break
    return matches


def _lookup_from_sqlite_snapshot(
    identifier: str,
    snapshot: Dict[str, Any],
    *,
    unavailable_reason: str = "",
) -> Dict[str, Any]:
    """SQLite / cache lookup with duplicate preservation across fallback."""
    known_dups = _known_duplicate_ncrps_from_db()
    if identifier in known_dups:
        return {
            "status": LookupStatus.DUPLICATE_INCONSISTENT,
            "record": None,
            "snapshot": snapshot,
            "live": False,
            "data_freshness": "cached",
            "message": (
                "This NCRP ID was previously observed with conflicting duplicate rows in Google Sheets. "
                "Self-service access remains blocked until officers resolve the master data."
                + (f" ({unavailable_reason})" if unavailable_reason else "")
            ),
        }

    matches = _sqlite_matches_for_ncrp(snapshot, identifier)
    if len(matches) > 1:
        payloads = [
            json.dumps({k: v for k, v in dict(m).items() if not str(k).startswith("__")}, sort_keys=True)
            for m in matches
        ]
        if len(set(payloads)) > 1:
            return {
                "status": LookupStatus.DUPLICATE_INCONSISTENT,
                "record": None,
                "matches": matches,
                "snapshot": snapshot,
                "live": False,
                "data_freshness": "cached",
                "message": "Multiple inconsistent cached records share this NCRP ID.",
            }

    if matches:
        return {
            "status": LookupStatus.FOUND,
            "record": matches[0],
            "snapshot": snapshot,
            "live": False,
            "data_freshness": "cached",
            "message": (
                f"Google Sheets unavailable; using last valid SQLite cache ({unavailable_reason})."
                if unavailable_reason
                else "Record found in local SQLite dataset."
            ),
        }

    if unavailable_reason:
        return {
            "status": LookupStatus.SOURCE_UNAVAILABLE,
            "record": None,
            "snapshot": snapshot,
            "live": False,
            "data_freshness": "unavailable",
            "message": (
                "Complaint verification is temporarily unavailable because the live data source "
                "could not be reached and no trustworthy cached match was found."
            ),
        }
    return {
        "status": LookupStatus.NOT_FOUND,
        "record": None,
        "snapshot": snapshot,
        "live": False,
        "data_freshness": "cached",
        "message": "No matching complaint in local SQLite dataset.",
    }


def resolve_complaint_lookup(record_input: str, *, force_refresh: bool = False) -> Dict[str, Any]:
    """Authoritative lookup: Google Sheets when live; SQLite cache as fallback.

    Distinguishes found / not_found / source_unavailable / invalid_input /
    duplicate_inconsistent. A successful Sheets response with no match does
    NOT fall back to an outdated SQLite row that may have been removed.
    Conflicting duplicate NCRPs remain blocked on live and cached paths.

    ``force_refresh=True`` bypasses the Sheets memory cache (required for
    Download Draft Again so DRAFT_LOCATION smart-chip updates are visible).
    """
    identifier = normalize_ncrp_id(record_input)
    if not identifier:
        return {
            "status": LookupStatus.INVALID_INPUT,
            "record": None,
            "snapshot": load_dataset_snapshot(),
            "live": False,
            "data_freshness": "unknown",
            "message": "Invalid NCRP input.",
        }

    config = load_sheets_config()
    if config.can_use_live:
        try:
            sheet_snapshot = fetch_sheet_values(config=config, force_refresh=force_refresh)
            _maybe_sync_sheet_into_sqlite(sheet_snapshot)
            result = lookup_ncrp_in_snapshot(identifier, sheet_snapshot)
            dataset = dict(result.snapshot or sheet_snapshot.to_dataset_dict())
            inferred = infer_roles(dataset.get("headers") or [])
            dataset.setdefault("secondary_field", inferred.get("secondary_field"))
            dataset.setdefault("summary_fields", inferred.get("summary_fields"))
            dataset["primary_field"] = dataset.get("primary_field") or inferred.get("primary_field")
            # Never return a usable record for conflicting duplicates.
            record = None
            if result.status == LookupStatus.FOUND:
                record = coerce_record(result.record) if result.record else None
            return {
                "status": result.status,
                "record": record,
                "snapshot": dataset,
                "live": True,
                "data_freshness": "live",
                "message": result.message,
                "matches": result.matches,
            }
        except Exception as exc:
            # Connectivity / auth failures are not incorrect NCRP entries.
            cached = load_dataset_snapshot(force_refresh=True)
            return _lookup_from_sqlite_snapshot(identifier, cached, unavailable_reason=type(exc).__name__)

    # Sheets disabled / credentials missing: SQLite is the operable dataset.
    return _lookup_from_sqlite_snapshot(identifier, load_dataset_snapshot())


def ensure_generated_drafts_table() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {GENERATED_DRAFTS_TABLE} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                crn TEXT NOT NULL,
                phone TEXT NOT NULL,
                pdf_path TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_generated_draft(record: Dict[str, Any], snapshot: Dict[str, Any], tracker: Tracker, pdf_path: Path, phone: str) -> None:
    ensure_generated_drafts_table()
    crn = tracker.get_slot("crn") or display_value(record.get(snapshot.get("primary_field"))) or ""
    payload = json.dumps(
        {
            "record": dict(record),
            "snapshot": snapshot,
        },
        ensure_ascii=True,
    )
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            f"""
            INSERT INTO {GENERATED_DRAFTS_TABLE} (crn, phone, pdf_path, record_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (str(crn), str(phone), str(pdf_path).replace("\\", "/"), payload, datetime.now().isoformat()),
        )
        conn.commit()


def find_generated_draft(crn: str, phone: str) -> Optional[Dict[str, str]]:
    if not crn or not phone:
        return None
    ensure_generated_drafts_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f"""
            SELECT crn, phone, pdf_path, record_json, created_at
            FROM {GENERATED_DRAFTS_TABLE}
            WHERE crn = ? AND phone = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (str(crn), str(phone)),
        ).fetchone()
        if not row:
            return None
        return {key: row[key] for key in row.keys()}


def find_record_by_input(record_input: str) -> Tuple[Optional[OrderedDict[str, Any]], Dict[str, Any]]:
    lookup = resolve_complaint_lookup(record_input)
    if lookup["status"] == LookupStatus.FOUND and lookup.get("record"):
        return lookup["record"], lookup["snapshot"]

    # Non-NCRP / broader scan only against the local snapshot (legacy path).
    snapshot = lookup.get("snapshot") or load_dataset_snapshot()
    primary_field = snapshot.get("primary_field")
    records = snapshot.get("records", [])
    normalized_input = normalize_text(record_input)
    if not normalized_input:
        return None, snapshot

    if lookup["status"] == LookupStatus.NOT_FOUND and lookup.get("live"):
        # Authoritative Sheets miss — do not revive a removed SQLite row.
        return None, snapshot

    for record in records:
        if value_matches_field(record, primary_field, record_input):
            return record, snapshot

    for record in records:
        for field_name, field_value in record.items():
            if field_name.startswith("__"):
                continue
            if record_matches(field_value, record_input):
                return record, snapshot

    return None, snapshot


def find_record_by_primary_field(record_input: str) -> Tuple[Optional[OrderedDict[str, Any]], Dict[str, Any]]:
    lookup = resolve_complaint_lookup(record_input)
    if lookup["status"] == LookupStatus.FOUND and lookup.get("record"):
        return lookup["record"], lookup["snapshot"]
    return None, lookup.get("snapshot") or load_dataset_snapshot()


def find_record_lookup(record_input: str, *, force_refresh: bool = False) -> Dict[str, Any]:
    """Full lookup result including status flags for action handlers."""
    return resolve_complaint_lookup(record_input, force_refresh=force_refresh)


def load_record_from_slots(tracker: Tracker) -> Tuple[Optional[OrderedDict[str, Any]], Dict[str, Any]]:
    raw_record = tracker.get_slot("record_json")
    snapshot = load_dataset_snapshot()
    if raw_record:
        try:
            loaded = json.loads(raw_record)
            if isinstance(loaded, dict):
                return coerce_record(loaded), snapshot
        except json.JSONDecodeError:
            pass

    crn = tracker.get_slot("crn")
    if crn:
        record, snapshot = find_record_by_primary_field(str(crn))
        return record, snapshot

    return None, snapshot


def build_summary_lines(record: Dict[str, Any], snapshot: Dict[str, Any]) -> List[str]:
    headers = snapshot.get("headers", [])
    summary_fields = snapshot.get("summary_fields", [])
    primary_field = snapshot.get("primary_field")
    secondary_field = snapshot.get("secondary_field")

    preferred: List[str] = []
    for candidate in [primary_field, secondary_field]:
        if candidate and candidate not in preferred and candidate in record:
            preferred.append(candidate)

    for candidate in summary_fields + headers:
        if candidate and candidate not in preferred and candidate in record:
            preferred.append(candidate)

    lines = []
    for field_name in preferred:
        value = display_value(record.get(field_name))
        if value:
            lines.append(f"{field_name}: {value}")
        if len(lines) >= 8:
            break
    return lines


def find_first_existing_field(record: Dict[str, Any], candidates: Iterable[str]) -> Optional[str]:
    for candidate in candidates:
        if candidate in record and display_value(record.get(candidate)):
            return candidate
    return None


def build_confirmation_message(record: Dict[str, Any], snapshot: Dict[str, Any]) -> str:
    date_field = find_first_existing_field(record, CONFIRMATION_FIELD_ALIASES["date"])
    fraud_field = find_first_existing_field(record, CONFIRMATION_FIELD_ALIASES["fraud"])

    date_value = display_value(record.get(date_field)) if date_field else "the reported date"
    fraud_value = display_value(record.get(fraud_field)) if fraud_field else "an incident"

    fraud_lower = fraud_value.lower()
    if "fraud" in fraud_lower or "incident" in fraud_lower:
        fraud_phrase = fraud_value
    else:
        fraud_phrase = f"{fraud_value} fraud"

    return f"We found your report regarding a {fraud_phrase} incident on {date_value}."


def build_full_field_lines(record: Dict[str, Any], snapshot: Dict[str, Any]) -> List[str]:
    headers = snapshot.get("headers", [])
    ordered_fields = [field for field in headers if field in record]
    if not ordered_fields:
        ordered_fields = [field for field in record.keys() if not field.startswith("__")]

    lines = []
    for field_name in ordered_fields:
        value = display_value(record.get(field_name))
        if value:
            lines.append(f"{field_name}: {value}")
    return lines


def missing_required_fields(record: Dict[str, Any], snapshot: Dict[str, Any]) -> List[str]:
    headers = snapshot.get("headers", []) or []
    required_fields = [field for field in headers if field and not str(field).startswith("__")]
    missing = []
    for field_name in required_fields:
        if not display_value(record.get(field_name)):
            missing.append(field_name)
    return missing


def generate_pdf_for_record(record: Dict[str, Any], snapshot: Dict[str, Any], tracker: Tracker) -> Path:
    from reportlab.lib.pagesizes import LETTER
    from reportlab.pdfgen import canvas

    crn = tracker.get_slot("crn") or display_value(record.get(snapshot.get("primary_field"))) or "Unknown"
    dob = tracker.get_slot("dob") or "Unknown"
    victim_name = tracker.get_slot("victim_name") or display_value(record.get("Name of the Complainant")) or "Unknown"
    victim_address = tracker.get_slot("victim_address") or "Unknown"
    victim_contact = tracker.get_slot("victim_contact") or display_value(record.get("Phone Number")) or "Unknown"

    output_dir = DRAFT_OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"complaint_{normalize_text(crn) or 'record'}_{datetime.now().strftime('%Y%m%d%H%M%S')}.pdf"
    file_path = output_dir / filename

    c = canvas.Canvas(str(file_path), pagesize=LETTER)
    width, height = LETTER
    y = height - 72
    line_gap = 16
    left_margin = 72

    def draw_line(text: str, font_size: int = 11) -> None:
        nonlocal y
        if y < 72:
            c.showPage()
            y = height - 72
        c.setFont("Helvetica", font_size)
        wrapped = []
        remaining = text
        max_chars = 90
        while remaining:
            wrapped.append(remaining[:max_chars])
            remaining = remaining[max_chars:]
        for segment in wrapped:
            if y < 72:
                c.showPage()
                y = height - 72
            c.drawString(left_margin, y, segment)
            y -= line_gap

    c.setFont("Helvetica-Bold", 14)
    c.drawString(left_margin, y, "FIR Complaint Draft")
    y -= line_gap * 2

    draw_line(f"CRN: {crn}")
    draw_line(f"DOB: {dob}")
    draw_line(f"Victim Name: {victim_name}")
    draw_line(f"Address: {victim_address}")
    draw_line(f"Contact: {victim_contact}")
    draw_line("Record Details:", font_size=12)

    for line in build_full_field_lines(record, snapshot):
        draw_line(f"  {line}")

    c.showPage()
    c.save()
    return file_path
def build_prompt_for_secondary_field(snapshot: Dict[str, Any]) -> Tuple[str, str]:
    secondary_field = select_verification_field(snapshot)
    if secondary_field:
        label = field_label(secondary_field)
        return secondary_field, f"Please enter your {label}."
    return "", "Please enter the verification detail for this complaint."


def get_attempt_count(tracker: Tracker, slot_name: str) -> int:
    raw = tracker.get_slot(slot_name)
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


def record_field_ci(record: Dict[str, Any], *candidates: str) -> Tuple[Optional[str], str]:
    normalized_map = {normalize_text(key): key for key in record.keys() if not str(key).startswith("__")}
    for candidate in candidates:
        key = normalized_map.get(normalize_text(candidate))
        if key:
            return key, display_value(record.get(key))
    return None, ""


def format_reporting_date_for_display(raw_value: object) -> str:
    """Format Date of Reporting as 'DD Month YYYY' without inventing values.

    Google Sheets values for this project are day-first (D/M/YYYY), matching
    the Hyderabad / India locale used in the live workbook.
    """
    text = display_value(raw_value)
    if not text:
        return ""

    if isinstance(raw_value, datetime):
        return raw_value.strftime("%d %B %Y")

    # Day-first (D/M/YYYY) matches the live India-locale Google Sheet values.
    candidates = [
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y-%m-%d",
        "%d/%m/%y",
        "%d-%m-%y",
    ]
    parsed: Optional[datetime] = None
    for fmt in candidates:
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue

    if parsed is None:
        # Unexpected source format — do not fabricate a date.
        return ""

    return parsed.strftime("%d %B %Y")


def build_citizen_summary_text(record: Dict[str, Any], snapshot: Dict[str, Any], tracker: Tracker) -> str:
    """Citizen-facing confirmation paragraph only (no NCRP/status/bullets)."""
    _ = (snapshot, tracker)  # call-site compatibility; not shown in citizen summary
    complainant_name = record_field_ci(record, *CONFIRMATION_FIELD_ALIASES["name"])[1]
    complaint_type = record_field_ci(record, *CONFIRMATION_FIELD_ALIASES["fraud"])[1]
    # Prefer Date of Reporting; fall back through established aliases only.
    _, date_raw = record_field_ci(record, "Date of Reporting")
    if not date_raw:
        date_raw = record_field_ci(record, *CONFIRMATION_FIELD_ALIASES["date"])[1]
    formatted_date = format_reporting_date_for_display(date_raw)

    if complainant_name and complaint_type and formatted_date:
        return (
            f"Dear {complainant_name}, you have reported a {complaint_type} complaint "
            f"on {formatted_date}.\n\n"
            "Please confirm whether these details are correct."
        )

    # Missing source fields — do not invent citizen details.
    return (
        "We located your complaint record, but some confirmation details are incomplete "
        "in the source data.\n\n"
        "Please confirm whether these details are correct."
    )


def present_complaint_summary(
    dispatcher: CollectingDispatcher, record: Dict[str, Any], snapshot: Dict[str, Any], tracker: Tracker
) -> List[Dict[Text, Any]]:
    dispatcher.utter_message(
        text=build_citizen_summary_text(record, snapshot, tracker),
        buttons=[
            {"title": "Yes, Proceed", "payload": "/confirm_summary"},
            {"title": "No, Information is Incorrect", "payload": "/deny_summary"},
        ],
    )
    return [SlotSet("phone_attempts", "0")]


def get_officer_draft_attrs(record: Dict[str, Any]) -> Dict[str, str]:
    _, generated = record_field_ci(record, "DRAFT_GENERATED", "Draft Generated")
    _, location = record_field_ci(record, "DRAFT_LOCATION", "Draft Location")
    _, updated = record_field_ci(record, "LAST_UPDATED", "Last Updated")
    return {
        "DRAFT_GENERATED": generated,
        "DRAFT_LOCATION": location,
        "LAST_UPDATED": updated,
    }


def is_officer_draft_generated(attrs: Dict[str, str]) -> bool:
    return normalize_text(attrs.get("DRAFT_GENERATED")) in {"yes", "y", "true", "1"}


def is_draft_marked_no(attrs: Dict[str, str]) -> bool:
    return normalize_text(attrs.get("DRAFT_GENERATED")) in {"no", "n", "false", "0"}


def is_case_a_officer_draft(attrs: Dict[str, str]) -> bool:
    """Case A: officer draft already generated (LAST_UPDATED not required)."""
    return is_officer_draft_generated(attrs) and bool(display_value(attrs.get("DRAFT_LOCATION")))


def is_case_b_officer_draft_absent(attrs: Dict[str, str]) -> bool:
    """Case B: DRAFT_GENERATED empty/NO and DRAFT_LOCATION empty and LAST_UPDATED empty."""
    generated = display_value(attrs.get("DRAFT_GENERATED"))
    generated_absent = (not generated) or is_draft_marked_no(attrs)
    return (
        generated_absent
        and not display_value(attrs.get("DRAFT_LOCATION"))
        and not display_value(attrs.get("LAST_UPDATED"))
    )


def is_inward_yes(record: Dict[str, Any]) -> Optional[bool]:
    _, value = record_field_ci(record, "Inward Receipt Status", "Inward Status", "Inward")
    if not value:
        return None
    normalized = normalize_text(value)
    if normalized in {"yes", "y", "true", "1", "received"}:
        return True
    if normalized in {"no", "n", "false", "0", "pending"}:
        return False
    return None


def _meaningful_status_value(value: object) -> bool:
    text = display_value(value)
    if not text:
        return False
    return normalize_text(text) not in {"0", "na", "n/a", "-", "nil", "none", "null"}


def registration_number_is_valid(value: object) -> bool:
    """Reject blank and placeholder registration numbers such as 0."""
    return _meaningful_status_value(value)


def classify_ps_fir_date(value: object) -> str:
    """Return 'valid', 'empty', or 'invalid' for PS FIR Date."""
    text = display_value(value)
    if not text:
        return "empty"
    if normalize_text(text) in {"0", "na", "n/a", "-", "nil", "none", "null"}:
        # Placeholder — treat as no recorded date (not a calendar date).
        return "empty"
    if re.search(r"\d", text) and re.search(r"[/\-.]", text):
        return "valid"
    if re.search(r"\d", text) and re.search(r"[A-Za-z]", text):
        return "valid"
    return "invalid"


def classify_fir_or_petty(value: object) -> str:
    """Return 'zero_fir', 'pms', 'empty', or 'unknown'."""
    text = display_value(value)
    if not text:
        return "empty"
    category = normalize_text(text)
    if "zero" in category:
        return "zero_fir"
    if category == "pms" or "petty" in category:
        return "pms"
    return "unknown"


def classify_pending_rfi_or_rfai(value: object) -> str:
    """Return 'pending' or 'none' for C-Mitra Status RFI/RFAI detection.

    Case-insensitive contiguous substring match on stripped status text
    (punctuation and spaces preserved). Any status containing ``rfi`` or
    ``rfai`` matches, including values such as ``RFI completed``.

    Preserving separators avoids false positives from FIR wording
    (e.g. ``0-FIR Filed by C-Mitra`` does not contain contiguous ``rfi``).
    """
    status = str(value or "").strip().casefold()
    if not status:
        return "none"
    if "rfi" in status or "rfai" in status:
        return "pending"
    return "none"


def detect_explicit_rfi(record: Dict[str, Any]) -> bool:
    """True when C-Mitra Status contains RFI or RFAI (substring rule)."""
    _, value = record_field_ci(record, "C-Mitra Status")
    return classify_pending_rfi_or_rfai(value) == "pending"


def utter_thank_you(dispatcher: CollectingDispatcher) -> None:
    dispatcher.utter_message(text=THANK_YOU_MESSAGE)


def utter_status_unavailable(dispatcher: CollectingDispatcher) -> None:
    """Legacy closer — prefer ``offer_status_unavailable_with_draft`` for citizen branches."""
    dispatcher.utter_message(text=STATUS_UNAVAILABLE_MESSAGE)
    utter_thank_you(dispatcher)


def offer_status_unavailable_with_draft(
    dispatcher: CollectingDispatcher,
    *,
    include_submission_instructions: bool,
) -> List[Dict[Text, Any]]:
    return offer_status_with_draft_button(
        dispatcher,
        STATUS_UNAVAILABLE_MESSAGE,
        include_submission_instructions=include_submission_instructions,
        extra_buttons=[contact_cmitra_button()],
    )


def draft_download_button() -> Dict[str, str]:
    return {"title": "Download Draft Again", "payload": "/speak_yes"}


def contact_cmitra_button() -> Dict[str, str]:
    return {"title": "Contact C-Mitra", "payload": "/contact_direct_officer"}


def offer_status_with_draft_button(
    dispatcher: CollectingDispatcher,
    text: str,
    *,
    include_submission_instructions: bool,
    extra_buttons: Optional[List[Dict[str, str]]] = None,
) -> List[Dict[Text, Any]]:
    """Show a status message with Download Draft Again available in every branch.

    Keeps the verified session open (no AllSlotsReset / ConversationPaused) so the
    citizen can click the draft button. Uses trained ``/speak_yes`` + context sentinel.
    """
    buttons: List[Dict[str, str]] = [draft_download_button()]
    if extra_buttons:
        buttons.extend(extra_buttons)
    dispatcher.utter_message(text=text, buttons=buttons)
    ctx = CTX_DRAFT_AGAIN if include_submission_instructions else CTX_DRAFT_AGAIN_NO_RESUBMIT
    return [SlotSet("saved_draft_pdf_path", ctx)]


def utter_case_b_contact_officer(
    dispatcher: CollectingDispatcher,
) -> List[Dict[Text, Any]]:
    """Screen 10 — Contact Officer (Case B) with draft download still offered."""
    return offer_status_with_draft_button(
        dispatcher,
        (
            "Please contact the C-Mitra Helpdesk directly to speak with an officer who can assist you.\n\n"
            f"{HELPDESK_CONTACT_BLOCK}\n\n"
            "An officer will generate your complaint draft and assist you with the next steps. "
            "Please have your NCRP CRN ready when you call."
        ),
        include_submission_instructions=True,
        extra_buttons=[contact_cmitra_button()],
    )


def utter_helpdesk_contact_and_end(dispatcher: CollectingDispatcher) -> List[Dict[Text, Any]]:
    dispatcher.utter_message(
        text=(
            "Please contact the C-Mitra Helpdesk directly to speak with an officer who can assist you.\n\n"
            f"{HELPDESK_CONTACT_BLOCK}\n\n"
            "Please have your NCRP Complaint Reference Number ready when you call."
        )
    )
    utter_thank_you(dispatcher)
    return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]


def find_approved_rfai_template() -> Optional[Path]:
    root = Path(__file__).resolve().parent
    for rel in RFAI_TEMPLATE_CANDIDATES:
        candidate = root / rel
        if candidate.is_file():
            return candidate
    return None


def approved_rfai_template_url() -> str:
    """Return the officer-approved RFI/RFAI form URL, or empty if unset."""
    url = (RFAI_TEMPLATE_URL or "").strip()
    if url.startswith("https://") or url.startswith("http://"):
        return url
    return ""


def utter_missing_officer_draft(dispatcher: CollectingDispatcher) -> None:
    dispatcher.utter_message(
        text=(
            "Your complaint draft has been marked as generated, but we are currently unable to retrieve "
            "the document. Please contact a C-Mitra officer for assistance.\n"
            f"{HELPLINE_BLOCK}"
        )
    )


def signed_complaint_submission_instructions(crn: Optional[str] = None) -> str:
    """Approved Phase 5 signed-complaint submission instructions."""
    ncrp_line = ""
    normalized = normalize_ncrp_id(crn) if crn else ""
    if normalized:
        ncrp_line = f"\nYour NCRP Complaint Reference Number: {normalized}\n"
    return (
        "Please review the complaint draft, take a printout and sign it by hand or affix your left thumb impression.\n\n"
        "You may submit the signed complaint using either of the following methods:\n\n"
        "Option 1 — Courier / Post\n"
        "Cyber-Mitra Helpdesk,\n"
        "Station House Office,\n"
        "Cybercrime Police Station,\n"
        "PO BOX #501,\n"
        "C/O Hyderabad GPO,\n"
        "Hyderabad – 500001.\n\n"
        "Option 2 — Drop-box Submission\n"
        "Cybercrime Police Station,\n"
        "Office of Commissioner of Police,\n"
        "Alimineti Madhava Reddy Flyover,\n"
        "Avanti Nagar, Basheer Bagh,\n"
        "Hyderabad, Telangana – 500029.\n\n"
        "Google Maps location:\n"
        "https://maps.app.goo.gl/7ecGc6X8tCwV8pcw7\n"
        f"{ncrp_line}\n"
        "Important: Please mention your 14-digit NCRP Complaint Reference Number in bold and underlined "
        "format on the envelope."
    )


def utter_inward_no_completion(dispatcher: CollectingDispatcher, crn: Optional[str] = None) -> None:
    dispatcher.utter_message(text=signed_complaint_submission_instructions(crn))
    dispatcher.utter_message(text=HELPLINE_BLOCK)
    utter_thank_you(dispatcher)


def session_is_verified_for_draft(tracker: Tracker) -> bool:
    crn = normalize_ncrp_id(tracker.get_slot("crn") or "")
    phone = only_digits(tracker.get_slot("verification_value") or "")
    record_json = tracker.get_slot("record_json")
    return bool(crn and is_valid_phone_number(phone) and record_json)


# Backward-compatible alias for prior Phase 5 tests/helpers.
AWAITING_DRAFT_CHOICE_SENTINEL = CTX_DRAFT_AGAIN


def routing_context(tracker: Tracker) -> str:
    return tracker.get_slot("saved_draft_pdf_path") or ""


def awaiting_draft_again(tracker: Tracker) -> bool:
    return routing_context(tracker) in {CTX_DRAFT_AGAIN, CTX_DRAFT_AGAIN_NO_RESUBMIT, AWAITING_DRAFT_CHOICE_SENTINEL}


def awaiting_rfai_template(tracker: Tracker) -> bool:
    return routing_context(tracker) == CTX_RFAI_TEMPLATE


def awaiting_draft_download_choice(tracker: Tracker) -> bool:
    """Legacy name — true when Download Draft Again is pending."""
    return awaiting_draft_again(tracker)


def deliver_authorized_officer_draft(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
    record: Dict[str, Any],
    *,
    include_submission_instructions: bool = True,
) -> List[Dict[Text, Any]]:
    """Issue a session-bound officer draft link (never generates a document).

    Always re-resolves DRAFT_LOCATION from live Sheets cell metadata when possible
    so smart-chip / URL replacements are reflected without restart or retrain.
    """
    crn = normalize_ncrp_id(tracker.get_slot("crn") or "") or normalize_ncrp_id(
        record_field_ci(record, "NCRP id", "CRN")[1]
    )

    # Live refresh: bypass values cache and read current DRAFT_LOCATION cell metadata.
    live_record = record
    if crn:
        lookup = find_record_lookup(crn, force_refresh=True)
        if lookup.get("status") == LookupStatus.DUPLICATE_INCONSISTENT:
            dispatcher.utter_message(
                text=(
                    "Multiple inconsistent records were found for this NCRP ID. "
                    f"Document access is blocked. Please contact C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
                )
            )
            utter_thank_you(dispatcher)
            return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]
        if lookup.get("status") == LookupStatus.FOUND and lookup.get("record"):
            live_record = lookup["record"]
            # Re-check Case A eligibility against the freshest officer draft flags.
            if not is_case_a_officer_draft(get_officer_draft_attrs(live_record)):
                utter_missing_officer_draft(dispatcher)
                if include_submission_instructions:
                    utter_inward_no_completion(dispatcher, crn)
                else:
                    utter_thank_you(dispatcher)
                return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]

    location_info = resolve_draft_location_reference(live_record, force_cell_metadata=True)
    attrs = get_officer_draft_attrs(live_record)
    display_location = attrs.get("DRAFT_LOCATION") or location_info.get("display_value") or ""
    resolution = resolve_officer_draft(
        crn or "",
        display_location,
        resolved_uri=location_info.get("resolved_uri") or "",
        mime_hint=location_info.get("mime_type") or "",
        ambiguous=bool(location_info.get("ambiguous")),
    )
    if resolution.status not in {"ready_local", "ready_drive"}:
        utter_missing_officer_draft(dispatcher)
        if include_submission_instructions:
            dispatcher.utter_message(
                text=(
                    "If you already have the officer-provided complaint draft, you may still submit the signed "
                    "complaint using the instructions below."
                )
            )
            utter_inward_no_completion(dispatcher, crn)
        else:
            utter_thank_you(dispatcher)
        return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]

    # Ensure prior session tokens cannot open a superseded draft.
    revoke_tokens_for_sender(str(tracker.sender_id or ""))
    token = issue_download_token(
        ncrp_id=crn or "",
        sender_id=tracker.sender_id,
        resolution=resolution,
    )
    if not token:
        utter_missing_officer_draft(dispatcher)
        if include_submission_instructions:
            utter_inward_no_completion(dispatcher, crn)
        else:
            utter_thank_you(dispatcher)
        return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]

    ref = secure_document_ref(token)
    if resolution.kind == "drive_file":
        dispatcher.utter_message(
            text=(
                "Your authorized officer draft download link is ready for this verified session.\n"
                f"{ref}\n\n"
                "Opening the link starts the download of the officer-generated complaint document "
                "authorized for this session."
            )
        )
    elif resolution.kind == "drive":
        dispatcher.utter_message(
            text=(
                "Your authorized officer draft link is ready. "
                "This opens the officer-shared Google Drive location; C-Mitra does not change Drive permissions "
                "and does not confirm that the file was downloaded to your device.\n"
                f"{ref}\n\n"
                "If the document is inaccessible, please contact a C-Mitra officer."
            )
        )
    else:
        dispatcher.utter_message(
            text=(
                "Your authorized officer draft download link is ready for this verified session.\n"
                f"{ref}\n\n"
                "Opening the link starts the download. C-Mitra reports the link as issued; "
                "confirm the file on your device after saving."
            )
        )
    if include_submission_instructions:
        utter_inward_no_completion(dispatcher, crn)
    else:
        utter_thank_you(dispatcher)
    return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]


def offer_download_draft_again_inward_no(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
    record: Dict[str, Any],
) -> List[Dict[Text, Any]]:
    """Inward NO + Case A — signed draft not received + Download Draft Again only."""
    _ = (tracker, record)
    return offer_status_with_draft_button(
        dispatcher,
        (
            "Your complaint draft has been generated by the C-Mitra officer. However, we have not yet "
            "received your signed complaint draft.\n\n"
            "Kindly submit your signed complaint draft to the C-Mitra Helpdesk at the earliest so that we "
            "can initiate further processing of your complaint.\n\n"
            "If required, you can download your complaint draft again using the option below."
        ),
        include_submission_instructions=True,
    )


def offer_inward_yes_received_pending(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
    record: Dict[str, Any],
) -> List[Dict[Text, Any]]:
    """Inward YES + empty PS FIR Date + empty FIR or Petty?"""
    _ = (tracker, record)
    return offer_status_with_draft_button(
        dispatcher,
        (
            "Your signed complaint draft has been received by the C-Mitra Helpdesk.\n\n"
            "We will shortly initiate the necessary processing of your complaint.\n\n"
            "In the meantime, if you require any assistance, please contact the C-Mitra Helpdesk.\n\n"
            "Helpline: 040-4189-3111\n"
            "Available Hours: 08:00 AM – 08:00 PM, all days."
        ),
        include_submission_instructions=False,
        extra_buttons=[contact_cmitra_button()],
    )


def offer_pending_rfai(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
    record: Dict[str, Any],
    *,
    include_submission_instructions: bool = True,
) -> List[Dict[Text, Any]]:
    """RFI/RFAI branch — form link + draft download + contact (trained intents only)."""
    _ = (tracker, record)
    form_url = approved_rfai_template_url()
    form_line = (
        f"Kindly open and complete the RFAI form using the link below:\n{form_url}\n\n"
        if form_url
        else "Kindly download and complete the RFAI form with the required information.\n\n"
    )
    extra: List[Dict[str, str]] = []
    if form_url:
        # Direct URL payload — frontend opens it without consuming /speak_yes (draft uses /speak_yes).
        extra.append({"title": "Download RFAI/RFI Template", "payload": form_url})
    else:
        extra.append({"title": "Download RFAI/RFI Template", "payload": "/speak_yes"})
    extra.append(contact_cmitra_button())

    text = (
        "Additional information regarding your complaint is required to proceed further "
        "with your case.\n\n"
        f"{form_line}"
        "If you require any assistance, please contact the C-Mitra Helpdesk.\n\n"
        "You may also download your complaint draft using the option below when an officer draft is available."
    )
    if form_url:
        return offer_status_with_draft_button(
            dispatcher,
            text,
            include_submission_instructions=include_submission_instructions,
            extra_buttons=extra,
        )

    # No hosted form URL — keep legacy /speak_yes → RFAI template path; draft via ActionDownload is unavailable
    # on the packaged model, so surface draft after explaining the form is helpdesk-assisted.
    dispatcher.utter_message(text=text, buttons=extra)
    return [SlotSet("saved_draft_pdf_path", CTX_RFAI_TEMPLATE)]


def deliver_rfai_template(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
) -> List[Dict[Text, Any]]:
    """Deliver the officer-approved RFI/RFAI form (JotForm URL preferred; local PDF optional)."""
    form_url = approved_rfai_template_url()
    if form_url:
        dispatcher.utter_message(
            text=(
                "Please open the authorized RFI/RFAI form using the link below and complete it "
                "with the required information.\n"
                f"{form_url}"
            )
        )
        dispatcher.utter_message(
            text=(
                "Please complete the RFAI form with the required information. "
                "For assistance regarding submission of the completed form, please contact the C-Mitra Helpdesk."
            )
        )
        return [SlotSet("saved_draft_pdf_path", None)]

    template = find_approved_rfai_template()
    if not template:
        dispatcher.utter_message(
            text=(
                "We are currently unable to provide the RFAI form through the self-service portal.\n\n"
                "Please contact the C-Mitra Helpdesk for assistance in obtaining and completing the required form.\n\n"
                f"{HELPDESK_CONTACT_BLOCK}"
            )
        )
        utter_thank_you(dispatcher)
        return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]

    # Gateway only serves files under secure_storage/officer_drafts.
    from officer_draft_access import DraftResolution, SECURE_DRAFT_ROOT

    resolved = template.resolve()
    try:
        resolved.relative_to(SECURE_DRAFT_ROOT.resolve())
    except ValueError:
        dispatcher.utter_message(
            text=(
                "We are currently unable to provide the RFAI form through the self-service portal.\n\n"
                "Please contact the C-Mitra Helpdesk for assistance in obtaining and completing the required form.\n\n"
                f"{HELPDESK_CONTACT_BLOCK}"
            )
        )
        utter_thank_you(dispatcher)
        return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]

    resolution = DraftResolution(
        status="ready_local",
        kind="local",
        local_path=resolved,
        drive_url="",
        display_name=resolved.name,
        message="approved_rfai_template",
    )
    crn = normalize_ncrp_id(tracker.get_slot("crn") or "") or "00000000000000"
    token = issue_download_token(ncrp_id=crn, sender_id=tracker.sender_id, resolution=resolution)
    if not token:
        dispatcher.utter_message(
            text=(
                "We are currently unable to provide the RFAI form through the self-service portal.\n\n"
                f"Please contact the C-Mitra Helpdesk for assistance.\n\n{HELPDESK_CONTACT_BLOCK}"
            )
        )
        utter_thank_you(dispatcher)
        return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]

    ref = secure_document_ref(token)
    dispatcher.utter_message(
        text=(
            "Your authorized RFAI template download link is ready for this verified session.\n"
            f"{ref}"
        )
    )
    dispatcher.utter_message(
        text=(
            "Please complete the RFAI form with the required information. "
            "For assistance regarding submission of the completed form, please contact the C-Mitra Helpdesk."
        )
    )
    return [SlotSet("saved_draft_pdf_path", None)]

def route_inward_yes(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
    record: Dict[str, Any],
    crn: Optional[str],
) -> List[Dict[Text, Any]]:
    """Authoritative Inward YES tree: PS FIR Date → FIR or Petty? → pending received.

    Every citizen-facing status branch includes Download Draft Again (no resubmit copy).
    """
    _ = crn
    ps_date_raw = record_field_ci(record, "PS FIR Date")[1]
    date_kind = classify_ps_fir_date(ps_date_raw)
    contact = [contact_cmitra_button()]

    if date_kind == "valid":
        ps_name = display_value(record_field_ci(record, "PS Name @ FIR")[1]) or "Not recorded"
        ps_date = display_value(ps_date_raw)
        return offer_status_with_draft_button(
            dispatcher,
            (
                "Your FIR has been sent to the respective police station for further processing.\n\n"
                f"Police Station: {ps_name}\n\n"
                f"Date: {ps_date}\n\n"
                "For further information regarding your case, please contact the concerned police station."
            ),
            include_submission_instructions=False,
            extra_buttons=contact,
        )

    if date_kind == "invalid":
        return offer_status_unavailable_with_draft(dispatcher, include_submission_instructions=False)

    # PS FIR Date empty → FIR or Petty?
    category = classify_fir_or_petty(record_field_ci(record, "FIR or Petty?")[1])
    fir_number = record_field_ci(record, "FIR/PMS Number", "FIR Number")[1]

    if category == "zero_fir":
        if registration_number_is_valid(fir_number):
            return offer_status_with_draft_button(
                dispatcher,
                (
                    "Your complaint has been registered as a Zero FIR.\n\n"
                    f"Zero FIR Number: {display_value(fir_number)}\n\n"
                    "For further assistance, please contact the C-Mitra Helpdesk."
                ),
                include_submission_instructions=False,
                extra_buttons=contact,
            )
        return offer_status_unavailable_with_draft(dispatcher, include_submission_instructions=False)

    if category == "pms":
        if registration_number_is_valid(fir_number):
            return offer_status_with_draft_button(
                dispatcher,
                (
                    "Your complaint comes under the PMS category.\n\n"
                    f"PMS Number: {display_value(fir_number)}\n\n"
                    "For further information regarding your complaint, please contact the C-Mitra Helpdesk."
                ),
                include_submission_instructions=False,
                extra_buttons=contact,
            )
        return offer_status_unavailable_with_draft(dispatcher, include_submission_instructions=False)

    if category == "empty":
        return offer_inward_yes_received_pending(dispatcher, tracker, record)

    return offer_status_unavailable_with_draft(dispatcher, include_submission_instructions=False)


def route_inward_no(
    dispatcher: CollectingDispatcher,
    tracker: Tracker,
    record: Dict[str, Any],
    crn: Optional[str],
) -> List[Dict[Text, Any]]:
    """Authoritative Inward NO tree: RFI/RFAI first, then draft availability.

    Every branch includes Download Draft Again (with signed-submission instructions on click).
    """
    _ = crn
    _, status_value = record_field_ci(record, "C-Mitra Status")
    rfi_kind = classify_pending_rfi_or_rfai(status_value)

    if rfi_kind == "pending":
        return offer_pending_rfai(
            dispatcher, tracker, record, include_submission_instructions=True
        )

    draft_attrs = get_officer_draft_attrs(record)
    if is_case_a_officer_draft(draft_attrs):
        return offer_download_draft_again_inward_no(dispatcher, tracker, record)
    if is_case_b_officer_draft_absent(draft_attrs):
        return utter_case_b_contact_officer(dispatcher)

    return offer_status_with_draft_button(
        dispatcher,
        (
            "Draft information for this complaint is incomplete or inconsistent. "
            f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
        ),
        include_submission_instructions=True,
        extra_buttons=[contact_cmitra_button()],
    )


def route_after_summary_confirmation(
    dispatcher: CollectingDispatcher, tracker: Tracker, record: Dict[str, Any], snapshot: Dict[str, Any]
) -> List[Dict[Text, Any]]:
    """Authoritative post-confirmation routing: Inward Receipt Status FIRST.

    Blank Inward + C-Mitra Status containing RFI/RFAI → RFAI workflow.
    Blank Inward without RFI/RFAI → status-unavailable.
    Unknown/invalid nonblank Inward → status-unavailable.
    """
    crn = tracker.get_slot("crn") or record_field_ci(record, "NCRP id", "CRN")[1]
    lookup = find_record_lookup(str(crn), force_refresh=True) if crn else {"status": LookupStatus.NOT_FOUND}
    if lookup.get("status") == LookupStatus.DUPLICATE_INCONSISTENT:
        dispatcher.utter_message(
            text=(
                "Multiple inconsistent records were found for this NCRP ID. "
                "Automated self-service cannot continue. "
                f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
            )
        )
        utter_thank_you(dispatcher)
        return [AllSlotsReset(), ConversationPaused()]
    if lookup.get("status") == LookupStatus.SOURCE_UNAVAILABLE:
        dispatcher.utter_message(
            text=(
                "Complaint status could not be refreshed due to a temporary data-source issue. "
                f"Please contact the C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
            )
        )
        utter_thank_you(dispatcher)
        return [AllSlotsReset(), ConversationPaused()]

    refreshed = lookup.get("record")
    refreshed_snapshot = lookup.get("snapshot") or snapshot
    if refreshed:
        record = refreshed
        snapshot = refreshed_snapshot

    inward = is_inward_yes(record)
    if inward is True:
        return route_inward_yes(dispatcher, tracker, record, str(crn) if crn else None)
    if inward is False:
        return route_inward_no(dispatcher, tracker, record, str(crn) if crn else None)

    # Blank or unknown Inward Receipt Status.
    _, inward_raw = record_field_ci(record, "Inward Receipt Status", "Inward Status", "Inward")
    if not display_value(inward_raw):
        _, status_value = record_field_ci(record, "C-Mitra Status")
        if classify_pending_rfi_or_rfai(status_value) == "pending":
            return offer_pending_rfai(
                dispatcher,
                tracker,
                record,
                include_submission_instructions=False,
            )

    return offer_status_unavailable_with_draft(dispatcher, include_submission_instructions=False)


def ask_for_confirmation(dispatcher: CollectingDispatcher, record: Dict[str, Any], snapshot: Dict[str, Any]) -> None:
    summary_text = build_confirmation_message(record, snapshot)
    dispatcher.utter_message(text=summary_text)


def prompt_existing_draft(dispatcher: CollectingDispatcher, draft_path: str) -> None:
    dispatcher.utter_message(
        text="An existing document reference is available. Do you want to download a copy of it?",
        buttons=[
            {"title": "Yes", "payload": "/speak_yes"},
        ],
    )


def maybe_prompt_existing_draft(dispatcher: CollectingDispatcher, tracker: Tracker, crn: str, phone: str) -> bool:
    # Model-generated reference PDFs must not be treated as officer drafts or auto-offered.
    return False


def send_report_summary(dispatcher: CollectingDispatcher, record: Dict[str, Any], snapshot: Dict[str, Any]) -> None:
    summary_text = build_confirmation_message(record, snapshot)
    dispatcher.utter_message(text=summary_text)


def send_report_outcome(
    dispatcher: CollectingDispatcher, tracker: Tracker, record: Dict[str, Any], snapshot: Dict[str, Any]
) -> List[Dict[Text, Any]]:
    # Legacy helper retained for compatibility; never auto-generate PDFs.
    return present_complaint_summary(dispatcher, record, snapshot, tracker)


def prompt_for_secondary_detail(dispatcher: CollectingDispatcher, snapshot: Dict[str, Any]) -> None:
    _, prompt = build_prompt_for_secondary_field(snapshot)
    dispatcher.utter_message(text=prompt)


class ActionVerifyCRN(Action):
    def name(self) -> Text:
        return "action_verify_crn"

    def run(self, dispatcher, tracker, domain):
        identifier = (tracker.latest_message.get("text") or "").strip()
        existing_record, existing_snapshot = load_record_from_slots(tracker)
        existing_verification_field = tracker.get_slot("verification_field") or select_verification_field(
            existing_snapshot, existing_record
        )

        if not identifier:
            dispatcher.utter_message(
                text="Please enter the complaint reference number or identifier shown in the sheet.",
                buttons=[
                    {"title": "Try again", "payload": "/restart_crn"},
                    {"title": "Exit", "payload": "/exit"},
                ],
            )
            return [SlotSet("crn", None), SlotSet("record_json", None), SlotSet("verification_field", None)]

        # If a complaint is already loaded, we are in phone verification step.
        # Route here safely when intent classification accidentally maps phone input to provide_crn.
        if existing_record and existing_verification_field:
            phone_digits = only_digits(identifier)
            if not is_valid_phone_number(phone_digits):
                dispatcher.utter_message(
                    text="Invalid Phone number. Please enter your registered phone number."
                )
                dispatcher.utter_message(text=f"Please enter your {field_label(existing_verification_field)}.")
                return [SlotSet("verification_value", None)]

            if value_matches_field(existing_record, existing_verification_field, phone_digits):
                events = present_complaint_summary(
                    dispatcher, existing_record, existing_snapshot, tracker
                )
                return [SlotSet("verification_value", phone_digits), *events]

            phone_attempts = get_attempt_count(tracker, "phone_attempts") + 1
            if phone_attempts >= MAX_VERIFY_ATTEMPTS:
                dispatcher.utter_message(
                    text=(
                        "Mobile verification attempts exceeded. "
                        f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
                    )
                )
                utter_thank_you(dispatcher)
                return [AllSlotsReset(), ConversationPaused()]
            dispatcher.utter_message(
                text=(
                    f"The {field_label(existing_verification_field)} does not match our records. "
                    f"Please enter a valid number. Attempts remaining: {MAX_VERIFY_ATTEMPTS - phone_attempts}."
                )
            )
            return [SlotSet("verification_value", None), SlotSet("phone_attempts", str(phone_attempts))]

        identifier_digits = normalize_ncrp_id(identifier)
        if not identifier_digits:
            crn_attempts = get_attempt_count(tracker, "crn_attempts") + 1
            if crn_attempts >= MAX_VERIFY_ATTEMPTS:
                dispatcher.utter_message(
                    text=(
                        "NCRP verification attempts exceeded. "
                        f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}\n\n"
                        "If you do not have an NCRP ID, report cybercrime through Helpline 1930 "
                        "or https://cybercrime.gov.in"
                    )
                )
                utter_thank_you(dispatcher)
                return [AllSlotsReset(), ConversationPaused()]
            dispatcher.utter_message(
                text=(
                    "A valid 14-digit NCRP Complaint Reference Number is required. "
                    f"Attempts remaining: {MAX_VERIFY_ATTEMPTS - crn_attempts}."
                )
            )
            return [
                SlotSet("crn", None),
                SlotSet("record_json", None),
                SlotSet("verification_field", None),
                SlotSet("crn_attempts", str(crn_attempts)),
            ]

        lookup = find_record_lookup(identifier_digits, force_refresh=True)
        record = lookup.get("record")
        snapshot = lookup.get("snapshot") or load_dataset_snapshot()

        if lookup.get("status") == LookupStatus.SOURCE_UNAVAILABLE:
            dispatcher.utter_message(
                text=(
                    "Complaint verification is temporarily unavailable due to a data-source issue. "
                    "This is not counted as an incorrect NCRP entry. "
                    f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
                )
            )
            return [
                SlotSet("crn", None),
                SlotSet("record_json", None),
                SlotSet("verification_field", None),
            ]

        if lookup.get("status") == LookupStatus.DUPLICATE_INCONSISTENT:
            dispatcher.utter_message(
                text=(
                    "Multiple inconsistent records were found for this NCRP ID. "
                    "For data integrity, automated self-service cannot continue. "
                    f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
                )
            )
            return [
                SlotSet("crn", None),
                SlotSet("record_json", None),
                SlotSet("verification_field", None),
            ]

        if record:
            verification_field = select_verification_field(snapshot, record)
            prompt = "Please enter the 10-digit mobile phone number registered with your complaint."
            if lookup.get("data_freshness") == "cached" and not lookup.get("live"):
                prompt += " (Record loaded from the last valid local cache.)"
            dispatcher.utter_message(text=prompt)
            slot_updates = [
                SlotSet("crn", identifier_digits),
                SlotSet("record_json", json.dumps(dict(record), ensure_ascii=True)),
                SlotSet("verification_field", verification_field or None),
                SlotSet("verification_field_label", field_label(verification_field) if verification_field else None),
                SlotSet("verification_value", None),
                SlotSet("crn_attempts", "0"),
                SlotSet("phone_attempts", "0"),
            ]
            if snapshot.get("primary_field"):
                slot_updates.append(SlotSet("primary_field", snapshot.get("primary_field")))
            if snapshot.get("secondary_field"):
                slot_updates.append(SlotSet("secondary_field", snapshot.get("secondary_field")))
            return slot_updates

        crn_attempts = get_attempt_count(tracker, "crn_attempts") + 1
        if crn_attempts >= MAX_VERIFY_ATTEMPTS:
            dispatcher.utter_message(
                text=(
                    "No matching complaint record was found and verification attempts were exceeded. "
                    f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}\n\n"
                    "If you do not have an NCRP ID, report cybercrime through Helpline 1930 "
                    "or https://cybercrime.gov.in"
                )
            )
            utter_thank_you(dispatcher)
            return [AllSlotsReset(), ConversationPaused()]

        dispatcher.utter_message(
            text=(
                "No complaint record was found for that NCRP number. Please re-enter a valid 14-digit NCRP ID. "
                f"Attempts remaining: {MAX_VERIFY_ATTEMPTS - crn_attempts}."
            ),
            buttons=[
                {"title": "Try again", "payload": "/restart_crn"},
                {"title": "Exit", "payload": "/exit"},
            ],
        )
        return [
            SlotSet("crn", None),
            SlotSet("record_json", None),
            SlotSet("verification_field", None),
            SlotSet("crn_attempts", str(crn_attempts)),
        ]


class ActionVerifySecondaryDetail(Action):
    def name(self) -> Text:
        return "action_verify_secondary_detail"

    def run(self, dispatcher, tracker, domain):
        user_value = (tracker.latest_message.get("text") or "").strip()
        record, snapshot = load_record_from_slots(tracker)
        verification_field = tracker.get_slot("verification_field") or select_verification_field(snapshot, record)
        user_digits = only_digits(user_value)

        if not record:
            # If NLU routes an NCRP entry here before a record is loaded, reuse CRN verification.
            return ActionVerifyCRN().run(dispatcher, tracker, domain)

        # Fresh Sheets lookup before mobile match / summary (authoritative master).
        crn = normalize_ncrp_id(tracker.get_slot("crn") or "")
        if crn:
            lookup = find_record_lookup(crn, force_refresh=True)
            if lookup.get("status") == LookupStatus.SOURCE_UNAVAILABLE:
                dispatcher.utter_message(
                    text=(
                        "Complaint verification is temporarily unavailable due to a data-source issue. "
                        f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
                    )
                )
                return [SlotSet("verification_value", None)]
            if lookup.get("status") == LookupStatus.DUPLICATE_INCONSISTENT:
                dispatcher.utter_message(
                    text=(
                        "Multiple inconsistent records were found for this NCRP ID. "
                        f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
                    )
                )
                utter_thank_you(dispatcher)
                return [AllSlotsReset(), ConversationPaused()]
            if lookup.get("record"):
                record = lookup["record"]
                snapshot = lookup.get("snapshot") or snapshot
                verification_field = select_verification_field(snapshot, record) or verification_field

        if verification_field:
            if not is_valid_phone_number(user_digits):
                dispatcher.utter_message(
                    text="Please enter a valid 10-digit mobile phone number registered with your complaint."
                )
                return [SlotSet("verification_value", None)]
            if not value_matches_field(record, verification_field, user_value):
                phone_attempts = get_attempt_count(tracker, "phone_attempts") + 1
                if phone_attempts >= MAX_VERIFY_ATTEMPTS:
                    dispatcher.utter_message(
                        text=(
                            "Mobile verification attempts exceeded. "
                            f"Please contact the C-Mitra Helpdesk for assistance.\n{HELPLINE_BLOCK}"
                        )
                    )
                    utter_thank_you(dispatcher)
                    return [AllSlotsReset(), ConversationPaused()]
                dispatcher.utter_message(
                    text=(
                        f"The {field_label(verification_field)} does not match our records. "
                        f"Please enter a valid number. Attempts remaining: {MAX_VERIFY_ATTEMPTS - phone_attempts}."
                    )
                )
                return [SlotSet("verification_value", None), SlotSet("phone_attempts", str(phone_attempts))]

        events = present_complaint_summary(dispatcher, record, snapshot, tracker)
        return [
            SlotSet("verification_value", only_digits(user_value)),
            SlotSet("record_json", json.dumps(dict(record), ensure_ascii=True)),
            *events,
        ]


class ActionGenerateTicket(Action):
    def name(self) -> Text:
        return "action_generate_ticket"

    def run(self, dispatcher, tracker, domain):
        record, snapshot = load_record_from_slots(tracker)
        primary_field = tracker.get_slot("primary_field") or snapshot.get("primary_field") or "crn"
        identifier = tracker.get_slot("crn") or "XXXX"

        if record and primary_field in record:
            identifier = display_value(record.get(primary_field)) or identifier

        ticket_id = f"TKT-{identifier}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        dispatcher.utter_message(text=f"Your complaint ticket has been generated. Ticket ID: {ticket_id}")
        return []


class ActionHandleYes(Action):
    def name(self) -> Text:
        return "action_handle_yes"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        # Context-specific /speak_yes: Download Draft Again or Download RFAI Template.
        if awaiting_rfai_template(tracker):
            if not session_is_verified_for_draft(tracker):
                dispatcher.utter_message(
                    text=(
                        "Document download is available only after successful NCRP and registered mobile verification. "
                        f"Please restart self-service or contact C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
                    )
                )
                return [SlotSet("saved_draft_pdf_path", None)]
            # Refresh authoritative complaint identity before template delivery.
            crn = normalize_ncrp_id(tracker.get_slot("crn") or "")
            if crn:
                find_record_lookup(crn, force_refresh=True)
            return deliver_rfai_template(dispatcher, tracker)

        if awaiting_draft_again(tracker):
            include_submission = routing_context(tracker) != CTX_DRAFT_AGAIN_NO_RESUBMIT
            if not session_is_verified_for_draft(tracker):
                dispatcher.utter_message(
                    text=(
                        "Draft download is available only after successful NCRP and registered mobile verification. "
                        f"Please restart self-service or contact C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
                    )
                )
                return [SlotSet("saved_draft_pdf_path", None)]
            record, _snapshot = load_record_from_slots(tracker)
            if not record:
                dispatcher.utter_message(text="I could not load the verified complaint record for draft retrieval.")
                return [SlotSet("saved_draft_pdf_path", None)]
            crn = normalize_ncrp_id(tracker.get_slot("crn") or "")
            lookup = find_record_lookup(crn, force_refresh=True) if crn else {"status": LookupStatus.NOT_FOUND}
            if lookup.get("status") == LookupStatus.DUPLICATE_INCONSISTENT:
                dispatcher.utter_message(
                    text=(
                        "Multiple inconsistent records were found for this NCRP ID. "
                        f"Document access is blocked. Please contact C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
                    )
                )
                utter_thank_you(dispatcher)
                return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]
            if lookup.get("record"):
                record = lookup["record"]
            if not is_case_a_officer_draft(get_officer_draft_attrs(record)):
                utter_missing_officer_draft(dispatcher)
                if include_submission:
                    utter_inward_no_completion(dispatcher, crn)
                else:
                    utter_thank_you(dispatcher)
                return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]
            return deliver_authorized_officer_draft(
                dispatcher,
                tracker,
                record,
                include_submission_instructions=include_submission,
            )

        dispatcher.utter_message(
            text="Please enter your 14-digit NCRP Complaint Reference Number (CRN)."
        )
        return [
            SlotSet("crn_attempts", "0"),
            SlotSet("phone_attempts", "0"),
            SlotSet("saved_draft_pdf_path", None),
        ]


class ActionPostConfirmationCheck(Action):
    def name(self) -> Text:
        return "action_post_confirmation_check"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        record, snapshot = load_record_from_slots(tracker)
        if not record:
            dispatcher.utter_message(text="I could not load the complaint record. Please enter the NCRP ID again.")
            return [SlotSet("record_json", None), SlotSet("crn", None)]
        return route_after_summary_confirmation(dispatcher, tracker, record, snapshot)


class ActionDownloadOfficerDraft(Action):
    def name(self) -> Text:
        return "action_download_officer_draft"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        """Compatibility path when /download_officer_draft is recognized (needs retrain on current model)."""
        if not session_is_verified_for_draft(tracker):
            dispatcher.utter_message(
                text=(
                    "Draft download is available only after successful NCRP and registered mobile verification. "
                    f"Please restart self-service or contact C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
                )
            )
            return []

        record, _snapshot = load_record_from_slots(tracker)
        if not record:
            dispatcher.utter_message(text="I could not load the verified complaint record for draft retrieval.")
            return []

        crn = normalize_ncrp_id(tracker.get_slot("crn") or "")
        lookup = find_record_lookup(crn, force_refresh=True) if crn else {"status": LookupStatus.NOT_FOUND}
        if lookup.get("status") == LookupStatus.DUPLICATE_INCONSISTENT:
            dispatcher.utter_message(
                text=(
                    "Multiple inconsistent records were found for this NCRP ID. "
                    f"Document access is blocked. Please contact C-Mitra Helpdesk.\n{HELPLINE_BLOCK}"
                )
            )
            utter_thank_you(dispatcher)
            return [AllSlotsReset(), ConversationPaused()]
        if lookup.get("record"):
            record = lookup["record"]

        inward = is_inward_yes(record)
        include_submission = inward is False
        if not is_case_a_officer_draft(get_officer_draft_attrs(record)):
            utter_missing_officer_draft(dispatcher)
            if include_submission:
                utter_inward_no_completion(dispatcher, crn)
            else:
                utter_thank_you(dispatcher)
            return [AllSlotsReset(), ConversationPaused()]

        return deliver_authorized_officer_draft(
            dispatcher,
            tracker,
            record,
            include_submission_instructions=include_submission,
        )


class ActionGenerateDraft(Action):
    def name(self) -> Text:
        return "action_generate_draft"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        dispatcher.utter_message(
            text=(
                "C-Mitra does not automatically generate complaint drafts. "
                "Only C-Mitra officers prepare drafts. "
                f"Please contact the Helpdesk if you need assistance.\n{HELPLINE_BLOCK}"
            )
        )
        return []


class ActionGeneratePdf(Action):
    def name(self) -> Text:
        return "action_generate_pdf"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        dispatcher.utter_message(
            text=(
                "Automatic complaint reference PDF generation is disabled. "
                f"Please contact C-Mitra Helpdesk for authorized documents.\n{HELPLINE_BLOCK}"
            )
        )
        return []


class ActionExit(Action):
    def name(self) -> Text:
        return "action_exit"

    def run(self, dispatcher, tracker, domain):
        dispatcher.utter_message(
            text=(
                "We are now closing this conversation.\n "
                "Thank you for connecting with C-Mitra Self Service Portal. We appreciate your time.\n"
                "Have a safe day.\nRegards C-Mitra"
            )
        )
        return [SlotSet("saved_draft_pdf_path", None), AllSlotsReset(), ConversationPaused()]
