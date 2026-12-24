"""板级载流温升确定性求解器（工具生态赛道 · 物理场快速求解原型）。

输入：嘉立创 EDA 专业版 .eprj3 工程 + 用户显式给出的网络电流（绝不猜测电流）。
输出：供电路径逐段电阻/电流密度/IPC-2221 温升、瓶颈段、满足温升目标的建议线宽，
      以及在隔离副本上写回加宽后的源码，并用官方 CLI format validate 复验。

单位：几何与线宽为 mil，铜厚由 LAYER_PHYS 解析为 oz 并换算为 mil（1 oz = 1.378 mil）。
边界：本求解器是静态近似，不替代热仿真与 EDA DRC；电流分配采用单源单汇最小电阻路径，
      多负载并联、过孔载流、邻近走线耦合与铜皮散热尚未建模，均在输出中显式声明。
"""
from __future__ import annotations

import heapq
import json
import math
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .eprj3 import load_project
from .model import Document, Project

OZ_TO_MIL = 1.378                 # 1 oz 铜厚 ≈ 1.378 mil ≈ 35 um
COPPER_R_MOHM = 0.6787            # R[mOhm] = 0.6787 * L[mm? no: mil] / (w[mil]*t[mil])
IPC_K_EXTERNAL = 0.048
IPC_K_INTERNAL = 0.024
EXE_CANDIDATES = [
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe",
]


@dataclass
class CurrentSpec:
    net: str
    amps: float
    source: Optional[str] = None   # "J2:2" 或 "x,y"，None 时取最远焊盘对
    sink: Optional[str] = None


@dataclass
class SegmentResult:
    record_id: str
    line_no: int
    layer: int
    width_mil: float
    length_mil: float
    resistance_mohm: float
    current_a: float
    delta_t_c: float
    recommended_width_mil: float
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass
class PathResult:
    board: str
    net: str
    amps: float
    source_label: str
    sink_label: str
    source_xy: Tuple[float, float]
    sink_xy: Tuple[float, float]
    copper_oz: float
    copper_oz_assumed: bool
    external_layers: bool
    segments: List[SegmentResult]
    total_resistance_mohm: float
    max_delta_t_c: float
    bottleneck: Optional[SegmentResult]
    target_delta_t_c: float
    assumptions: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "board": self.board,
            "net": self.net,
            "amps": self.amps,
            "source": self.source_label,
            "sink": self.sink_label,
            "source_xy": list(self.source_xy),
            "sink_xy": list(self.sink_xy),
            "copper_oz": self.copper_oz,
            "copper_oz_assumed": self.copper_oz_assumed,
            "external_layers": self.external_layers,
            "target_delta_t_c": self.target_delta_t_c,
            "total_resistance_mohm": round(self.total_resistance_mohm, 3),
            "max_delta_t_c": round(self.max_delta_t_c, 2),
            "bottleneck": self.bottleneck.__dict__ if self.bottleneck else None,
            "segments": [s.__dict__ for s in self.segments],
            "assumptions": self.assumptions,
            "warnings": self.warnings,
        }


def ipc2221_delta_t(amps: float, width_mil: float, thickness_mil: float, external: bool = True) -> float:
    """IPC-2221 经验公式：ΔT = (I / (k * A^0.44))^(1/0.725)，A = w*t (mil²)。"""
    if amps <= 0 or width_mil <= 0 or thickness_mil <= 0:
        raise ValueError("电流、线宽与铜厚必须为正数")
    k = IPC_K_EXTERNAL if external else IPC_K_INTERNAL
    area = width_mil * thickness_mil
    return (amps / (k * (area ** 0.44))) ** (1.0 / 0.725)


def ipc2221_min_width(amps: float, thickness_mil: float, target_delta_t: float = 10.0,
                      external: bool = True) -> float:
    """反解满足目标温升的最小线宽（mil）。"""
    if target_delta_t <= 0 or amps <= 0 or thickness_mil <= 0:
        raise ValueError("目标温升、电流与铜厚必须为正数")
    k = IPC_K_EXTERNAL if external else IPC_K_INTERNAL
    area = (amps / (k * (target_delta_t ** 0.725))) ** (1.0 / 0.44)
    return area / thickness_mil


def copper_oz_from_doc(doc: Document) -> Tuple[float, bool]:
    """从 LAYER_PHYS 的 material 字段解析铜厚（oz）；无法确认时返回 1oz 并标注为假设。"""
    oz: List[float] = []
    for p in doc.by_type("LAYER_PHYS"):
        mat = str(p.attrs.get("material") or "")
        m = re.search(r"(\d+(?:\.\d+)?)\s*oz", mat, re.I)
        if m:
            oz.append(float(m.group(1)))
    if oz:
        return max(oz), False
    return 1.0, True


def _q(x: float, y: float, grid: float = 0.5) -> Tuple[int, int]:
    return (round(x / grid), round(y / grid))


def _load_source_lines(path: str) -> List[str]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read().splitlines()


def _parse_record(line: str) -> Optional[Tuple[str, str, Dict]]:
    if "||" not in line:
        return None
    left, right = line.split("||", 1)
    try:
        h = json.loads(left)
        attrs = json.loads(right.rstrip("|"))
    except (ValueError, TypeError):
        return None
    if not isinstance(h, dict) or not isinstance(attrs, dict):
        return None
    return str(h.get("type", "")), str(h.get("id", "")), attrs


class BoardGeometry:
    """一块 PCB 文档的走线/过孔/焊盘几何，用于构建最小电阻路径图。"""

    def __init__(self, doc: Document, source_path: str = ""):
        self.doc = doc
        self.source_path = source_path
        self.source_lines: List[str] = _load_source_lines(source_path) if source_path and os.path.isfile(source_path) else []
        self.line_no_by_id: Dict[str, int] = {}
        self.copper_oz, self.copper_oz_assumed = copper_oz_from_doc(doc)
        self.copper_mil = self.copper_oz * OZ_TO_MIL

        # 从原始文本读取 LINE 记录行号（用于精确写回）
        if self.source_lines:
            for idx, line in enumerate(self.source_lines, 1):
                rec = _parse_record(line)
                if rec and rec[0] == "LINE":
                    self.line_no_by_id[rec[1]] = idx

        if self.source_lines:
            raw_line_count = sum(1 for l in self.source_lines if l.startswith('{"type":"LINE"'))
            if raw_line_count < len(doc.by_type("LINE")):
                raise ValueError(
                    f"源文件 {source_path} 的 LINE 记录数({raw_line_count})少于解析结果"
                    f"({len(doc.by_type('LINE'))})，拒绝写回以防错位"
                )

        self.segments: List[Dict] = []
        for p in doc.by_type("LINE"):
            a = p.attrs
            try:
                x1, y1, x2, y2 = (float(a["startX"]), float(a["startY"]),
                                  float(a["endX"]), float(a["endY"]))
                width = float(a["width"])
                layer = int(a["layerId"])
            except (KeyError, TypeError, ValueError):
                continue
            length = math.hypot(x2 - x1, y2 - y1)
            if length <= 0 or width <= 0:
                continue
            self.segments.append({
                "id": p.id, "net": str(a.get("netName") or ""), "layer": layer,
                "width": width, "length": length, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "line_no": self.line_no_by_id.get(p.id, 0),
                "resistance_mohm": COPPER_R_MOHM * length / (width * self.copper_mil),
            })

        self.vias: List[Dict] = []
        for p in doc.by_type("VIA"):
            a = p.attrs
            try:
                self.vias.append({
                    "net": str(a.get("netName") or ""),
                    "x": float(a["centerX"]), "y": float(a["centerY"]),
                })
            except (KeyError, TypeError, ValueError):
                continue

        # 焊盘坐标：PAD_NET ["PAD_NET", comp_id, pin, pad_id] + padNet → PAD.centerX/Y
        pad_coords = {}
        for p in doc.by_type("PAD"):
            a = p.attrs
            if "centerX" in a and "centerY" in a:
                try:
                    pad_coords[p.id] = (float(a["centerX"]), float(a["centerY"]))
                except (TypeError, ValueError):
                    pass
        self.pads: List[Dict] = []
        for p in doc.by_type("PAD_NET"):
            parts = []
            try:
                parts = json.loads(p.id)
            except (ValueError, TypeError):
                continue
            if not isinstance(parts, list) or len(parts) < 4:
                continue
            comp_id, pin, pad_id = parts[1], parts[2], parts[3]
            if pad_id in pad_coords:
                self.pads.append({
                    "net": str(p.attrs.get("padNet") or ""),
                    "label": f"{comp_id}:{pin}",
                    "xy": pad_coords[pad_id],
                })

        self.copper_layers = sorted({
            s["layer"] for s in self.segments
        })

    def pads_of(self, net: str) -> List[Dict]:
        return [p for p in self.pads if p["net"] == net]

    def segments_of(self, net: str) -> List[Dict]:
        return [s for s in self.segments if s["net"] == net]


def _resolve_endpoint(spec: Optional[str], pads: List[Dict], segs: List[Dict]) -> Optional[Tuple[Tuple[float, float], str]]:
    if not spec:
        return None
    spec = spec.strip()
    if "," in spec:
        try:
            x, y = spec.split(",", 1)
            return (float(x), float(y)), f"({x},{y})"
        except ValueError:
            raise ValueError(f"坐标格式错误：{spec}，应为 x,y")
    for p in pads:
        if p["label"].lower() == spec.lower():
            return p["xy"], p["label"]
    raise ValueError(f"找不到端点 {spec}；该网络可用焊盘：{', '.join(p['label'] for p in pads[:12]) or '无'}")


def solve_path(geo: BoardGeometry, spec: CurrentSpec, target_delta_t: float = 10.0) -> PathResult:
    """在最小电阻供电路径上求解逐段温升与瓶颈。"""
    if spec.amps <= 0:
        raise ValueError("电流必须大于 0 A")
    if target_delta_t <= 0:
        raise ValueError("目标温升必须大于 0 ℃")

    segs = geo.segments_of(spec.net)
    if not segs:
        raise ValueError(f"该板未找到网络 {spec.net} 的走线")
    pads = geo.pads_of(spec.net)

    src = _resolve_endpoint(spec.source, pads, segs)
    dst = _resolve_endpoint(spec.sink, pads, segs)
    assumptions: List[str] = [
        f"铜厚按 LAYER_PHYS 解析为 {geo.copper_oz:g} oz（1 oz = {OZ_TO_MIL} mil）"
        if not geo.copper_oz_assumed else
        f"工程未标明铜厚，按 {geo.copper_oz:g} oz 假设",
        "电流沿最小电阻单路径流动；未做多负载并联分流、过孔载流与铜皮散热建模",
        "采用 IPC-2221 经验公式，只作静态近似，不替代热仿真与 EDA DRC",
    ]
    warnings: List[str] = []
    if geo.copper_oz_assumed:
        warnings.append("LAYER_PHYS 未给出铜厚，结果依赖 1 oz 假设")

    if src and dst:
        source_xy, source_label = src
        sink_xy, sink_label = dst
        source_mode = "specified"
    else:
        # 焊盘实体位于 FOOTPRINT 文档，板坐标需按元件位置/旋转变换；
        # 在最小闭环中不自行推算，改为按走线端点估计，并显式声明。
        pts = [p["xy"] for p in pads]
        if len(pts) >= 2:
            best = max(((a, b) for a in pts for b in pts),
                       key=lambda ab: math.hypot(ab[0][0] - ab[1][0], ab[0][1] - ab[1][1]))
            source_xy, sink_xy = best
            assumptions.append("未指定源/汇，自动选取该网络焊盘中欧氏距离最远的一对作为供电路线端点")
        else:
            ends = [(s["x1"], s["y1"]) for s in segs] + [(s["x2"], s["y2"]) for s in segs]
            if len(ends) < 2:
                raise ValueError(f"网络 {spec.net} 的走线端点不足，无法估计供电路径")
            best = max(((a, b) for a in ends for b in ends),
                       key=lambda ab: math.hypot(ab[0][0] - ab[1][0], ab[0][1] - ab[1][1]))
            source_xy, sink_xy = best
            assumptions.append("未指定源/汇，且工程无板坐标焊盘表，自动选取该网络走线端点中距离最远的一对估计供电路径")
        source_label, sink_label = f"({source_xy[0]:g},{source_xy[1]:g})", f"({sink_xy[0]:g},{sink_xy[1]:g})"
        source_mode = "farthest_ends"

    # 构建加权图：节点=(layer, qx, qy)，边=LINE 段；VIA 连接同坐标的所有铜层
    graph: Dict[Tuple, List[Tuple[Tuple, float, Dict]]] = {}

    def add_edge(u, v, w, meta):
        graph.setdefault(u, []).append((v, w, meta))
        graph.setdefault(v, []).append((u, w, meta))

    for s in segs:
        u = (s["layer"],) + _q(s["x1"], s["y1"])
        v = (s["layer"],) + _q(s["x2"], s["y2"])
        add_edge(u, v, s["resistance_mohm"], s)

    for via in geo.vias:
        if via["net"] != spec.net:
            continue
        q = _q(via["x"], via["y"])
        for i, l1 in enumerate(geo.copper_layers):
            for l2 in geo.copper_layers[i + 1:]:
                add_edge((l1,) + q, (l2,) + q, 0.0, {"via": True})

    # 端点吸附到最近节点（同网络），允许图中有端点未精确落在焊盘中心的情况
    nodes = list(graph.keys())

    def nearest_node(xy, layer=None):
        cands = [n for n in nodes if layer is None or n[0] == layer]
        if not cands:
            return None
        return min(cands, key=lambda n: math.hypot(n[1] * 0.5 - xy[0], n[2] * 0.5 - xy[1]))

    start = nearest_node(source_xy)
    end = nearest_node(sink_xy)
    if start is None or end is None or start == end:
        raise ValueError(f"网络 {spec.net} 的走线图无法连接所选源/汇端点")

    # Dijkstra（权重为电阻 mOhm）
    dist = {start: 0.0}
    prev: Dict[Tuple, Tuple[Tuple, Dict]] = {}
    heap = [(0.0, start)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist.get(u, math.inf) + 1e-12:
            continue
        if u == end:
            break
        for v, w, meta in graph.get(u, []):
            nd = d + w
            if nd < dist.get(v, math.inf) - 1e-12:
                dist[v] = nd
                prev[v] = (u, meta)
                heapq.heappush(heap, (nd, v))
    if end not in dist:
        raise ValueError(f"网络 {spec.net} 的源/汇之间走线不连通，可能未布线或被分割")

    # 回溯路径段
    cur = end
    path_metas = []
    while cur != start:
        p, meta = prev[cur]
        if not meta.get("via"):
            path_metas.append(meta)
        cur = p
    path_metas.reverse()
    if not path_metas:
        raise ValueError(f"网络 {spec.net} 的源/汇之间只有过孔，没有走线")

    external = all(layer in (1, 2) for layer in geo.copper_layers)
    if not external:
        assumptions.append("工程含内层走线，内层按 IPC-2221 外部层系数 k=0.024 计算")
    results: List[SegmentResult] = []
    for s in path_metas:
        seg_external = s["layer"] in (1, 2)
        dt = ipc2221_delta_t(spec.amps, s["width"], geo.copper_mil, seg_external)
        rec_w = ipc2221_min_width(spec.amps, geo.copper_mil, target_delta_t, seg_external)
        results.append(SegmentResult(
            record_id=s["id"], line_no=s["line_no"], layer=s["layer"],
            width_mil=s["width"], length_mil=s["length"],
            resistance_mohm=s["resistance_mohm"], current_a=spec.amps,
            delta_t_c=dt, recommended_width_mil=rec_w,
            x1=s["x1"], y1=s["y1"], x2=s["x2"], y2=s["y2"],
        ))
    bottleneck = max(results, key=lambda r: r.delta_t_c)
    if bottleneck.delta_t_c > target_delta_t:
        warnings.append(
            f"瓶颈温升 {bottleneck.delta_t_c:.1f}℃ 超过目标 {target_delta_t:g}℃，"
            f"建议该段线宽由 {bottleneck.width_mil:g} mil 加宽至 {bottleneck.recommended_width_mil:.1f} mil"
        )
    return PathResult(
        board=geo.doc.uuid, net=spec.net, amps=spec.amps,
        source_label=source_label, sink_label=sink_label,
        source_xy=source_xy, sink_xy=sink_xy,
        copper_oz=geo.copper_oz, copper_oz_assumed=geo.copper_oz_assumed,
        external_layers=external, segments=results,
        total_resistance_mohm=dist[end], max_delta_t_c=bottleneck.delta_t_c,
        bottleneck=bottleneck, target_delta_t_c=target_delta_t,
        assumptions=assumptions, warnings=warnings,
    )


def patch_widths(source_text: str, fixes: Dict[str, float]) -> Tuple[str, List[str]]:
    """按记录 id 精确替换 LINE 的 width 字段；仅改动匹配行内的 width，其余字节不变。"""
    out_lines = source_text.splitlines()
    changed: List[str] = []
    remaining = dict(fixes)
    for idx, line in enumerate(out_lines):
        rec = _parse_record(line)
        if not rec or rec[0] != "LINE":
            continue
        rid = rec[1]
        if rid not in remaining:
            continue
        if line.count('"width":') != 1:
            return source_text, [f"记录 {rid} 的 width 字段不唯一，拒绝写回"]
        new_line = re.sub(r'"width":\s*[0-9.eE+-]+', f'"width":{remaining[rid]:.4f}', line, count=1)
        if new_line == line:
            return source_text, [f"记录 {rid} 未发生有效变更"]
        out_lines[idx] = new_line
        changed.append(rid)
        del remaining[rid]
    if remaining:
        return source_text, [f"找不到 LINE 记录：{', '.join(remaining)}"]
    return "\n".join(out_lines) + "\n", changed


def detect_cli_exe() -> str:
    exe = os.environ.get("LCEDA_PRO_EXE", "")
    if exe and os.path.isfile(exe):
        return exe
    for p in EXE_CANDIDATES:
        if os.path.isfile(p):
            return p
    return ""


def validate_with_cli(file_path: str, exe: str = "", no_schema: bool = True) -> Dict:
    """调用嘉立创 EDA CLI format validate 复验写回后的源码。"""
    exe = exe or detect_cli_exe()
    if not exe:
        return {"available": False, "error": "未找到嘉立创 EDA 专业版 CLI"}
    cmd = [exe, "format", "validate", "--file", file_path]
    if no_schema:
        cmd.append("--no-schema")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
    except Exception as e:  # pragma: no cover
        return {"available": False, "error": str(e)}
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                payload = json.loads(line)
                val = payload.get("value", {})
                return {
                    "available": True,
                    "ok": bool(val.get("ok")),
                    "summary": val.get("summary", {}),
                    "problems": val.get("problems", []),
                }
            except (ValueError, TypeError):
                pass
    return {"available": False, "error": "CLI 未返回合法 JSON", "raw": r.stdout[:400]}


def find_pcb_source(project_path: str, board_uuid: str) -> str:
    """根据工程文档 uuid 定位对应的 .epcb2 源文件。"""
    root = os.path.dirname(project_path)
    if os.path.isfile(project_path):
        # 索引文件所在目录或其父目录
        pass
    for dirpath, _, files in os.walk(root):
        for fn in files:
            if not fn.lower().endswith(".epcb2"):
                continue
            fp = os.path.join(dirpath, fn)
            for line in _load_source_lines(fp):
                if line.startswith('{"type":"DOCHEAD"') and f'"uuid":"{board_uuid}"' in line:
                    return fp
    return ""


def load_board_geometry(project_path: str, board_uuid: Optional[str] = None) -> BoardGeometry:
    """从 .eprj3 工程加载指定（或第一个）真实 PCB 文档的几何。"""
    proj: Project = load_project(project_path)
    pcbs = [d for d in proj.documents if d.doc_type == "PCB"]
    if not pcbs:
        raise ValueError("该工程没有 PCB 文档")
    if board_uuid:
        doc = next((d for d in pcbs if d.uuid == board_uuid), None)
        if doc is None:
            raise ValueError(f"找不到 PCB 文档 {board_uuid}")
    else:
        doc = max(pcbs, key=lambda d: len(d.by_type("LINE")))
    src = find_pcb_source(project_path, doc.uuid)
    return BoardGeometry(doc, src)


def run_case(project_path: str, spec: CurrentSpec, out_dir: str = "solver_out",
             board_uuid: Optional[str] = None, target_delta_t: float = 10.0,
             writeback: bool = True) -> Dict:
    """端到端跑通：解析 → 求解 → 写回隔离副本 → CLI 复验，返回可序列化结果。"""
    geo = load_board_geometry(project_path, board_uuid)
    result = solve_path(geo, spec, target_delta_t)
    payload = result.to_dict()
    if not geo.source_path:
        payload["validation"] = {"available": False, "error": "未找到该 PCB 的 .epcb2 源文件"}
        return payload
    with open(geo.source_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    base = validate_with_cli(geo.source_path)
    payload["source_file"] = geo.source_path
    payload["baseline_validation"] = base.get("summary", {"error": None, "warning": None})
    if writeback and result.bottleneck and result.bottleneck.delta_t_c > target_delta_t:
        fixes = {result.bottleneck.record_id: round(result.bottleneck.recommended_width_mil, 4)}
        fixed, changed = patch_widths(text, fixes)
        if changed:
            os.makedirs(out_dir, exist_ok=True)
            dst = os.path.join(out_dir, os.path.basename(geo.source_path))
            with open(dst, "w", encoding="utf-8", newline="") as f:
                f.write(fixed)
            after = validate_with_cli(dst)
            before_err = base.get("summary", {}).get("error", 0)
            after_err = after.get("summary", {}).get("error", 0)
            payload["writeback"] = {
                "changed_records": changed,
                "output_file": dst,
                "after_validation": after.get("summary", {}),
                "no_new_errors": after_err <= before_err,
            }
    return payload


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(
        prog="panelguard.solver",
        description="板级载流温升确定性求解器（用户给定电流，绝不猜测）",
    )
    ap.add_argument("project", help=".eprj3 工程索引文件")
    ap.add_argument("--net", required=True, help="电源/信号网络名，如 VBAT")
    ap.add_argument("--amps", required=True, type=float, help="该网络电流（A），必须由用户给出")
    ap.add_argument("--source", help="起点：Designator:Pin 或 x,y；缺省自动取最远端点")
    ap.add_argument("--sink", help="终点：Designator:Pin 或 x,y；缺省自动取最远端点")
    ap.add_argument("--board", help="指定 PCB 文档 uuid；缺省取走线最多的板")
    ap.add_argument("--target-dt", type=float, default=10.0, help="目标温升 ℃（默认 10）")
    ap.add_argument("--out", default="solver_out", help="隔离副本输出目录")
    ap.add_argument("--no-writeback", action="store_true", help="只求解，不生成加宽后的隔离副本")
    args = ap.parse_args(argv)
    try:
        payload = run_case(
            args.project, CurrentSpec(args.net, args.amps, args.source, args.sink),
            out_dir=args.out, board_uuid=args.board, target_delta_t=args.target_dt,
            writeback=not args.no_writeback,
        )
    except (ValueError, OSError) as e:
        print(f"[错误] {e}", file=__import__("sys").stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
