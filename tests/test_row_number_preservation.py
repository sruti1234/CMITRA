"""Regression: __row_number__ must survive coerce/lookup for smart-chip draft retrieval."""

from __future__ import annotations

import unittest
from collections import OrderedDict
from unittest.mock import patch

import actions


class RowNumberPreservationTests(unittest.TestCase):
    def test_coerce_record_preserves_row_number_and_ncrp(self):
        record = {
            "NCRP id": "33704260015478",
            "DRAFT_LOCATION": "example.pdf",
            "__row_number__": 4,
            "__ncrp_id__": "33704260015478",
        }
        coerced = actions.coerce_record(record)
        self.assertIsInstance(coerced, OrderedDict)
        self.assertEqual(coerced.get("__row_number__"), 4)
        self.assertEqual(coerced.get("__ncrp_id__"), "33704260015478")
        self.assertEqual(coerced.get("DRAFT_LOCATION"), "example.pdf")

    def test_find_record_lookup_keeps_row_number_from_live_snapshot(self):
        class _Snap:
            def to_dataset_dict(self):
                return {
                    "headers": ["NCRP id", "DRAFT_LOCATION"],
                    "primary_field": "NCRP id",
                    "records": [],
                }

        live_record = {
            "NCRP id": "33704260015478",
            "DRAFT_LOCATION": "example.pdf",
            "__row_number__": 4,
            "__ncrp_id__": "33704260015478",
        }

        class _Result:
            status = actions.LookupStatus.FOUND
            record = live_record
            snapshot = None
            message = "ok"
            matches = [live_record]

        with patch("actions.load_sheets_config") as cfg_mock, patch(
            "actions.fetch_sheet_values"
        ) as fetch_mock, patch("actions.lookup_ncrp_in_snapshot") as lookup_mock, patch(
            "actions._maybe_sync_sheet_into_sqlite"
        ):
            cfg = cfg_mock.return_value
            cfg.can_use_live = True
            fetch_mock.return_value = _Snap()
            lookup_mock.return_value = _Result()
            result = actions.find_record_lookup("33704260015478", force_refresh=True)

        self.assertEqual(result["status"], actions.LookupStatus.FOUND)
        self.assertEqual(result["record"].get("__row_number__"), 4)


if __name__ == "__main__":
    unittest.main()
