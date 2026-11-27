from __future__ import annotations

import unittest
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from step_11b_analysis import (
    bootstrap_interval,
    build_results,
    load_inputs,
    paired_randomization_pvalue,
    transition_counts,
    worst_case_bounds,
)

WEAK = "FOMO3D_PUBLIC_CONTEXT_HASH_MODULO"
SAFE = "DICE2WIN_COMMIT_BLOCKHASH"


class Step11BAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.results = build_results(load_inputs())

    def test_bootstrap_is_deterministic(self) -> None:
        values = np.array([1, 1, -1, 0, 0], dtype=float)
        self.assertEqual(bootstrap_interval(values), bootstrap_interval(values))

    def test_randomization_is_deterministic(self) -> None:
        values = np.array([1, 1, -1, 0, 0, 1, -1], dtype=float)
        self.assertEqual(
            paired_randomization_pvalue(values), paired_randomization_pvalue(values)
        )
        self.assertTrue(0.0 < paired_randomization_pvalue(values) <= 1.0)

    def test_transition_counts(self) -> None:
        frame = pd.DataFrame({
            "valid_pair": [True, True, True, True],
            "canonical_win": [False, True, True, False],
            "manipulated_win": [True, False, True, False],
        })
        self.assertEqual(
            transition_counts(frame),
            {"loss_to_win": 1, "win_to_loss": 1, "unchanged_win": 1, "unchanged_loss": 1},
        )

    def test_worst_case_bounds_contain_point(self) -> None:
        frame = pd.DataFrame({
            "valid_pair": [True, False, True],
            "canonical_win": [True, True, False],
            "manipulated_win": [False, None, True],
        })
        bounds = worst_case_bounds(frame)
        self.assertLessEqual(bounds["delta_worst_lower"], bounds["delta_point"])
        self.assertGreaterEqual(bounds["delta_worst_upper"], bounds["delta_point"])
        self.assertEqual(bounds["undecided_pairs"], 1)

    def test_confirmatory_summary_shape(self) -> None:
        summary = self.results["confirm_summary"]
        self.assertEqual(len(summary), 6)
        self.assertTrue((summary["total_pairs"] == 1000).all())
        self.assertTrue((summary["validity_rate"] == 1.0).all())
        selective = summary[summary["capability"] == "BUILDER_SELECTIVE_INCLUSION"]
        self.assertTrue((selective["liveness_status"] == "NOT_CHECKED").all())

    def test_robustness_summary_shape(self) -> None:
        summary = self.results["robust_summary"]
        self.assertEqual(len(summary), 18)
        self.assertEqual(
            sorted(summary["participant_count"].unique()), [2, 5, 10]
        )
        self.assertTrue((summary["total_pairs"] == 200).all())

    def test_confirmatory_null_and_best_response_gap(self) -> None:
        summary = self.results["confirm_summary"].set_index(
            ["family_id", "capability"]
        )
        primary = summary.loc[(WEAK, "BUILDER_REORDER")]
        self.assertAlmostEqual(primary["delta_p_win"], -0.002)
        self.assertLessEqual(primary["ci_95_low"], 0.0)
        self.assertGreaterEqual(primary["ci_95_high"], 0.0)
        matched = self.results["legacy_vs_best_response"]
        weak_reorder = matched[
            (matched["family_id"] == WEAK)
            & (matched["capability"] == "BUILDER_REORDER")
        ].iloc[0]
        self.assertEqual(weak_reorder["matched_contexts"], 200)
        self.assertGreater(weak_reorder["difference"], 0.0)
        self.assertGreater(weak_reorder["ci_95_low"], 0.0)

    def test_randomization_primary_comparison(self) -> None:
        randomization = self.results["randomization"]
        primary = randomization[
            randomization["is_primary_comparison"]
            & (randomization["dataset"] == "CONFIRMATORY_HOLDOUT")
        ].iloc[0]
        self.assertEqual(primary["family_id"], WEAK)
        self.assertEqual(primary["capability"], "BUILDER_REORDER")
        self.assertGreater(primary["randomization_p_two_sided"], 0.05)
        robust_primary = randomization[
            randomization["is_primary_comparison"]
            & (randomization["dataset"] == "PARTICIPANT_ROBUSTNESS")
        ].iloc[0]
        self.assertLess(robust_primary["randomization_p_two_sided"], 0.05)

    def test_strata_cover_ten_partitions(self) -> None:
        strata = self.results["strata_confirm"]
        weak = strata[
            (strata["family_id"] == WEAK)
            & (strata["capability"] == "BUILDER_REORDER")
        ]
        self.assertEqual(sorted(weak["stratum"].unique()), list(range(10)))
        self.assertEqual(int(weak["pairs"].sum()), 1000)

    def test_economic_sensitivity_modeled_label(self) -> None:
        for key in ("economics_confirm", "economics_robust"):
            economics = self.results[key]
            self.assertTrue(
                (economics["cost_evidence"] == "REPLAYED_FEE_PLUS_MODELED_BID_AND_OPPORTUNITY").all()
            )
            positive = economics[economics["delta_p_win"] > 0]
            non_positive = economics[economics["delta_p_win"] <= 0]
            self.assertTrue(positive["break_even_prize_wei"].notna().all())
            self.assertTrue(non_positive["break_even_prize_wei"].isna().all())

    def test_batch_acceptance(self) -> None:
        coverage = self.results["coverage"].set_index("dataset")
        confirm = coverage.loc["CONFIRMATORY_HOLDOUT"]
        self.assertEqual(confirm["observation_rows"], 24000)
        self.assertEqual(confirm["scenario_executions"], 6000)
        self.assertEqual(confirm["contexts"], 1000)
        robust = coverage.loc["PARTICIPANT_ROBUSTNESS"]
        self.assertEqual(robust["observation_rows"], 14400)
        self.assertEqual(robust["scenario_executions"], 3600)
        self.assertEqual(robust["contexts"], 200)
        self.assertTrue((self.results["audit"]["status"] == "PASS").all())


if __name__ == "__main__":
    unittest.main()
