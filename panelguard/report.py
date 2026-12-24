"""报告与产物输出。"""
from __future__ import annotations

import json
import os
from typing import Dict

from .engine import CheckResult


def write_report(results: Dict[str, CheckResult], summary: Dict, out_dir: str) -> list:
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for name, r in results.items():
        for fname, content in r.artifacts.items():
            path = os.path.join(out_dir, fname)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(content)
            written.append(path)
    report = {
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
