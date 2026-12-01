"""Google Sheets master-data client for C-Mitra (Phase 1).

Google Sheets is the authoritative complaint dataset when enabled and
authenticated. SQLite remains a local cache / controlled fallback.

This module never logs credential contents or private complaint payloads.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ncrp_utils import normalize_ncrp_id


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_CREDENTIAL_PATH = PROJECT_ROOT / "config" / "google_service_account.json"
DEFAULT_SPREADSHEET_ID = "1p4Jor3EuYiYvdxoeZ_tROxHK-vbnjr0RYuPJy3lTygg"
DEFAULT_SHEET_NAME = "Data"
DEFAULT_CACHE_TTL_SECONDS = 30

# Officer-managed draft metadata columns (expected AB/AC/AD). Chatbot must not write these.
OFFICER_DRAFT_HEADERS = ("DRAFT_GENERATED", "DRAFT_LOCATION", "LAST_UPDATED")

# Documented from the current Excel/SQLite seed headers (Phase 1 inspection).
# Live Google Sheets headers must be verified at runtime via fetch_headers().
DOCUMENTED_STATUS_FIELDS = {
    "inward_receipt_status": "Inward Receipt Status",
    "date_of_receipt": "Date of Receipt",
    "fir_or_petty": "FIR or Petty?",
    "fir_pms_number": "FIR/PMS Number",
    "ps_name_at_fir": "PS Name @ FIR",
    "ps_fir_date": "PS FIR Date",
    "zero_fir_serial_no": "Zero FIR Serial No",
    "hcp_jurisdiction": "HCP Jurisdiction",
    "different_jurisdiction": "If different jurisdiction/which",
    "admin_status": "Admin Status",
    "cmitra_status": "C-Mitra Status",
    # Not present in the current seed headers — do not invent values:
    "rfi_rfia_rfai": None,
    "zero_fir_forwarding": None,
    "final_fir": None,  # closest seed field is FIR/PMS Number + FIR or Petty?
}


class LookupStatus(str, Enum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    SOURCE_UNAVAILABLE = "source_unavailable"
    INVALID_INPUT = "invalid_input"
    DUPLICATE_INCONSISTENT = "duplicate_inconsistent"


@dataclass
class SheetsConfig:
    enabled: bool = False
    spreadsheet_id: str = DEFAULT_SPREADSHEET_ID
    sheet_name: str = DEFAULT_SHEET_NAME
    credentials_path: Path = DEFAULT_CREDENTIAL_PATH
    cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS

    @property
    def credentials_available(self) -> bool:
        return self.credentials_path.is_file()

    @property
    def can_use_live(self) -> bool:
        return self.enabled and bool(self.spreadsheet_id) and self.credentials_available


@dataclass
class SheetSnapshot:
    headers: List[str] = field(default_factory=list)
    records: List[Dict[str, Any]] = field(default_factory=list)
    primary_field: Optional[str] = None
    sheet_name: str = ""
    spreadsheet_id: str = ""
    fetched_at: float = 0.0
    source: str = "google_sheets"
    live: bool = True

    def to_dataset_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "live": self.live,
            "headers": list(self.headers),
            "primary_field": self.primary_field,
            "records": list(self.records),
            "sheet_name": self.sheet_name,
            "spreadsheet_id": self.spreadsheet_id,
            "fetched_at": self.fetched_at,
            "data_freshness": "live" if self.live else "cached",
        }


@dataclass
class LookupResult:
    status: LookupStatus
    record: Optional[Dict[str, Any]] = None
    matches: List[Dict[str, Any]] = field(default_factory=list)
    snapshot: Optional[Dict[str, Any]] = None
    message: str = ""
    live: bool = False
    data_freshness: str = "unknown"


_memory_cache: Dict[str, Any] = {
    "snapshot": None,
    "fetched_at": 0.0,
    "error": None,
}


def _load_dotenv_if_present() -> None:
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path, override=False)
    except ImportError:
        # Minimal .env parser so Phase 1 works without an extra dependency.
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


def load_sheets_config() -> SheetsConfig:
    _load_dotenv_if_present()
    enabled_raw = (os.getenv("GOOGLE_SHEETS_ENABLED") or "false").strip().lower()
    enabled = enabled_raw in {"1", "true", "yes", "on"}
    spreadsheet_id = (os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID") or DEFAULT_SPREADSHEET_ID).strip()
    sheet_name = (os.getenv("GOOGLE_SHEETS_SHEET_NAME") or DEFAULT_SHEET_NAME).strip() or DEFAULT_SHEET_NAME
    creds_env = (os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE") or "").strip()
    credentials_path = Path(creds_env) if creds_env else DEFAULT_CREDENTIAL_PATH
    if not credentials_path.is_absolute():
        credentials_path = (PROJECT_ROOT / credentials_path).resolve()
    ttl_raw = (os.getenv("GOOGLE_SHEETS_CACHE_TTL_SECONDS") or str(DEFAULT_CACHE_TTL_SECONDS)).strip()
    try:
        ttl = max(1, int(ttl_raw))
    except ValueError:
        ttl = DEFAULT_CACHE_TTL_SECONDS
    return SheetsConfig(
        enabled=enabled,
        spreadsheet_id=spreadsheet_id,
        sheet_name=sheet_name,
        credentials_path=credentials_path,
        cache_ttl_seconds=ttl,
    )


def clear_memory_cache() -> None:
    _memory_cache["snapshot"] = None
    _memory_cache["fetched_at"] = 0.0
    _memory_cache["error"] = None


def _infer_primary_field(headers: List[str]) -> Optional[str]:
    aliases = {
        "ncrpid",
        "crn",
        "complaintreferencenumber",
        "complaintid",
        "referencenumber",
        "caseid",
    }
    for header in headers:
        normalized = "".join(ch for ch in str(header).lower() if ch.isalnum())
        if normalized in aliases or normalized == "ncrpid":
            return header
    for header in headers:
        normalized = "".join(ch for ch in str(header).lower() if ch.isalnum())
        if "ncrp" in normalized:
            return header
    return headers[0] if headers else None


def _rows_to_records(values: List[List[Any]]) -> Tuple[List[str], List[Dict[str, Any]]]:
    if not values:
        return [], []
    headers = [str(cell).strip() if cell is not None else "" for cell in values[0]]
    # Replace blank headers with stable placeholders; trim trailing empties.
    cleaned: List[str] = []
    for index, header in enumerate(headers):
        cleaned.append(header if header else f"Column_{index + 1}")
    while cleaned and cleaned[-1].startswith("Column_"):
        cleaned.pop()

    records: List[Dict[str, Any]] = []
    primary_field = _infer_primary_field(cleaned)
    for row_index, row in enumerate(values[1:], start=2):
        record: Dict[str, Any] = {}
        empty = True
        for col_index, header in enumerate(cleaned):
            raw = row[col_index] if col_index < len(row) else ""
            if raw is None:
                continue
            text = str(raw).strip()
            if text == "":
                continue
            empty = False
            if primary_field and header == primary_field:
                normalized = normalize_ncrp_id(text)
                record[header] = normalized if normalized else text
            else:
                record[header] = text
        if empty:
            continue
        record["__row_number__"] = row_index
        if primary_field and primary_field in record:
            ncrp = normalize_ncrp_id(record.get(primary_field))
            if ncrp:
                record[primary_field] = ncrp
                record["__ncrp_id__"] = ncrp
        records.append(record)
    return cleaned, records


# Read-only Sheets + Drive so smart-chip URIs can be resolved and authorized files retrieved.
GOOGLE_READONLY_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
)


def _build_google_credentials(credentials_path: Path):
    from google.oauth2 import service_account

    return service_account.Credentials.from_service_account_file(
        str(credentials_path),
        scopes=list(GOOGLE_READONLY_SCOPES),
    )


def _build_sheets_service(credentials_path: Path):
    from googleapiclient.discovery import build

    credentials = _build_google_credentials(credentials_path)
    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def _build_drive_service(credentials_path: Path):
    from googleapiclient.discovery import build

    credentials = _build_google_credentials(credentials_path)
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


def column_index_to_a1(index_zero_based: int) -> str:
    """Convert 0-based column index to A1 column letters (0 -> A, 27 -> AB)."""
    if index_zero_based < 0:
        raise ValueError("column index must be >= 0")
    n = index_zero_based + 1
    letters = ""
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def extract_link_candidates_from_cell(cell: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract URI candidates from Sheets CellData (chips, hyperlinks, HYPERLINK formulas)."""
    if not isinstance(cell, dict):
        return []
    found: List[Dict[str, str]] = []

    for run in cell.get("chipRuns") or []:
        if not isinstance(run, dict):
            continue
        props = ((run.get("chip") or {}).get("richLinkProperties") or {})
        uri = str(props.get("uri") or "").strip()
        if uri:
            found.append(
                {
                    "uri": uri,
                    "mimeType": str(props.get("mimeType") or "").strip(),
                    "source": "chipRuns",
                }
            )

    hyperlink = str(cell.get("hyperlink") or "").strip()
    if hyperlink:
        found.append({"uri": hyperlink, "mimeType": "", "source": "hyperlink"})

    user_entered = cell.get("userEnteredValue") or {}
    formula = str(user_entered.get("formulaValue") or "").strip()
    if formula.upper().startswith("=HYPERLINK"):
        match = re.search(r'HYPERLINK\s*\(\s*"([^"]+)"', formula, flags=re.IGNORECASE)
        if match:
            found.append({"uri": match.group(1).strip(), "mimeType": "", "source": "hyperlink_formula"})

    for key in ("formattedValue", "effectiveValue"):
        value = cell.get(key)
        text = ""
        if isinstance(value, dict):
            text = str(value.get("stringValue") or "").strip()
        else:
            text = str(value or "").strip()
        if text.lower().startswith(("http://", "https://")):
            found.append({"uri": text, "mimeType": "", "source": key})

    unique: List[Dict[str, str]] = []
    seen = set()
    for item in found:
        uri = item["uri"]
        if uri in seen:
            continue
        seen.add(uri)
        unique.append(item)
    return unique


def fetch_draft_location_cell(
    *,
    row_number: int,
    config: Optional[SheetsConfig] = None,
    draft_header: str = "DRAFT_LOCATION",
) -> Dict[str, Any]:
    """Fetch DRAFT_LOCATION CellData (including smart-chip metadata) for one row."""
    config = config or load_sheets_config()
    if not config.can_use_live:
        raise RuntimeError("Google Sheets unavailable for cell metadata retrieval.")
    if int(row_number) < 2:
        raise ValueError("row_number must reference a data row (>= 2).")

    # Header row from values API (stable header names; positions may shift).
    snapshot = fetch_sheet_values(config=config, force_refresh=True)
    try:
        col_index = snapshot.headers.index(draft_header)
    except ValueError as exc:
        raise RuntimeError(f"Header {draft_header!r} not found in live sheet.") from exc

    a1 = f"'{config.sheet_name}'!{column_index_to_a1(col_index)}{int(row_number)}"
    service = _build_sheets_service(config.credentials_path)
    response = (
        service.spreadsheets()
        .get(
            spreadsheetId=config.spreadsheet_id,
            ranges=[a1],
            includeGridData=True,
            fields=(
                "sheets(data(rowData(values("
                "formattedValue,userEnteredValue,effectiveValue,hyperlink,textFormatRuns,chipRuns"
                "))))"
            ),
        )
        .execute()
    )
    try:
        cell = response["sheets"][0]["data"][0]["rowData"][0]["values"][0]
    except (KeyError, IndexError, TypeError):
        cell = {}
    candidates = extract_link_candidates_from_cell(cell if isinstance(cell, dict) else {})
    formatted = ""
    if isinstance(cell, dict):
        formatted = str(cell.get("formattedValue") or "").strip()
    return {
        "range": a1,
        "formatted_value": formatted,
        "candidates": candidates,
        "cell": cell if isinstance(cell, dict) else {},
    }


def resolve_draft_location_reference(
    record: Dict[str, Any],
    *,
    config: Optional[SheetsConfig] = None,
    force_cell_metadata: bool = True,
) -> Dict[str, Any]:
    """Resolve DRAFT_LOCATION for a complaint record using live cell metadata when possible.

    Returns a sanitized resolution dict for officer-draft retrieval. Does not log raw URIs
    in callers; callers should use ``resolved_uri`` privately.
    """
    config = config or load_sheets_config()
    display = str(record.get("DRAFT_LOCATION") or record.get("Draft Location") or "").strip()
    row_number = record.get("__row_number__")
    # Recover sheet row when internal key was stripped from a prior coerce/slot payload.
    if force_cell_metadata and config.can_use_live and not row_number:
        ncrp = str(record.get("__ncrp_id__") or record.get("NCRP id") or record.get("CRN") or "").strip()
        if ncrp:
            try:
                from ncrp_utils import normalize_ncrp_id

                target = normalize_ncrp_id(ncrp) or ncrp
                snapshot = fetch_sheet_values(config=config, force_refresh=True)
                for live_row in snapshot.records:
                    live_ncrp = str(
                        live_row.get("__ncrp_id__")
                        or live_row.get("NCRP id")
                        or live_row.get("CRN")
                        or ""
                    ).strip()
                    live_norm = normalize_ncrp_id(live_ncrp) or live_ncrp
                    if live_norm == target and live_row.get("__row_number__"):
                        row_number = live_row.get("__row_number__")
                        if not display:
                            display = str(live_row.get("DRAFT_LOCATION") or "").strip()
                        break
            except Exception:
                pass
    result: Dict[str, Any] = {
        "display_value": display,
        "resolved_uri": "",
        "mime_type": "",
        "source": "values_api",
        "candidate_count": 0,
        "ambiguous": False,
        "diagnostic": "",
    }

    if force_cell_metadata and config.can_use_live and row_number:
        try:
            cell_info = fetch_draft_location_cell(row_number=int(row_number), config=config)
            candidates = cell_info.get("candidates") or []
            result["candidate_count"] = len(candidates)
            result["display_value"] = cell_info.get("formatted_value") or display
            if len(candidates) > 1:
                # Conflicting file references — do not pick arbitrarily.
                uris = [c.get("uri") for c in candidates if c.get("uri")]
                if len(set(uris)) > 1:
                    result["ambiguous"] = True
                    result["diagnostic"] = "multiple_conflicting_draft_location_uris"
                    result["source"] = "cell_metadata"
                    return result
            if candidates:
                chosen = candidates[0]
                result["resolved_uri"] = chosen.get("uri") or ""
                result["mime_type"] = chosen.get("mimeType") or ""
                result["source"] = chosen.get("source") or "cell_metadata"
                return result
            # No chip/hyperlink — fall through to display/text value.
            result["source"] = "cell_metadata_no_uri"
            result["diagnostic"] = "draft_location_cell_has_no_link_uri"
        except Exception as exc:
            result["diagnostic"] = f"cell_metadata_unavailable:{type(exc).__name__}"

    # Fallback: values-API / record text (URL string or local ref). Never treat a bare
    # smart-chip filename as a Drive URI.
    if display.lower().startswith(("http://", "https://")):
        result["resolved_uri"] = display
        result["source"] = "record_text_url"
    else:
        result["resolved_uri"] = display
        result["source"] = "record_text_local_or_label"
    return result


def fetch_sheet_values(
    config: Optional[SheetsConfig] = None,
    *,
    force_refresh: bool = False,
) -> SheetSnapshot:
    """Fetch worksheet values with an in-memory TTL cache (default 30s)."""
    config = config or load_sheets_config()
    now = time.time()
    cached: Optional[SheetSnapshot] = _memory_cache.get("snapshot")
    if (
        not force_refresh
        and cached is not None
        and (now - float(_memory_cache.get("fetched_at") or 0.0)) < config.cache_ttl_seconds
    ):
        return cached

    if not config.can_use_live:
        reasons = []
        if not config.enabled:
            reasons.append("GOOGLE_SHEETS_ENABLED is false")
        if not config.spreadsheet_id:
            reasons.append("spreadsheet id missing")
        if not config.credentials_available:
            reasons.append(f"credentials file missing at {config.credentials_path}")
        raise RuntimeError("Google Sheets unavailable: " + "; ".join(reasons))

    service = _build_sheets_service(config.credentials_path)
    range_name = f"'{config.sheet_name}'"
    response = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=config.spreadsheet_id, range=range_name)
        .execute()
    )
    values = response.get("values", [])
    headers, records = _rows_to_records(values)
    snapshot = SheetSnapshot(
        headers=headers,
        records=records,
        primary_field=_infer_primary_field(headers),
        sheet_name=config.sheet_name,
        spreadsheet_id=config.spreadsheet_id,
        fetched_at=now,
        source="google_sheets",
        live=True,
    )
    _memory_cache["snapshot"] = snapshot
    _memory_cache["fetched_at"] = now
    _memory_cache["error"] = None
    return snapshot


def fetch_headers(config: Optional[SheetsConfig] = None) -> List[str]:
    snapshot = fetch_sheet_values(config=config, force_refresh=True)
    return list(snapshot.headers)


def find_records_by_ncrp(
    ncrp_value: object,
    records: List[Dict[str, Any]],
    primary_field: Optional[str] = None,
) -> List[Dict[str, Any]]:
    target = normalize_ncrp_id(ncrp_value)
    if not target:
        return []
    matches: List[Dict[str, Any]] = []
    for record in records:
        candidates = []
        if record.get("__ncrp_id__"):
            candidates.append(record.get("__ncrp_id__"))
        if primary_field and primary_field in record:
            candidates.append(record.get(primary_field))
        for key, value in record.items():
            if str(key).startswith("__"):
                continue
            key_norm = "".join(ch for ch in str(key).lower() if ch.isalnum())
            if "ncrp" in key_norm or key_norm in {"crn", "complaintid", "referencenumber"}:
                candidates.append(value)
        for candidate in candidates:
            if normalize_ncrp_id(candidate) == target:
                matches.append(record)
                break
    return matches


def lookup_ncrp_in_snapshot(ncrp_value: object, snapshot: SheetSnapshot) -> LookupResult:
    target = normalize_ncrp_id(ncrp_value)
    if not target:
        return LookupResult(
            status=LookupStatus.INVALID_INPUT,
            snapshot=snapshot.to_dataset_dict(),
            message="NCRP must be exactly 14 digits after normalization.",
            live=snapshot.live,
            data_freshness="live" if snapshot.live else "cached",
        )
    matches = find_records_by_ncrp(target, snapshot.records, snapshot.primary_field)
    base = snapshot.to_dataset_dict()
    if not matches:
        return LookupResult(
            status=LookupStatus.NOT_FOUND,
            snapshot=base,
            message="No matching complaint in authoritative dataset.",
            live=snapshot.live,
            data_freshness="live" if snapshot.live else "cached",
        )
    if len(matches) > 1:
        # Compare key identity fields; identical duplicates collapse to one.
        payloads = [json.dumps({k: v for k, v in m.items() if not str(k).startswith("__")}, sort_keys=True) for m in matches]
        if len(set(payloads)) > 1:
            return LookupResult(
                status=LookupStatus.DUPLICATE_INCONSISTENT,
                record=matches[0],
                matches=matches,
                snapshot=base,
                message="Multiple inconsistent records share this NCRP ID.",
                live=snapshot.live,
                data_freshness="live" if snapshot.live else "cached",
            )
    return LookupResult(
        status=LookupStatus.FOUND,
        record=matches[0],
        matches=matches[:1],
        snapshot=base,
        message="Record found.",
        live=snapshot.live,
        data_freshness="live" if snapshot.live else "cached",
    )


def credentials_setup_instructions() -> str:
    config = load_sheets_config()
    return (
        "Google Sheets credentials are not available yet.\n"
        f"1. Place the service-account JSON at: {config.credentials_path}\n"
        "2. Share the spreadsheet with the service-account email (Viewer is enough for reads).\n"
        f"3. Spreadsheet ID: {config.spreadsheet_id}\n"
        f"4. Worksheet name: {config.sheet_name}\n"
        "5. Set GOOGLE_SHEETS_ENABLED=true in .env\n"
        "6. Install: pip install google-api-python-client google-auth google-auth-httplib2\n"
        "7. Run: python sync_google_sheet.py --dry-run   then   python sync_google_sheet.py\n"
        "Do not commit the JSON file or paste its contents into logs or tickets."
    )
