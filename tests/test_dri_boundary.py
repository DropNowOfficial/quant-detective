"""Unit tests for scripts/check_dri_boundary.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest


def _load_check_dri_boundary():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "check_dri_boundary.py"
    spec = importlib.util.spec_from_file_location("check_dri_boundary", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_dri_boundary = _load_check_dri_boundary()


class DriBoundaryTest(unittest.TestCase):
    def test_risk_dri_allows_us_watch_and_rejects_slack_plumbing_or_transport(self):
        ok = check_dri_boundary.check_dri_paths(
            "Risk",
            ["market_data/us_watch.py", "tests/test_us_watch_gates.py", "docs/deep-research-and-workflow.zh-CN.md"],
        )
        self.assertEqual(ok, [])

        bad = check_dri_boundary.check_dri_paths(
            "Risk",
            ["market_data/us_watch.py", "market_data/slack_alerts.py", "market_data/transport.py"],
        )
        self.assertEqual(bad, ["market_data/slack_alerts.py", "market_data/transport.py"])

    def test_alpha_dri_cannot_self_modify_signal_audit_or_live_watch(self):
        bad = check_dri_boundary.check_dri_paths(
            "Alpha",
            ["research_lab/factors.py", "market_data/signal_audit.py", "market_data/us_watch.py"],
        )
        self.assertEqual(bad, ["market_data/signal_audit.py", "market_data/us_watch.py"])

    def test_alert_plumbing_freeze_ratio(self):
        self.assertTrue(check_dri_boundary.check_alert_plumbing_freeze(0, 0))
        self.assertFalse(check_dri_boundary.check_alert_plumbing_freeze(10, 14))
        self.assertTrue(check_dri_boundary.check_alert_plumbing_freeze(10, 15))


if __name__ == "__main__":
    unittest.main()
