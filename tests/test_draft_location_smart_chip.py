"""DRAFT_LOCATION smart-chip / Drive reference resolution tests (no citizen writes)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from google_sheets_data import (  # noqa: E402
    column_index_to_a1,
    extract_link_candidates_from_cell,
)
from officer_draft_access import (  # noqa: E402
    classify_draft_location,
    extract_drive_file_id,
    resolve_officer_draft,
)


class TestCellParsing(unittest.TestCase):
    def test_column_ab(self):
        self.assertEqual(column_index_to_a1(27), "AB")

    def test_chip_runs_uri(self):
        cell = {
            "formattedValue": "complaint.pdf",
            "chipRuns": [
                {
                    "chip": {
                        "richLinkProperties": {
                            "uri": "https://drive.google.com/file/d/FILEID123/view",
                            "mimeType": "application/pdf",
                        }
                    }
                }
            ],
        }
        candidates = extract_link_candidates_from_cell(cell)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["source"], "chipRuns")
        self.assertIn("/file/d/FILEID123/", candidates[0]["uri"])
        self.assertEqual(candidates[0]["mimeType"], "application/pdf")

    def test_hyperlink_and_formula(self):
        cell = {
            "formattedValue": "Draft",
            "hyperlink": "https://drive.google.com/file/d/HYPER1/view",
            "userEnteredValue": {
                "formulaValue": '=HYPERLINK("https://drive.google.com/file/d/FORM1/view","Draft")'
            },
        }
        candidates = extract_link_candidates_from_cell(cell)
        uris = {c["uri"] for c in candidates}
        self.assertIn("https://drive.google.com/file/d/HYPER1/view", uris)
        self.assertIn("https://drive.google.com/file/d/FORM1/view", uris)

    def test_filename_alone_not_uri(self):
        cell = {"formattedValue": "only-a-name.pdf", "userEnteredValue": {"stringValue": "only-a-name.pdf"}}
        self.assertEqual(extract_link_candidates_from_cell(cell), [])


class TestClassification(unittest.TestCase):
    def test_types(self):
        self.assertEqual(classify_draft_location(""), "blank")
        self.assertEqual(
            classify_draft_location("https://drive.google.com/drive/folders/FOLDER1"),
            "drive_folder",
        )
        self.assertEqual(
            classify_draft_location("https://docs.google.com/spreadsheets/d/SHEET1/edit"),
            "drive_spreadsheet",
        )
        self.assertEqual(
            classify_draft_location("https://drive.google.com/file/d/FILE1/view"),
            "drive_file",
        )
        self.assertEqual(classify_draft_location("fixtures/sample_officer_draft.pdf"), "local_ref")
        self.assertEqual(extract_drive_file_id("https://drive.google.com/file/d/AbC_123/view"), "AbC_123")


class TestResolutionRules(unittest.TestCase):
    def test_folder_rejected(self):
        res = resolve_officer_draft(
            "33704260015851",
            "https://drive.google.com/drive/folders/FOLDER1?usp=sharing",
        )
        self.assertEqual(res.status, "invalid")
        self.assertEqual(res.diagnostic, "drive_folder_requires_specific_file_link")

    def test_spreadsheet_url_rejected(self):
        res = resolve_officer_draft(
            "33704260015851",
            "https://docs.google.com/spreadsheets/d/SHEET1/edit",
        )
        self.assertEqual(res.status, "invalid")
        self.assertEqual(res.diagnostic, "google_sheet_not_an_officer_draft")

    def test_ambiguous(self):
        res = resolve_officer_draft("33704260015851", "x", ambiguous=True)
        self.assertEqual(res.status, "ambiguous")

    def test_blank(self):
        self.assertEqual(resolve_officer_draft("33704260015851", "").status, "missing")

    def test_local_fixture(self):
        res = resolve_officer_draft("99999999999999", "fixtures/sample_officer_draft.pdf")
        self.assertEqual(res.status, "ready_local")

    def test_spreadsheet_chip_mime_rejected(self):
        with patch(
            "officer_draft_access._drive_file_metadata",
            return_value=(
                {
                    "id": "SHEET1",
                    "name": "workbook",
                    "mimeType": "application/vnd.google-apps.ritz",
                    "trashed": False,
                },
                "",
            ),
        ):
            res = resolve_officer_draft(
                "33704260015851",
                "https://drive.google.com/file/d/SHEET1/view",
                resolved_uri="https://docs.google.com/spreadsheets/d/SHEET1/edit",
                mime_hint="application/vnd.google-apps.ritz",
            )
        self.assertEqual(res.status, "invalid")

    def test_authorized_pdf_metadata(self):
        with patch(
            "officer_draft_access._drive_file_metadata",
            return_value=(
                {
                    "id": "FILEPDF",
                    "name": "complaint.pdf",
                    "mimeType": "application/pdf",
                    "trashed": False,
                },
                "",
            ),
        ):
            res = resolve_officer_draft(
                "33704260015237",
                "complaint.pdf",
                resolved_uri="https://drive.google.com/file/d/FILEPDF/view",
                mime_hint="application/pdf",
            )
        self.assertEqual(res.status, "ready_drive")
        self.assertEqual(res.kind, "drive_file")
        self.assertEqual(res.drive_file_id, "FILEPDF")

    def test_trashed_rejected(self):
        with patch(
            "officer_draft_access._drive_file_metadata",
            return_value=({"id": "X", "mimeType": "application/pdf", "trashed": True}, ""),
        ):
            res = resolve_officer_draft(
                "1",
                "https://drive.google.com/file/d/X/view",
            )
        self.assertEqual(res.status, "inaccessible")
        self.assertEqual(res.diagnostic, "drive_file_trashed")

    def test_unauthorized(self):
        with patch("officer_draft_access._drive_file_metadata", return_value=(None, "unauthorized")):
            res = resolve_officer_draft("1", "https://drive.google.com/file/d/X/view")
        self.assertEqual(res.status, "inaccessible")
        self.assertEqual(res.diagnostic, "drive_file_unauthorized_for_service_account")


if __name__ == "__main__":
    unittest.main(verbosity=2)
