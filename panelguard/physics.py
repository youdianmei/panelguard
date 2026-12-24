"""板级电流场扩展物理模型：多负载树状分流、过孔载流、同网铺铜与参考平面统计。

与 solver.solve_path 的单源单汇最小电阻路径不同，本模块按真实网络的焊盘分布
构建最小电阻供电树，按电流守恒把各段电流累加为下游负载电流之和，避免把总电流
错误地压在某一个末端分支上（真实工程中最常见的瓶颈误判来源）。

边界（全部显式输出，不隐含）：
- 电流由用户显式给出；未指定各负载电流时按均分假设并明确标注，可用 load_map 给出真实分配；
- 过孔孔壁电阻按典型 1 mil (25 um) 镀铜厚度和 LAYER_PHYS 叠层总厚度估算；
- 同网铺铜仅做覆盖统计与保守提示，不把不确定的 EDA 填充面积折算成虚假的温升折减；
- 仍属 IPC-2221 静态近似，不替代热仿真、EDA DRC/ERC 与实板测试。
"""
from __future__ import annotations

import heapq
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .solver import (
    BoardGeometry,
    COPPER_R_MOHM,
    _q,
    ipc2221_delta_t,
    ipc2221_min_width,
)

COPPER_RESISTIVITY_MIL = 0.6787   # mΩ * mil² / mil，与 solver.COPPER_R_MOHM 一致
DEFAULT_PLATING_MIL = 1.0         # 典型孔壁镀铜 25 μm ≈ 1 mil
DEFAULT_BOARD_THICK_MIL = 62.0    # 典型 1.6 mm 双面板；LAYER_PHYS 可给出实测值


@dataclass
class FlowSegment:
    record_id: str
    line_no: int
    layer: int
    width_mil: float
    length_mil: float
    resistance_mohm: float
    current_a: float
    voltage_drop_mv: float
    power_mw: float
    delta_t_c: float
    recommended_width_mil: float
    x1: float
    y1: float
    x2: float
    y2: float
    pour_covered: bool = False


@dataclass
class ViaFlow:
    id: str
    x: float
    y: float
    layer_from: int
    layer_to: int
    hole_diameter_mil: float
    via_diameter_mil: float
    current_a: float
    resistance_mohm: float
    voltage_drop_mv: float
    power_mw: float
    delta_t_c: float
    plating_mil: float


@dataclass
class PourInfo:
    """POUR 矩形元信息（仅统计网络/层分布，不臆造实际填充几何）。"""
    count: int
    by_net_layer: Dict[str, int]
    reference_layers: List[int]
    rects: List[Dict]


@dataclass
class NetworkFlowResult:
    board: str
    net: str
    amps: float
    source_label: str
    sink_labels: List[str]
    sink_currents: Dict[str, float]
    load_mode: str
    copper_oz: float
    copper_oz_assumed: bool
    board_thickness_mil: float
    thickness_assumed: bool
    segments: List[FlowSegment]
    vias: List[ViaFlow]
    total_resistance_mohm: float       # 源到最远汇的树路径电阻
    max_voltage_drop_mv: float
    max_delta_t_c: float
    bottleneck: Optional[FlowSegment]
    max_via_delta_t_c: float
    target_delta_t_c: float
    pour_info: PourInfo
    assumptions: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "board": self.board,
            "net": self.net,
            "amps": self.amps,
            "source": self.source_label,
            "sinks": self.sink_labels,
            "sink_currents": {k: round(v, 4) for k, v in self.sink_currents.items()},
            "load_mode": self.load_mode,
            "copper_oz": self.copper_oz,
            "copper_oz_assumed": self.copper_oz_assumed,
            "board_thickness_mil": round(self.board_thickness_mil, 2),
            "thickness_assumed": self.thickness_assumed,
            "solver_model": "multi_load_tree",
            "target_delta_t_c": self.target_delta_t_c,
            "total_resistance_mohm": round(self.total_resistance_mohm, 3),
            "max_voltage_drop_mv": round(self.max_voltage_drop_mv, 3),
            "max_delta_t_c": round(self.max_delta_t_c, 2),
            "bottleneck": self.bottleneck.__dict__ if self.bottleneck else None,
            "segments": [s.__dict__ for s in self.segments],
            "vias": [v.__dict__ for v in self.vias],
            "max_via_delta_t_c": round(self.max_via_delta_t_c, 2),
            "pour_info": {
                "count": self.pour_info.count,
                "by_net_layer": self.pour_info.by_net_layer,
                "reference_layers": self.pour_info.reference_layers,
            },
            "assumptions": self.assumptions,
            "warnings": self.warnings,
        }


def board_thickness_mil(doc) -> Tuple[float, bool]:
    """从 LAYER_PHYS 的 thickness 累加板厚（mil）；无有效值时返回 62 mil 假设。"""
    vals = []
    for p in doc.by_type("LAYER_PHYS"):
        try:
            t = float(p.attrs.get("thickness") or 0)
            if 0.1 < t < 200:
                vals.append(t)
        except (TypeError, ValueError):
            continue
    if vals and sum(vals) >= 10:
        return sum(vals), False
    return DEFAULT_BOARD_THICK_MIL, True


def via_resistance_mohm(hole_mil: float, thickness_mil: float,
                        plating_mil: float = DEFAULT_PLATING_MIL) -> float:
    """过孔孔壁电阻：R = ρ * L / (π * d * t_plating)，单位 mΩ。"""
    if hole_mil <= 0 or thickness_mil <= 0 or plating_mil <= 0:
        raise ValueError("过孔孔径、板厚与镀铜厚度必须为正数")
    area = math.pi * hole_mil * plating_mil
    return COPPER_RESISTIVITY_MIL * thickness_mil / area


def via_delta_t_c(amps: float, hole_mil: float,
                  plating_mil: float = DEFAULT_PLATING_MIL) -> float:
    """按 IPC-2221 等效截面估算过孔温升：等效线宽 w_eq = π*d，厚度 = 镀铜厚度。"""
    return ipc2221_delta_t(amps, math.pi * hole_mil, plating_mil, external=True)


def parse_pour_rects(geo: BoardGeometry) -> PourInfo:
    """读取 POUR 矩形元信息；只做分布统计，不把未校准的坐标系当成精确几何。"""
    by_net_layer: Dict[str, int] = {}
    refs: List[int] = []
    rects: List[Dict] = []
    for p in geo.doc.by_type("POUR"):
        a = p.attrs
        net = str(a.get("netName") or "")
        try:
            layer = int(a.get("layerId") or 0)
        except (TypeError, ValueError):
            layer = 0
        key = f"{net}@L{layer}"
        by_net_layer[key] = by_net_layer.get(key, 0) + 1
        if net.upper() == "GND":
            refs.append(layer)
        path = a.get("path") or []
        if path and isinstance(path[0], list) and path[0] and path[0][0] == "R":
            r = path[0]
            rects.append({
                "id": p.id, "net": net, "layer": layer,
                "raw": [float(x) for x in r[1:5] if isinstance(x, (int, float))],
            })
    return PourInfo(len(rects), by_net_layer, sorted(set(refs)), rects)


def _compose_graph(geo: BoardGeometry, net: str, thickness_mil: float,
                   plating_mil: float = DEFAULT_PLATING_MIL):
    """构建同网电阻图：LINE 边 + VIA 边（VIA 权重为孔壁电阻）。"""
    graph: Dict[Tuple, List[Tuple[Tuple, float, str, Dict]]] = {}
    segs = geo.segments_of(net)

    def add(u, v, w, kind, meta):
        graph.setdefault(u, []).append((v, w, kind, meta))
        graph.setdefault(v, []).append((u, w, kind, meta))

    for s in segs:
        u = (s["layer"],) + _q(s["x1"], s["y1"])
        v = (s["layer"],) + _q(s["x2"], s["y2"])
        add(u, v, s["resistance_mohm"], "line", s)

    via_meta = {}
    for p in geo.doc.by_type("VIA"):
        a = p.attrs
        if str(a.get("netName") or "") != net:
            continue
        try:
            x, y = float(a["centerX"]), float(a["centerY"])
            hole = float(a.get("holeDiameter") or 0)
            dia = float(a.get("viaDiameter") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if hole <= 0:
            continue
        q = _q(x, y)
        r = via_resistance_mohm(hole, thickness_mil, plating_mil)
        via_meta[p.id] = {
            "id": p.id, "x": x, "y": y, "hole": hole, "diameter": dia,
            "resistance_mohm": r, "plating_mil": plating_mil,
        }
        layers = geo.copper_layers
        for i, l1 in enumerate(layers):
            for l2 in layers[i + 1:]:
                add((l1,) + q, (l2,) + q, r, "via", via_meta[p.id])
    return graph, segs, via_meta


def solve_network(geo: BoardGeometry, net: str, amps: float,
                  source: Optional[str] = None,
                  sinks: Optional[List[str]] = None,
                  load_map: Optional[Dict[str, float]] = None,
                  target_delta_t: float = 10.0,
                  cli_pads: Optional[List[Dict]] = None,
                  plating_mil: float = DEFAULT_PLATING_MIL) -> NetworkFlowResult:
    """按最小电阻供电树求解多负载电流分配与逐段温升。

    source / sinks 支持 "Designator:Pin" 或 "x,y"；source 缺省时自动选取使全树
    总电阻最小的焊盘；sinks 缺省时取同一连续走线分量内的其余全部焊盘。
    """
    if amps <= 0:
        raise ValueError("电流必须大于 0 A")
    if target_delta_t <= 0:
        raise ValueError("目标温升必须大于 0 ℃")

    thickness_mil, thickness_assumed = board_thickness_mil(geo.doc)
    graph, segs, via_meta = _compose_graph(geo, net, thickness_mil, plating_mil)
    if not segs:
        raise ValueError(f"该板未找到网络 {net} 的走线")

    cli_net_pads = [p for p in (cli_pads or []) if p.get("net") == net
                    and p.get("x") is not None and p.get("y") is not None]
    pads = ([{"label": p["label"], "xy": (float(p["x"]), float(p["y"]))} for p in cli_net_pads]
            if cli_net_pads else geo.pads_of(net))
    if len(pads) < 2:
        if cli_net_pads:
            raise ValueError(f"网络 {net} 只定位到 {len(pads)} 个焊盘，无法确定多负载供电树")
        raise ValueError(f"网络 {net} 缺少板坐标焊盘，请启用 CLI 焊盘校准或使用 solve_path")

    nodes = list(graph.keys())
    if not nodes:
        raise ValueError(f"网络 {net} 的走线图为空")

    def nearest_node(xy):
        return min(nodes, key=lambda n: math.hypot(n[1] * 0.5 - xy[0], n[2] * 0.5 - xy[1]))

    def resolve(label: str):
        label = label.strip()
        if "," in label:
            try:
                x, y = label.split(",", 1)
                return (float(x), float(y)), f"({x},{y})"
            except ValueError:
                raise ValueError(f"坐标格式错误：{label}，应为 x,y")
        for p in pads:
            if p["label"].lower() == label.lower():
                return p["xy"], p["label"]
        raise ValueError(f"找不到端点 {label}；该网络可用焊盘：{', '.join(p['label'] for p in pads[:12])}")

    def dijkstra(start):
        dist = {start: 0.0}
        prev: Dict[Tuple, Tuple[Tuple, float, str, Dict]] = {}
        pq = [(0.0, start)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist.get(u, math.inf) + 1e-12:
                continue
            for v, w, kind, meta in graph.get(u, []):
                nd = d + w
                if nd < dist.get(v, math.inf) - 1e-12:
                    dist[v] = nd
                    prev[v] = (u, w, kind, meta)
                    heapq.heappush(pq, (nd, v))
        return dist, prev

    pad_nodes = [(p["label"], p["xy"], nearest_node(p["xy"])) for p in pads]
    assumptions: List[str] = [
        f"铜厚按 LAYER_PHYS 解析为 {geo.copper_oz:g} oz（1 oz = 1.378 mil）"
        if not geo.copper_oz_assumed else f"工程未标明铜厚，按 {geo.copper_oz:g} oz 假设",
        f"板厚按 LAYER_PHYS 累加为 {thickness_mil:.1f} mil"
        if not thickness_assumed else f"工程未标明板厚，按 {thickness_mil:g} mil 假设",
        f"过孔按典型 {plating_mil:g} mil 镀铜壁建模，孔壁电阻 R=ρL/(πdt)，温升按 IPC-2221 等效截面近似",
        "供电拓扑为最小电阻生成树，各段电流等于其下游负载电流之和；采用 IPC-2221 静态近似，不替代热仿真与 EDA DRC",
    ]
    warnings: List[str] = []
    if geo.copper_oz_assumed:
        warnings.append("LAYER_PHYS 未给出铜厚，结果依赖 1 oz 假设")
    if thickness_assumed:
        warnings.append("LAYER_PHYS 未给出有效板厚，过孔电阻依赖 62 mil 假设")
    if cli_net_pads:
        assumptions.append("焊盘板坐标由嘉立创 EDA CLI getAllPinsByPrimitiveId 实测读取，未自行推算")
    else:
        warnings.append("未启用 CLI 焊盘坐标校准，源/汇按走线端点估计")

    pour_info = parse_pour_rects(geo)
    if pour_info.count:
        assumptions.append(
            f"工程含 {pour_info.count} 个 POUR 铺铜区（{', '.join(f'{k}:{v}' for k, v in pour_info.by_net_layer.items())}）；"
            "因铺铜实际填充宽度需 EDA 重算，未把铺铜面积折算为温升折减，结果偏保守"
        )

    # 自动选择源：使从该焊盘到其它焊盘的树总电阻最小者（典型为电源入口连接器）
    if source:
        src_xy, src_label = resolve(source)
        src_node = nearest_node(src_xy)
    else:
        best = None
        for label, xy, node in pad_nodes:
            dist, _ = dijkstra(node)
            reach = [dist[n] for _, _, n in pad_nodes if n in dist and n != node]
            cost = sum(reach) + 10.0 * (len(pad_nodes) - 1 - len(reach))
            if best is None or cost < best[0]:
                best = (cost, label, xy, node, len(reach))
        _, src_label, src_xy, src_node, reach_cnt = best
        assumptions.append(
            f"未指定电源入口，自动选取使供电树总电阻最小的焊盘 {src_label} 作为电流源"
            f"（可达其余 {reach_cnt}/{len(pad_nodes) - 1} 个焊盘）"
        )
        if reach_cnt < len(pad_nodes) - 1:
            warnings.append("该网络焊盘分属多个不相连的走线分量，本树仅覆盖与源相连的分量")

    dist, prev = dijkstra(src_node)
    sink_map: Dict[str, Tuple[Tuple[float, float], Tuple]] = {}
    if sinks:
        for label in sinks:
            xy, lab = resolve(label)
            n = nearest_node(xy)
            if n not in dist:
                raise ValueError(f"负载 {lab} 与电源入口 {src_label} 之间走线不连通")
            sink_map[lab] = (xy, n)
    else:
        for label, xy, node in pad_nodes:
            if label == src_label or node == src_node:
                continue
            if node in dist:
                sink_map[label] = (xy, node)
    if not sink_map:
        raise ValueError(f"网络 {net} 在电源入口 {src_label} 所在分量内没有其它负载焊盘")

    if load_map:
        unknown = set(load_map) - set(sink_map)
        if unknown:
            raise ValueError(f"load_map 含未知负载：{', '.join(sorted(unknown))}")
        total = sum(load_map.values())
        if abs(total - amps) > 1e-6:
            raise ValueError(f"load_map 电流之和 {total:g} A 与给定总电流 {amps:g} A 不一致")
        sink_currents = {lab: float(load_map[lab]) for lab in sink_map}
        load_mode = "user_load_map"
        assumptions.append("各负载电流由用户通过 load_map 显式给定")
    else:
        each = amps / len(sink_map)
        sink_currents = {lab: each for lab in sink_map}
        load_mode = "equal_split"
        assumptions.append(
            f"未提供各负载实测电流，按 {len(sink_map)} 个负载均分 {amps:g} A（每路 {each:g} A）；"
            "可用 --load-map 指定真实分配"
        )
        warnings.append("负载电流为均分假设，实际器件电流不同会改变瓶颈位置")

    # 沿生成树反向累加各边电流
    edge_current: Dict[Tuple, float] = {}
    for lab, (_xy, node) in sink_map.items():
        cur = node
        while cur != src_node and cur in prev:
            up, _w, _kind, meta = prev[cur]
            key = ("line", meta["id"]) if _kind == "line" else ("via", meta["id"], up, cur)
            edge_current[key] = edge_current.get(key, 0.0) + sink_currents[lab]
            cur = up

    # 逐段结果
    external = all(layer in (1, 2) for layer in geo.copper_layers)
    if not external:
        assumptions.append("工程含内层走线，内层按 IPC-2221 内层系数 k=0.024 计算")
    line_by_id = {s["id"]: s for s in segs}
    flow_segs: List[FlowSegment] = []
    for (kind, rid), cur in edge_current.items():
        if kind != "line":
            continue
        s = line_by_id[rid]
        seg_ext = s["layer"] in (1, 2)
        dt = ipc2221_delta_t(cur, s["width"], geo.copper_mil, seg_ext)
        rec_w = ipc2221_min_width(cur, geo.copper_mil, target_delta_t, seg_ext)
        flow_segs.append(FlowSegment(
            record_id=rid, line_no=s["line_no"], layer=s["layer"],
            width_mil=s["width"], length_mil=s["length"],
            resistance_mohm=s["resistance_mohm"], current_a=cur,
            voltage_drop_mv=cur * s["resistance_mohm"],
            power_mw=cur * cur * s["resistance_mohm"],
            delta_t_c=dt, recommended_width_mil=rec_w,
            x1=s["x1"], y1=s["y1"], x2=s["x2"], y2=s["y2"],
        ))
    flow_segs.sort(key=lambda x: x.delta_t_c, reverse=True)
    bottleneck = flow_segs[0] if flow_segs else None

    # 逐过孔结果：同一过孔可能被多条树边共用，按经过它的电流求和
    via_current: Dict[str, float] = {}
    via_layers: Dict[str, Tuple[int, int]] = {}
    for key, amp in edge_current.items():
        if len(key) != 4 or key[0] != "via":
            continue
        _, rid, up, cur = key
        via_current[rid] = via_current.get(rid, 0.0) + amp
        via_layers[rid] = (up[0], cur[0])
    flow_vias: List[ViaFlow] = []
    for vid, amp in via_current.items():
        meta = via_meta.get(vid)
        if not meta:
            continue
        l1, l2 = via_layers.get(vid, (1, 2))
        r = meta["resistance_mohm"]
        flow_vias.append(ViaFlow(
            id=vid, x=meta["x"], y=meta["y"], layer_from=l1, layer_to=l2,
            hole_diameter_mil=meta["hole"], via_diameter_mil=meta["diameter"],
            current_a=amp, resistance_mohm=r,
            voltage_drop_mv=amp * r, power_mw=amp * amp * r,
            delta_t_c=via_delta_t_c(amp, meta["hole"], plating_mil),
            plating_mil=plating_mil,
        ))
    flow_vias.sort(key=lambda x: x.delta_t_c, reverse=True)
    max_via_dt = flow_vias[0].delta_t_c if flow_vias else 0.0

    max_dist = max(dist[n] for _, n in sink_map.values() if n in dist)
    max_drop = max((s.voltage_drop_mv for s in flow_segs), default=0.0)
    max_dt = bottleneck.delta_t_c if bottleneck else 0.0
    if bottleneck and bottleneck.delta_t_c > target_delta_t:
        warnings.append(
            f"瓶颈温升 {bottleneck.delta_t_c:.1f}℃ 超过目标 {target_delta_t:g}℃，"
            f"该段电流 {bottleneck.current_a:g} A，建议线宽 {bottleneck.width_mil:g} → {bottleneck.recommended_width_mil:.1f} mil"
        )
    if max_via_dt > target_delta_t:
        warnings.append(f"过孔最高温升 {max_via_dt:.1f}℃ 超过目标 {target_delta_t:g}℃，需增加并联过孔或加大孔径")

    return NetworkFlowResult(
        board=geo.doc.uuid, net=net, amps=amps,
        source_label=src_label, sink_labels=sorted(sink_map),
        sink_currents=sink_currents, load_mode=load_mode,
        copper_oz=geo.copper_oz, copper_oz_assumed=geo.copper_oz_assumed,
        board_thickness_mil=thickness_mil, thickness_assumed=thickness_assumed,
        segments=flow_segs, vias=flow_vias,
        total_resistance_mohm=max_dist, max_voltage_drop_mv=max_drop,
        max_delta_t_c=max_dt, bottleneck=bottleneck,
        max_via_delta_t_c=max_via_dt, target_delta_t_c=target_delta_t,
        pour_info=pour_info, assumptions=assumptions, warnings=warnings,
    )
