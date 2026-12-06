# -*- coding: utf-8 -*-
"""对解析器的基本回归测试。

测试数据路径优先级：
1. 环境变量 ``TMEN_TEST_FILE``；
2. 默认相对路径 ``../results/gp5.tmen``（本仓库位于实验目录内时的示例文件）。

若找不到测试数据，则跳过（unittest.skip），不视为失败。
"""
import os
import unittest

from tmen_parser import parse_tmen


def _find_test_file() -> str | None:
    env = os.environ.get("TMEN_TEST_FILE")
    if env and os.path.isfile(env):
        return env
    default = os.path.join(os.path.dirname(__file__), "..", "..", "results", "gp5.tmen")
    default = os.path.normpath(default)
    if os.path.isfile(default):
        return default
    return None


_TEST_FILE = _find_test_file()


@unittest.skipUnless(_TEST_FILE, "未找到 .tmen 测试数据（可用 TMEN_TEST_FILE 指定）")
class TestParseTMEN(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmen = parse_tmen(_TEST_FILE)

    def test_sample_count(self):
        self.assertGreater(self.tmen.sample_count, 0)

    def test_sampling_rate(self):
        self.assertGreater(self.tmen.sampling_rate, 0)

    def test_channel_present(self):
        self.assertGreaterEqual(len(self.tmen.channels), 1)

    def test_float32_range(self):
        for ch in self.tmen.channels:
            # 血压信号应落在合理物理范围（此处仅做宽松校验）
            self.assertLess(ch.max, 1e6)
            self.assertGreater(ch.min, -1e6)

    def test_duration_consistency(self):
        if self.tmen.sampling_rate:
            expected = self.tmen.sample_count / self.tmen.sampling_rate
            self.assertAlmostEqual(self.tmen.duration, expected, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
