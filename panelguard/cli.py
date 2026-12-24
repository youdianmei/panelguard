"""PanelGuard 命令行入口。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Dict

from . import __version__, default_engine
from .eprj3 import InvalidProjectError, load_project
from .report import write_report

TOPIC = "#嘉立创EDA AI生态热身赛"
EXE_CANDIDATES = [
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe",
]


def detect_cli() -> Dict:
    """探测本机嘉立创 EDA 专业版内置 CLI（不安装客户端也能分析 .eprj3）。"""
    exe = os.environ.get("LCEDA_PRO_EXE", "")
    if not exe:
        exe = next((p for p in EXE_CANDIDATES if os.path.isfile(p)), EXE_CANDIDATES[0])
    if not os.path.isfile(exe):
        return {
            "installed": False,
            "hint": "未找到嘉立创 EDA 专业版 V4.1.70+；这不影响 .eprj3 静态体检，"
                    "仅影响 --doctor 与 format validate。若装在其它目录可设置环境变量 LCEDA_PRO_EXE。",
        }
    try:
        r = subprocess.run([exe, "doctor"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
        payload = None
        try:
            payload = json.loads(r.stdout.strip())
        except (ValueError, TypeError):
            pass
        return {"installed": True, "exe": exe, "doctor": payload or r.stdout.strip()[:800]}
    except Exception as e:  # pragma: no cover
        return {"installed": True, "exe": exe, "error": str(e)}


def _brief_metrics(name: str, m: Dict) -> str:
    """终端只打印复刻者关心的关键指标；完整明细保留在 report.json / 中文报告。"""
    if name == "bom_readiness":
        n = m.get("components", 0)
        s = (f"元件 {n} | C号 {m.get('with_lcsc', 0)}/{n} ({m.get('lcsc_coverage', 0) * 100:.1f}%)"
             f" | 可识别 {m.get('identifiable_coverage', 0) * 100:.1f}%"
             f" | 需自行选型 {m.get('unidentified', 0)}")
        cross = m.get("author_bom_crosscheck") or {}
        if cross:
            s += (f" | 作者BOM对应「{cross.get('board', '')}」"
                  f"{cross.get('matched_in_author_bom', 0)}/{cross.get('board_designators', 0)}"
                  f" ({cross.get('match_rate', 0) * 100:.1f}%)")
        return s
    if name == "sch_pcb_consistency":
        return (f"PCB {m.get('pcb_docs', 0)} / SCH页 {m.get('sch_pages', 0)}"
                f" | 位号一致 {m.get('consistency_rate', 0) * 100:.1f}%"
                f" | 仅PCB {m.get('only_pcb', 0)} | 仅SCH {m.get('only_sch', 0)}")
    if name == "net_integrity":
        return (f"焊盘 {m.get('pcb_pads', 0)} / 网络 {m.get('nets', 0)}"
                f" | 单脚 {m.get('single_pad_nets', 0)} | 异常名 {m.get('abnormal_net_names', 0)}"
                f" | 未分配网络 {m.get('unconnected_pads', 0)}")
    if name == "fabrication_profile":
        return (f"板 {m.get('boards', 0)} | 走线 {m.get('total_tracks', 0)}"
                f" | 过孔 {m.get('total_vias', 0)} | 详见 fabrication_profile.json")
    if name == "replication_report":
        return (f"工程信息完整度 {m.get('replication_score')}/100 ({m.get('level')}) "
                f"| 新手先看 复刻指南.html，评分构成见 replication_report.md")
    return str(m)


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="panelguard",
        description="底座工程信息体检（早期能力）；主线载流温升求解请用 python -m panelguard 或 python -m panelguard.solver",
        epilog=(
            "常用示例：\n"
            "  python -m panelguard.cli --list\n"
            "  python -m panelguard.cli \"<工程>.eprj3\" -o out\n"
            "  python -m panelguard.cli \"<工程>.eprj3\" --only bom_readiness net_integrity\n"
            "  python -m panelguard.cli --doctor\n\n"
            "话题：" + TOPIC
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("project", nargs="?", help=".eprj3 工程索引文件或工程目录")
    ap.add_argument("-o", "--out", default="out", help="输出目录（默认 out）")
    ap.add_argument("--only", nargs="*", help="只运行指定能力（如 bom_readiness）；可用 --list 查看")
    ap.add_argument("--doctor", action="store_true", help="探测嘉立创 EDA CLI 环境（可选，不影响体检）")
    ap.add_argument("--list", action="store_true", help="列出全部能力")
    ap.add_argument("--version", action="version", version=__version__)
    return ap


def main(argv=None) -> int:
    ap = _build_parser()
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
    if os.path.exists(args.out) and not os.path.isdir(args.out):
        print(f"[错误] 输出路径已存在且不是目录：{args.out}", file=sys.stderr)
        return 2

    try:
        proj = load_project(args.project)
        results = engine.run(proj, only=args.only)
    except (InvalidProjectError, ValueError) as e:
        print(f"[错误] {e}", file=sys.stderr)
        hint = ""
        if not os.path.exists(args.project):
            hint = "\n若尚未拉取公开基准工程，请先运行：python benchmarks/fetch_benchmarks.py"
        print(f"提示：用 --list 查看能力，用 --doctor 检查 EDA 环境。{hint}", file=sys.stderr)
        return 2

    summary = engine.summary(results)
    written = write_report(results, summary, args.out,
                           project_name=proj.name, source_path=args.project)

    print(f"工程: {proj.name} | PCB {len(proj.pcb_docs)} | SCH页 {len(proj.sch_docs)} | 元件 {len(proj.pcb_components)}")
    if summary["replication_score"] is None:
        print("仅运行了指定能力子集，未计算可复刻性总分（去掉 --only 可生成完整报告）")
    else:
        print(f"能力 {summary['checks']} 通过 {summary['passed']} | 阻断 {summary['errors']} | 警告 {summary['warnings']} | "
              f"可复刻性 {summary['replication_score']}/100 ({summary['level']})")
    for name, r in results.items():
        print(f"  [{'PASS' if r.passed else 'FAIL'}] {name:22s} {_brief_metrics(name, r.metrics)}")
    print(f"产物: {len(written)} 个文件 -> {os.path.abspath(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
