"""报告与产物输出。"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Dict

from . import __version__
from .engine import CheckResult

# 本工具生成的全部产物名；重跑时只清理这些文件，避免与上次结果混杂，也不碰用户其它文件
KNOWN_ARTIFACTS = {
    "bom_replication.csv",
    "lcsc_order_list.csv",
    "author_bom_diff.csv",
    "sch_pcb_diff.csv",
    "net_issues.csv",
    "fabrication_profile.json",
    "replication_report.md",
    "复刻指南.html",
    "report.json",
}


def write_report(results: Dict[str, CheckResult], summary: Dict, out_dir: str,
                 project_name: str = "", source_path: str = "", clean: bool = True) -> list:
    os.makedirs(out_dir, exist_ok=True)
    if clean:
        for fname in KNOWN_ARTIFACTS:
            p = os.path.join(out_dir, fname)
            if os.path.isfile(p):
                os.remove(p)
    written = []
    for name, r in results.items():
        for fname, content in r.artifacts.items():
            path = os.path.join(out_dir, fname)
            # CSV 写 UTF-8 BOM，Windows Excel 双击直接打开不乱码；JSON/MD 保持 UTF-8
            enc = "utf-8-sig" if fname.lower().endswith(".csv") else "utf-8"
            with open(path, "w", encoding=enc, newline="") as f:
                f.write(content)
            written.append(path)
    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "version": __version__,
        "project": project_name,
        "source_path": source_path,
        "summary": summary,
        "checks": {
            name: {
                "passed": r.passed,
                "metrics": r.metrics,
                "issues": [{"severity": i.severity, "code": i.code, "message": i.message, "detail": i.detail}
                           for i in r.issues],
            }
            for name, r in results.items()
        },
    }
    path = os.path.join(out_dir, "report.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    written.append(path)
    return written
