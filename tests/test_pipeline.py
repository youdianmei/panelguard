"""至少 3 个可运行测试案例，覆盖 V3 解析、最终一致性、全部能力与端到端。"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from panelguard import default_engine, build_project
from panelguard.eprj3 import load_eprj3, parse_source
from fixtures.make_fixtures import make_panel_project, make_clean_project, doclines

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(os.path.dirname(HERE), "fixtures")


class TestV3Parser(unittest.TestCase):
    def test_parse_dochead_and_records(self):
        src = doclines("PCB", "aa00000000000001", "bb00000000000001", [
            ("COMPONENT", "c1", {"designator": "R1", "value": "1k", "supplierPart": "C1"}),
            ("PAD", "p1", {"component": "c1", "number": "1", "netName": "GND"}),
        ])
        docs = parse_source(src)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].doc_type, "PCB")
        proj = build_project(docs)
        self.assertEqual(len(proj.components), 1)
        self.assertEqual(proj.components[0].designator, "R1")
        self.assertEqual(len(proj.components[0].pads), 1)
        self.assertIn("GND", proj.nets)

    def test_final_consistency_keeps_higher_ticket(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"aa00000000000001","client":"c1"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":2}||{"designator":"R1","value":"1k"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":5}||{"designator":"R1","value":"10k"}|\n'
        )
        docs = parse_source(src)
        proj = build_project(docs)
        self.assertEqual(proj.components[0].value, "10k")

    def test_atomic_delete_empty_inner(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"aa00000000000001","client":"c1"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":2}||{"designator":"R1","value":"1k"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||\n'
        )
        docs = parse_source(src)
        self.assertEqual(len(docs[0].primitives), 0)


class TestPanelMixedProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = os.path.join(FIX, "panel_mixed.eprj3")
        with open(p, "wb") as f:
            f.write(make_panel_project())
        cls.docs = load_eprj3(p)
        cls.proj = build_project(cls.docs, "panel_mixed.eprj3")
        cls.results = default_engine().run(cls.proj)

    def test_real_eprj3_zip_loaded(self):
        self.assertEqual(len(self.docs), 2)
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
        r = self.results["diffpair"]
        codes = {i.code for i in r.issues}
        self.assertIn("ABNORMAL_DIFF_NAME", codes)
        self.assertIn("INNER_PLANE_MISSING", codes)

    def test_preflight_blocks(self):
        r = self.results["preflight"]
        self.assertFalse(r.passed)
        self.assertGreater(r.metrics["blocking_errors"], 0)


class TestRepairCycle(unittest.TestCase):
    def test_fix_resolves_refdes_and_raises_score(self):
        from panelguard.checks.repair import repair_cycle
        p = os.path.join(FIX, "panel_mixed.eprj3")
        with open(p, "wb") as f:
            f.write(make_panel_project())
        proj = build_project(load_eprj3(p), "panel_mixed.eprj3")
        cycle = repair_cycle(proj, default_engine())
        self.assertEqual(cycle["results"]["refdes"].metrics["remaining_conflicts"], 0)
        self.assertGreater(cycle["score_after"], cycle["score_before"])


class TestCleanProject(unittest.TestCase):
    def test_clean_project_passes_all(self):
        p = os.path.join(FIX, "single_clean.eprj3")
        with open(p, "wb") as f:
            f.write(make_clean_project())
        proj = build_project(load_eprj3(p), "single_clean.eprj3")
        results = default_engine().run(proj)
        for name, r in results.items():
            self.assertTrue(r.passed, msg=f"{name} failed: {r.issues}")
        self.assertTrue(default_engine().summary(results)["orderable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
