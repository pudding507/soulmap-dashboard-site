#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""红线页的四条口径 —— 喂假数据验,不连库。2026-12-21 新建。

  ① 只比已过完的整天
  ② 每行取最近一个完整日,对照此前 baseline_days 天(比率用合计相除)
  ③ 往不利方向超过门槛才标红;成本类是上涨不利
  ④ 比率类样本不够写「样本不足」;卡缺数据只影响自己那一行
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import render_redline as rl      # noqa: E402

RUN = "2026-12-10"
CFG = dict(rl.DEFAULTS)


def days(vals, **extra):
    """vals 从 12-02 起一天一个 (num, den)。"""
    return [dict(date=f"2026-12-{2 + i:02d}", n=n, d=d, **extra) for i, (n, d) in enumerate(vals)]


RATE = dict(id="x", zh="x", card="c", num="n", den="d", unit="pct", better="up")


class RedlineTest(unittest.TestCase):
    def test_only_complete_days(self):
        rows = days([(50, 100)] * 8) + [dict(date=RUN, n=1, d=100)]      # 当天半天数据
        r = rl.compute_row(RATE, {"c": rows}, RUN, CFG)
        self.assertEqual(r["day"], "2026-12-09")
        self.assertEqual(r["status"], "ok")

    def test_baseline_is_pooled(self):
        rows = days([(10, 100)] * 6 + [(90, 100), (50, 100)])
        r = rl.compute_row(RATE, {"c": rows}, RUN, CFG)
        self.assertEqual(r["base_days"], 7)
        self.assertAlmostEqual(r["base"], 150 / 700)

    def test_red_on_drop_only(self):
        down = rl.compute_row(RATE, {"c": days([(50, 100)] * 7 + [(30, 100)])}, RUN, CFG)
        up = rl.compute_row(RATE, {"c": days([(50, 100)] * 7 + [(80, 100)])}, RUN, CFG)
        self.assertEqual((down["status"], up["status"]), ("red", "ok"))

    def test_cost_red_on_rise(self):
        spec = dict(RATE, better="down", amount_ratio=True)
        r = rl.compute_row(spec, {"c": days([(50, 100)] * 7 + [(80, 100)])}, RUN, CFG)
        self.assertEqual(r["status"], "red")

    def test_thin_sample(self):
        r = rl.compute_row(RATE, {"c": days([(5, 10)] * 7 + [(0, 10)])}, RUN, CFG)
        self.assertEqual(r["status"], "thin")

    def test_den_once_ignores_where(self):
        rows = []
        for i in range(8):
            d = f"2026-12-{2 + i:02d}"
            rows += [dict(date=d, v="old", n=90, d=100), dict(date=d, v="new", n=10 + i, d=100)]
        spec = dict(RATE, where={"v": "new"}, den_once=True, better="none")
        r = rl.compute_row(spec, {"c": rows}, RUN, CFG)
        self.assertEqual((r["num"], r["den"], r["status"]), (17, 100, "info"))

    def test_missing_card_and_page_still_renders(self):
        cfg = dict(CFG, groups=[dict(title="g", rows=[RATE, dict(RATE, id="y", card="gone")])])
        groups = rl.compute({"c": days([(50, 100)] * 8)}, RUN, cfg)
        self.assertEqual([r["status"] for r in groups[0][1]], ["ok", "nodata"])
        self.assertIn("无数据", rl.render_html(groups, RUN, cfg))

    def test_shipped_config_is_valid(self):
        cfg = rl.load_config()
        ids = [r["id"] for g in cfg["groups"] for r in g["rows"]]
        self.assertEqual(len(ids), len(set(ids)))
        for g in cfg["groups"]:
            for r in g["rows"]:
                self.assertIn(r.get("better", "up"), ("up", "down", "none"))
                self.assertTrue({"id", "zh", "card", "num"} <= set(r))


if __name__ == "__main__":
    unittest.main()


class DashboardEmbedTest(unittest.TestCase):
    def test_broken_config_returns_empty_block(self):
        import tempfile
        old = rl.CONFIG_JSON
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("{ 写坏了")
        rl.CONFIG_JSON = Path(f.name)
        try:
            rl.load_config.__defaults__ = (rl.CONFIG_JSON,)
            self.assertEqual(rl.block_for_dashboard({"c": []}, RUN), "")
        finally:
            rl.CONFIG_JSON = old
            rl.load_config.__defaults__ = (old,)

    def test_block_is_scoped(self):
        cfg = dict(CFG, groups=[dict(title="g", rows=[RATE])])
        h = rl.block_html(rl.compute({"c": days([(50, 100)] * 8)}, RUN, cfg), RUN, cfg)
        self.assertTrue(h.startswith("<style>") and 'class="rl"' in h)
        self.assertNotIn("<html", h)
