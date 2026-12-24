"""真实开源工程测试案例（>3 个）：全部吃真实 .eprj3，零预设假结果。"""
from __future__ import annotations

import glob
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from panelguard import default_engine
from panelguard.eprj3 import load_project
from benchmarks.run_benchmark import find_projects, evaluate

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _by_name(name: str):
    for p in find_projects():
        if os.path.basename(p) == name:
            return p
    raise FileNotFoundError(name)


class TestRealOpenSourceProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = default_engine()
        cls.gps = load_project(_by_name("nrf52840 gps tracker.eprj3"))
        cls.gps_res = cls.engine.run(cls.gps)

    def test_1_index_distinguishes_design_docs_from_embedded_libs(self):
        """真实工程有 2 PCB / 5 SCH_PAGE，250 个内嵌库文档不得误判为板卡。"""
        self.assertEqual(len(self.gps.pcb_docs), 2)
        self.assertEqual(len(self.gps.sch_docs), 5)
        self.assertGreater(len(self.gps.documents), 200)
        self.assertEqual(len(self.gps_res["sch_pcb_consistency"].issues), 1)  # 仅 ANT 差异

    def test_2_padnet_full_pin_coverage_no_fake_duplicates(self):
        """PAD_NET 精确关联：48/48 元件有引脚，无 44 个重复位号误报。"""
        comps = self.gps.pcb_components
        self.assertEqual(len(comps), 48)
        self.assertEqual(sum(1 for c in comps if c.pads), 48)
        self.assertEqual(sum(len(c.pads) for c in comps), 250)
        codes = [i.code for i in self.gps_res["sch_pcb_consistency"].issues]
        self.assertNotIn("DUPLICATE_REFDES_ON_BOARD", codes)

    def test_3_sch_attr_merge_board_isolated_lcsc_coverage(self):
        """按板隔离合并原理图属性后真实 LCSC 覆盖 33/48 (0.6875)，不跨板串味。"""
        b = self.gps_res["bom_readiness"].metrics
        self.assertEqual(b["with_lcsc"], 33)
        self.assertEqual(b["unidentified"], 12)
        self.assertAlmostEqual(b["lcsc_coverage"], 0.6875, places=4)
        self.assertEqual(b["with_lcsc_with_author_bom"], 34)

    def test_4_real_net_issues_match_author_readme(self):
        """单脚网络 BUSY/IRQ/RXEN 与作者 README『未使用/预留』一致，异常 $ 网络被检出。"""
        issues = self.gps_res["net_integrity"].issues
        single = {n for i in issues if i.code == "SINGLE_PAD_NET" for n in i.detail["nets"]}
        abnormal = {n for i in issues if i.code == "ABNORMAL_NET_NAME" for n in i.detail["nets"]}
        self.assertTrue({"BUSY", "IRQ", "RXEN"}.issubset(single))
        self.assertEqual(abnormal, {"$1N427", "$1N7062"})

    def test_5_unrouted_and_empty_pcb_projects_scored_honestly(self):
        """纯原理图与空 PCB 工程不得虚报可下单。"""
        p1 = load_project(_by_name("case1_power_regulator.eprj3"))
        r1 = self.engine.run(p1)
        self.assertEqual(len(p1.pcb_docs), 0)
        self.assertEqual(r1["replication_report"].metrics["replication_score"], 20)
        p5 = load_project(_by_name("case5_power_amp_adc.eprj3"))
        r5 = self.engine.run(p5)
        self.assertEqual(len(p5.pcb_components), 0)
        self.assertEqual(r5["replication_report"].metrics["replication_score"], 45)

    def test_6_full_ground_truth_benchmark(self):
        """11 个真实工程、64 条人工核验真值断言全部命中。"""
        with open(os.path.join(ROOT, "benchmarks", "ground_truth.json"), encoding="utf-8") as f:
            gt = json.load(f)
        paths = find_projects()
        self.assertEqual(len(paths), 11)
        total = hit = 0
        for path in paths:
            proj = load_project(path)
            res = self.engine.run(proj)
            checks = evaluate(gt["projects"][proj.name]["ground_truth"], proj, res)
            total += len(checks)
            hit += sum(1 for c in checks.values() if c["ok"])
        self.assertEqual((hit, total), (64, 64))


if __name__ == "__main__":
    unittest.main()
