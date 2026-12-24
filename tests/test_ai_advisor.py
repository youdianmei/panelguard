"""模型解读层的确定性验收测试 + 探查入口测试。"""
import json
import os
import unittest

from panelguard.ai_advisor import advise, build_prompt, verify_advice
from panelguard.inspect import inspect_project
from benchmarks.model_compatibility import vendor_of

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX_555 = os.path.join(ROOT, "benchmarks", "fixtures", "breath555_vbus_0p5a.json")
FIX_GPS = os.path.join(ROOT, "benchmarks", "fixtures", "gps_v1_vbat_3a.json")
GPS_PROJ = os.path.join(ROOT, "benchmarks", "data", "gps_tracker", "hardware",
                        "pcb", "nrf52840 gps tracker", "nrf52840 gps tracker.eprj3")


def _load(p):
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


class TestAiAdvisor(unittest.TestCase):
    def test_1_prompt_uses_only_verified_evidence(self):
        p = build_prompt(_load(FIX_GPS))
        self.assertIn("3.0 A", p)
        self.assertIn("9.576", p)
        self.assertIn("40.08", p)
        self.assertIn("未收敛", p)

    def test_2_verifier_catches_fabrication_and_hallucination(self):
        payload = _load(FIX_GPS)
        good = ("VBAT 3.0 A，总电阻 9.576 mΩ，最高温升 40.08 ℃，瓶颈 20 mil。"
                "写回隔离副本 DRC 未收敛，禁止直接采用。建议并联铜或过孔分流。")
        self.assertTrue(verify_advice(good, payload)["ok"])
        bad = ("电流 5 A，温升 40.08 ℃，总电阻 9.576 mΩ，瓶颈 20 mil，"
               "写回后可直接采用，保证量产可用。建议加宽。")
        v = verify_advice(bad, payload)
        self.assertFalse(v["ok"])
        failed = [c["check"] for c in v["checks"] if not c["pass"]]
        self.assertIn("电流不臆造", failed)
        self.assertIn("无夸大承诺", failed)
        self.assertIn("未收敛诚实标注", failed)

    def test_3_verifier_catches_invented_gate_on_no_writeback(self):
        payload = _load(FIX_555)
        bad = ("0.5 A，70.233 mΩ，5.16 ℃，10.0 mil，建议改布局。"
               "写回隔离副本 DRC 未收敛，禁止直接采用。")
        v = verify_advice(bad, payload)
        self.assertFalse(v["ok"])
        self.assertIn("未写回不臆造门禁", [c["check"] for c in v["checks"] if not c["pass"]])

    def test_4_verifier_catches_reversed_target_direction(self):
        payload = _load(FIX_555)
        bad = ("0.5 A，70.233 mΩ，5.16 ℃，未达目标 10.0 ℃，10.0 mil，建议改布局或并联铜。")
        v = verify_advice(bad, payload)
        self.assertFalse(v["ok"])
        self.assertIn("温升达标方向正确", [c["check"] for c in v["checks"] if not c["pass"]])

    @unittest.skipUnless(os.environ.get("PANELGUARD_TEST_MODEL"), "需设 PANELGUARD_TEST_MODEL 才调用本地模型")
    def test_5_live_model_compatibility(self):
        model = os.environ["PANELGUARD_TEST_MODEL"]
        for path in (FIX_555, FIX_GPS):
            r = advise(_load(path), model)
            self.assertTrue(r["ok"], f"{model} 在 {os.path.basename(path)} 未通过：{r.get('advice')}")


class TestInspect(unittest.TestCase):
    def test_6_inspect_lists_real_boards_and_nets(self):
        if not os.path.isfile(GPS_PROJ):
            self.skipTest("基准工程未拉取")
        out = inspect_project(GPS_PROJ)
        self.assertEqual(out["pcb_count"], 2)
        self.assertIn("VBAT", out["boards"][0]["nets"])
        detail = inspect_project(GPS_PROJ, net="VBAT")
        self.assertEqual(detail["net"], "VBAT")
        self.assertGreater(detail["net_segments"], 0)

    def test_7_vendor_mapping_distinguishes_vendors(self):
        self.assertEqual(vendor_of("qwen3:8b"), "阿里巴巴 · 通义千问 (Qwen)")
        self.assertEqual(vendor_of("llama3.1:8b"), "Meta (Llama)")
        self.assertEqual(vendor_of("gemma3:4b"), "Google (Gemma)")
        self.assertEqual(vendor_of("deepseek-r1:8b"), "深度求索 (DeepSeek)")
        self.assertEqual(vendor_of("mistral:7b"), "Mistral AI")
        self.assertEqual(vendor_of("glm4:9b"), "智谱 AI (GLM)")
        self.assertEqual(vendor_of("unknown:1b"), "未知厂商")


if __name__ == "__main__":
    unittest.main()
