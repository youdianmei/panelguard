"""PanelGuard 命令行入口。"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__, default_engine
from .adapter_cli import detect_cli
from .eprj3 import build_project, load_eprj3
from .report import write_report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="panelguard", description="多板制造一致性引擎")
    ap.add_argument("project", nargs="?", help=".eprj3 工程文件或 V3 日志源码文件")
    ap.add_argument("-o", "--out", default="out", help="输出目录")
    ap.add_argument("--only", nargs="*", help="只运行指定能力（如 refdes bom）")
    ap.add_argument("--doctor", action="store_true", help="探测嘉立创 EDA CLI 环境")
    ap.add_argument("--list", action="store_true", help="列出全部能力")
    ap.add_argument("--fix", action="store_true", help="执行检测→修复→复验闭环并重跑")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    engine = default_engine()
    if args.doctor:
        print(json.dumps(detect_cli(), ensure_ascii=False, indent=2))
        return 0
    if args.list:
        for name, chk in engine.checks.items():
            print(f"{name:12s} {chk.description}")
        return 0
    if not args.project:
        ap.error("请提供 .eprj3 工程文件，或使用 --doctor / --list")

    docs = load_eprj3(args.project)
    proj = build_project(docs, name=os.path.basename(args.project))
    if args.fix:
        from .checks.repair import repair_cycle
        cycle = repair_cycle(proj, engine)
        results, summary = cycle["results"], cycle["after"]
        print(f"闭环修复: 可下单评分 {cycle['score_before']} -> {cycle['score_after']}")
    else:
        results = engine.run(proj, only=args.only)
        summary = engine.summary(results)
    written = write_report(results, summary, args.out)

    print(f"工程: {proj.name} | 文档 {len(docs)} | 元件 {len(proj.components)} | 网络 {len(proj.nets)}")
    print(f"能力 {summary['checks']} 通过 {summary['passed']} | 阻断 {summary['errors']} | 警告 {summary['warnings']} | 可下单 {summary['orderable']}")
    for name, r in results.items():
        print(f"  [{ 'PASS' if r.passed else 'FAIL' }] {name:12s} {r.metrics}")
    print(f"产物: {len(written)} 个文件 -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
