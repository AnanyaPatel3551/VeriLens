"""Unit tests for Checkpoint A dev_live_v2 isolation and live_eval_v2 runtime hygiene."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from verilens.eval_runner import run_frozen_evaluation
from verilens.live_eval_v2 import build_runtime_request
from verilens.schemas import ResearchLimits


class TestCheckpointADatasetIsolation(unittest.TestCase):
    def test_dev_live_v2_is_disjoint_from_final_live_v2_and_has_all_categories(
        self,
    ) -> None:
        dev = json.loads(
            Path("evals/datasets/dev_live_v2/dev_suite.json").read_text(
                encoding="utf-8"
            )
        )
        final = json.loads(
            Path("evals/datasets/live_v2/candidates_draft.json").read_text(
                encoding="utf-8"
            )
        )
        dev_ids = {c["id"] for c in dev["cases"]}
        final_ids = {c["id"] for c in final["cases"]}
        self.assertEqual(len(dev_ids), 16)
        self.assertEqual(dev_ids & final_ids, set())

        dev_qs = {c["question"].strip().lower() for c in dev["cases"]}
        final_qs = {c["question"].strip().lower() for c in final["cases"]}
        self.assertEqual(dev_qs & final_qs, set())

        cats: dict[str, int] = {}
        for c in dev["cases"]:
            self.assertGreaterEqual(len(c["target_propositions"]), 1)
            for u in c.get("reference_urls", []):
                self.assertNotIn("example.org", u)
                self.assertNotIn("example.net", u)
            cats[c["category"]] = cats.get(c["category"], 0) + 1
        self.assertEqual(len(cats), 8)
        self.assertTrue(all(v == 2 for v in cats.values()))

    def test_runtime_request_strips_all_golden_fields(self) -> None:
        case = {
            "id": "secret-01",
            "question": "How many bits are in one standard byte?",
            "target_propositions": [{"statement": "8 bits"}],
            "reference_urls": ["https://secret-ref.org"],
            "acceptance_criteria": "Must say 8 bits.",
            "human_verdict": "supported",
        }
        req = build_runtime_request(case, limits=ResearchLimits())
        dumped = json.dumps(req.model_dump(mode="json"))
        self.assertIn("How many bits are in one standard byte?", dumped)
        self.assertNotIn("secret-ref.org", dumped)
        self.assertNotIn("Must say 8 bits.", dumped)
        self.assertNotIn("target_propositions", dumped)
        self.assertNotIn("human_verdict", dumped)

    def test_legacy_frozen_suite_remains_exact_32_of_32(self) -> None:
        summary = run_frozen_evaluation(split="all")
        self.assertEqual(summary["total_cases"], 32)
        self.assertEqual(summary["passed_cases"], 32)


if __name__ == "__main__":
    unittest.main()
