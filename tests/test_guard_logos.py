"""AA 给 logo 文件名带缓存指纹（"kimi.svg?dpl=dpl_xxx"），落盘必须剥掉。

指纹进了文件名，取色扫描 glob("*.svg") 一个都不匹配 → 厂商色整轮退到按名生成
（公开站颜色漂移实测根因），站点镜像与"上次裁剪失败自愈"也全部失灵。
"""
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import fetch_model_data as F


def logo_env():
    """替换两个 logo 目录到临时目录；返回 (stack, tmpdir) —— 测试体里再叠其他 patch。"""
    td = tempfile.TemporaryDirectory()
    stack = ExitStack()
    stack.callback(td.cleanup)
    data = Path(td.name) / "data"
    stack.enter_context(patch.object(F, "LOGOS_DIR", data / "logos"))
    stack.enter_context(patch.object(F, "RAW_DIR", data / "logos_raw"))
    return stack, td


class GuardLogos(unittest.TestCase):
    def test_落盘剥掉query_取色扫描能匹配(self):
        stack, _ = logo_env()
        with stack:
            rows = [{"logo": "/img/logos/kimi.svg?dpl=dpl_abc123"},
                    {"logo": "/img/logos/openai.svg"}]
            with patch.object(F, "fetch", lambda url, **k: b"<svg/>"), \
                 patch.object(F, "_cropped", lambda raw: None):
                F.guard_logos(rows, True)
            names = sorted(p.name for p in F.LOGOS_DIR.iterdir())
            self.assertEqual(names, ["kimi.svg", "openai.svg"],
                             f"落盘文件名不该带缓存指纹：{names}")
            self.assertEqual(rows[0]["logo_local"], "logos/kimi.svg")

    def test_指纹换了不重复下载(self):
        """指纹只该影响 URL，不该影响"原件在不在"的判断：同一 logo 换指纹后
        不该再发一次下载（下一轮 dpl 必变，照旧下载会让缓存与自愈全失灵）。"""
        stack, _ = logo_env()
        with stack:
            calls = []
            rows = [{"logo": "/img/logos/kimi.svg?dpl=dpl_abc123"}]

            def fake_fetch(url, **k):
                calls.append(url)
                return b"<svg v1/>"

            with patch.object(F, "fetch", fake_fetch), \
                 patch.object(F, "_cropped", lambda raw: None):
                F.guard_logos(rows, True)
                rows[0]["logo"] = "/img/logos/kimi.svg?dpl=dpl_NEXT456"
                F.guard_logos(rows, True)
            self.assertEqual(calls, ["https://artificialanalysis.ai/img/logos/kimi.svg?dpl=dpl_abc123"],
                             f"指纹变化不该触发重新下载：{calls}")
            self.assertEqual(rows[0]["logo_local"], "logos/kimi.svg")

    def test_下载失败该行不logo(self):
        stack, _ = logo_env()
        with stack:
            rows = [{"logo": "/img/logos/kimi.svg?dpl=dpl_abc123"}]

            def boom(url, **k):
                raise OSError("net down")

            with patch.object(F, "fetch", boom):
                F.guard_logos(rows, True)
            self.assertEqual(rows[0]["logo_local"], "")


if __name__ == "__main__":
    unittest.main()
