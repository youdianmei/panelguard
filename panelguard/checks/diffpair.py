"""能力 4：差分对 / 内电层拼板冲突检测。

对应社区痛点：拼板后差分对变成 D+_$4IFO 之类异常命名、无法保存、DRC 误报线宽；
以及内电层板手动拼板后内电层失效、网络无法继承。

本模块检查：
1. 差分对 P/N 是否成对、命名是否含拼板异常后缀（_$xxxx、_4IFO 等）；
2. 内电层/铺铜是否覆盖所有子板（拼板后只剩部分板有内电层 → 失效）。
"""
from __future__ import annotations

import re
from typing import Dict

from ..engine import BaseCheck, CheckResult, Issue
from ..model import Project

_ABNORMAL_SUFFIX = re.compile(r"_\$|_4IFO|_FIO|_\d+IFO", re.IGNORECASE)
_PAIR_SUFFIX = (("_P", "_N"), ("_+", "_-"), ("_p", "_n"))


class DiffPlaneCheck(BaseCheck):
    name = "diffpair"
    description = "检测拼板后差分对命名/配对异常与内电层失效"

    def run(self, project: Project, **kwargs) -> CheckResult:
        issues: List[Issue] = []
        net_names = list(project.nets.keys())

        abnormal = [n for n in net_names if _ABNORMAL_SUFFIX.search(n)]
        for n in abnormal:
            issues.append(Issue(
                severity="error", code="ABNORMAL_DIFF_NAME",
                message=f"网络 {n} 含拼板异常后缀，会导致差分对无法保存/DRC 误报",
                detail={"net": n},
            ))

        # 差分对 P/N 配对检查
        groups: Dict[str, set] = {}
        for n in net_names:
            for a, b in _PAIR_SUFFIX:
                if n.endswith(a):
                    groups.setdefault(n[:-len(a)], set()).add("P")
                elif n.endswith(b):
                    groups.setdefault(n[:-len(b)], set()).add("N")
        unpaired = [g for g, sides in groups.items() if sides != {"P", "N"}]
        for g in unpaired:
            issues.append(Issue(
                severity="warning", code="UNPAIRED_DIFF",
                message=f"差分对 {g} 的 P/N 不成对，拼板后可能失效",
                detail={"group": g},
            ))

        # 内电层覆盖检查
        plane_boards = {pl.board_id for pl in project.planes}
        all_boards = {c.board_id for c in project.components}
        missing_plane = sorted(all_boards - plane_boards) if all_boards else []
        if project.planes and missing_plane:
            issues.append(Issue(
                severity="error", code="INNER_PLANE_MISSING",
                message=f"{len(missing_plane)} 块子板缺少内电层/铺铜，手动拼板会导致内电层失效",
                detail={"boards": missing_plane},
            ))

        return CheckResult(
            name=self.name,
            passed=not any(i.severity == "error" for i in issues),
            issues=issues,
            metrics={
                "diff_groups": len(groups),
                "abnormal_names": len(abnormal),
                "unpaired_diff": len(unpaired),
                "plane_boards": len(plane_boards),
                "pcb_boards": len(all_boards),
            },
        )
