"""Authoritative Inward / FIR-PMS / RFAI routing fixture tests."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actions  # noqa: E402


class TestHelpers(unittest.TestCase):
    def test_citizen_summary_paragraph(self):
        record = {
            "Name of the Complainant": "Ashritha",
            "Type of Fraud": "Financial",
            "Date of Reporting": "4/9/2026",
            "NCRP id": "33704260023457",
            "C-Mitra Status": "RFI sent",
        }
        text = actions.build_citizen_summary_text(record, {"live": True}, MagicMock())
        self.assertEqual(
            text,
            "Dear Ashritha, you have reported a Financial complaint on 04 September 2026.\n\n"
            "Please confirm whether these details are correct.",
        )
        self.assertNotIn("NCRP", text)
        self.assertNotIn("C-Mitra Status", text)
        self.assertNotIn("Complaint Summary", text)
        self.assertNotIn("- ", text)

    def test_ps_fir_date(self):
        self.assertEqual(actions.classify_ps_fir_date(""), "empty")
        self.assertEqual(actions.classify_ps_fir_date("0"), "empty")
        self.assertEqual(actions.classify_ps_fir_date("7/9/2026"), "valid")
        self.assertEqual(actions.classify_ps_fir_date("not-a-date"), "invalid")

    def test_fir_or_petty(self):
        self.assertEqual(actions.classify_fir_or_petty(""), "empty")
        self.assertEqual(actions.classify_fir_or_petty("Zero FIR"), "zero_fir")
        self.assertEqual(actions.classify_fir_or_petty("PMS"), "pms")
        self.assertEqual(actions.classify_fir_or_petty("Something Else"), "unknown")

    def test_rfi(self):
        # Contiguous case-insensitive substring; no completed/closed exclusions.
        for value in (
            "RFI",
            "RFAI",
            "RFI sent",
            "RFAI sent",
            "RFI required",
            "Pending RFI",
            "RFAI pending",
            "RFI sent to victim",
            "Additional information required - RFAI",
            "rfi",
            "rfai",
            "RFI completed",
            "RFAI sent to victim",
            "RfI MiXeD",
        ):
            self.assertEqual(actions.classify_pending_rfi_or_rfai(value), "pending", value)
        for value in (
            "0-FIR Filed by C-Mitra",
            "Zero FIR",
            "ZERO FIR",
            "PMS",
            "",
            "   ",
            "FIR filed",
        ):
            self.assertEqual(actions.classify_pending_rfi_or_rfai(value), "none", value)

    def test_registration_number(self):
        self.assertFalse(actions.registration_number_is_valid("0"))
        self.assertFalse(actions.registration_number_is_valid(""))
        self.assertTrue(actions.registration_number_is_valid("0-812/2026"))
        self.assertTrue(actions.registration_number_is_valid("811"))


class TestRouting(unittest.TestCase):
    def _dispatcher(self):
        d = MagicMock()
        d.utter_message = MagicMock()
        return d

    def _tracker(self, **slots):
        t = MagicMock()
        t.sender_id = "final-route-test"
        t.get_slot = MagicMock(side_effect=lambda k: slots.get(k))
        return t

    def _route(self, dispatcher, tracker, record):
        original = actions.find_record_lookup
        actions.find_record_lookup = lambda _n, **_kwargs: {
            "status": actions.LookupStatus.FOUND,
            "record": record,
            "snapshot": {},
        }
        try:
            return actions.route_after_summary_confirmation(dispatcher, tracker, record, {})
        finally:
            actions.find_record_lookup = original

    def _blob(self, dispatcher):
        return "\n".join(c.kwargs.get("text") or "" for c in dispatcher.utter_message.call_args_list)

    def _buttons(self, dispatcher):
        buttons = []
        for c in dispatcher.utter_message.call_args_list:
            buttons.extend(c.kwargs.get("buttons") or [])
        return buttons

    def test_inward_yes_ps_fir_date_priority(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "33704260023457",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "7/9/2026",
            "PS Name @ FIR": "nallkunta",
            "FIR or Petty?": "Zero FIR",
            "FIR/PMS Number": "0-880/2026",
            "C-Mitra Status": "RFI sent",
            "DRAFT_GENERATED": "",
            "DRAFT_LOCATION": "",
        }
        self._route(d, self._tracker(crn="33704260023457"), record)
        blob = self._blob(d)
        self.assertIn("FIR has been sent to the respective police station", blob)
        self.assertIn("Police Station: nallkunta", blob)
        self.assertIn("Date: 7/9/2026", blob)
        self.assertNotIn("Zero FIR Number", blob)
        self.assertNotIn("additional information", blob.lower())
        self.assertNotIn("PO BOX #501", blob)

    def test_inward_yes_zero_fir(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "33704260015226",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "0",
            "FIR or Petty?": "Zero FIR",
            "FIR/PMS Number": "0-813/2026",
            "DRAFT_GENERATED": "",
            "DRAFT_LOCATION": "",
        }
        self._route(d, self._tracker(crn="33704260015226"), record)
        blob = self._blob(d)
        self.assertIn("registered as a Zero FIR", blob)
        self.assertIn("Zero FIR Number: 0-813/2026", blob)
        self.assertNotIn("FIR has been sent", blob)

    def test_inward_yes_zero_fir_placeholder_rejected(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "1",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "",
            "FIR or Petty?": "Zero FIR",
            "FIR/PMS Number": "0",
        }
        self._route(d, self._tracker(crn="1"), record)
        blob = self._blob(d)
        self.assertIn("unable to confirm the latest status", blob.lower())
        self.assertNotIn("Zero FIR Number: 0", blob)

    def test_inward_yes_pms(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "2",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "",
            "FIR or Petty?": "PMS",
            "FIR/PMS Number": "0-120/2026",
        }
        self._route(d, self._tracker(crn="2"), record)
        blob = self._blob(d)
        self.assertIn("PMS category", blob)
        self.assertIn("PMS Number: 0-120/2026", blob)

    def test_inward_yes_pending_received_buttons(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "33704260015237",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "0",
            "FIR or Petty?": "",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "fixtures/sample_officer_draft.pdf",
        }
        events = self._route(d, self._tracker(crn="33704260015237"), record)
        blob = self._blob(d)
        self.assertIn("signed complaint draft has been received", blob.lower())
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertEqual(titles, ["Download Draft Again", "Contact C-Mitra"])
        self.assertNotIn("Thank you for connecting", blob)
        slot_ok = False
        for e in events:
            name = getattr(e, "key", None) or (e.get("name") if isinstance(e, dict) else None)
            val = getattr(e, "value", None) if not isinstance(e, dict) else e.get("value")
            if name == "saved_draft_pdf_path" and val == actions.CTX_DRAFT_AGAIN_NO_RESUBMIT:
                slot_ok = True
        self.assertTrue(slot_ok)

    def test_inward_no_rfi_priority_over_draft(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "3",
            "Inward Receipt Status": "No",
            "C-Mitra Status": "RFI sent",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "https://drive.google.com/file/d/abc/view",
            "LAST_UPDATED": "",
        }
        self._route(d, self._tracker(crn="3"), record)
        blob = self._blob(d)
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertIn("additional information regarding your complaint is required", blob.lower())
        self.assertEqual(
            titles,
            ["Download Draft Again", "Download RFAI/RFI Template", "Contact C-Mitra"],
        )
        self.assertTrue(
            any(
                (b.get("payload") or "").startswith("https://form.jotform.com/")
                for b in self._buttons(d)
            )
        )
        self.assertNotIn("PO BOX #501", blob)
        self.assertNotIn("An officer will generate your complaint draft", blob)

    def test_inward_no_case_a_download_again(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "33704260015851",
            "Inward Receipt Status": "No",
            "C-Mitra Status": "0-FIR Filed by C-Mitra",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "https://drive.google.com/file/d/abc123XYZ/view",
            "LAST_UPDATED": "",
        }
        self._route(d, self._tracker(crn="33704260015851"), record)
        blob = self._blob(d)
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertIn("have not yet received your signed complaint draft", blob)
        self.assertEqual(titles, ["Download Draft Again"])
        self.assertNotIn("Would you like to download", blob)

    def test_inward_no_case_b_screen10(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "33704260016789",
            "Inward Receipt Status": "No",
            "C-Mitra Status": "0-FIR Filed by C-Mitra",
            "DRAFT_GENERATED": "",
            "DRAFT_LOCATION": "",
            "LAST_UPDATED": "",
        }
        self._route(d, self._tracker(crn="33704260016789"), record)
        blob = self._blob(d)
        self.assertIn("Helpdesk Number: 040-4189-3111", blob)
        self.assertIn("An officer will generate your complaint draft", blob)
        self.assertEqual(
            [b.get("title") for b in self._buttons(d)],
            ["Download Draft Again", "Contact C-Mitra"],
        )

    def test_blank_inward_with_rfi_offers_rfai(self):
        d = self._dispatcher()
        record = {"NCRP id": "9", "Inward Receipt Status": "", "C-Mitra Status": "RFI sent"}
        self._route(d, self._tracker(crn="9"), record)
        blob = self._blob(d)
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertIn("additional information regarding your complaint is required", blob.lower())
        self.assertEqual(
            titles,
            ["Download Draft Again", "Download RFAI/RFI Template", "Contact C-Mitra"],
        )
        self.assertNotIn("unable to confirm the latest status", blob.lower())

    def test_blank_inward_without_rfi_unavailable(self):
        d = self._dispatcher()
        record = {"NCRP id": "9", "Inward Receipt Status": "", "C-Mitra Status": "0-FIR Filed by C-Mitra"}
        self._route(d, self._tracker(crn="9"), record)
        blob = self._blob(d)
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertIn("unable to confirm the latest status", blob.lower())
        self.assertIn("Download Draft Again", titles)
        self.assertNotIn("Download RFAI/RFI Template", titles)

    def test_unknown_inward_unavailable(self):
        d = self._dispatcher()
        record = {"NCRP id": "9", "Inward Receipt Status": "maybe", "C-Mitra Status": "RFI sent"}
        self._route(d, self._tracker(crn="9"), record)
        blob = self._blob(d)
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertIn("unable to confirm the latest status", blob.lower())
        self.assertIn("Download Draft Again", titles)
        self.assertNotIn("Download RFAI/RFI Template", titles)

    def test_inward_yes_fir_to_ps_offers_draft_button(self):
        d = self._dispatcher()
        record = {
            "NCRP id": "33704260023457",
            "Inward Receipt Status": "Yes",
            "PS FIR Date": "7/9/2026",
            "PS Name @ FIR": "nallkunta",
            "FIR or Petty?": "Zero FIR",
            "FIR/PMS Number": "0-880/2026",
            "DRAFT_GENERATED": "YES",
            "DRAFT_LOCATION": "x",
        }
        events = self._route(d, self._tracker(crn="33704260023457"), record)
        titles = [b.get("title") for b in self._buttons(d)]
        self.assertEqual(titles, ["Download Draft Again", "Contact C-Mitra"])
        self.assertNotIn("Thank you for connecting", self._blob(d))
        slot_ok = False
        for e in events:
            name = getattr(e, "key", None) or (e.get("name") if isinstance(e, dict) else None)
            val = getattr(e, "value", None) if not isinstance(e, dict) else e.get("value")
            if name == "saved_draft_pdf_path" and val == actions.CTX_DRAFT_AGAIN_NO_RESUBMIT:
                slot_ok = True
        self.assertTrue(slot_ok)

    def test_rfai_template_jotform_link(self):
        d = self._dispatcher()
        t = self._tracker(
            saved_draft_pdf_path=actions.CTX_RFAI_TEMPLATE,
            crn="33704260015851",
            verification_value="6303749530",
            record_json="{}",
        )
        actions.deliver_rfai_template(d, t)
        blob = self._blob(d)
        self.assertIn("https://form.jotform.com/253550784367062", blob)
        self.assertIn("Please complete the RFAI form with the required information", blob)
        self.assertNotIn("unable to provide the RFAI form", blob)
        self.assertNotIn("secure_document/", blob)

    def test_rfai_template_missing_when_url_cleared(self):
        d = self._dispatcher()
        t = self._tracker(
            saved_draft_pdf_path=actions.CTX_RFAI_TEMPLATE,
            crn="33704260015851",
            verification_value="6303749530",
            record_json="{}",
        )
        original = actions.RFAI_TEMPLATE_URL
        actions.RFAI_TEMPLATE_URL = ""
        try:
            actions.deliver_rfai_template(d, t)
        finally:
            actions.RFAI_TEMPLATE_URL = original
        blob = self._blob(d)
        self.assertIn("unable to provide the RFAI form", blob)
        self.assertNotIn("secure_document/", blob)


if __name__ == "__main__":
    unittest.main(verbosity=2)
