"""2026-12-06 Sol/Sonnet 条带与线尾 TTL 回放的定向测试。"""
from datetime import date
import unittest

import watchlist_band as W
import fetch_model_data as F


class BandThreshold(unittest.TestCase):
    def model(self, creator, name, dist):
        return {"creator": creator, "name": name, "dist_front": dist}

    def test_widest_same_tier_sol_sonnet_gap(self):
        models = [
            self.model("OpenAI", "GPT-6.2 Sol (max)", 0.0),
            self.model("OpenAI", "GPT-6.2 Sol (low)", 0.0),
            self.model("Anthropic", "Claude Sonnet 5.5 (max)", 0.15),
            self.model("Anthropic", "Claude Sonnet 5.5 (low)", 0.21),
        ]
        threshold, pairs = W.band_threshold(models)
        self.assertAlmostEqual(threshold, 0.21)
        self.assertEqual(len(pairs), 2)

    def test_no_common_tier_falls_back_to_widest_pair(self):
        models = [
            self.model("OpenAI", "GPT-6.2 Sol (max)", 0.0),
            self.model("Anthropic", "Claude Sonnet 5.5 (xhigh)", 0.3),
        ]
        threshold, pairs = W.band_threshold(models)
        self.assertAlmostEqual(threshold, 0.3)
        self.assertEqual(pairs, [])


class PlottedOnly(unittest.TestCase):
    def test_prepare_drops_unplotted_models(self):
        raw = [
            {"name": "Shown", "creator": "Acme", "index": 30, "apt_usd": 1.0, "tok_s": 100},
            {"name": "Hidden", "creator": "Beta", "index": 31, "apt_usd": None},
        ]
        day = W._prepare(raw, "2026-12-15")
        self.assertEqual([m["name"] for m in day.models], ["Shown"])


class LineCover(unittest.TestCase):
    def test_interior_expired_survives_while_worse_valid(self):
        today = date(2026, 12, 9)
        trial = {
            "Xiaomi": {"best_rank": 61, "expires": date(2026, 12, 9)},
            "Joy": {"best_rank": 68, "expires": date(2026, 12, 18)},
        }
        active, line = W._line_cover(trial, 56, today)
        self.assertEqual(line, 68)
        self.assertIn("Xiaomi", active)

    def test_line_tail_pops_and_cascades(self):
        today = date(2026, 12, 18)
        trial = {
            "Xiaomi": {"best_rank": 61, "expires": date(2026, 12, 9)},
            "Joy": {"best_rank": 68, "expires": date(2026, 12, 18)},
            "Thinking": {"best_rank": 57, "expires": date(2026, 12, 18)},
            "Baidu": {"best_rank": 57, "expires": date(2026, 12, 28)},
        }
        active, line = W._line_cover(trial, 56, today)
        self.assertEqual(line, 57)
        self.assertEqual(sorted(active), ["Baidu"])


if __name__ == "__main__":
    unittest.main()


class WatchlistTransition(unittest.TestCase):
    def rows(self):
        return [
            {"name": "Mistral Large 4", "creator": "Mistral"},
            {"name": "Baidu ERNIE", "creator": "Baidu"},
            {"name": "JoyAI-VL", "creator": "Joy Future Academy"},
        ]

    def test_pause_inactive_restore_active_and_keep_pinned(self):
        cfg = {
            "keyword_include": ["mistral", "baidu"],
            "keyword_dormant": ["joyai"],
            "keyword_include_pinned": ["mistral"],
        }
        plan = F.plan_watchlist_transition(
            cfg, self.rows(), {"Baidu", "Joy Future Academy"})
        self.assertEqual(plan["paused"], [])
        self.assertIn("joyai", plan["include"])
        self.assertNotIn("joyai", plan["dormant"])

        cfg["keyword_include_pinned"] = []
        plan = F.plan_watchlist_transition(
            cfg, self.rows(), {"Baidu", "Joy Future Academy"})
        self.assertEqual(plan["paused"], ["mistral"])
        self.assertIn("mistral", plan["dormant"])
        self.assertIn("joyai", plan["include"])


if __name__ == "__main__":
    unittest.main()
