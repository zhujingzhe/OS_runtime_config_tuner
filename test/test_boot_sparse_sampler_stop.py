import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from kernel_tuner.strategies.boot_sparse import sampler_cli
from kernel_tuner.strategies.boot_sparse.sampler_evaluation import should_stop_sampling_run


class _FakeEvaluator:
    def get_capability_vector_with_repeats(self, **kwargs):
        return {"final_mean_vector": {"latency": 1.0}, "metrics_stats": {}}

    def close(self):
        return None


class _FakeSSH:
    def close(self):
        return None


class BootSparseSamplerStopTests(unittest.TestCase):
    def test_should_stop_sampling_run_on_reboot_timeout(self):
        self.assertTrue(
            should_stop_sampling_run(
                "reboot_retry_exhausted: target did not come back after 6 attempts"
            )
        )

    def test_main_stops_after_dangerous_reboot_failure(self):
        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as tmpdir:
            tmp_path = Path(tmpdir)
            space_file = tmp_path / "space.json"
            baseline_file = tmp_path / "baseline.json"
            history_file = tmp_path / "history.json"
            dangerous_file = tmp_path / "dangerous.json"
            fatal_file = tmp_path / "fatal.json"

            space_file.write_text("[]", encoding="utf-8")
            baseline_file.write_text("{}", encoding="utf-8")

            sampled = [
                ({"param_a": "1"}, {"trial": 1}),
                ({"param_b": "2"}, {"trial": 2}),
                ({"param_c": "3"}, {"trial": 3}),
            ]
            apply_outcomes = [
                None,
                TimeoutError(
                    "reboot_retry_exhausted: target did not come back after 6 attempts "
                    "(interval=10s, waited~60s)"
                ),
            ]

            class FakeGrubController:
                def __init__(self, ssh):
                    self.ssh = ssh

                def apply_via_grub_reboot(self, params):
                    outcome = apply_outcomes.pop(0)
                    if outcome is not None:
                        raise outcome

            argv = [
                "--trials",
                "5",
                "--no-warmup",
                "--space",
                str(space_file.relative_to(PROJECT_ROOT)),
                "--baseline-file",
                str(baseline_file.relative_to(PROJECT_ROOT)),
                "--history",
                str(history_file.relative_to(PROJECT_ROOT)),
                "--dangerous-combos",
                str(dangerous_file.relative_to(PROJECT_ROOT)),
                "--fatal-errors",
                str(fatal_file.relative_to(PROJECT_ROOT)),
            ]

            with mock.patch.object(sampler_cli, "load_sampling_value_blacklist", return_value={}), mock.patch.object(
                sampler_cli, "load_json_histories", return_value=[]
            ), mock.patch.object(sampler_cli, "build_param_usage_counts", return_value={}), mock.patch.object(
                sampler_cli, "load_boot_space", return_value=[{"name": "foo"}]
            ), mock.patch.object(
                sampler_cli, "filter_space", return_value=[{"name": "foo"}]
            ), mock.patch.object(
                sampler_cli, "_load_baseline_from_file", return_value=({}, {"overall": 0.0, "per_metric": {}})
            ), mock.patch.object(
                sampler_cli,
                "sparse_sample_candidate_with_trace",
                side_effect=lambda *args, **kwargs: sampled.pop(0),
            ), mock.patch.object(
                sampler_cli, "create_ssh", side_effect=lambda: _FakeSSH()
            ), mock.patch.object(
                sampler_cli, "GrubController", FakeGrubController
            ), mock.patch.object(
                sampler_cli, "build_evaluator", return_value=_FakeEvaluator()
            ), mock.patch.object(
                sampler_cli, "compute_score", return_value=1.0
            ):
                sampler_cli.main(argv)

            history_rows = json.loads(history_file.read_text(encoding="utf-8"))
            dangerous_rows = json.loads(dangerous_file.read_text(encoding="utf-8"))

            self.assertEqual(len(history_rows), 2)
            self.assertEqual(history_rows[0]["status"], "success")
            self.assertEqual(history_rows[1]["status"], "failed")
            self.assertIn("reboot_retry_exhausted", history_rows[1]["error"])
            self.assertEqual(len(dangerous_rows), 1)
            self.assertEqual(dangerous_rows[0]["trial"], 2)
            self.assertFalse(fatal_file.exists())


if __name__ == "__main__":
    unittest.main()
