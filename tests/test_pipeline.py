"""可运行测试案例（>3 个）：覆盖官方 V3 真实格式解析、最终一致性、全部能力与修复闭环。

所有工程样例均为经 `lceda-pro format validate` 校验 0 error 的真实 .eprj3 文件夹工程。
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from panelguard import default_engine, build_project
from panelguard.eprj3 import load_eprj3, parse_source
from fixtures.make_fixtures import doc_source, _component, _pad, _net, _board_rows

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(os.path.dirname(HERE), "fixtures")
MIXED = os.path.join(FIX, "panel_mixed.eprj3")
CLEAN = os.path.join(FIX, "single_clean.eprj3")


def _real_src(prims):
    return doc_source("PCB", "aa00000000000001", "bb00000000000001", prims)


class TestV3Parser(unittest.TestCase):
    def test_real_attr_designator_and_pad(self):
        """真实格式：位号在 ATTR(parentId + key=Designator)，PAD 有 netName/num。"""
        prims = _board_rows("aa00000000000001", "Demo")
        prims += _component("comp1", "R1", "10k", "C25804", "0603")
        prims += [_pad("pad1", "1", "GND", 100, 100)]
        src = _real_src(prims)
        docs = parse_source(src)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].doc_type, "PCB")
        proj = build_project(docs)
        self.assertEqual(len(proj.components), 1)
        self.assertEqual(proj.components[0].designator, "R1")
        self.assertEqual(proj.components[0].supplier_part, "C25804")
        # 真实 V3 格式中 PAD 行不带 componentRef，网络归属由 netName / PAD_NET 表达
        self.assertIn("GND", proj.nets)
        self.assertEqual(proj.nets["GND"].member_pads[0][1].split(":")[1], "1")

    def test_final_consistency_keeps_higher_ticket(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"aa00000000000001","client":"c1"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":2}||{"value":"1k"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":5}||{"value":"10k"}|\n'
        )
        docs = parse_source(src)
        self.assertEqual(docs[0].primitives[0].attrs["value"], "10k")

    def test_final_consistency_tie_keeps_smaller_client(self):
        """官方规则：ticket 相同时文档头 client 小者胜。"""
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"b"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||{"value":"from-b"}|\n'
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"a"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||{"value":"from-a"}|\n'
        )
        docs = parse_source(src)
        self.assertEqual(docs[0].primitives[0].attrs["value"], "from-a")

    def test_atomic_delete_empty_inner(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"aa00000000000001","client":"c1"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":2}||{"value":"1k"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||""|\n'
        )
        docs = parse_source(src)
        self.assertEqual(len(docs[0].primitives), 0)

    def test_keyed_net_id_and_diff_pair(self):
        src = _real_src([_board_rows("a1", "D")[0], _net("USB_D+", "USB_D-")])
        proj = build_project(parse_source(src))
        self.assertTrue(proj.nets["USB_D+"].diff_pair)


class TestPanelMixedProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = load_eprj3(MIXED)
        cls.proj = build_project(cls.docs, "panel_mixed.eprj3")
        cls.results = default_engine().run(cls.proj)

    def test_real_eprj3_folder_loaded(self):
        self.assertEqual(len(self.docs), 3)  # BoardA, BoardB, Panel_2x1
        self.assertEqual(len(self.proj.components), 4)
        self.assertEqual(len(self.proj.nets), 3)  # GND, +3V3, USB_D+_$4IFO

    def test_refdes_detects_duplicates_and_remaps_to_zero(self):
        r = self.results["refdes"]
        self.assertEqual(r.metrics["duplicate_designators"], 2)  # C1, R1
        self.assertEqual(r.metrics["remaining_conflicts"], 0)
        self.assertTrue(r.passed)
        self.assertIn("refdes_mapping.csv", r.artifacts)

    def test_bom_merges_and_flags_missing_part(self):
        r = self.results["bom"]
        self.assertEqual(r.metrics["missing_supplier_part"], 1)
        self.assertFalse(r.passed)
        self.assertIn("merged_bom.csv", r.artifacts)

    def test_ratlines_denoise(self):
        r = self.results["ratlines"]
        self.assertGreaterEqual(r.metrics["cross_board_merged_nets"], 2)  # GND, +3V3
        self.assertGreater(r.metrics["estimated_fake_ratlines"], 0)
        self.assertIn("fake_ratlines.csv", r.artifacts)

    def test_diffpair_and_inner_plane_conflicts(self):
        codes = {i.code for i in self.results["diffpair"].issues}
        self.assertIn("ABNORMAL_DIFF_NAME", codes)
        self.assertIn("INNER_PLANE_MISSING", codes)

    def test_preflight_blocks(self):
        r = self.results["preflight"]
        self.assertFalse(r.passed)
        self.assertGreater(r.metrics["blocking_errors"], 0)


class TestRepairCycle(unittest.TestCase):
    def test_fix_resolves_refdes_and_raises_score(self):
        from panelguard.checks.repair import repair_cycle
        proj = build_project(load_eprj3(MIXED), "panel_mixed.eprj3")
        cycle = repair_cycle(proj, default_engine())
        self.assertEqual(cycle["results"]["refdes"].metrics["remaining_conflicts"], 0)
        self.assertGreater(cycle["score_after"], cycle["score_before"])


class TestCleanProject(unittest.TestCase):
    def test_clean_project_passes_all(self):
        proj = build_project(load_eprj3(CLEAN), "single_clean.eprj3")
        results = default_engine().run(proj)
        for name, r in results.items():
            self.assertTrue(r.passed, msg=f"{name} failed: {r.issues}")
        self.assertTrue(default_engine().summary(results)["orderable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
