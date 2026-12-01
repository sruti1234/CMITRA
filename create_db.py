from __future__ import annotations

import argparse
import json
import re
import sqlite3
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
import xml.etree.ElementTree as ET

from ncrp_utils import normalize_ncrp_id


NS = {
    "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "rel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}

DB_PATH = Path("complaints.db")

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
    "dob",
    "date of birth",
    "phone number",
    "mobile number",
    "contact number",
    "name of the complainant",
    "complainant name",
    "victim name",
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


def normalize_text(value: object) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def canonicalize_record_identifiers(record: Dict[str, object], headers: List[str]) -> None:
    ncrp_header = match_header(headers, PRIMARY_FIELD_ALIASES)
    if not ncrp_header or ncrp_header not in record:
        return
    normalized = normalize_ncrp_id(record.get(ncrp_header))
    if normalized:
        record[ncrp_header] = normalized


def normalize_header(value: object) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"\s+", " ", text)


def column_index_to_name(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def column_name_to_index(cell_ref: str) -> int:
    letters = re.match(r"[A-Z]+", cell_ref or "")
    if not letters:
        return 0
    value = 0
    for char in letters.group(0):
        value = value * 26 + (ord(char) - 64)
    return value - 1


def parse_shared_strings(zf: zipfile.ZipFile) -> List[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []

    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    shared_strings: List[str] = []
    for item in root.findall("main:si", NS):
        parts = [node.text or "" for node in item.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")]
        shared_strings.append("".join(parts))
    return shared_strings


def parse_date_style_ids(zf: zipfile.ZipFile) -> set[int]:
    if "xl/styles.xml" not in zf.namelist():
        return set()

    root = ET.fromstring(zf.read("xl/styles.xml"))
    custom_formats: Dict[int, str] = {}

    num_fmts = root.find("main:numFmts", NS)
    if num_fmts is not None:
        for num_fmt in num_fmts.findall("main:numFmt", NS):
            num_fmts_id = int(num_fmt.attrib["numFmtId"])
            custom_formats[num_fmts_id] = num_fmt.attrib.get("formatCode", "")

    def looks_like_date_format(format_code: str) -> bool:
        code = format_code.lower()
        if not code:
            return False
        if any(token in code for token in ("[h]", "[m]", "[s]")):
            return True
        return bool(re.search(r"(?<!\\)[ymdhs]", code))

    date_numfmt_ids = {
        14,
        15,
        16,
        17,
        18,
        19,
        20,
        21,
        22,
        27,
        28,
        29,
        30,
        31,
        32,
        33,
        34,
        35,
        36,
        45,
        46,
        47,
        50,
        51,
        52,
        53,
        54,
        55,
        56,
        57,
        58,
    }

    for num_fmt_id, format_code in custom_formats.items():
        if looks_like_date_format(format_code):
            date_numfmt_ids.add(num_fmt_id)

    date_style_ids: set[int] = set()
    cell_xfs = root.find("main:cellXfs", NS)
    if cell_xfs is None:
        return date_style_ids

    for style_index, xf in enumerate(cell_xfs.findall("main:xf", NS)):
        num_fmt_id = int(xf.attrib.get("numFmtId", "0"))
        if num_fmt_id in date_numfmt_ids:
            date_style_ids.add(style_index)

    return date_style_ids


def excel_serial_to_string(raw_value: float) -> str:
    base = datetime(1899, 12, 30)
    dt = base + timedelta(days=raw_value)
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and dt.microsecond == 0:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def read_cell_value(
    cell: ET.Element,
    shared_strings: List[str],
    date_style_ids: set[int],
    header_name: str,
) -> Optional[str]:
    cell_type = cell.attrib.get("t")
    style_index = int(cell.attrib.get("s", "0"))

    value_element = cell.find("main:v", NS)
    inline_string = cell.find("main:is", NS)

    if cell_type == "inlineStr" and inline_string is not None:
        parts = [node.text or "" for node in inline_string.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")]
        return "".join(parts).strip() or None

    if value_element is None:
        return None

    raw_value = value_element.text
    if raw_value is None:
        return None

    if cell_type == "s":
        index = int(raw_value)
        return shared_strings[index] if 0 <= index < len(shared_strings) else None

    if cell_type == "b":
        return "TRUE" if raw_value == "1" else "FALSE"

    if cell_type == "str":
        return raw_value.strip() or None

    if cell_type == "e":
        return raw_value.strip() or None

    header_key = normalize_text(header_name)
    if style_index in date_style_ids or "date" in header_key:
        try:
            numeric_value = float(raw_value)
            if -100000 <= numeric_value <= 100000:
                return excel_serial_to_string(numeric_value)
            return raw_value.strip() or None
        except ValueError:
            return raw_value.strip() or None

    if raw_value.isdigit():
        return raw_value

    try:
        number = float(raw_value)
        if number.is_integer():
            return str(int(number))
        return str(number)
    except ValueError:
        return raw_value.strip() or None


def get_sheet_target(zf: zipfile.ZipFile, sheet_name: Optional[str]) -> Tuple[str, str]:
    workbook = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}

    sheets = workbook.find("main:sheets", NS)
    if sheets is None:
        raise ValueError("Workbook does not contain any sheets.")

    available = []
    for sheet in sheets.findall("main:sheet", NS):
        available.append((sheet.attrib["name"], rel_map[sheet.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]]))

    if not available:
        raise ValueError("Workbook does not contain any readable sheets.")

    if sheet_name:
        for candidate_name, target in available:
            if candidate_name == sheet_name:
                return candidate_name, target
        raise ValueError(f"Sheet '{sheet_name}' was not found. Available sheets: {', '.join(name for name, _ in available)}")

    return available[0]


def normalize_sheet_path(sheet_target: str) -> str:
    target = (sheet_target or "").lstrip("/")
    if target.startswith("xl/"):
        return target
    return f"xl/{target}"


def iter_sheet_rows(xlsx_path: Path, sheet_name: Optional[str] = None) -> Tuple[str, List[str], List[Dict[str, object]]]:
    with zipfile.ZipFile(xlsx_path) as zf:
        shared_strings = parse_shared_strings(zf)
        date_style_ids = parse_date_style_ids(zf)
        resolved_sheet_name, sheet_target = get_sheet_target(zf, sheet_name)

        sheet_path = normalize_sheet_path(sheet_target)
        sheet_root = ET.fromstring(zf.read(sheet_path))
        sheet_data = sheet_root.find("main:sheetData", NS)
        if sheet_data is None:
            return resolved_sheet_name, [], []

        rows = sheet_data.findall("main:row", NS)
        if not rows:
            return resolved_sheet_name, [], []

        header_row = rows[0]
        headers: List[str] = []
        for cell in header_row.findall("main:c", NS):
            col_index = column_name_to_index(cell.attrib.get("r", "A1"))
            while len(headers) <= col_index:
                headers.append("")
            value = read_cell_value(cell, shared_strings, date_style_ids, "")
            headers[col_index] = str(value or f"Column {column_index_to_name(col_index)}").strip()

        cleaned_headers = [header if header else f"Column {column_index_to_name(index)}" for index, header in enumerate(headers)]
        while cleaned_headers and cleaned_headers[-1].startswith("Column "):
            cleaned_headers.pop()

        records: List[Dict[str, object]] = []
        for row in rows[1:]:
            values: Dict[str, object] = {}
            for cell in row.findall("main:c", NS):
                col_index = column_name_to_index(cell.attrib.get("r", "A1"))
                if col_index >= len(cleaned_headers):
                    continue
                header_name = cleaned_headers[col_index]
                value = read_cell_value(cell, shared_strings, date_style_ids, header_name)
                if value is not None and str(value).strip() != "":
                    values[header_name] = value

            if values:
                values["__row_number__"] = int(row.attrib.get("r", "0"))
                records.append(values)

        return resolved_sheet_name, cleaned_headers, records


def match_header(headers: Iterable[str], aliases: Iterable[str]) -> Optional[str]:
    normalized_headers = {normalize_text(header): header for header in headers}
    for alias in aliases:
        candidate = normalized_headers.get(normalize_text(alias))
        if candidate:
            return candidate
    return None


def infer_roles(headers: List[str]) -> Dict[str, object]:
    primary_field = match_header(headers, PRIMARY_FIELD_ALIASES)
    secondary_field = match_header(headers, SECONDARY_FIELD_ALIASES)

    if secondary_field == primary_field:
        secondary_field = None

    summary_fields: List[str] = []
    used = {field for field in (primary_field, secondary_field) if field}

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


def create_database(excel_path: Path, sheet_name: Optional[str] = None, db_path: Path = DB_PATH) -> None:
    if not excel_path.exists():
        raise FileNotFoundError(f"Excel file not found: {excel_path}")

    resolved_sheet_name, headers, records = iter_sheet_rows(excel_path, sheet_name=sheet_name)
    roles = infer_roles(headers)
    for record in records:
        canonicalize_record_identifiers(record, headers)

    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("DROP TABLE IF EXISTS complaint_records")
        cursor.execute("DROP TABLE IF EXISTS complaint_metadata")
        cursor.execute(
            """
            CREATE TABLE complaint_metadata (
                meta_key TEXT PRIMARY KEY,
                meta_value TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE complaint_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                row_number INTEGER,
                record_json TEXT NOT NULL
            )
            """
        )

        metadata = {
            "source_file": str(excel_path),
            "sheet_name": resolved_sheet_name,
            "headers": json.dumps(headers),
            "primary_field": roles["primary_field"] or "",
            "secondary_field": roles["secondary_field"] or "",
            "summary_fields": json.dumps(roles["summary_fields"]),
            "total_rows": str(len(records)),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }

        cursor.executemany(
            "INSERT INTO complaint_metadata (meta_key, meta_value) VALUES (?, ?)",
            list(metadata.items()),
        )

        cursor.executemany(
            "INSERT INTO complaint_records (row_number, record_json) VALUES (?, ?)",
            [(int(record.pop("__row_number__", 0)), json.dumps(record, ensure_ascii=True)) for record in records],
        )

        conn.commit()

    print(f"Database created from {excel_path} ({len(records)} rows, sheet '{resolved_sheet_name}')")


def main() -> None:
    parser = argparse.ArgumentParser(description="Load complaint data from an Excel sheet into SQLite.")
    parser.add_argument(
        "--excel",
        required=True,
        help="Path to the NCRP Excel export.",
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help="Optional sheet name. Defaults to the first sheet.",
    )
    parser.add_argument(
        "--db",
        default=str(DB_PATH),
        help="Output SQLite database path.",
    )
    args = parser.parse_args()

    create_database(Path(args.excel), sheet_name=args.sheet, db_path=Path(args.db))


if __name__ == "__main__":
    main()
