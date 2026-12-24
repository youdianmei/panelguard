"""多板真实工程防错料测试：属性按板隔离、作者 BOM 补料、采购清单与评分封顶。"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from benchmarks.run_benchmark import find_projects
from panelguard import default_engine
from panelguard.cli import main
from panelguard.eprj3 import load_project


def _gps() -> str:
    for p in find_projects():
        if os.path.basename(p) == "nrf52840 gps tracker.eprj3":
            return p
    raise FileNotFoundError("请先运行 python benchmarks/fetch_benchmarks.py")


def _component(comps, board_hint, des):
    for c in comps:
        if c.designator == des and board_hint in c.board_id:
            return c
    raise AssertionError(f"not found: {board_hint} {des}")


class TestMultiBoardReplication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proj = load_project(_gps())
        cls.engine = default_engine()
        cls.results = cls.engine.run(cls.proj)
        cls.tmp = tempfile.TemporaryDirectory()
        with contextlib.redirect_stdout(io.StringIO()):
            main([_gps(), "-o", cls.tmp.name])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _csv(self, name):
        with open(os.path.join(self.tmp.name, name), encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_1_board_isolated_attributes_no_mislabelled_module(self):
        """v1 的 C2 是 nRF52840 核心板模块(26脚)，不得被 v2.1 的 10uF/C15850 污染。"""
        comps = self.proj.pcb_components
        # PCB1 = 6c5a3041, prototype = 6913e029
        v2_c2 = _component(comps, "6c5a3041", "C2")
        v1_c2 = _component(comps, "6913e029", "C2")
        self.assertEqual(v2_c2.value, "10uF")
        self.assertEqual(v2_c2.supplier_part, "C15850")
        self.assertEqual(v2_c2.footprint, "C0805")
        self.assertEqual(len(v2_c2.pads), 2)
        self.assertEqual(v1_c2.value, "")
        self.assertEqual(v1_c2.supplier_part, "")
        self.assertEqual(v1_c2.footprint, "PROMICRO NRF52840")
        self.assertEqual(len(v1_c2.pads), 26)

    def test_2_r5_divider_resistor_not_polluted(self):
        """v1 的 R5/R6 是 200k/300k 分压电阻，不得被 v2.1 的 1MΩ 覆盖。"""
        comps = self.proj.pcb_components
        self.assertEqual(_component(comps, "6c5a3041", "R5").supplier_part, "C22935")
        self.assertEqual(_component(comps, "6913e029", "R5").supplier_part, "")
        rows = self._csv("bom_replication.csv")
        v1_r5 = [r for r in rows if "prototype" in r["板"] and r["位号"] == "R5"][0]
        self.assertIn("200kΩ", v1_r5["作者型号"])
        self.assertIn("分压电阻", v1_r5["作者BOM描述"])
        self.assertNotIn("C22935", v1_r5["立创编号"])

    def test_3_multi_board_warnings_and_suspect_refdes(self):
        """输出多板防混料、同名位号冲突与模块占位位号告警。"""
        codes = {i.code for r in self.results.values() for i in r.issues}
        self.assertIn("MULTI_BOARD_DESIGN", codes)
        self.assertIn("CROSS_BOARD_SAME_DESIGNATOR", codes)
        self.assertIn("REFDES_FOOTPRINT_SUSPECT", codes)
        self.assertIn("AUTHOR_BOM_BOARD", codes)
        with open(os.path.join(self.tmp.name, "replication_report.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("多板工程 · 防混料提醒", md)

    def test_4_author_bom_supplies_selection_notes(self):
        """作者 BOM 的描述、型号、C 号与选型备注进入采购表与差异清单。"""
        rows = self._csv("bom_replication.csv")
        v1_c2 = [r for r in rows if "prototype" in r["板"] and r["位号"] == "C2"][0]
        self.assertIn("nRF52840 核心板模块", v1_c2["作者BOM描述"])
        self.assertIn("3.3V", v1_c2["作者备注"])
        v1_u11 = [r for r in rows if "prototype" in r["板"] and r["位号"] == "U11"][0]
        self.assertEqual(v1_u11["作者LCSC"], "C15134")
        self.assertEqual(v1_u11["采购状态"], "作者BOM记录C号(下单前核对在售/封装)")
        self.assertNotIn("可直接下单", v1_u11["采购状态"])
        diff = self._csv("author_bom_diff.csv")
        self.assertTrue(any(r["位号"] == "C2" and "核心板模块" in r["作者描述"] for r in diff))
        self.assertTrue(any(r["位号"] == "ANT1" and r["状态"] == "仅工程有" for r in diff))

    def test_5_lcsc_order_list_groups_by_board_and_cnumber(self):
        """按板 + C 号合并数量，复刻者可直接照单采购。"""
        rows = self._csv("lcsc_order_list.csv")
        v2_cap = [r for r in rows if r["板"] == "PCB1" and r["候选立创编号"] == "C15850"]
        self.assertEqual(len(v2_cap), 1)
        self.assertEqual(v2_cap[0]["板上数量"], "4")
        self.assertEqual(set(v2_cap[0]["位号"].split(", ")), {"C1", "C2", "C7", "C10"})
        self.assertIn("核对商城在售", v2_cap[0]["下单前必做"])
        v1_u11 = [r for r in rows if "prototype" in r["板"] and r["候选立创编号"] == "C15134"]
        self.assertEqual(len(v1_u11), 1)
        self.assertEqual(v1_u11[0]["来源"], "作者BOM")
        self.assertFalse(any("prototype" in r["板"] and r["候选立创编号"] == "C15850" for r in rows))

    def test_6_blocking_error_caps_score_below_60(self):
        """存在阻断级 error 时，评分封顶 59，不得显示「可直接复刻下单」。"""
        gps_score = self.results["replication_report"].metrics["replication_score"]
        self.assertGreaterEqual(gps_score, 60)  # GPS tracker 无阻断错误
        for name in ("case1_power_regulator.eprj3", "BREATH-555.eprj3", "rc_filter_demo.eprj3"):
            path = next(p for p in find_projects() if os.path.basename(p) == name)
            r = self.engine.run(load_project(path))
            rep = r["replication_report"].metrics
            self.assertLessEqual(rep["replication_score"], 59, name)
            self.assertIn("不建议直接复刻", rep["level"], name)

    def test_7_fabrication_profile_has_mm_units(self):
        """制造参数同时给出 mil 与 mm，避免复刻者手工换算。"""
        with open(os.path.join(self.tmp.name, "fabrication_profile.json"), encoding="utf-8") as f:
            data = json.load(f)
        for board in data.values():
            self.assertIn("min_track_width_mm", board)
            self.assertAlmostEqual(board["min_track_width_mil"] * 0.0254,
                                   board["min_track_width_mm"], places=4)
            for layer in board["stackup"]:
                self.assertIn("thickness_mm", layer)

    def test_8_null_placeholder_not_treated_as_lcsc(self):
        """日志/导出中的 'None'、'—' 占位符不得被当成真实立创编号。"""
        from panelguard.eprj3 import _clean_attr, NULL_TOKENS
        for v in ("None", "null", "—", "-", "N/A", "", None):
            self.assertEqual(_clean_attr(v), "")
        self.assertEqual(_clean_attr(" C15850 "), "C15850")


if __name__ == "__main__":
    unittest.main()
