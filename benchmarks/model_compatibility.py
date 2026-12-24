"""模型兼容性实测记录（赛事要求：同一作品版本、同一组样例、注明模型名称/版本、预期结果、运行命令）。

样例为两个真实 .eprj3 工程经 solver.py 计算得到的确定性输出：
- benchmarks/fixtures/breath555_vbus_0p5a.json（BREATH-555，VBUS 0.5 A，未超温、未写回）
- benchmarks/fixtures/gps_v1_vbat_3a.json（gps_tracker v1，VBAT 3 A，超温且写回 DRC 未收敛）

用法：
    python benchmarks/model_compatibility.py                 # 测试本机 Ollama 全部模型
    python benchmarks/model_compatibility.py --models qwen3:8b
    python benchmarks/model_compatibility.py --check-only    # 仅检查样例与验收器，不调用模型
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from typing import Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from panelguard.ai_advisor import advise, verify_advice  # noqa: E402
from panelguard.solver import run_case  # noqa: E402

FIXTURES = [
    ("BREATH-555 / VBUS 0.5A", "benchmarks/fixtures/breath555_vbus_0p5a.json"),
    ("gps_tracker v1 / VBAT 3A", "benchmarks/fixtures/gps_v1_vbat_3a.json"),
]
EXPECTED = ("数值与求解器一致、不臆造电流、未收敛时明确禁止直接采用、给出可执行建议")
BASE_URL = "http://127.0.0.1:11434"


def vendor_of(model: str) -> str:
    m = model.lower()
    for prefix, vendor in (
        ("qwen", "阿里巴巴 · 通义千问 (Qwen)"),
        ("llama", "Meta (Llama)"),
        ("gemma", "Google (Gemma)"),
        ("deepseek", "深度求索 (DeepSeek)"),
        ("mistral", "Mistral AI"),
        ("mixtral", "Mistral AI"),
        ("glm", "智谱 AI (GLM)"),
        ("phi", "Microsoft (Phi)"),
    ):
        if m.startswith(prefix):
            return vendor
    return "未知厂商"


def available_models(base_url: str = BASE_URL) -> List[Dict]:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=5) as r:
            return json.loads(r.read().decode("utf-8")).get("models", [])
    except Exception:
        return []


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description="模型兼容性实测与记录")
    ap.add_argument("--models", nargs="*", default=None, help="指定模型名；缺省探测本机全部")
    ap.add_argument("--base-url", default=BASE_URL)
    ap.add_argument("--check-only", action="store_true", help="只校验样例与验收器")
    ap.add_argument("--out", default=os.path.join(ROOT, "benchmarks", "model_compatibility.json"))
    args = ap.parse_args(argv)

    records = []
    for name, rel in FIXTURES:
        path = os.path.join(ROOT, rel)
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        records.append({"sample": name, "fixture": rel, "payload": payload})

    if args.check_only:
        for r in records:
            v = verify_advice("未测试模型，仅校验样例", r["payload"])
            print(r["sample"], "keys_ok", set(r["payload"]) >= {"net", "amps", "bottleneck", "max_delta_t_c"})
        return 0

    tags = {m["name"]: m for m in available_models(args.base_url)}
    models = args.models or list(tags.keys())
    if not models:
        print("未发现可用模型（本机 Ollama 未运行？）", file=sys.stderr)
        return 2

    results = []
    for model in models:
        per_sample = []
        for r in records:
            res = advise(r["payload"], model, args.base_url)
            per_sample.append({
                "sample": r["sample"],
                "fixture": r["fixture"],
                "pass": bool(res.get("ok")),
                "expected_result": EXPECTED,
                "run_command": f"python -m panelguard.ai_advisor {r['fixture']} --model {model}",
                "verification": res.get("verification"),
                "advice": res.get("advice"),
                "error": res.get("error"),
                "eval_count": res.get("eval_count"),
                "eval_duration_s": res.get("eval_duration_s"),
            })
        results.append({
            "vendor": vendor_of(model),
            "model": model,
            "version_digest": (tags.get(model) or {}).get("digest"),
            "parameter_size": ((tags.get(model) or {}).get("details") or {}).get("parameter_size"),
            "samples_passed": sum(1 for x in per_sample if x["pass"]),
            "samples_total": len(per_sample),
            "vendor_passed": all(x["pass"] for x in per_sample),
            "samples": per_sample,
        })

    report = {
        "说明": "同一作品版本、同一组 2 个真实工程样例；仅全部样例通过的厂商计入兼容性实测通过。",
        "base_url": args.base_url,
        "expected_result": EXPECTED,
        "results": results,
        "passed_vendors": sorted({r["vendor"] for r in results if r["vendor_passed"]}),
        "passed_vendor_count": len({r["vendor"] for r in results if r["vendor_passed"]}),
        "note": "同一家厂商只计一次；厂商内只要有任一模型通过全部样例即计入。",
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    for r in results:
        print(f"{r['model']}: {r['samples_passed']}/{r['samples_total']} 通过"
              f"{'（厂商通过）' if r['vendor_passed'] else '（未通过，不计入）'}")
    print("record:", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
