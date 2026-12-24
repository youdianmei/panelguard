"""PanelGuard 命令行入口。"""
from __future__ import annotations

import argparse
import json
import os
import sys

import subprocess

from . import __version__, default_engine
from .eprj3 import load_project
from .report import write_report


def detect_cli() -> Dict:
    """探测本机嘉立创 EDA 专业版内置 CLI。"""
    exe = r"C:\Program Files\lceda-pro\lceda-pro.exe"
    if not os.path.isfile(exe):
        return {"installed": False, "exe": exe, "hint": "请安装嘉立创 EDA 专业版 V4.1.70+"}
    try:
        r = subprocess.run([exe, "doctor"], capture_output=True, text=True, timeout=30)
        return {"installed": True, "exe": exe, "doctor": r.stdout.strip()[:800]}
    except Exception as e:  # pragma: no cover
        return {"installed": True, "exe": exe, "error": str(e)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="panelguard", description="开源硬件复刻体检引擎")
    ap.add_argument("project", nargs="?", help=".eprj3 工程索引文件或工程目录")
    ap.add_argument("-o", "--out", default="out", help="输出目录")
    ap.add_argument("--only", nargs="*", help="只运行指定能力（如 bom_readiness）")
    ap.add_argument("--doctor", action="store_true", help="探测嘉立创 EDA CLI 环境")
    ap.add_argument("--list", action="store_true", help="列出全部能力")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    engine = default_engine()
    if args.doctor:
        print(json.dumps(detect_cli(), ensure_ascii=False, indent=2))
        return 0
    if args.list:
        for name, chk in engine.checks.items():
            print(f"{name:22s} {chk.description}")
        return 0
    if not args.project:
        ap.error("请提供 .eprj3 工程索引文件或工程目录，或使用 --doctor / --list")

    proj = load_project(args.project)
    results = engine.run(proj, only=args.only)
    summary = engine.summary(results)
    written = write_report(results, summary, args.out)

    print(f"工程: {proj.name} | PCB {len(proj.pcb_docs)} | SCH页 {len(proj.sch_docs)} | 元件 {len(proj.pcb_components)}")
    print(f"能力 {summary['checks']} 通过 {summary['passed']} | 阻断 {summary['errors']} | 警告 {summary['warnings']} | "
          f"可复刻性 {summary['replication_score']}/100 ({summary['level']})")
    for name, r in results.items():
        print(f"  [{'PASS' if r.passed else 'FAIL'}] {name:22s} {r.metrics}")
    print(f"产物: {len(written)} 个文件 -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
