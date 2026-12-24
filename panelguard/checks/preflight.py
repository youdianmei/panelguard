"""能力 5：SMT 下单预检与可下单评分。

把前几个能力的结果汇总成一份「能不能直接发给 JLC SMT」的体检结论，
给出可下单评分与阻断项清单；并标记报价相关风险（缺料号、多料号同值可合并降本）。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from ..engine import BaseCheck, CheckResult, Issue
from ..model import Project


class PreflightCheck(BaseCheck):
    name = "preflight"
    description = "汇总阻断项，输出 SMT 可下单评分"

    def run(self, project: Project, **kwargs) -> CheckResult:
        issues: List[Issue] = []

        # 位号唯一性
        seen: Dict[str, int] = defaultdict(int)
        for c in project.components:
            seen[c.designator] += 1
        dup = [d for d, n in seen.items() if n > 1]
        if dup:
            issues.append(Issue("error", "REFDES_CONFLICT",
                                f"{len(dup)} 个位号重复（阻断下单）", {"designators": dup[:30]}))

        # 料号完整性
        missing = [c.designator for c in project.components if not c.supplier_part]
        if missing:
            issues.append(Issue("error", "NO_LCSC_PART",
                                f"{len(missing)} 个元件无立创编号（无法 SMT 备料）",
                                {"designators": missing[:30]}))

        # 同值多料号（可合并降本提示）
        by_value: Dict[str, set] = defaultdict(set)
        for c in project.components:
            if c.value and c.supplier_part:
                by_value[c.value].add(c.supplier_part)
        multi = {v: parts for v, parts in by_value.items() if len(parts) > 1}
        if multi:
            issues.append(Issue("info", "VALUE_MULTI_PART",
                                f"{len(multi)} 种参数对应多个料号，合并可降本并减少备料行",
                                {"examples": {k: sorted(v) for k, v in list(multi.items())[:5]}}))

        errors = sum(1 for i in issues if i.severity == "error")
        score = max(0, 100 - errors * 25 - len(issues) * 3)
        return CheckResult(
            name=self.name,
            passed=errors == 0,
            issues=issues,
            metrics={
                "blocking_errors": errors,
                "orderable_score": score,
                "verdict": "可直接下单" if errors == 0 else "需修复阻断项后再下单",
            },
        )
