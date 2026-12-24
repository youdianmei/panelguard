"""多负载树、过孔载流、回流缝合与 DRC 门禁写回器的回归测试。"""
from __future__ import annotations

import json
import math
import os
import tempfile
import unittest

from panelguard.physics import (
    board_thickness_mil,
    parse_pour_rects,
    solve_network,
    via_delta_t_c,
    via_resistance_mohm,
)
from panelguard.remediation import build_strategies, max_safe_current
from panelguard.return_path import (
    analyze_return_paths,
    patch_stitching_vias,
    verify_return_writeback,
)
from panelguard.solver import (
    ipc2221_delta_t,
    load_board_geometry,
    patch_widths,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GPS = os.path.join(ROOT, "benchmarks", "data", "gps_tracker",
                   "hardware", "pcb", "nrf52840 gps tracker", "nrf52840 gps tracker.eprj3")
GPS_V1 = "6c5a30410389ff37"
CLI_EXE = r"C:\Program Files\lceda-pro\lceda-pro.exe"


class TestPhysicsFormulas(unittest.TestCase):
    def test_via_resistance_and_delta_t(self):
        r = via_resistance_mohm(12.0, 62.4, 1.0)
        self.assertGreater(r, 0.5)
        self.assertLess(r, 2.0)
        self.assertGreater(via_delta_t_c(1.0, 12.0), 0)
        self.assertGreater(via_delta_t_c(2.0, 12.0), via_delta_t_c(1.0, 12.0))
        self.assertLess(via_delta_t_c(1.0, 20.0), via_delta_t_c(1.0, 12.0))
        with self.assertRaises(ValueError):
            via_resistance_mohm(0, 62.4)

    def test_max_safe_current_inverse(self):
        w = 82.85
        i = max_safe_current(3.0, w, 1.378, 10.0, True)
        self.assertAlmostEqual(ipc2221_delta_t(i, w, 1.378, True), 10.0, places=6)

    def test_patch_widths_preserves_exact_eol(self):
        text = '{"type":"LINE","id":"a"}||{"width":20}|\r\n{"type":"LINE","id":"b"}||{"width":10}|'
        fixed, changed = patch_widths(text, {"a": 40.0})
        self.assertEqual(changed, ["a"])
        self.assertEqual(fixed.count("\r\n"), 1)
        self.assertFalse(fixed.endswith("\n"))
        self.assertIn('"width":40.0000', fixed)


@unittest.skipUnless(os.path.isfile(GPS), "需先运行 python benchmarks/fetch_benchmarks.py")
class TestRealBoardPhysics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.geo = load_board_geometry(GPS, GPS_V1)

    def test_1_layer_phys_and_pour_metadata(self):
        thick, assumed = board_thickness_mil(self.geo.doc)
        self.assertFalse(assumed)
        self.assertGreater(thick, 40)
        pour = parse_pour_rects(self.geo)
        self.assertEqual(pour.count, 4)
        self.assertIn(1, pour.reference_layers)
        self.assertIn(2, pour.reference_layers)

    def test_2_multi_load_tree_distribution(self):
        from panelguard.cli_bridge import probe_board
        probed = probe_board(GPS, GPS_V1, with_drc=False)
        pads = probed["pads"]
        r = solve_network(self.geo, "VBAT", 3.0, source="J1:1", cli_pads=pads)
        self.assertEqual(r.load_mode, "equal_split")
        self.assertEqual(len(r.sink_labels), 3)
        self.assertAlmostEqual(sum(r.sink_currents.values()), 3.0)
        self.assertGreater(r.max_delta_t_c, 10)
        self.assertEqual(r.bottleneck.current_a, 3.0)
        self.assertEqual(r.bottleneck.width_mil, 30.0)
        # 显式 load_map 与均分一致时结果相同
        lm = {k: 1.0 for k in r.sink_labels}
        r2 = solve_network(self.geo, "VBAT", 3.0, source="J1:1", cli_pads=pads, load_map=lm)
        self.assertEqual(r2.load_mode, "user_load_map")
        self.assertAlmostEqual(r2.max_delta_t_c, r.max_delta_t_c, places=6)
        with self.assertRaises(ValueError):
            solve_network(self.geo, "VBAT", 3.0, source="J1:1", cli_pads=pads,
                          load_map={"J1:1": 3.0})

    def test_3_return_path_analysis_and_writeback_shape(self):
        rp = analyze_return_paths(self.geo)
        self.assertEqual(rp["gnd_via_count"], 58)
        self.assertEqual(rp["layer_change_via_count"], 14)
        self.assertEqual(rp["missing_count"], 14)
        self.assertGreaterEqual(sum(bool(m["proposed_stitching_via"]) for m in rp["missing"]), 5)
        props = [m["proposed_stitching_via"] for m in rp["missing"]
                 if m["proposed_stitching_via"]][:3]
        with open(self.geo.source_path, encoding="utf-8", newline="") as f:
            text = f.read()
        fixed, added = patch_stitching_vias(text, props)
        self.assertEqual(len(added), 3)
        self.assertEqual(len({a["id"] for a in added}), 3)
        self.assertEqual(fixed.endswith("\n"), text.endswith("\n"))
        # 新记录插在已有 VIA 之间，而非文件末尾
        self.assertNotIn(f'{{"type":"VIA","ticket":99998,"id":"{added[-1]["id"]}"}}',
                         fixed.splitlines()[-1])
        self.assertEqual(len([l for l in fixed.splitlines() if l.startswith('{"type":"VIA"')]),
                         len([l for l in text.splitlines() if l.startswith('{"type":"VIA"')]) + 3)

    @unittest.skipUnless(os.path.isfile(CLI_EXE), "需安装嘉立创 EDA 专业版 CLI")
    def test_4_real_drc_gate_for_stitching_vias(self):
        rp = analyze_return_paths(self.geo)
        props = [m["proposed_stitching_via"] for m in rp["missing"]
                 if m["proposed_stitching_via"]][:3]
        with open(self.geo.source_path, encoding="utf-8", newline="") as f:
            text = f.read()
        fixed, added = patch_stitching_vias(text, props)
        tmp = tempfile.mkdtemp(prefix="panelguard_stitch_")
        try:
            dst = os.path.join(tmp, "stitch.epcb2")
            with open(dst, "w", encoding="utf-8", newline="") as f:
                f.write(fixed)
            res = verify_return_writeback(GPS, GPS_V1, dst)
            self.assertTrue(res["available"], res.get("error"))
            self.assertEqual(res["drc"]["state"], "passed")
            self.assertEqual(res["drc"]["totalCount"], 0)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_5_strategy_list_honesty(self):
        fixture = os.path.join(ROOT, "benchmarks", "fixtures", "gps_v1_vbat_3a.json")
        with open(fixture, encoding="utf-8") as f:
            payload = json.load(f)
        strategies = build_strategies(payload["writeback"], 10.0, 1.378, True)
        self.assertEqual(len(strategies), 3)
        self.assertTrue(strategies[0]["adoptable"])
        self.assertEqual(strategies[0]["drc_count"], 0)
        self.assertTrue(strategies[1]["adoptable"])
        self.assertFalse(strategies[2]["adoptable"])


if __name__ == "__main__":
    unittest.main()
