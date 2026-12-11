"""Synthetic controls for the proposal-only decontamination pre-stage."""
import importlib.util
from pathlib import Path
from unittest import TestCase

PATH = Path(__file__).resolve().parents[1] / "decontamination" / "decon_stage.py"
SPEC = importlib.util.spec_from_file_location("decon_stage", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class DecontaminationValidationTests(TestCase):
    def setUp(self):
        self.probes = [{"id": 1, "text": "synthetic duplicate"}]
        self.reference = ["synthetic duplicate"]

    def test_valid_control(self):
        self.assertEqual(MODULE.decontaminate(self.probes, self.reference), ([], [1], {1: 1.0}))

    def test_invalid_thresholds_rejected(self):
        for value in (float("nan"), float("inf"), -0.1, 1.1, True, "0.35", 10**400):
            with self.subTest(value=value), self.assertRaises(ValueError):
                MODULE.decontaminate(self.probes, self.reference, threshold=value)

    def test_missing_or_invalid_reference_rejected(self):
        for reference in ([], [" "], [1], "synthetic duplicate"):
            with self.subTest(reference=reference), self.assertRaises(ValueError):
                MODULE.decontaminate(self.probes, reference)

    def test_duplicate_ids_rejected(self):
        probes = self.probes + [{"id": 1, "text": "unrelated phrase"}]
        with self.assertRaises(ValueError):
            MODULE.decontaminate(probes, self.reference)

    def test_reference_iterator_reused_for_each_probe(self):
        probes = self.probes + [{"id": 2, "text": "synthetic duplicate"}]
        self.assertEqual(MODULE.decontaminate(probes, iter(self.reference)), ([], [1, 2], {1: 1.0, 2: 1.0}))
