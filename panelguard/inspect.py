"""新用户探查入口：在跑求解前先列出工程里真实的板、网络与焊盘。

用法：
    python -m panelguard.inspect "<工程>.eprj3"
    python -m panelguard.inspect "<工程>.eprj3" --net VBAT --cli
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from typing import Dict, List, Optional

from .eprj3 import load_project
from .solver import BoardGeometry, load_board_geometry


def inspect_project(project_path: str, net: str = "", with_cli: bool = False,
                    board_uuid: str = "") -> Dict:
    proj = load_project(project_path)
    boards: List[Dict] = []
    for d in proj.documents:
        if d.doc_type != "PCB":
            continue
        nets = Counter(x.attrs.get("netName") for x in d.by_type("LINE") if x.attrs.get("netName"))
        boards.append({
            "uuid": d.uuid,
            "lines": len(d.by_type("LINE")),
            "vias": len(d.by_type("VIA")),
            "pours": len(d.by_type("POUR")),
            "nets": dict(nets.most_common()),
        })
    out: Dict = {"project": project_path, "pcb_count": len(boards), "boards": boards}
    if not boards:
        return out
    chosen = board_uuid or max(boards, key=lambda b: b["lines"])["uuid"]
    geo = load_board_geometry(project_path, chosen)
    out["selected_board"] = chosen
    out["copper_oz"] = geo.copper_oz
    out["copper_oz_assumed"] = geo.copper_oz_assumed
    out["source_file"] = geo.source_path
    if net:
        segs = geo.segments_of(net)
        out["net"] = net
        out["net_segments"] = len(segs)
        out["net_vias"] = len([v for v in geo.vias if v["net"] == net])
        if with_cli:
            from .cli_bridge import probe_board
            probed = probe_board(project_path, chosen, with_drc=False)
            if probed.get("available"):
                out["cli_available"] = True
                out["pads"] = [{"label": p["label"], "x": p["x"], "y": p["y"]}
                               for p in probed["pads"] if p.get("net") == net]
            else:
                out["cli_available"] = False
                out["cli_error"] = probed.get("error")
        else:
            out["hint"] = "加 --cli 可由嘉立创 EDA CLI 读取该网络精确位号:引脚与板坐标"
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="探查 .eprj3 工程中的板、网络与焊盘（求解前先看有什么）")
    ap.add_argument("project", help=".eprj3 工程索引文件")
    ap.add_argument("--net", default="", help="只看指定网络的走线数与焊盘")
    ap.add_argument("--board", default="", help="指定 PCB 文档 uuid")
    ap.add_argument("--cli", action="store_true", help="调用嘉立创 EDA CLI 读取真实焊盘坐标")
    args = ap.parse_args(argv)
    try:
        out = inspect_project(args.project, args.net, args.cli, args.board)
    except (OSError, ValueError, KeyError) as e:
        print(f"[错误] {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
