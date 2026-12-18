"""Tests for Priyal's inventory tools. Run python -m unittest discover -s tests -p test_inventory.py."""
import csv
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from sherlock_tools.inventory import (
    ProfileDatasetInput, GetClaimsInventoryInput, GetPendingClaimsInput,
    profile_dataset, get_claims_inventory, get_pending_claims,
)

ROOT = Path(__file__).resolve().parents[1]


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        for file in ROOT.glob("*_sample.csv"):
            shutil.copy(file, self.folder)
        env = patch.dict(os.environ, {"SHERLOCK_CLAIMS_SOURCE_DIR": str(self.folder)})
        env.start()
        self.addCleanup(env.stop)

    def edit_claims(self, edit):
        path = self.folder / "synthea_claims_sample.csv"
        with path.open(newline="") as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, list(reader)
        edit(rows)
        with path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_profiles(self):
        for dataset, count in [("synthea_claims", 20), ("synthea_transactions", 30),
                               ("synpuf_inpatient", 20), ("synpuf_outpatient", 20)]:
            out = profile_dataset(ProfileDatasetInput(dataset=dataset))
            self.assertEqual(out.row_count, count)
            self.assertTrue(out.valid)

    def test_inventory_grouping_and_amount_coverage(self):
        out = get_claims_inventory(GetClaimsInventoryInput(group_by=["status", "period"]))
        self.assertEqual(out.claim_count, 20)
        self.assertEqual(out.total_amount, 1104.18)
        self.assertEqual(out.amount_known_claim_count, 5)
        self.assertEqual(out.amount_missing_claim_count, 15)
        self.assertEqual(sum(g.claim_count for g in out.groups), 20)
        self.assertEqual({g.dimensions["status"] for g in out.groups}, {"CLOSED"})
        selected = get_claims_inventory(GetClaimsInventoryInput(
            payer="dual eligible", provider="a683f239-94c4-39a3-94a6-05a0ffda1dcb",
            start_date="2024-01-27", end_date="2024-01-27"))
        self.assertGreaterEqual(selected.claim_count, 1)

    def test_synpuf(self):
        out = get_claims_inventory(GetClaimsInventoryInput(dataset="synpuf_inpatient"))
        self.assertEqual(out.total_amount, 230000)
        self.assertEqual(out.amount_type, "claim_payment")
        pending = get_pending_claims(GetPendingClaimsInput(dataset="synpuf_outpatient"))
        self.assertFalse(pending.status_available)
        self.assertEqual(pending.unknown_status_claim_count, 20)
        self.assertIsNone(pending.total_amount)

    def test_pending_and_pagination(self):
        self.assertEqual(get_pending_claims(GetPendingClaimsInput()).claim_count, 0)
        def change(rows):
            rows[0]["STATUS1"] = "PENDING"
            rows[1]["STATUSP"] = "OPEN"
        self.edit_claims(change)
        first = get_pending_claims(GetPendingClaimsInput(limit=1))
        self.assertEqual(first.claim_count, 2)
        self.assertTrue(first.has_more)
        second = get_pending_claims(GetPendingClaimsInput(limit=1, offset=1))
        self.assertFalse(second.has_more)
        self.assertNotEqual(first.claims[0].claim_id, second.claims[0].claim_id)

    def test_invalid_data(self):
        self.edit_claims(lambda rows: rows.append(dict(rows[0])))
        profile = profile_dataset(ProfileDatasetInput())
        self.assertFalse(profile.valid)
        self.assertEqual(profile.duplicate_id_rows, 2)
        with self.assertRaises(ValueError):
            get_claims_inventory(GetClaimsInventoryInput())

    def test_invalid_filters(self):
        with self.assertRaises(ValidationError):
            GetClaimsInventoryInput(start_date="2025-01-01", end_date="2024-01-01")
        with self.assertRaises(ValidationError):
            GetClaimsInventoryInput(group_by=["status", "status"])
        with self.assertRaises(ValidationError):
            GetPendingClaimsInput(limit=0)


if __name__ == "__main__":
    unittest.main()
