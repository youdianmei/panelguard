"""模型驱动决策层的确定性验收测试 + 探查入口测试。"""
import json
import os
import unittest

from panelguard.ai_advisor import advise, build_strategy_prompt, verify_strategy_advice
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
    def test_1_prompt_uses_verified_evidence_and_drc_strategies(self):
        p = build_strategy_prompt(_load(FIX_GPS))
        self.assertIn("3.0 A", p)
        self.assertIn("9.576", p)
        self.assertIn("31.34", p)
        self.assertIn("82.85", p)
        self.assertIn("2.049", p)
        self.assertIn("adaptive_widen", p)
        self.assertIn("derate_current", p)
        self.assertIn("判定口径", p)

    def test_2_verifier_accepts_valid_decision_and_catches_hallucination(self):
        payload = _load(FIX_GPS)
        good = json.dumps({
            "selected_strategy": "derate_current",
            "reason": "3.0 A 下最高温升 31.34℃，0-DRC 最大安全电流 2.049 A",
            "next_action": "需降流至 2.049 A 以下或增加并联铜",
        }, ensure_ascii=False)
        self.assertTrue(verify_strategy_advice(good, payload)["ok"])

        bad = json.dumps({
            "selected_strategy": "invented_strategy",
            "reason": "电流 5 A，温升 31.34℃，加宽至 197.05 mil 后满足目标",
            "next_action": "可直接采用，保证量产可用",
        }, ensure_ascii=False)
        v = verify_strategy_advice(bad, payload)
        self.assertFalse(v["ok"])
        failed = [c["check"] for c in v["checks"] if not c["pass"]]
        self.assertIn("策略在候选集中", failed)
        self.assertIn("电流不臆造", failed)
        self.assertIn("无夸大承诺", failed)
        self.assertIn("未达标诚实标注", failed)

    def test_3_verifier_rejects_invalid_json(self):
        v = verify_strategy_advice("我认为应该加宽", _load(FIX_GPS))
        self.assertFalse(v["ok"])
        self.assertIn("结构化 JSON 输出", [c["check"] for c in v["checks"] if not c["pass"]])

    def test_4_verifier_catches_invented_gate_and_reversed_direction(self):
        payload = _load(FIX_555)
        bad = json.dumps({
            "selected_strategy": "none",
            "reason": "0.5 A，总电阻 50.044 mΩ，最高温升 1.98 ℃，写回隔离副本 DRC 未收敛",
            "next_action": "需改版，重新布线",
        }, ensure_ascii=False)
        v = verify_strategy_advice(bad, payload)
        self.assertFalse(v["ok"])
        names = [c["check"] for c in v["checks"] if not c["pass"]]
        self.assertIn("未写回不臆造门禁", names)
        self.assertIn("达标无需改版方向正确", names)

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
