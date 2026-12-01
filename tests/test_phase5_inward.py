"""Inward / draft regression helpers (aligned to authoritative Inward-first routing)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actions  # noqa: E402


class TestInwardHelpers(unittest.TestCase):
    def test_inward_values(self):
        self.assertTrue(actions.is_inward_yes({"Inward Receipt Status": "Yes"}))
        self.assertTrue(actions.is_inward_yes({"Inward Receipt Status": "yes"}))
        self.assertFalse(actions.is_inward_yes({"Inward Receipt Status": "No"}))
        self.assertFalse(actions.is_inward_yes({"Inward Receipt Status": "NO"}))
        self.assertIsNone(actions.is_inward_yes({"Inward Receipt Status": ""}))
        self.assertIsNone(actions.is_inward_yes({"Inward Receipt Status": "Maybe"}))

    def test_submission_instructions(self):
        text = actions.signed_complaint_submission_instructions("33704260015851")
        self.assertIn("PO BOX #501", text)
        self.assertIn("Basheer Bagh", text)
        self.assertIn("https://maps.app.goo.gl/7ecGc6X8tCwV8pcw7", text)
        self.assertIn("bold and underlined", text)
        self.assertIn("33704260015851", text)


class TestInwardRouting(unittest.TestCase):
    def _dispatcher(self):
        d = MagicMock()
        d.utter_message = MagicMock()
        return d

    def _tracker(self, **slots):
        t = MagicMock()
        t.sender_id = "phase5-test"
        t.get_slot = MagicMock(side_effect=lambda k: slots.get(k))
        return t

    def test_inward_no_download_again(self):
        dispatcher = self._dispatcher()
        record = {
            "NCRP id": "33704260015851",
            "C-Mitra Status": "0-FIR Filed by C-Mitra",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "https://drive.google.com/file/d/abc123XYZ/view?usp=sharing",
            "Inward Receipt Status": "No",
            "LAST_UPDATED": "",
        }
        tracker = self._tracker(crn="33704260015851", verification_value="9876543210", record_json="{}")
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {"primary_field": "NCRP id"},
        }
        try:
            events = actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
            blob = "\n".join(c.kwargs.get("text") or "" for c in dispatcher.utter_message.call_args_list)
            self.assertIn("have not yet received your signed complaint draft", blob)
            buttons = []
            for c in dispatcher.utter_message.call_args_list:
                buttons.extend(c.kwargs.get("buttons") or [])
            self.assertEqual([b.get("title") for b in buttons], ["Download Draft Again"])
            self.assertEqual([b.get("payload") for b in buttons], ["/speak_yes"])
            slot_ok = False
            for e in events:
                name = getattr(e, "key", None) or (e.get("name") if isinstance(e, dict) else None)
                val = getattr(e, "value", None) if not isinstance(e, dict) else e.get("value")
                if name == "saved_draft_pdf_path" and val == actions.CTX_DRAFT_AGAIN:
                    slot_ok = True
            self.assertTrue(slot_ok)
        finally:
            actions.find_record_lookup = original

    def test_rfi_only_when_inward_no(self):
        dispatcher = self._dispatcher()
        record = {
            "NCRP id": "33704260015298",
            "C-Mitra Status": "RFI sent",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "https://drive.google.com/file/d/abc/view",
            "Inward Receipt Status": "No",
        }
        tracker = self._tracker(crn="33704260015298")
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {},
        }
        try:
            actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
            blob = "\n".join(c.kwargs.get("text") or "" for c in dispatcher.utter_message.call_args_list)
            self.assertIn("additional information regarding your complaint is required", blob.lower())
            buttons = []
            for c in dispatcher.utter_message.call_args_list:
                buttons.extend(c.kwargs.get("buttons") or [])
            self.assertIn("Download Draft Again", [b.get("title") for b in buttons])
        finally:
            actions.find_record_lookup = original

    def test_inward_yes_ps_date_not_resubmit(self):
        dispatcher = self._dispatcher()
        record = {
            "NCRP id": "33704260023457",
            "C-Mitra Status": "0-FIR Filed by C-Mitra",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "x",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "7/9/2026",
            "PS Name @ FIR": "nallkunta",
            "FIR or Petty?": "Zero FIR",
            "FIR/PMS Number": "0-880/2026",
        }
        tracker = self._tracker(crn="33704260023457")
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {},
        }
        try:
            actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
            blob = "\n".join(c.kwargs.get("text") or "" for c in dispatcher.utter_message.call_args_list)
            self.assertIn("FIR has been sent to the respective police station", blob)
            self.assertNotIn("Would you like to download", blob)
            self.assertNotIn("Courier / Post", blob)
        finally:
            actions.find_record_lookup = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
