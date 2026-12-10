"""2026-12-06 用户要求极深/极浅品牌色不再当标识色，并取第二个主题色。"""
import unittest

import vendor_colors as V


class VendorColors(unittest.TestCase):
    def palette(self, theme, colors):
        return {"acme": {
            "theme": theme,
            "colors": colors,
            "counts": {c: 1 for c in colors},
            "brand": "#64748B",
        }}

    def test_dark_theme_uses_second_brand_color(self):
        got = V.derive(["acme"], self.palette(
            "#161D26", ["#FFFFFF", "#161D26", "#FF6200"]))["acme"]
        self.assertEqual(got["color"], "#FF6200")
        self.assertEqual(got["source"], "svg+alt")

    def test_extreme_light_theme_is_rejected(self):
        got = V.derive(["acme"], self.palette(
            "#FFFDF5", ["#FFFDF5", "#3366CC"]))["acme"]
        self.assertEqual(got["color"], "#3366CC")

    def test_dark_only_logo_falls_back_to_generated(self):
        got = V.derive(["acme"], self.palette(
            "#161D26", ["#161D26"]))["acme"]
        self.assertEqual(got["source"], "generated")
        self.assertGreaterEqual(V.hsl(got["color"])[2], V.LUM_MIN)

    def test_usable_band_excludes_extremes(self):
        self.assertFalse(V.usable("#161D26"))
        self.assertFalse(V.usable("#FFFDF5"))
        self.assertTrue(V.usable("#FF6200"))


if __name__ == "__main__":
    unittest.main()
