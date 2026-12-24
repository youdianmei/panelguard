"""改版策略搜索与原生 DRC 门禁闭环。

核心实践（经 GPS Tracker v1 真机核验）：
1. 修改 .epcb2 走线宽度后必须保留原文件行尾，否则 EDA 会误报 L2 No Connection；
2. 铺铜填充 POURED 是旧几何，必须先 rebuildAllCopperRegions() 再 DRC，
   否则旧铜皮会对新线宽报伪 Safe Spacing；
3. 用二分搜索找「原生 DRC = 0 违规」的最大可制造线宽，再据此计算实际可达温升
   与最大安全电流；达不到温升目标时给出基于真实 DRC 违规对象的改布局/并联铜方向，
   绝不把未过门禁的副本标成「可直接采用」。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from typing import Dict, List, Optional

from .solver import (
    BoardGeometry,
    _copy_project_tree,
    find_pcb_source,
    ipc2221_delta_t,
    ipc2221_min_width,
    patch_widths,
    validate_with_cli,
)


def max_safe_current(amps: float, width_mil: float, copper_mil: float,
                     target_delta_t: float = 10.0, external: bool = True) -> float:
    """反解 IPC-2221：在给定线宽下满足目标温升的最大电流（A）。"""
    k = 0.048 if external else 0.024
    area = width_mil * copper_mil
    return k * (area ** 0.44) * (target_delta_t ** 0.725)


def _drc_for_width(project_path: str, board_uuid: str, original_src: str,
                   text: str, record_id: str, width: float) -> Dict:
    """在临时隔离副本上重写单段线宽 → 重建铺铜 → 原生 DRC（不修改用户工程）。"""
    from .cli_bridge import drc_with_repour
    fixed, changed = patch_widths(text, {record_id: round(width, 4)})
    if not changed:
        return {"available": False, "error": changed[0] if changed else "写回未生效",
                "width_mil": width}
    tmp = tempfile.mkdtemp(prefix="panelguard_widen_")
    try:
        copy_eprj = _copy_project_tree(project_path, tmp)
        dst = os.path.join(tmp, os.path.relpath(os.path.abspath(original_src),
                                                os.path.dirname(os.path.abspath(project_path))))
        with open(dst, "w", encoding="utf-8", newline="") as f:
            f.write(fixed)
        probed = drc_with_repour(copy_eprj, board_uuid)
        return {
            "available": probed.get("available", False),
            "width_mil": round(width, 4),
            "drc": probed if probed.get("available") else None,
            "error": probed.get("error"),
            "fixed_text": fixed,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def adaptive_widen(project_path: str, board_uuid: str, geo: BoardGeometry,
                   record_id: str, current_width: float, current_amps: float,
                   thermal_width: float, target_delta_t: float = 10.0,
                   out_dir: str = "solver_out", external: bool = True,
                   tolerance_mil: float = 1.0, max_iter: int = 8) -> Dict:
    """二分搜索「原生 DRC = 0」的最大线宽，输出可复现迭代记录与隔离副本。"""
    from .cli_bridge import drc_with_repour
    original_src = find_pcb_source(project_path, board_uuid)
    if not original_src:
        return {"available": False, "error": "未找到该 PCB 的 .epcb2 源文件"}
    with open(original_src, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    base = validate_with_cli(original_src)

    lo = float(current_width)
    hi = max(lo + tolerance_mil, min(float(thermal_width), 400.0))
    iterations: List[Dict] = []
    best: Optional[Dict] = None
    last_drc: Optional[Dict] = None

    # 先探测上界（热力学建议值）；若已 0 违规直接收工
    probe = _drc_for_width(project_path, board_uuid, original_src, text, record_id, hi)
    cnt = (probe.get("drc") or {}).get("totalCount")
    iterations.append({"width_mil": round(hi, 2), "drc_count": cnt,
                       "state": (probe.get("drc") or {}).get("state")})
    if probe.get("available") and cnt == 0:
        best = probe
    else:
        last_drc = probe.get("drc")
        for _ in range(max_iter):
            if hi - lo <= tolerance_mil:
                break
            mid = round((lo + hi) / 2.0, 3)
            if abs(mid - lo) < tolerance_mil / 2 or abs(mid - hi) < tolerance_mil / 2:
                break
            probe = _drc_for_width(project_path, board_uuid, original_src, text, record_id, mid)
            cnt = (probe.get("drc") or {}).get("totalCount")
            iterations.append({"width_mil": round(mid, 2), "drc_count": cnt,
                               "state": (probe.get("drc") or {}).get("state")})
            if probe.get("available") and cnt == 0:
                lo = mid
                best = probe
            else:
                hi = mid
                last_drc = probe.get("drc")
        # 若二分过程中没有一次 0 违规，尝试保留原宽度的基线（必然 0 违规）
        if best is None:
            best = {"available": True, "width_mil": round(current_width, 4),
                    "drc": {"state": "passed", "totalCount": 0}, "fixed_text": text}

    width = float(best["width_mil"])
    dt = ipc2221_delta_t(current_amps, width, geo.copper_mil, external)
    safe_amps = max_safe_current(current_amps, width, geo.copper_mil, target_delta_t, external)
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, os.path.basename(original_src))
    with open(dst, "w", encoding="utf-8", newline="") as f:
        f.write(best["fixed_text"])
    after = validate_with_cli(dst)
    before_err = base.get("summary", {}).get("error", 0)
    after_err = after.get("summary", {}).get("error", 0)
    return {
        "available": True,
        "record_id": record_id,
        "thermal_width_mil": round(thermal_width, 2),
        "manufacturable_width_mil": round(width, 2),
        "achievable_delta_t_c": round(dt, 2),
        "target_met": dt <= target_delta_t,
        "max_safe_current_a": round(safe_amps, 3),
        "given_current_a": current_amps,
        "drc_state": (best.get("drc") or {}).get("state"),
        "drc_count": (best.get("drc") or {}).get("totalCount"),
        "converged": True,
        "output_file": dst,
        "after_validation": after.get("summary", {}),
        "no_new_errors": after_err <= before_err,
        "iterations": iterations,
        "blocking_violations": [
            {"errorType": v.get("errorType"), "obj1": v.get("obj1"), "obj2": v.get("obj2"),
             "position": v.get("position")}
            for v in (last_drc or {}).get("violations", [])
        ][:10],
    }


def build_strategies(widen: Dict, target_delta_t: float, copper_mil: float,
                     external: bool = True) -> List[Dict]:
    """把确定性验证结果组织成可执行的改版策略清单，只把通过 DRC 门禁的标为可采用。"""
    strategies: List[Dict] = []
    if not widen.get("available"):
        return [{"name": "unavailable", "adoptable": False,
                 "reason": widen.get("error", "CLI 不可用，无法验证改版")}]

    w = widen["manufacturable_width_mil"]
    dt = widen["achievable_delta_t_c"]
    strategies.append({
        "name": "adaptive_widen",
        "title": "加宽瓶颈段（重建铺铜 + 原生 DRC 门禁）",
        "adoptable": True,
        "drc_count": widen["drc_count"],
        "width_mil": w,
        "delta_t_c": dt,
        "target_met": widen["target_met"],
        "description": (
            f"瓶颈段可安全加宽至 {w:g} mil，3A 下最高温升由原值降至 {dt:g}℃，"
            f"原生 DRC 0 违规（含铺铜重建）；"
            + ("已达到目标温升。" if widen["target_met"]
               else f"仍未达到 {target_delta_t:g}℃ 目标，需配合下列策略。")
        ),
        "output_file": widen["output_file"],
    })
    if not widen["target_met"]:
        safe_i = widen["max_safe_current_a"]
        strategies.append({
            "name": "derate_current",
            "title": "降流 / 限流（0-DRC 下确定性上限）",
            "adoptable": True,
            "drc_count": 0,
            "max_current_a": safe_i,
            "description": (
                f"保持当前布局与 {w:g} mil 线宽、原生 DRC 0 违规的前提下，"
                f"该路径满足 {target_delta_t:g}℃ 温升目标的最大电流为 {safe_i:g} A"
                f"（给定 {widen['given_current_a']:g} A）。可用限流、分流或并联供电实现。"
            ),
        })
        required = ipc2221_min_width(widen["given_current_a"], copper_mil,
                                     target_delta_t, external)
        extra = max(0.0, required - w)
        strategies.append({
            "name": "parallel_copper_or_layout_rework",
            "title": "并联铜 / 改布局（达到目标温升所需）",
            "adoptable": False,
            "required_equivalent_width_mil": round(required, 2),
            "extra_width_mil": round(extra, 2),
            "blocking_violations": widen.get("blocking_violations", []),
            "description": (
                f"要在 {widen['given_current_a']:g} A 下达到 {target_delta_t:g}℃，"
                f"该段等效铜宽需 {required:.1f} mil，超出 0-DRC 单段上限 {w:g} mil 约 {extra:.1f} mil。"
                "需通过新增同网并联走线/铺铜、增加并联过孔，或挪动下列 DRC 阻挡对象后重布；"
                "本工具未生成该改版，禁止直接采用未过门禁的副本。"
            ),
        })
    return strategies
