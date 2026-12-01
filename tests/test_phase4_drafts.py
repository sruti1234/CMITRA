"""Phase 4 officer-draft retrieval tests (fixtures; no live Sheet writes)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actions  # noqa: E402
from officer_draft_access import (  # noqa: E402
    SECURE_DRAFT_ROOT,
    get_token_record,
    issue_download_token,
    resolve_officer_draft,
)


FIXTURE_PDF = SECURE_DRAFT_ROOT / "fixtures" / "sample_officer_draft.pdf"


class TestRfiPriority(unittest.TestCase):
    def test_rfi_sent_only(self):
        self.assertTrue(actions.detect_explicit_rfi({"C-Mitra Status": "RFI sent"}))
        self.assertFalse(actions.detect_explicit_rfi({"C-Mitra Status": "draft sent"}))
        self.assertFalse(actions.detect_explicit_rfi({"C-Mitra Status": ""}))
        self.assertFalse(actions.detect_explicit_rfi({"Remarks of C-Mitra Officer": "RFI sent"}))


class TestDraftResolution(unittest.TestCase):
    def test_blank_and_invalid(self):
        self.assertEqual(resolve_officer_draft("33704260015851", "").status, "missing")
        self.assertEqual(
            resolve_officer_draft("33704260015851", "http://evil.example/file.pdf").status,
            "invalid",
        )

    def test_drive_folder_rejected(self):
        url = "https://drive.google.com/drive/folders/1Jlaln2kFqfmhSJdS0W1gW0yGuKo_Q7kt?usp=sharing"
        res = resolve_officer_draft("33704260015851", url)
        self.assertEqual(res.status, "invalid")
        self.assertEqual(res.kind, "drive_folder")
        self.assertEqual(res.diagnostic, "drive_folder_requires_specific_file_link")

    def test_drive_file_url_classified(self):
        from officer_draft_access import classify_draft_location

        url = "https://drive.google.com/file/d/abc123XYZ/view?usp=sharing"
        self.assertEqual(classify_draft_location(url), "drive_file")

    def test_local_fixture(self):
        self.assertTrue(FIXTURE_PDF.is_file(), "fixture PDF missing")
        res = resolve_officer_draft("99999999999999", "fixtures/sample_officer_draft.pdf")
        self.assertEqual(res.status, "ready_local")
        self.assertTrue(res.local_path and res.local_path.is_file())

    def test_path_traversal_rejected(self):
        res = resolve_officer_draft("99999999999999", "../config/google_service_account.json")
        self.assertIn(res.status, {"invalid", "inaccessible"})

    def test_token_issue_and_lookup(self):
        res = resolve_officer_draft("99999999999999", "fixtures/sample_officer_draft.pdf")
        token = issue_download_token(ncrp_id="99999999999999", sender_id="test-sender", resolution=res)
        self.assertTrue(token)
        row = get_token_record(token)
        self.assertEqual(row["ncrp_id"], "99999999999999")
        self.assertEqual(row["source_kind"], "local")


class TestRoutingHelpers(unittest.TestCase):
    def _dispatcher(self):
        d = MagicMock()
        d.utter_message = MagicMock()
        return d

    def test_case_a_not_generated(self):
        dispatcher = self._dispatcher()
        tracker = MagicMock()
        tracker.get_slot = MagicMock(side_effect=lambda k: {"crn": "33704260000001"}.get(k))
        tracker.sender_id = "t1"
        record = {
            "NCRP id": "33704260000001",
            "C-Mitra Status": "draft sent",
            "DRAFT_GENERATED": "",
            "DRAFT_LOCATION": "",
            "LAST_UPDATED": "",
            "Inward Receipt Status": "No",
        }
        # Patch lookup to return same record
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {"primary_field": "NCRP id", "headers": list(record.keys())},
        }
        try:
            events = actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
            texts = " ".join(
                str(c.kwargs.get("text") or (c.args[0] if c.args else ""))
                for c in dispatcher.utter_message.call_args_list
                if c.kwargs or c.args
            )
            # utter_message called as keyword text=
            joined = []
            for call in dispatcher.utter_message.call_args_list:
                joined.append(call.kwargs.get("text") or "")
            blob = "\n".join(joined)
            # Inward NO + Case B → Screen 10 Contact Officer (no portal PDF generation).
            # Fixture has Inward Receipt Status No and empty draft metadata.
            self.assertIn("please contact the c-mitra helpdesk directly", blob.lower())
            self.assertIn("an officer will generate your complaint draft", blob.lower())
            self.assertNotIn("secure_document/", blob.lower())
            self.assertTrue(any(e.get("event") == "pause" or e.__class__.__name__ for e in events) or events)
        finally:
            actions.find_record_lookup = original

    def test_rfi_blocks_draft(self):
        dispatcher = self._dispatcher()
        tracker = MagicMock()
        tracker.get_slot = MagicMock(side_effect=lambda k: {"crn": "33704260015298"}.get(k))
        tracker.sender_id = "t2"
        record = {
            "NCRP id": "33704260015298",
            "C-Mitra Status": "RFI sent",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "https://drive.google.com/file/d/abc/view",
            "Inward Receipt Status": "No",
        }
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {"primary_field": "NCRP id"},
        }
        try:
            actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
            joined = "\n".join(call.kwargs.get("text") or "" for call in dispatcher.utter_message.call_args_list)
            self.assertIn("additional information regarding your complaint is required", joined.lower())
            buttons = []
            for call in dispatcher.utter_message.call_args_list:
                buttons.extend(call.kwargs.get("buttons") or [])
            self.assertIn("Download Draft Again", [b.get("title") for b in buttons])
            self.assertNotIn("secure_document/", joined)
        finally:
            actions.find_record_lookup = original

    def test_draft_yes_inward_no_drive(self):
        dispatcher = self._dispatcher()
        tracker = MagicMock()
        tracker.get_slot = MagicMock(
            side_effect=lambda k: {
                "crn": "33704260015851",
                "verification_value": "9876543210",
                "record_json": "{}",
            }.get(k)
        )
        tracker.sender_id = "t3"
        record = {
            "NCRP id": "33704260015851",
            "C-Mitra Status": "0-FIR Filed by C-Mitra",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "https://drive.google.com/file/d/abc123XYZ/view?usp=sharing",
            "Inward Receipt Status": "No",
            # Placeholder Zero FIR serial must not preempt Inward NO draft offer.
            "FIR or Petty?": "Zero FIR",
            "Zero FIR Serial No": "0",
            "FIR/PMS Number": "0",
        }
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {"primary_field": "NCRP id"},
        }
        try:
            actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
            joined = "\n".join(call.kwargs.get("text") or "" for call in dispatcher.utter_message.call_args_list)
            buttons = []
            for call in dispatcher.utter_message.call_args_list:
                buttons.extend(call.kwargs.get("buttons") or [])
            self.assertIn("have not yet received your signed complaint draft", joined)
            self.assertTrue(any(b.get("title") == "Download Draft Again" for b in buttons))
            self.assertTrue(any(b.get("payload") == "/speak_yes" for b in buttons))
            self.assertFalse(any(b.get("payload") == "/exit" for b in buttons))
        finally:
            actions.find_record_lookup = original

    def test_no_auto_pdf_generation(self):
        dispatcher = self._dispatcher()
        tracker = MagicMock()
        tracker.latest_message = {"intent": {"name": "zero_fir"}}
        ActionGeneratePdf = actions.ActionGeneratePdf
        ActionGeneratePdf().run(dispatcher, tracker, {})
        joined = "\n".join(call.kwargs.get("text") or "" for call in dispatcher.utter_message.call_args_list)
        self.assertIn("disabled", joined.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
