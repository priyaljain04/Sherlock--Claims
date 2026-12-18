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
