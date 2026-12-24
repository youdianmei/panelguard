"""能力 2：混合 BOM 合并。

对应痛点：拼板后每块子板各自一份 BOM，位号重复、无法在 JLC SMT 一次下单；
或相同器件分散多行、无法合并统计需求总量。本模块按供应商料号聚合，
位号自然序合并，输出可直接用于 SMT 备料的混合 BOM，并标出缺料号项。
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from typing import Dict, List

from ..engine import BaseCheck, CheckResult, Issue
from ..model import Project
from .refdes import natural_key


class BomMergeCheck(BaseCheck):
    name = "bom"
    description = "跨板按料号聚合生成 SMT 可下单的混合 BOM"

    def run(self, project: Project, **kwargs) -> CheckResult:
        groups: Dict[str, List] = defaultdict(list)
        missing_part: List[str] = []
        for c in project.components:
            key = c.supplier_part or f"__MISSING__::{c.value or c.designator}"
            if not c.supplier_part:
                missing_part.append(c.designator)
            groups[key].append(c)

        rows: List[Dict] = []
        for key, comps in sorted(groups.items(), key=lambda kv: natural_key(kv[0])):
            refs = sorted({c.designator for c in comps}, key=natural_key)
            sample = comps[0]
            rows.append({
                "supplier_part": "" if key.startswith("__MISSING__") else key,
                "value": sample.value,
                "manufacturer_part": sample.manufacturer_part,
                "footprint": sample.footprint,
                "qty": len(comps),
                "designators": ",".join(refs),
                "boards": len({c.board_id for c in comps}),
            })

        issues: List[Issue] = []
        if missing_part:
            issues.append(Issue(
                severity="error", code="MISSING_SUPPLIER_PART",
                message=f"{len(missing_part)} 个元件缺少供应商料号，无法在 SMT 备料",
                detail={"designators": missing_part[:30]},
            ))

        buf = io.StringIO()
        fields = ["supplier_part", "value", "manufacturer_part", "footprint", "qty", "designators", "boards"]
        w = csv.DictWriter(buf, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

        return CheckResult(
            name=self.name,
            passed=len(issues) == 0,
            issues=issues,
            metrics={
                "rows_before": len(project.components),
                "rows_after": len(rows),
                "compress_ratio": round(1 - len(rows) / max(1, len(project.components)), 3),
                "missing_supplier_part": len(missing_part),
            },
            artifacts={"merged_bom.csv": buf.getvalue()},
        )
