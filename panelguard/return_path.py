"""参考平面回流连续性分析与缝合过孔坐标建议。

依据（全部来自真实工程与官方 CLI，不臆造几何）：
- 从 POUR 元信息读取 GND 参考平面所在铜层（L1/L2 等）；
- 从 VIA 真实坐标读取所有换层过孔，以及各 GND 缝合过孔坐标；
- 若某非 GND 换层过孔半径 radius_mil 内没有 GND 缝合过孔，则判为「回流过孔缺失」，
  在几何避障后给出具体缝合过孔建议坐标；
- 可选写回隔离副本并调用重建铺铜 + 原生 DRC 门禁验证。

边界：本模块分析的是「过孔级回流连续性」，不尝试根据未校准的 POURED 填充坐标
判定平面被走线割裂；未做阻抗/场仿真，不宣称 SI/EMI 达标。
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Dict, List, Optional, Tuple

from .physics import parse_pour_rects
from .solver import (
    BoardGeometry,
    _copy_project_tree,
    _point_seg_dist,
    find_pcb_source,
    validate_with_cli,
)


def _via_radius(geo: BoardGeometry, v: Dict) -> float:
    for p in geo.doc.by_type("VIA"):
        if p.id == v.get("id"):
            try:
                return float(p.attrs.get("viaDiameter") or 24.0) / 2.0
            except (TypeError, ValueError):
                return 12.0
    return 12.0


def _candidate_clear(geo: BoardGeometry, xy: Tuple[float, float],
                     via_radius: float, clearance_mil: float = 1.0) -> bool:
    """候选缝合过孔是否与所有异网走线/过孔保持安全间距。"""
    x, y = xy
    for s in geo.segments:
        if s["net"] == "GND":
            continue
        if _point_seg_dist(x, y, s["x1"], s["y1"], s["x2"], s["y2"]) < s["width"] / 2.0 + via_radius + clearance_mil:
            return False
    for v in geo.vias:
        if v["net"] == "GND":
            continue
        if math.hypot(x - v["x"], y - v["y"]) < _via_radius(geo, v) + via_radius + clearance_mil:
            return False
    return True


def propose_stitching_via(geo: BoardGeometry, target: Dict, radius_mil: float = 25.0,
                          offset_mil: float = 18.0, clearance_mil: float = 25.0) -> Optional[Dict]:
    """在目标换层过孔附近寻找一个不与异网铜冲突的 GND 缝合过孔坐标。"""
    x, y = target["x"], target["y"]
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)]
    distances = [offset_mil, radius_mil, radius_mil * 1.5, radius_mil * 2.0,
                 radius_mil * 2.5, radius_mil * 3.0]
    candidates = [(x + dx * d, y + dy * d) for d in distances for dx, dy in dirs]
    for cx, cy in candidates:
        if any(math.hypot(cx - v["x"], cy - v["y"]) <= radius_mil
               for v in geo.vias if v["net"] == "GND"):
            continue
        if _candidate_clear(geo, (cx, cy), radius_mil / 2.0, clearance_mil):
            return {"x": round(cx, 4), "y": round(cy, 4), "near_net": target["net"],
                    "near_via": target["id"], "distance_mil": round(math.hypot(cx - x, cy - y), 2)}
    return None


def analyze_return_paths(geo: BoardGeometry, radius_mil: float = 25.0,
                         clearance_mil: float = 25.0) -> Dict:
    """统计换层过孔的回流连续性，并给出缝合过孔坐标建议。"""
    pour = parse_pour_rects(geo)
    ref_layers = pour.reference_layers
    gnd_vias = [v for v in geo.vias if v["net"].upper() == "GND"]
    other_vias = [v for v in geo.vias if v["net"].upper() != "GND"]
    missing: List[Dict] = []
    covered: List[Dict] = []
    for v in other_vias:
        nearest = min((math.hypot(v["x"] - g["x"], v["y"] - g["y"]) for g in gnd_vias), default=math.inf)
        entry = {"id": v["id"], "net": v["net"], "x": v["x"], "y": v["y"],
                 "nearest_gnd_via_mil": round(nearest, 2) if math.isfinite(nearest) else None}
        if nearest <= radius_mil:
            covered.append(entry)
        else:
            proposal = propose_stitching_via(geo, v, radius_mil, clearance_mil=clearance_mil)
            entry["proposed_stitching_via"] = proposal
            missing.append(entry)
    return {
        "reference_layers": ref_layers,
        "pour_distribution": pour.by_net_layer,
        "gnd_via_count": len(gnd_vias),
        "layer_change_via_count": len(other_vias),
        "radius_mil": radius_mil,
        "covered_count": len(covered),
        "missing_count": len(missing),
        "covered": covered,
        "missing": missing,
        "assumptions": [
            "以 POUR 元信息中的 GND 铺铜层作为参考平面（" +
            ("、".join(f"L{x}" for x in ref_layers) if ref_layers else "未发现 GND 铺铜") + "）",
            f"以非 GND 换层过孔 {radius_mil:g} mil 内是否存在 GND 缝合过孔作为回流连续性判据",
            "缝合过孔坐标按同层异网走线/过孔几何避障给出，最终仍须经重建铺铜 + 原生 DRC 复验",
            "本分析不判定参考平面被走线割裂，也不做阻抗或 EMI 场仿真",
        ],
    }


def patch_stitching_vias(source_text: str, proposals: List[Dict],
                         hole_mil: float = 12.0078, via_mil: float = 24.0158) -> Tuple[str, List[Dict]]:
    """把 GND 缝合过孔插入已有 VIA 记录之后；保留原文件行尾与末尾换行状态。

    实测发现把任何新记录追加到 .epcb2 文件末尾会让 EDA 误报 2 项 L2 No Connection；
    插入在同类型记录中间则不触发该解析器行为。
    """
    added: List[Dict] = []
    if not proposals:
        return source_text, added
    lines = source_text.splitlines(keepends=True)
    insert_at = 0
    for idx, raw in enumerate(lines):
        if raw.lstrip().startswith('{"type":"VIA"'):
            insert_at = idx + 1
    if insert_at == 0:
        return source_text, ["未找到已有 VIA 记录，拒绝写回以防破坏文件结构"]
    new_lines: List[str] = []
    for i, p in enumerate(proposals, 1):
        vid = f"pgst{i:012x}"
        h = {"type": "VIA", "ticket": 99998, "id": vid}
        a = {
            "partitionId": "", "groupId": 0, "netName": "GND", "ruleName": "",
            "centerX": p["x"], "centerY": p["y"],
            "holeDiameter": hole_mil, "viaDiameter": via_mil, "viaType": "NORMAL",
            "topSolderExpansion": None, "bottomSolderExpansion": None,
            "locked": False, "unusedInnerLayers": [], "propagationDelay": 0,
        }
        eol = "\r\n" if lines[insert_at - 1].endswith("\r\n") else "\n"
        new_lines.append(json.dumps(h, separators=(",", ":")) + "||" +
                         json.dumps(a, separators=(",", ":")) + "|" + eol)
        added.append({"id": vid, "x": p["x"], "y": p["y"], "near_net": p.get("near_net")})
    out = lines[:insert_at] + new_lines + lines[insert_at:]
    return "".join(out), added


def verify_return_writeback(project_path: str, board_uuid: str, patched_source_path: str) -> Dict:
    """在完整工程隔离副本上写入缝合过孔并跑重建铺铜 + 原生 DRC。"""
    import shutil
    import tempfile
    from .cli_bridge import drc_with_repour
    original_src = find_pcb_source(project_path, board_uuid)
    if not original_src:
        return {"available": False, "error": "未找到原始 .epcb2 源文件"}
    rel = os.path.relpath(os.path.abspath(original_src),
                          os.path.dirname(os.path.abspath(project_path)))
    with open(patched_source_path, "r", encoding="utf-8", newline="") as f:
        content = f.read()
    tmp = tempfile.mkdtemp(prefix="panelguard_stitch_")
    try:
        copy_eprj = _copy_project_tree(project_path, tmp)
        dst = os.path.join(tmp, rel)
        with open(dst, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        drc = drc_with_repour(copy_eprj, board_uuid)
        return {"available": drc.get("available", False), "drc": drc,
                "error": drc.get("error")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    import sys
    from .solver import load_board_geometry
    ap = argparse.ArgumentParser(
        prog="panelguard.return_path",
        description="换层过孔回流连续性分析与缝合过孔坐标建议（真实工程 + 原生 DRC 门禁）",
    )
    ap.add_argument("project", help=".eprj3 工程索引文件")
    ap.add_argument("--board", help="指定 PCB 文档 uuid；缺省取走线最多的板")
    ap.add_argument("--radius", type=float, default=25.0, help="回流过孔有效半径 mil（默认 25）")
    ap.add_argument("--clearance", type=float, default=25.0, help="候选缝合过孔避障余量 mil（默认 25，覆盖天线/高压间距规则）")
    ap.add_argument("--max-stitch", type=int, default=5, help="最多写回并 DRC 验证几个缝合过孔（默认 5）")
    ap.add_argument("--out", default="solver_out", help="隔离副本与报告输出目录")
    ap.add_argument("--no-verify", action="store_true", help="只分析并给出坐标，不写回隔离副本")
    args = ap.parse_args(argv)
    try:
        geo = load_board_geometry(args.project, args.board)
        analysis = analyze_return_paths(geo, args.radius, args.clearance)
        payload = {"board": geo.doc.uuid, "analysis": analysis}
        proposals = [m["proposed_stitching_via"] for m in analysis["missing"]
                     if m["proposed_stitching_via"]][:max(0, args.max_stitch)]
        if proposals and not args.no_verify and geo.source_path:
            text = open(geo.source_path, "r", encoding="utf-8", newline="").read()
            fixed, added = patch_stitching_vias(text, proposals)
            os.makedirs(args.out, exist_ok=True)
            dst = os.path.join(args.out, "回流缝合副本.epcb2")
            with open(dst, "w", encoding="utf-8", newline="") as f:
                f.write(fixed)
            verified = verify_return_writeback(args.project, geo.doc.uuid, dst)
            drc = verified.get("drc") or {}
            payload["stitch_writeback"] = {
                "added_vias": added,
                "output_file": dst,
                "format_validation": validate_with_cli(dst).get("summary", {}),
                "drc_state": drc.get("state"),
                "drc_count": drc.get("totalCount"),
                "drc_passed": bool(verified.get("available") and drc.get("totalCount") == 0),
                "error": verified.get("error"),
            }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as e:
        print(f"[错误] {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
