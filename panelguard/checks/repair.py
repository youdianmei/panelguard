"""修复闭环：把重映射应用回工程，产出位号唯一、可直接下单的工程。

PanelGuard 不止于「检测」，而是「检测 → 修复 → 复验」闭环：
- 用 refdes 能力产出的全局唯一映射表，重命名所有元件位号及其关联焊盘/网络成员；
- 修复后重跑引擎，可量化看到可下单评分的提升。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict

from ..engine import Engine
from ..model import Project
from .refdes import split_refdes, natural_key


def apply_refdes_remap(project: Project) -> Dict[str, str]:
    """就地应用位号全局唯一重映射，返回 old->new 映射字典。"""
    by_des: Dict[str, list] = defaultdict(list)
    for c in project.components:
        by_des[c.designator].append(c.board_id)
    dup = {d for d, bids in by_des.items() if len(bids) > 1}

    board_ids = sorted({c.board_id for c in project.components})
    board_index = {b: i + 1 for i, b in enumerate(board_ids)}

    mapping: Dict[str, str] = {}
    for c in project.components:
        if c.designator in dup:
            prefix, num, suffix = split_refdes(c.designator)
            new_des = f"{prefix}{num}_{board_index[c.board_id]}{suffix}"
        else:
            new_des = c.designator
        mapping[c.designator] = new_des
        c.designator = new_des

    # 同步焊盘与网络成员中的位号
    for c in project.components:
        for pad in c.pads:
            pad.designator = c.designator
    for net in project.nets.values():
        net.member_pads = [
            (bid, f"{mapping.get(ref.split(':')[0], ref.split(':')[0])}:{ref.split(':')[1]}"
             if ":" in ref else ref)
            for bid, ref in net.member_pads
        ]
    return mapping


def repair_cycle(project: Project, engine: Engine) -> Dict:
    """执行完整「检测→修复→复验」闭环，返回前后对比。"""
    before_results = engine.run(project)
    before = engine.summary(before_results)
    apply_refdes_remap(project)
    after_results = engine.run(project)
    after = engine.summary(after_results)
    score_before = before_results["preflight"].metrics["orderable_score"]
    score_after = after_results["preflight"].metrics["orderable_score"]
    return {
        "before": before,
        "after": after,
        "score_before": score_before,
        "score_after": score_after,
        "results": after_results,
    }
