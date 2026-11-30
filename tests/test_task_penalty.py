"""Global score penalty calibration, balanced reference and explicit exclusions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_size as T
import fetch_model_data as F
import render_scatter_svg as R


def row(name, score, seconds, tier='high', family='a', speed=100, cost=1.0):
    return dict(name=name, family=family, index=score, task_s=seconds,
                task_est_s=None, tier=tier, tok_s=speed, apt_usd=cost)


def balanced_field():
    """一个明确的甜区：sweet 三项都不弱；max 很贵很慢，cheap 分太低。"""
    return [
        row('cheap', 20, 5, cost=0.05),
        row('sweet', 50, 30, cost=0.8),
        row('max-expensive', 65, 120, cost=20.0),
        row('mid', 45, 40, cost=1.2, family='b'),
    ]


class GlobalPenalty(unittest.TestCase):
    def test_nonreason_is_excluded_before_anchor_selection(self):
        rows = [row('low', 25, 10, 'low'), row('high', 50, 100, 'high')]
        baseline = T.fit_task_size_penalty(rows)
        # The outlier stays inside the existing time domain, but has the highest score.
        result = T.fit_task_size_penalty(rows + [row('off', 99, 50, 'non-reasoning')])
        self.assertAlmostEqual(result['lambda'], baseline['lambda'])
        self.assertEqual(result['excluded_non_reasoning'], 1)
        self.assertEqual(result['points'], 2)
        self.assertEqual(result['global_max_index'], 99)
        # 参考点不按档位过滤：三项齐全的 off 也可以是甜区。
        self.assertEqual(result['reference_index'], 99)
        self.assertEqual(result['reference_n'], 3)
        self.assertLess(T.size_factor(25, result), 1)
        self.assertLess(T.size_factor(50, result), 1)

    def test_none_excluded_but_minimal_and_low_retained(self):
        for tier in ('none', 'non-reasoning', 'non reasoning with fallback'):
            self.assertTrue(T.is_no_reasoning_tier(tier))
        for tier in ('minimal', 'min', 'low', '', 'high'):
            self.assertFalse(T.is_no_reasoning_tier(tier))
        result = T.fit_task_size_penalty([
            row('minimal', 25, 10, 'minimal'), row('high', 50, 100),
            row('none', 80, 50, 'none')])
        self.assertGreater(result['lambda'], 0)
        self.assertEqual(result['points'], 2)

    def test_single_global_factor_and_order_independence(self):
        rows = [row('low', 25, 10, 'low', cost=0.1),
                row('mid', 50, 30, cost=1.0),
                row('high', 60, 100, cost=10.0),
                row('singleton', 25, 30, family='b')]
        result = T.fit_task_size_penalty(rows)
        reverse = T.fit_task_size_penalty(list(reversed(rows)))
        self.assertEqual(result, reverse)
        self.assertEqual(result['reference_name'], 'mid')
        self.assertEqual(result['reference_index'], 50)
        factor = T.size_factor(25, result)
        self.assertGreater(factor, 0)
        self.assertLess(factor, 1)
        self.assertEqual(T.size_factor(50, result), 1)
        self.assertEqual(T.size_factor(100, result), 1)
        self.assertAlmostEqual(factor, (25 / 50) ** result['lambda'])

    def test_reference_is_balanced_point_not_the_max(self):
        result = T.fit_task_size_penalty(balanced_field())
        self.assertEqual(result['reference_kind'], 'maximin')
        self.assertEqual(result['reference_name'], 'sweet')
        self.assertEqual(result['reference_index'], 50)
        self.assertEqual(result['global_max_index'], 65)
        self.assertEqual(result['reference_n'], 4)
        pct = result['reference_percentiles']
        self.assertAlmostEqual(result['reference_balance'],
                               min(pct['index'], pct['cost'], pct['time']), places=3)

    def test_tps_weight_reduces_shrink_but_never_enlarges(self):
        block = T.fit_task_size_penalty(balanced_field())
        base = T.size_factor(35, block)
        boosted = T.size_factor(35, block, 1.5)
        self.assertAlmostEqual(base, boosted / 1.5)
        self.assertGreater(boosted, base)
        self.assertLessEqual(boosted, 1)
        self.assertEqual(T.size_factor(35, block, 1.0), base)
        self.assertEqual(T.size_factor(35, block, 99), T.size_factor(35, block, 1.5),
                         "TPS 权重按 tps_weight_cap 封顶")
        self.assertEqual(T.tps_weight(None), 1)
        self.assertEqual(T.tps_weight(.5), 1)
        self.assertEqual(T.tps_weight(1), 1.5)

    def test_task_size_penalty_publishes_tps_pct_and_weight(self):
        dists = (0.3, 0.2, 0.1, 0.0)
        models = [dict(name=f"M{i}", index=10 + i * 10, tok_s=speed,
                       time_per_task_s=30, tier='high', series_key=f"f{i}",
                       apt_usd=1, dist_front=dist)
                  for i, (speed, dist) in enumerate(zip((50, 100, 200, 400), dists))]
        block = F.task_size_penalty(models)
        by_speed = {m['tok_s']: m for m in models}
        self.assertEqual(block['tps_weight_cap'], .5)
        self.assertEqual(block['tps_pct_basis'], 'current measured × frontier proximity')
        self.assertEqual(block['front_scale'], .2)
        self.assertEqual(by_speed[50]['tps_weight'], 1)
        self.assertEqual(by_speed[100]['tps_weight'], 1)
        self.assertGreater(by_speed[200]['tps_weight'], 1)
        self.assertGreater(by_speed[400]['tps_weight'], by_speed[200]['tps_weight'])
        self.assertEqual(by_speed[400]['tps_pct'], 1)
        self.assertEqual(by_speed[400]['tps_reward'], 1,
                         "最前沿 + 最快拿满 TPS 奖励")

    def test_proximity_gates_same_tps_weight(self):
        models = [dict(name="near", index=30, tok_s=400, time_per_task_s=30,
                       tier='high', series_key="a", apt_usd=1, dist_front=0),
                  dict(name="far", index=30, tok_s=400, time_per_task_s=30,
                       tier='high', series_key="b", apt_usd=1, dist_front=.3),
                  dict(name="slow", index=10, tok_s=30, time_per_task_s=30,
                       tier='high', series_key="c", apt_usd=1, dist_front=0)]
        F.task_size_penalty(models)
        near, far, slow = models
        self.assertGreater(near['tps_weight'], far['tps_weight'],
                           "同样 TPS，离前沿近的权重更大")
        self.assertEqual(slow['tps_weight'], 1, "TPS 低于中位不拿保护")

    def test_apply_task_radii_uses_tps_weight(self):
        block = T.fit_task_size_penalty(balanced_field())
        pts = [dict(y=35, tp=30, tps_w=1.0), dict(y=35, tp=30, tps_w=1.5)]
        R.apply_task_radii(pts, block)
        self.assertGreater(pts[1]['r_task_pen'], pts[0]['r_task_pen'])

    def test_above_reference_marks_without_changing_area(self):
        block = T.fit_task_size_penalty(balanced_field())
        self.assertEqual(block['reference_index'], 50)
        self.assertTrue(T.above_reference(65, block))
        self.assertTrue(T.above_reference(51, block))
        self.assertFalse(T.above_reference(50, block), "甜区本身不算高于甜区")
        self.assertFalse(T.above_reference(49, block))
        self.assertEqual(T.size_factor(65, block), 1, "金环只是标记，面积仍按满尺寸")
        self.assertFalse(T.above_reference(65, {'lambda': 0, 'reference_index': 52})
                         and T.penalty_ready({'lambda': 0, 'reference_index': 52}))

    def test_apply_task_radii_marks_above_and_keeps_area(self):
        block = T.fit_task_size_penalty(balanced_field())
        pts = [dict(y=65, tp=30), dict(y=50, tp=30), dict(y=40, tp=30)]
        R.apply_task_radii(pts, block)
        self.assertTrue(pts[0]['above_sweet'])
        self.assertFalse(pts[1]['above_sweet'])
        self.assertFalse(pts[2]['above_sweet'])
        self.assertEqual(pts[0]['r_task_pen'], pts[0]['r_task'],
                         "甜区之上面积不放大，只加金环")
        self.assertLess(pts[2]['r_task_pen'], pts[2]['r_task'])

    def test_single_axis_outlier_does_not_move_reference(self):
        base = balanced_field()
        ref = T.fit_task_size_penalty(base)['reference_index']
        out = T.fit_task_size_penalty(base + [
            row('outlier', 200, 3600, cost=500.0, family='z')])
        self.assertEqual(out['reference_index'], ref,
                         "一个单轴离群点不该改变全图的参考点")

    def test_reference_requires_all_three_readings(self):
        rows = balanced_field() + [
            row('no-cost', 99, 10, cost=None),
            row('no-time', 98, None)]
        result = T.fit_task_size_penalty(rows)
        self.assertEqual(result['reference_n'], 4)
        self.assertEqual(result['reference_name'], 'sweet')

    def test_no_fit_and_invalid_inputs_do_not_shrink(self):
        for rows in ([], [row('one', 50, 100)],
                     [row('off', 25, 10, 'non-reasoning'), row('high', 50, 100)]):
            result = T.fit_task_size_penalty(rows)
            self.assertEqual(result['lambda'], 0)
            self.assertEqual(T.size_factor(25, result), 1)
        for value in (None, True, '25', float('nan'), 0, -1):
            self.assertEqual(T.size_factor(value, {'lambda': 2, 'global_max_index': 50}), 1)

    def test_old_payload_without_reference_falls_back_to_global_max(self):
        block = {'lambda': 2, 'global_max_index': 50}
        self.assertTrue(T.penalty_ready(block))
        self.assertEqual(T.reference_index(block), 50)
        self.assertAlmostEqual(T.size_factor(25, block), (25 / 50) ** 2)

    def test_penalized_radius_preserves_missing_and_never_enlarges(self):
        for seconds in (10, 30, 100):
            for factor in (0, .1, .5, 1):
                self.assertLessEqual(T.task_radius_penalized(seconds, 10, 100, factor),
                                     T.task_radius(seconds, 10, 100))
        self.assertEqual(T.task_radius_penalized(None, 10, 100, .1), T.R_MISSING)
        points = [dict(y=25, tp=10), dict(y=50, tp=100), dict(y=25, tp=None)]
        R.apply_task_radii(points, {'lambda': 2, 'global_max_index': 50})
        self.assertLess(points[0]['r_task_pen'], points[0]['r_task'])
        self.assertEqual(points[2]['r_task_pen'], T.R_MISSING)

    def test_fetch_only_fits_plotted_models(self):
        models = [dict(name=r['name'], index=r['index'], tok_s=r['tok_s'],
                       time_per_task_s=r['task_s'], tier=r['tier'], series_key=r['family'],
                       apt_usd=r['apt_usd']) for r in balanced_field()]
        expected = F.task_size_penalty(models)
        hidden = dict(models[0], name='hidden', apt_usd=None, index=99)
        self.assertEqual(expected, F.task_size_penalty(models + [hidden]))


if __name__ == '__main__':
    unittest.main()
