"""板级载流温升确定性求解器测试（真实工程基准 + 物理公式 + CLI 门禁）。"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from panelguard.solver import (
    CurrentSpec,
    drc_guided_width,
    ipc2221_delta_t,
    ipc2221_min_width,
    load_board_geometry,
    max_safe_width,
    patch_widths,
    run_case,
    solve_path,
    validate_with_cli,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GPS = os.path.join(ROOT, "benchmarks", "data", "gps_tracker",
                   "hardware", "pcb", "nrf52840 gps tracker", "nrf52840 gps tracker.eprj3")
GPS_V1 = "6c5a30410389ff37"


@unittest.skipUnless(os.path.isfile(GPS), "需先运行 python benchmarks/fetch_benchmarks.py")
class TestThermalSolver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.geo = load_board_geometry(GPS, GPS_V1)

    def test_1_ipc2221_formula_and_inverse(self):
        dt = ipc2221_delta_t(1.0, 20.0, 1.378, True)
        self.assertGreater(dt, 0)
        self.assertLess(dt, 20)
        # 线宽越大温升越低；内层散热差于外层
        self.assertLess(ipc2221_delta_t(1.0, 40.0, 1.378, True), dt)
        self.assertGreater(ipc2221_delta_t(1.0, 20.0, 1.378, False), dt)
        w = ipc2221_min_width(1.0, 1.378, 10.0, True)
        self.assertAlmostEqual(ipc2221_delta_t(1.0, w, 1.378, True), 10.0, places=6)

    def test_2_real_board_power_paths(self):
        self.assertEqual(self.geo.copper_oz, 1.0)
        self.assertFalse(self.geo.copper_oz_assumed)
        self.assertGreater(len(self.geo.segments), 300)
        self.assertGreater(len(self.geo.vias), 50)
        for net, amps in (("VBAT", 1.0), ("3.3V_AON", 0.3), ("3.3V_SW", 1.0)):
            r = solve_path(self.geo, CurrentSpec(net, amps))
            self.assertGreater(len(r.segments), 0, net)
            self.assertGreater(r.total_resistance_mohm, 0, net)
            self.assertGreater(r.max_delta_t_c, 0, net)
            self.assertLess(r.max_delta_t_c, 40, net)
            self.assertEqual(r.bottleneck, max(r.segments, key=lambda s: s.delta_t_c))
            self.assertTrue(r.assumptions)

    def test_3_writeback_and_cli_gate(self):
        r = solve_path(self.geo, CurrentSpec("VBAT", 3.0))
        self.assertGreater(r.max_delta_t_c, r.target_delta_t_c)
        with open(self.geo.source_path, "r", encoding="utf-8", newline="") as f:
            original = f.read()
        fixes = {r.bottleneck.record_id: round(r.bottleneck.recommended_width_mil, 4)}
        fixed, changed = patch_widths(original, fixes)
        self.assertEqual(changed, [r.bottleneck.record_id])
        # 只有一条 LINE 的 width 字段改变，其余行逐字节一致
        a, b = original.splitlines(), fixed.splitlines()
        self.assertEqual(len(a), len(b))
        diffs = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        self.assertEqual(len(diffs), 1)
        self.assertIn(f'"width":{fixes[r.bottleneck.record_id]:.4f}', b[diffs[0]])
        if validate_with_cli(self.geo.source_path).get("available"):
            tmp = tempfile.mkdtemp(prefix="panelguard_solver_")
            try:
                dst = os.path.join(tmp, "patched.epcb2")
                with open(dst, "w", encoding="utf-8", newline="") as f:
                    f.write(fixed)
                before = validate_with_cli(self.geo.source_path).get("summary", {}).get("error", 0)
                after = validate_with_cli(dst).get("summary", {}).get("error", 0)
                self.assertLessEqual(after, before)
            finally:
                shutil.rmtree(tmp)

    def test_4_end_to_end_cli_gate_output(self):
        tmp = tempfile.mkdtemp(prefix="panelguard_case_")
        try:
            out = run_case(GPS, CurrentSpec("VBAT", 3.0), out_dir=tmp, board_uuid=GPS_V1,
                           use_cli=False, cli_drc_verify=False)
            self.assertEqual(out["net"], "VBAT")
            self.assertGreater(out["max_delta_t_c"], 10)
            wb = out.get("writeback", {})
            self.assertTrue(wb.get("no_new_errors", False))
            self.assertTrue(os.path.isfile(wb["output_file"]))
            self.assertTrue(os.path.isfile(out["report_html"]))
            with open(out["report_html"], encoding="utf-8") as f:
                self.assertIn("热目标与工艺约束", f.read())
        finally:
            shutil.rmtree(tmp)

    def test_5_static_spacing_and_drc_guidance(self):
        r = solve_path(self.geo, CurrentSpec("VBAT", 3.0))
        safe = max_safe_width(self.geo, r.bottleneck, r.net)
        self.assertGreaterEqual(safe, r.bottleneck.width_mil)
        self.assertLess(safe, r.bottleneck.recommended_width_mil)
        drc = {"violations": [{"errorType": "Safe Spacing", "obj1": r.bottleneck.record_id,
                               "minDistance": 0.35, "clearance": 0.6}]}
        nxt = drc_guided_width(safe, drc, r.bottleneck.record_id)
        self.assertIsNotNone(nxt)
        self.assertLess(nxt, safe)

    def test_6_invalid_inputs_fail_honestly(self):
        with self.assertRaises(ValueError):
            solve_path(self.geo, CurrentSpec("VBAT", 0))
        with self.assertRaises(ValueError):
            solve_path(self.geo, CurrentSpec("NO_SUCH_NET", 1.0))
        with self.assertRaises(ValueError):
            solve_path(self.geo, CurrentSpec("VBAT", 1.0, source="X99:1", sink="X99:2"))


@unittest.skipUnless(os.path.isfile(GPS), "需先运行 python benchmarks/fetch_benchmarks.py")
@unittest.skipUnless(os.path.isfile(r"C:\Program Files\lceda-pro\lceda-pro.exe"),
                     "需安装嘉立创 EDA 专业版 CLI 4.1.140+")
class TestCliBridge(unittest.TestCase):
    def test_cli_pads_and_native_drc(self):
        from panelguard.cli_bridge import probe_board
        probed = probe_board(GPS, GPS_V1, with_drc=True)
        self.assertTrue(probed["available"], probed.get("error"))
        self.assertEqual(len(probed["pads"]), 148)
        self.assertTrue(any(p["label"] == "U1:1" and p["net"] == "VBAT" for p in probed["pads"]))
        self.assertEqual(probed["drc"]["state"], "passed")
        self.assertEqual(probed["drc"]["totalCount"], 0)
        # 用 CLI 实测焊盘坐标精确求解同一连续走线分量内两端
        geo = load_board_geometry(GPS, GPS_V1)
        r = solve_path(geo, CurrentSpec("VBAT", 1.0, source="U1:1", sink="J1:1"),
                       cli_pads=probed["pads"])
        self.assertGreater(len(r.segments), 0)
        self.assertTrue(any("CLI" in a for a in r.assumptions))


if __name__ == "__main__":
    unittest.main()
