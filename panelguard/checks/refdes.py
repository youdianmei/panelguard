"""能力 1：跨板位号全局唯一化重映射。

对应社区高频痛点：多块不同 PCB 手动混拼（Ctrl+Shift+V 保留原位号）后，
BOM / Pick&Place 里出现多条重复位号（如两块板都有 C1、R1），
导致 JLC SMT 备料无法下单。本模块按「位号_板序号」规则自动重映射，
产出位号全局唯一的映射表，并校验重映射后零冲突。
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from typing import Dict, List

from ..engine import BaseCheck, CheckResult, Issue
from ..model import Project


def natural_key(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def split_refdes(des: str):
    m = re.match(r"^([A-Za-z]+)(\d+)(.*)$", des)
    if m:
        return m.group(1), int(m.group(2)), m.group(3)
    return des, 0, ""


class RefdesRemapCheck(BaseCheck):
    name = "refdes"
    description = "检测跨板重复位号并生成全局唯一重映射表"

    def run(self, project: Project, **kwargs) -> CheckResult:
        by_des: Dict[str, List[str]] = defaultdict(list)
        for c in project.components:
            by_des[c.designator].append(c.board_id)

        dup = {d: bids for d, bids in by_des.items() if len(bids) > 1}
        issues: List[Issue] = []
        for des, bids in sorted(dup.items(), key=lambda kv: natural_key(kv[0])):
            issues.append(Issue(
                severity="error", code="DUPLICATE_REFDES",
                message=f"位号 {des} 在 {len(bids)} 块板上重复，SMT 备料会失败",
                detail={"designator": des, "boards": sorted(set(bids))},
            ))

        # 板排序 -> 稳定编号
        board_ids = sorted({c.board_id for c in project.components})
        board_index = {b: i + 1 for i, b in enumerate(board_ids)}

        mapping_rows: List[Dict] = []
        for c in sorted(project.components, key=lambda c: (natural_key(c.designator), c.board_id)):
            if c.designator in dup:
                prefix, num, suffix = split_refdes(c.designator)
                new_des = f"{prefix}{num}_{board_index[c.board_id]}{suffix}"
            else:
                new_des = c.designator
            mapping_rows.append({
                "board": c.board_id,
                "old_designator": c.designator,
                "new_designator": new_des,
                "value": c.value,
                "supplier_part": c.supplier_part,
            })

        # 校验重映射后零冲突
        new_des_list = [r["new_designator"] for r in mapping_rows]
        remaining_conflicts = len(new_des_list) - len(set(new_des_list))

        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["board", "old_designator", "new_designator", "value", "supplier_part"])
        w.writeheader()
        w.writerows(mapping_rows)

        return CheckResult(
            name=self.name,
            passed=remaining_conflicts == 0,
            issues=issues,
            metrics={
                "components": len(project.components),
                "duplicate_designators": len(dup),
                "remapped": sum(1 for r in mapping_rows if r["old_designator"] != r["new_designator"]),
                "remaining_conflicts": remaining_conflicts,
            },
            artifacts={"refdes_mapping.csv": buf.getvalue()},
        )
