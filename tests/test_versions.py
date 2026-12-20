"""评测版本口径的唯一判断：same / minor / major / unknown 与四类策略。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch_model_data as F
import render_scatter_svg as R
import versions


class VersionRelation(unittest.TestCase):
    def test_relation_table(self):
        cases = [
            ("5.0.2", "5.0.2", versions.SAME),
            ("v5.0.2", "5.0.2", versions.SAME),
            ("5.0.1", "5.0.2", versions.MINOR),
            ("5.0", "5.0.1", versions.MINOR),
            ("4.3.2", "5.0.1", versions.MAJOR),
            ("6", "5.0.1", versions.MAJOR),
            (None, None, versions.SAME),
            (None, "5.0.1", versions.UNKNOWN),
            ("", "5.0.1", versions.UNKNOWN),
        ]
        for a, b, want in cases:
            self.assertEqual(versions.relation(a, b), want, (a, b))

    def test_跨中段不是小版本_20261220口径(self):
        """5.0.2→5.1 评分标准整体跳档（实测中位 -3 分），必须按 major 隔离。"""
        self.assertEqual(versions.relation("5.0.2", "5.1"), versions.MAJOR)
        self.assertEqual(versions.relation("5.0", "5.1"), versions.MAJOR)
        self.assertFalse(versions.carry_compatible("5.0.2", "5.1"))
        self.assertFalse(versions.diff_compatible("5.0.2", "5.1"))
        self.assertFalse(versions.history_compatible("5.0.2", "5.1"))
        self.assertTrue(versions.carry_compatible("5.0.1", "5.0.2"),
                        "修订内重测可比（实测中位 0 分）：影子仍要跟到 5.0.2")

    def test_policy_predicates(self):
        self.assertTrue(versions.carry_compatible("5.0.1", "5.0.2"))
        self.assertFalse(versions.carry_compatible("4.9", "5.0"))
        self.assertTrue(versions.same("v1", "1"), "Progress 的 v1 与 1 是同一代")
        self.assertFalse(versions.same("5.0.1", "5.0.2"))
        self.assertTrue(versions.diff_compatible(None, None), "老数据两侧都空按同一代")
        self.assertFalse(versions.diff_compatible(None, "5.0"))
        self.assertTrue(versions.history_compatible("5.0.1", "5.0.2"))

    def test_version_change_summary_reports_major_relation(self):
        old = {"A": {"name": "A", "index": 45, "evaluation_version": "4.0"}}
        new = [{"name": "A", "index": 50, "evaluation_version": "5.0"}]
        out = F.version_change_summary(old, new)
        self.assertEqual(out["relation"], versions.MAJOR)
        self.assertEqual((out["from"], out["to"]), ("4.0", "5.0"))


class HistoryComparison(unittest.TestCase):
    def _points(self, prefix, version, offset, carry=None):
        return [{"s": f"{prefix} 5", "iv": version, "t": tier,
                 "y": 30 + offset, "x": 2.0, "v": 100,
                 **({"carry": carry} if carry else {})}
                for tier in ("low", "medium")]

    def test_minor_version_pairs_and_names_both_versions(self):
        old = self._points("Acme", "5.0.1", 0, carry="2026-11-17")
        new = self._points("Acme", "5.0.2", 3)
        lines = R.history_comparison(old, new)
        self.assertIn("同档变化中位", lines[1])
        self.assertIn("评测 5.0.1 → 5.0.2", lines[1])
        self.assertTrue(any(line.startswith("智能指数") for line in lines),
                        "同额档位必须给出跨小版本的对比数字")

    def test_major_version_is_not_compared(self):
        old = self._points("Acme", "4.9", 0, carry="2026-11-17")
        new = self._points("Acme", "5.0.2", 3)
        lines = R.history_comparison(old, new)
        self.assertIn("跨大版本或版本未知", lines[1])
        self.assertFalse(any(line.startswith("智能指数") for line in lines))


if __name__ == "__main__":
    unittest.main()
