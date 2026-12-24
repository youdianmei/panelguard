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
                    "id": p.id,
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


def solve_path(geo: BoardGeometry, spec: CurrentSpec, target_delta_t: float = 10.0,
               cli_pads: Optional[List[Dict]] = None) -> PathResult:
    """在最小电阻供电路径上求解逐段温升与瓶颈。

    cli_pads 由 CLI getAllPinsByPrimitiveId 提供（含 designator/pin/x/y/net）；
    未提供时回退到走线端点估计，并在 assumptions/warnings 中显式声明。
    """
    if spec.amps <= 0:
        raise ValueError("电流必须大于 0 A")
    if target_delta_t <= 0:
        raise ValueError("目标温升必须大于 0 ℃")

    segs = geo.segments_of(spec.net)
    if not segs:
        raise ValueError(f"该板未找到网络 {spec.net} 的走线")
    cli_net_pads = [p for p in (cli_pads or []) if p.get("net") == spec.net
                    and p.get("x") is not None and p.get("y") is not None]
    pads = ([{"label": p["label"], "xy": (float(p["x"]), float(p["y"]))} for p in cli_net_pads]
            if cli_net_pads else geo.pads_of(spec.net))

    # 先构建加权图（节点=(layer, qx, qy)，边=LINE 段；VIA 连接同坐标的所有铜层）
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

    nodes = list(graph.keys())

    def nearest_node(xy):
        return min(nodes, key=lambda n: math.hypot(n[1] * 0.5 - xy[0], n[2] * 0.5 - xy[1]))

    # 连通分量标记：同一网络可能因铜皮/元件引脚分成多段连续走线，
    # 求解器只计算连续走线铜上的路径，不臆造跨分量连接。
    comp_id: Dict[Tuple, int] = {}
    comp_size: Dict[int, int] = {}
    cid = 0
    for n in nodes:
        if n in comp_id:
            continue
        stack = [n]
        comp_id[n] = cid
        members = []
        while stack:
            cur = stack.pop()
            members.append(cur)
            for nxt, _w, _m in graph.get(cur, []):
                if nxt not in comp_id:
                    comp_id[nxt] = cid
                    stack.append(nxt)
        comp_size[cid] = len(members)
        cid += 1
    n_components = cid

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
    if cli_net_pads:
        assumptions.append("焊盘板坐标由嘉立创 EDA CLI getAllPinsByPrimitiveId 实测读取，未自行推算")
    else:
        warnings.append("未启用 CLI 焊盘坐标校准，源/汇按走线端点估计")
    if n_components > 1:
        assumptions.append(f"该网络走线按实际铜连通性分为 {n_components} 个独立分量，只在同一连续走线分量内求解")
        warnings.append(f"该网络有 {n_components} 个不相连的走线分量，分量间可能依赖铜皮或元件引脚连接，需人工核实")

    src = _resolve_endpoint(spec.source, pads, segs)
    dst = _resolve_endpoint(spec.sink, pads, segs)
    if src and dst:
        source_xy, source_label = src
        sink_xy, sink_label = dst
        # 显式指定时，两个端点需落在同一连续走线分量内
        s_node, e_node = nearest_node(source_xy), nearest_node(sink_xy)
        if comp_id[s_node] != comp_id[e_node]:
            raise ValueError(
                f"网络 {spec.net} 的 {source_label} 与 {sink_label} 不在同一段连续走线上"
                f"（该网络共 {n_components} 个走线分量，可能靠铜皮或元件引脚跨接）；"
                "求解器不臆造跨分量连接，请指定同一连续铜上的两端点"
            )
    else:
        # 自动模式：按焊盘归属的连续走线分量分组，选最大分量内距离最远的一对焊盘
        by_comp: Dict[int, List[Tuple[Tuple[float, float], str]]] = {}
        for p in pads:
            by_comp.setdefault(comp_id[nearest_node(p["xy"])], []).append((p["xy"], p["label"]))
        if by_comp:
            best_comp = max(by_comp, key=lambda c: (len(by_comp[c]), comp_size.get(c, 0)))
            group = by_comp[best_comp]
            if len(group) < 2:
                raise ValueError(f"网络 {spec.net} 最大连续走线分量内仅有 {len(group)} 个定位焊盘")
            best = max(((a, b) for a in group for b in group),
                       key=lambda ab: math.hypot(ab[0][0][0] - ab[1][0][0], ab[0][0][1] - ab[1][0][1]))
            (source_xy, sl), (sink_xy, dl) = best
            source_label, sink_label = sl, dl
            assumptions.append("未指定源/汇，自动选取最大连续走线分量内距离最远的一对焊盘作为供电路径端点")
        else:
            # 无焊盘坐标：在最大连通分量内取最远两个走线端点
            best_comp = max(comp_size, key=comp_size.get)
            comp_nodes = [n for n, c in comp_id.items() if c == best_comp]
            end_xy = [(n[1] * 0.5, n[2] * 0.5) for n in comp_nodes]
            best = max(((a, b) for a in end_xy for b in end_xy),
                       key=lambda ab: math.hypot(ab[0][0] - ab[1][0], ab[0][1] - ab[1][1]))
            source_xy, sink_xy = best
            source_label, sink_label = f"({source_xy[0]:g},{source_xy[1]:g})", f"({sink_xy[0]:g},{sink_xy[1]:g})"
            assumptions.append("未指定源/汇且无可用焊盘坐标，自动选取最大连续走线分量内最远两端点估计供电路径")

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


def _point_seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _seg_seg_dist(a, b) -> float:
    """两条线段的最短距离（mil）。"""
    ax1, ay1, ax2, ay2 = a["x1"], a["y1"], a["x2"], a["y2"]
    bx1, by1, bx2, by2 = b["x1"], b["y1"], b["x2"], b["y2"]
    # 先判相交
    def cross(ox, oy, px, py, qx, qy):
        return (px - ox) * (qy - oy) - (py - oy) * (qx - ox)
    c1 = cross(ax1, ay1, ax2, ay2, bx1, by1)
    c2 = cross(ax1, ay1, ax2, ay2, bx2, by2)
    c3 = cross(bx1, by1, bx2, by2, ax1, ay1)
    c4 = cross(bx1, by1, bx2, by2, ax2, ay2)
    if c1 * c2 < 0 and c3 * c4 < 0:
        return 0.0
    return min(
        _point_seg_dist(ax1, ay1, bx1, by1, bx2, by2),
        _point_seg_dist(ax2, ay2, bx1, by1, bx2, by2),
        _point_seg_dist(bx1, by1, ax1, ay1, ax2, ay2),
        _point_seg_dist(bx2, by2, ax1, ay1, ax2, ay2),
    )


def max_safe_width(geo: BoardGeometry, seg: SegmentResult, net: str,
                   clearance_mil: float = 1.0, margin_mil: float = 2.0) -> float:
    """按同层异网走线/过孔的外缘最小间距，估算该段可加宽到的最大安全线宽。

    考虑对方走线的半宽/过孔半径，并留 clearance + 余量（覆盖未建模的焊盘半径）。
    这是保守静态估算，最终仍须以原生 DRC 门禁为准。
    """
    allowance = math.inf
    for other in geo.segments:
        if other["id"] == seg.record_id or other["layer"] != seg.layer:
            continue
        if other["net"] == net:
            continue
        gap = _seg_seg_dist(seg.__dict__, other) - other["width"] / 2.0 - clearance_mil - margin_mil
        allowance = min(allowance, gap)
    via_radius = {}
    for p in geo.doc.by_type("VIA"):
        try:
            via_radius[p.id] = float(p.attrs.get("viaDiameter") or 24.0) / 2.0
        except (TypeError, ValueError):
            via_radius[p.id] = 12.0
    for v in geo.vias:
        if v["net"] == net:
            continue
        gap = _point_seg_dist(v["x"], v["y"], seg.x1, seg.y1, seg.x2, seg.y2) - via_radius.get(v.get("id"), 12.0) - clearance_mil - margin_mil
        allowance = min(allowance, gap)
    if not math.isfinite(allowance):
        return seg.recommended_width_mil
    # allowance = 中心线距 - 对方半宽 - clearance - 余量 = 允许的最大半宽
    return max(seg.width_mil, 2.0 * allowance)


def patch_widths(source_text: str, fixes: Dict[str, float]) -> Tuple[str, List[str]]:
    """按记录 id 精确替换 LINE 的 width 字段；仅改动匹配行内的 width，其余字节不变。

    必须保留原始行尾与「文件末尾是否有换行」：实测证明额外补一个末尾换行会让
    EDA 原生 DRC 误报 2 项与本改动无关的 L2 No Connection，属于写回器引入的伪违规。
    """
    out_lines = source_text.splitlines(keepends=True)
    changed: List[str] = []
    remaining = dict(fixes)
    for idx, raw in enumerate(out_lines):
        line = raw.rstrip("\r\n")
        eol = raw[len(line):]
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
        out_lines[idx] = new_line + eol
        changed.append(rid)
        del remaining[rid]
    if remaining:
        return source_text, [f"找不到 LINE 记录：{', '.join(remaining)}"]
    return "".join(out_lines), changed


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


def _copy_project_tree(project_path: str, dst_root: str) -> str:
    """把工程所在目录树完整复制到隔离目录，返回新 .eprj3 路径。"""
    import shutil
    root = os.path.dirname(os.path.abspath(project_path))
    rel = os.path.relpath(os.path.abspath(project_path), root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules")]
        target = os.path.join(dst_root, os.path.relpath(dirpath, root))
        os.makedirs(target, exist_ok=True)
        for fn in filenames:
            src = os.path.join(dirpath, fn)
            if os.path.getsize(src) > 30 * 1024 * 1024:
                continue  # 跳过超大非工程附件
            shutil.copy2(src, os.path.join(target, fn))
    return os.path.join(dst_root, rel)


def verify_writeback_drc(project_path: str, board_uuid: str, patched_source_path: str,
                         exe: str = "", rebuild_pour: bool = True) -> Dict:
    """在完整工程隔离副本上替换 .epcb2 并运行原生 DRC，验证不新增违规。

    默认先重建铺铜（rebuildAllCopperRegions），避免旧 POURED 填充造成伪违规。
    """
    import shutil
    import tempfile
    from .cli_bridge import drc_with_repour, probe_board
    root = os.path.dirname(os.path.abspath(project_path))
    original_src = find_pcb_source(project_path, board_uuid)
    if not original_src:
        return {"available": False, "error": "未找到该 PCB 的原始 .epcb2 源文件"}
    rel_src = os.path.relpath(os.path.abspath(original_src), root)
    if rel_src.startswith(".."):
        return {"available": False, "error": "原始源文件不在工程目录树内"}
    with open(patched_source_path, "r", encoding="utf-8", newline="") as f:
        content = f.read()
    tmp = tempfile.mkdtemp(prefix="panelguard_drc_")
    try:
        copy_eprj = _copy_project_tree(project_path, tmp)
        patched_copy = os.path.join(tmp, rel_src)
        with open(patched_copy, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        if rebuild_pour:
            probed = drc_with_repour(copy_eprj, board_uuid, exe=exe)
            return {"available": probed.get("available", False), "drc": probed, "error": probed.get("error")}
        probed = probe_board(copy_eprj, board_uuid, with_drc=True, exe=exe)
        return {
            "available": probed.get("available", False),
            "drc": probed.get("drc"),
            "error": probed.get("error"),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def drc_guided_width(current_width: float, drc: Dict, record_id: str,
                     margin_mil: float = 0.9) -> Optional[float]:
    """根据原生 DRC 的 Safe Spacing 违规量，给出下一步折减后的线宽。"""
    violations = (drc or {}).get("violations") or []
    deltas = []
    for v in violations:
        if v.get("errorType") != "Safe Spacing" or v.get("obj1") != record_id:
            continue
        try:
            gap = float(v.get("clearance", 0)) - float(v.get("minDistance", 0))
        except (TypeError, ValueError):
            continue
        deltas.append(max(0.0, gap) + margin_mil)
    if not deltas:
        return None
    return max(1.0, current_width - 2.0 * max(deltas))


def _network_as_path_result(flow):
    """把多负载树结果适配成报告渲染器所需的 PathResult 形态（不丢字段）。"""
    from .solver import PathResult, SegmentResult
    segs = [SegmentResult(
        record_id=s.record_id, line_no=s.line_no, layer=s.layer,
        width_mil=s.width_mil, length_mil=s.length_mil,
        resistance_mohm=s.resistance_mohm, current_a=s.current_a,
        delta_t_c=s.delta_t_c, recommended_width_mil=s.recommended_width_mil,
        x1=s.x1, y1=s.y1, x2=s.x2, y2=s.y2,
    ) for s in flow.segments]
    first = flow.segments[0] if flow.segments else None
    src_xy = (first.x1, first.y1) if first else (0.0, 0.0)
    sink_xy = (first.x2, first.y2) if first else (0.0, 0.0)
    bn = flow.bottleneck
    bn_seg = SegmentResult(
        record_id=bn.record_id, line_no=bn.line_no, layer=bn.layer,
        width_mil=bn.width_mil, length_mil=bn.length_mil,
        resistance_mohm=bn.resistance_mohm, current_a=bn.current_a,
        delta_t_c=bn.delta_t_c, recommended_width_mil=bn.recommended_width_mil,
        x1=bn.x1, y1=bn.y1, x2=bn.x2, y2=bn.y2,
    ) if bn else None
    return PathResult(
        board=flow.board, net=flow.net, amps=flow.amps,
        source_label=flow.source_label, sink_label="、".join(flow.sink_labels),
        source_xy=src_xy, sink_xy=sink_xy,
        copper_oz=flow.copper_oz, copper_oz_assumed=flow.copper_oz_assumed,
        external_layers=all(layer in (1, 2) for layer in (s.layer for s in segs)),
        segments=segs, total_resistance_mohm=flow.total_resistance_mohm,
        max_delta_t_c=flow.max_delta_t_c, bottleneck=bn_seg,
        target_delta_t_c=flow.target_delta_t_c,
        assumptions=flow.assumptions, warnings=flow.warnings,
    )


def run_case(project_path: str, spec: CurrentSpec, out_dir: str = "solver_out",
             board_uuid: Optional[str] = None, target_delta_t: float = 10.0,
             writeback: bool = True, use_cli: bool = True,
             cli_drc_verify: bool = True, multi_load: bool = True,
             sinks: Optional[List[str]] = None,
             load_map: Optional[Dict[str, float]] = None,
             rebuild_pour: bool = True) -> Dict:
    """端到端：CLI 焊盘校准 → 多负载树/单路径求解 → DRC 门禁改版 → HTML 报告。"""
    from .cli_bridge import probe_board
    from .thermal_report import render_thermal_report

    geo = load_board_geometry(project_path, board_uuid)
    cli_pads: Optional[List[Dict]] = None
    cli_drc = None
    if use_cli:
        probed = probe_board(project_path, geo.doc.uuid, with_drc=True)
        if probed.get("available"):
            cli_pads = probed.get("pads") or None
            cli_drc = probed.get("drc")

    flow = None
    if multi_load and cli_pads:
        from .physics import solve_network
        try:
            flow = solve_network(
                geo, spec.net, spec.amps, source=spec.source, sinks=sinks,
                load_map=load_map, target_delta_t=target_delta_t, cli_pads=cli_pads,
            )
        except ValueError:
            flow = None  # 回退到单路径模式，由 solve_path 给出明确错误
    if flow is not None:
        result = _network_as_path_result(flow)
        payload = flow.to_dict()
        payload["sink"] = "、".join(flow.sink_labels)
        payload["max_voltage_drop_mv"] = flow.max_voltage_drop_mv
    else:
        result = solve_path(geo, spec, target_delta_t, cli_pads=cli_pads)
        payload = result.to_dict()
    payload["cli_drc"] = cli_drc
    payload["cli_pads_count"] = len(cli_pads or [])
    from .return_path import analyze_return_paths
    payload["return_path"] = analyze_return_paths(geo)
    if not geo.source_path:
        payload["validation"] = {"available": False, "error": "未找到该 PCB 的 .epcb2 源文件"}
        return payload
    with open(geo.source_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    base = validate_with_cli(geo.source_path)
    payload["source_file"] = geo.source_path
    payload["baseline_validation"] = base.get("summary", {"error": None, "warning": None})

    # 优先走「重建铺铜 + 二分自适应加宽 + 原生 DRC 门禁」的新闭环
    if (flow is not None and writeback and result.bottleneck
            and result.bottleneck.delta_t_c > target_delta_t
            and use_cli and cli_drc_verify and rebuild_pour):
        from .remediation import adaptive_widen, build_strategies
        extend = all(layer in (1, 2) for layer in geo.copper_layers)
        widen = adaptive_widen(
            project_path, geo.doc.uuid, geo, result.bottleneck.record_id,
            result.bottleneck.width_mil, result.bottleneck.current_a,
            result.bottleneck.recommended_width_mil, target_delta_t,
            out_dir=out_dir, external=extend,
        )
        payload["writeback"] = widen
        payload["strategies"] = build_strategies(widen, target_delta_t,
                                                 geo.copper_mil, extend)
        os.makedirs(out_dir, exist_ok=True)
        report_path = os.path.join(out_dir, "载流温升报告.html")
        with open(report_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(render_thermal_report(geo, result, payload))
        payload["report_html"] = report_path
        return payload

    if writeback and result.bottleneck and result.bottleneck.delta_t_c > target_delta_t:
        thermal_width = result.bottleneck.recommended_width_mil
        safe_width = max_safe_width(geo, result.bottleneck, result.net)
        write_width = min(thermal_width, safe_width)
        rid = result.bottleneck.record_id
        os.makedirs(out_dir, exist_ok=True)
        dst = os.path.join(out_dir, os.path.basename(geo.source_path))
        before_err = base.get("summary", {}).get("error", 0)
        max_iter = 6 if (cli_drc_verify and use_cli) else 1
        iterations: List[Dict] = []
        wb: Dict = {
            "changed_records": [rid],
            "thermal_width_mil": round(thermal_width, 2),
            "static_spacing_limit_mil": round(safe_width, 2),
            "spacing_limited": safe_width < thermal_width - 0.01,
            "output_file": dst,
            "iterations": iterations,
        }
        for step in range(max_iter):
            fixed, changed = patch_widths(text, {rid: round(write_width, 4)})
            if not changed:
                break
            with open(dst, "w", encoding="utf-8", newline="") as f:
                f.write(fixed)
            after = validate_with_cli(dst)
            after_err = after.get("summary", {}).get("error", 0)
            wb.update({
                "manufacturable_width_mil": round(write_width, 2),
                "after_validation": after.get("summary", {}),
                "no_new_errors": after_err <= before_err,
            })
            if not (cli_drc_verify and use_cli):
                break
            verified = verify_writeback_drc(project_path, geo.doc.uuid, dst)
            drc = verified.get("drc")
            wb["cli_drc_after"] = drc
            wb["cli_drc_error"] = verified.get("error")
            cnt = (drc or {}).get("totalCount")
            iterations.append({"width_mil": round(write_width, 2), "drc_count": cnt,
                               "state": (drc or {}).get("state")})
            if drc and cnt == 0:
                wb["cli_drc_no_new_violations"] = True
                wb["converged"] = True
                break
            wb["cli_drc_no_new_violations"] = False
            nxt = drc_guided_width(write_width, drc, rid) if drc else None
            if nxt is None or nxt >= write_width - 0.1 or step == max_iter - 1 or nxt <= result.bottleneck.width_mil:
                wb["converged"] = False
                break
            write_width = nxt
        achievable_dt = ipc2221_delta_t(
            spec.amps, wb.get("manufacturable_width_mil", result.bottleneck.width_mil),
            geo.copper_mil, result.external_layers)
        wb["achievable_delta_t_c"] = round(achievable_dt, 2)
        payload["writeback"] = wb
    os.makedirs(out_dir, exist_ok=True)
    report_path = os.path.join(out_dir, "载流温升报告.html")
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(render_thermal_report(geo, result, payload))
    payload["report_html"] = report_path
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
    ap.add_argument("--no-cli", action="store_true", help="不启用 CLI 焊盘校准与原生 DRC（快速离线模式）")
    ap.add_argument("--no-cli-drc", action="store_true", help="跳过写回副本的原生 DRC 复验")
    ap.add_argument("--sinks", help="多负载树模式：逗号分隔的负载焊盘，如 C1:2,U1:1,U1:3；缺省取同分量全部焊盘")
    ap.add_argument("--load-map", help="多负载树模式：各负载电流，如 C1:2=1,U1:1=1,U1:3=1（之和须等于 --amps）")
    ap.add_argument("--single-path", action="store_true", help="使用旧的单源单汇最小电阻路径模型（默认多负载树）")
    ap.add_argument("--no-rebuild-pour", action="store_true", help="DRC 前不重建铺铜（不推荐，会产生旧铜皮伪违规）")
    args = ap.parse_args(argv)
    try:
        sinks = [x.strip() for x in args.sinks.split(",") if x.strip()] if args.sinks else None
        load_map = None
        if args.load_map:
            load_map = {}
            for item in args.load_map.split(","):
                k, v = item.split("=", 1)
                load_map[k.strip()] = float(v)
        payload = run_case(
            args.project, CurrentSpec(args.net, args.amps, args.source, args.sink),
            out_dir=args.out, board_uuid=args.board, target_delta_t=args.target_dt,
            writeback=not args.no_writeback, use_cli=not args.no_cli,
            cli_drc_verify=not args.no_cli_drc, multi_load=not args.single_path,
            sinks=sinks, load_map=load_map, rebuild_pour=not args.no_rebuild_pour,
        )
    except (ValueError, OSError) as e:
        print(f"[错误] {e}", file=__import__("sys").stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
