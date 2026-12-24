"""适配性回归：11 个真实工程 × 新手指南 × 一键入口。

这里的断言不针对某一个工程硬编码，而是验证「换任何工程都不崩、不串、不误导」。
"""
from __future__ import annotations

import json
import os
import re
import unittest

from panelguard import default_engine
from panelguard.eprj3 import load_project
from panelguard.newbie import _doc_texts
from panelguard.quickstart import find_projects
from benchmarks.run_benchmark import find_projects as find_benchmarks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestAdaptability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = sorted(find_benchmarks())
        cls.engine = default_engine()
        cls.runs = {}
        for p in cls.paths:
            proj = load_project(p)
            cls.runs[os.path.basename(p)] = (proj, cls.engine.run(proj))

    def test_1_all_real_projects_generate_guide_without_crash(self):
        """11 个真实工程全部生成新手指南，且不含误导性「可直接下单」措辞。"""
        self.assertEqual(len(self.runs), 11)
        for name, (proj, results) in self.runs.items():
            guide = results["replication_report"].artifacts.get("复刻指南.html", "")
            self.assertIn("<!DOCTYPE html>", guide, name)
            self.assertIn("#嘉立创EDA AI生态热身赛", guide, name)
            for phrase in ("可直接下单", "直接拿", "按板下单"):
                self.assertNotIn(phrase, guide, f"{name} 含误导措辞 {phrase}")

    def test_2_no_cross_project_document_leak(self):
        """清平调多工程集合的仓库总 README 不得串到单个工程指南里。"""
        for name, (proj, results) in self.runs.items():
            if name.startswith("case") or name in ("BREATH-555.eprj3", "rc_filter_demo.eprj3"):
                self.assertEqual([n for n, _ in _doc_texts(proj)], [], name)
                guide = results["replication_report"].artifacts["复刻指南.html"]
                self.assertNotIn("qingpingdiao/README.md", guide, name)
                if proj.pcb_components:
                    self.assertIn("工程附近未发现作者写的装配说明", guide, name)

    def test_3_no_parts_projects_honestly_refuse_to_make_bom(self):
        """纯原理图 / 无器件 PCB 工程明确拒绝编造采购表，而不是给空表。"""
        for name, (proj, results) in self.runs.items():
            guide = results["replication_report"].artifacts["复刻指南.html"]
            if not proj.pcb_components:
                self.assertIn("不会为这种工程编造 BOM 或打样参数", guide, name)
                self.assertNotIn("<tr class=", guide, name)
            else:
                self.assertIn("推荐先做：", guide, name)
                self.assertIn("<tr class=", guide, name)

    def test_4_copper_layers_match_author_readme(self):
        """铜层数按实际走线/铺铜层 ID 统计：GPS Tracker v1 与 v2.1 均为 2 层。"""
        name = "nrf52840 gps tracker.eprj3"
        fab = json.loads(self.runs[name][1]["fabrication_profile"].artifacts["fabrication_profile.json"])
        self.assertEqual(len(fab), 2)
        for board, data in fab.items():
            self.assertEqual(data["layer_count"], 2, board)
            self.assertEqual(data["layers"], ["1", "2"], board)

    def test_5_zero_lcsc_project_states_fully_unidentified(self):
        """整份工程都没有 C 号时，明确说明全部器件需自行选型。"""
        name = "BREATH-555.eprj3"
        guide = self.runs[name][1]["replication_report"].artifacts["复刻指南.html"]
        self.assertIn("本工程没有记录任何候选立创 C 号", guide)
        self.assertIn("全部 28 项都需要自行选型", guide)

    def test_6_quickstart_finds_project_from_downloaded_archive_layout(self):
        """新手解压 zip 后，一键入口能自动递归找到 .eprj3。"""
        gps = next(p for p in self.paths if p.endswith("nrf52840 gps tracker.eprj3"))
        archive_root = os.path.abspath(os.path.join(gps, "..", "..", "..", "..", ".."))
        found = find_projects(archive_root)
        self.assertTrue(any(os.path.basename(p) == "nrf52840 gps tracker.eprj3" for p in found))

    def test_7_one_click_launcher_exists(self):
        """Windows 双击入口与 macOS/Linux 入口均随仓库交付。"""
        for f in ("一键体检.bat", "start_here.sh", "panelguard/quickstart.py"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, f)), f)


if __name__ == "__main__":
    unittest.main()
