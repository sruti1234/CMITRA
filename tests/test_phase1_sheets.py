"""Isolated Phase 1 tests. Uses fixtures when live credentials are absent."""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from google_sheets_data import (  # noqa: E402
    LookupStatus,
    SheetSnapshot,
    credentials_setup_instructions,
    load_sheets_config,
    lookup_ncrp_in_snapshot,
)
from ncrp_utils import normalize_ncrp_id  # noqa: E402
from sync_google_sheet import upsert_snapshot_into_sqlite  # noqa: E402


FIXTURE = ROOT / "tests" / "fixtures" / "sheets_sample.json"
LIVE_DB = ROOT / "complaints.db"


class TestNcrpNormalization(unittest.TestCase):
    def test_plain_and_scientific(self):
        self.assertEqual(normalize_ncrp_id("33704260023457"), "33704260023457")
        self.assertEqual(normalize_ncrp_id("3.3704260023457E+13"), "33704260023457")
        self.assertEqual(normalize_ncrp_id("33704260023457.0"), "33704260023457")
        self.assertIsNone(normalize_ncrp_id("123"))
        self.assertIsNone(normalize_ncrp_id(""))


class TestExistingSqliteDataset(unittest.TestCase):
    def test_twenty_five_records_and_target(self):
        self.assertTrue(LIVE_DB.exists(), "complaints.db missing")
        with sqlite3.connect(LIVE_DB) as conn:
            count = conn.execute("SELECT COUNT(*) FROM complaint_records").fetchone()[0]
            self.assertEqual(count, 25)
            headers = json.loads(
                conn.execute(
                    "SELECT meta_value FROM complaint_metadata WHERE meta_key='headers'"
                ).fetchone()[0]
            )
            self.assertEqual(headers[26:29], ["DRAFT_GENERATED", "DRAFT_LOCATION", "LAST_UPDATED"])
            found = 0
            for (payload,) in conn.execute("SELECT record_json FROM complaint_records"):
                record = json.loads(payload)
                if normalize_ncrp_id(record.get("NCRP id")) == "33704260023457":
                    found += 1
            self.assertEqual(found, 1)


class TestFixtureLookupAndSync(unittest.TestCase):
    def setUp(self):
        payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.snapshot = SheetSnapshot(
            headers=list(payload["headers"]),
            records=list(payload["records"]),
            primary_field=payload.get("primary_field"),
            sheet_name=payload.get("sheet_name") or "Data",
            spreadsheet_id=payload.get("spreadsheet_id") or "fixture",
            source="fixture",
            live=False,
        )

    def test_lookup_statuses(self):
        found = lookup_ncrp_in_snapshot("33704260023457", self.snapshot)
        self.assertEqual(found.status, LookupStatus.FOUND)

        sci = lookup_ncrp_in_snapshot("3.3704260023458E+13", self.snapshot)
        self.assertEqual(sci.status, LookupStatus.FOUND)
        self.assertEqual(normalize_ncrp_id(sci.record.get("NCRP id")), "33704260023458")

        missing = lookup_ncrp_in_snapshot("99999999999999", self.snapshot)
        self.assertEqual(missing.status, LookupStatus.NOT_FOUND)

        invalid = lookup_ncrp_in_snapshot("abc", self.snapshot)
        self.assertEqual(invalid.status, LookupStatus.INVALID_INPUT)

    def test_upsert_no_duplicates_and_preserves_seed(self):
        tmp = tempfile.mkdtemp()
        db_path = Path(tmp) / "test.db"
        try:
            shutil.copy2(LIVE_DB, db_path)
            conn = sqlite3.connect(db_path)
            try:
                before = conn.execute("SELECT COUNT(*) FROM complaint_records").fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(before, 25)

            stats1 = upsert_snapshot_into_sqlite(self.snapshot, db_path=db_path)
            stats2 = upsert_snapshot_into_sqlite(self.snapshot, db_path=db_path)
            self.assertEqual(stats2["inserted"], 0)
            self.assertGreaterEqual(stats1["inserted"] + stats1["updated"] + stats1["unchanged"], 1)

            conn = sqlite3.connect(db_path)
            try:
                after = conn.execute("SELECT COUNT(*) FROM complaint_records").fetchone()[0]
                # Original 25 plus at most the new fixture NCRP not already present.
                self.assertGreaterEqual(after, 25)
                self.assertEqual(after, stats2.get("total_rows_after", after))
                ncrp_rows = conn.execute(
                    "SELECT COUNT(*) FROM complaint_records WHERE ncrp_id = ?",
                    ("33704260023458",),
                ).fetchone()[0]
                self.assertEqual(ncrp_rows, 1)

                # Second sync must not duplicate.
                dup = conn.execute(
                    "SELECT COUNT(*) FROM complaint_records WHERE ncrp_id = ?",
                    ("33704260023457",),
                ).fetchone()[0]
                self.assertEqual(dup, 1)
            finally:
                conn.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCredentialsGate(unittest.TestCase):
    def test_live_not_claimed_without_json(self):
        config = load_sheets_config()
        if config.credentials_available and config.enabled:
            self.skipTest("Live credentials present; gate test not applicable.")
        self.assertFalse(config.can_use_live)
        text = credentials_setup_instructions()
        self.assertIn("google_service_account.json", text)
        self.assertIn(config.spreadsheet_id, text)


class TestActionsLookupWithoutSheets(unittest.TestCase):
    def test_resolve_uses_sqlite(self):
        import actions

        actions.clear_dataset_snapshot_cache()
        result = actions.resolve_complaint_lookup("33704260023457")
        self.assertEqual(result["status"], LookupStatus.FOUND)
        self.assertIsNotNone(result["record"])
        phone = result["record"].get("Phone Number")
        self.assertTrue(phone)

        bad = actions.resolve_complaint_lookup("00000000000000")
        self.assertEqual(bad["status"], LookupStatus.NOT_FOUND)

        invalid = actions.resolve_complaint_lookup("not-an-ncrp")
        self.assertEqual(invalid["status"], LookupStatus.INVALID_INPUT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
