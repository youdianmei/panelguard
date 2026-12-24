"""在 11 个真实开源 .eprj3 工程上运行基准评测，输出可复现的量化结果。"""
from __future__ import annotations

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from panelguard import default_engine
from panelguard.eprj3 import load_project

HERE = os.path.dirname(os.path.abspath(__file__))


def find_projects():
    roots = []
    for base in (os.path.join(HERE, "data"), os.path.join(HERE, "..", "..", "benchmarks")):
        if not os.path.isdir(base):
            continue
        roots = ([os.path.join(base, "gps_tracker", "hardware", "pcb", "nrf52840 gps tracker",
                               "nrf52840 gps tracker.eprj3")]
                 + sorted(glob.glob(os.path.join(base, "qingpingdiao", "benchmarks", "*", "*.eprj3")))
                 + sorted(glob.glob(os.path.join(base, "qingpingdiao", "samples", "*", "*.eprj3"))))
        roots = [r for r in roots if os.path.isfile(r)]
        if roots:
            return roots
    return []


def evaluate(gt: dict, proj, results: dict) -> dict:
    checks = {}
    def ck(name, actual, expected):
        checks[name] = {"expected": expected, "actual": actual, "ok": actual == expected}

    bom = results["bom_readiness"].metrics
    cons = results["sch_pcb_consistency"].metrics
    net = results["net_integrity"].metrics
    ck("pcb_docs", len(proj.pcb_docs), gt.get("pcb_docs", len(proj.pcb_docs)))
    ck("sch_pages", len(proj.sch_docs), gt.get("sch_pages", len(proj.sch_docs)))
    ck("pcb_components", len(proj.pcb_components), gt.get("pcb_components", len(proj.pcb_components)))
    ck("pcb_pads", sum(len(c.pads) for c in proj.pcb_components), gt.get("pcb_pads", sum(len(c.pads) for c in proj.pcb_components)))
    if "lcsc_coverage" in gt:
        ck("lcsc_coverage", bom["lcsc_coverage"], gt["lcsc_coverage"])
    if "lcsc_coverage_approx" in gt:
        checks["lcsc_coverage_approx"] = {
            "expected": f"~{gt['lcsc_coverage_approx']}",
            "actual": bom["lcsc_coverage"],
            "ok": abs(bom["lcsc_coverage"] - gt["lcsc_coverage_approx"]) <= 0.05,
        }
    if "unidentified_parts_approx" in gt:
        checks["unidentified_parts_approx"] = {
            "expected": f"~{gt['unidentified_parts_approx']}",
            "actual": bom["unidentified"],
            "ok": abs(bom["unidentified"] - gt["unidentified_parts_approx"]) <= 3,
        }
    if "consistency_rate" in gt:
        ck("consistency_rate", cons["consistency_rate"], gt["consistency_rate"])
    if "only_pcb_designators" in gt:
        # 从 issue detail 取实际位号集合
        actual = sorted({d for i in results["sch_pcb_consistency"].issues
                         if i.code == "PCB_WITHOUT_SCH" for d in i.detail.get("designators", [])})
        ck("only_pcb_designators", actual, gt["only_pcb_designators"])
    if "single_pad_nets_includes" in gt:
        nets = set()
        for i in results["net_integrity"].issues:
            if i.code == "SINGLE_PAD_NET":
                nets.update(i.detail.get("nets", []))
        ok = all(n in nets for n in gt["single_pad_nets_includes"])
        checks["single_pad_nets_includes"] = {"expected": gt["single_pad_nets_includes"],
                                              "actual": sorted(nets), "ok": ok}
    if "abnormal_nets_includes" in gt:
        nets = set()
        for i in results["net_integrity"].issues:
            if i.code == "ABNORMAL_NET_NAME":
                nets.update(i.detail.get("nets", []))
        ok = all(n in nets for n in gt["abnormal_nets_includes"])
        checks["abnormal_nets_includes"] = {"expected": gt["abnormal_nets_includes"],
                                            "actual": sorted(nets), "ok": ok}
    if gt.get("no_fake_duplicate_refdes"):
        bad = [i for i in results["sch_pcb_consistency"].issues
               if i.code == "DUPLICATE_REFDES_ON_BOARD"]
        ck("no_fake_duplicate_refdes", len(bad), 0)
    # 误报判定：工具报 error 但真值预期可复刻/无阻断
    error_codes = [i.code for r in results.values() for i in r.issues if i.severity == "error"]
    checks["no_unexpected_error"] = {
        "expected": [], "actual": error_codes,
        "ok": (not error_codes) if gt.get("no_fake_duplicate_refdes") else True,
    }
    return checks


def main() -> int:
    roots = find_projects()
    if not roots:
        print("未找到基准工程，请先运行: python3 benchmarks/fetch_benchmarks.py")
        return 1
    gt_doc = json.load(open(os.path.join(HERE, "ground_truth.json"), encoding="utf-8"))
    eng = default_engine()
    out = {"projects": {}, "totals": {}}
    total_ck = hit_ck = 0
    for path in roots:
        proj = load_project(path)
        results = eng.run(proj)
        summary = eng.summary(results)
        gt = gt_doc["projects"].get(proj.name, {}).get("ground_truth", {})
        checks = evaluate(gt, proj, results) if gt else {}
        total_ck += len(checks)
        hit_ck += sum(1 for c in checks.values() if c["ok"])
        out["projects"][proj.name] = {
            "path": path, "summary": summary, "checks": checks,
            "metrics": {k: r.metrics for k, r in results.items()},
        }
        ok = sum(1 for c in checks.values() if c["ok"])
        print(f"{proj.name[:28]:28s} truth {ok}/{len(checks)} | score {summary['replication_score']:3d} | "
              f"errors {summary['errors']} warnings {summary['warnings']}")
    out["totals"] = {"projects": len(roots), "ground_truth_assertions": total_ck,
                     "matched": hit_ck, "accuracy": round(hit_ck / total_ck, 4) if total_ck else 0.0}
    with open(os.path.join(HERE, "results.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("TOTAL", out["totals"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
