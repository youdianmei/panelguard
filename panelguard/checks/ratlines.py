"""能力 3：拼板假飞线降噪。

对应社区最痛的一条：拼板后因多块子板使用相同网络名（GND、+3V3、VCC…），
编辑器把跨板同名网络误判为同一个网络，生成密密麻麻的「假飞线」，
把真正没连上的 DRC 错误淹没，工程师只能逐块删板做 DRC 再撤销。

本模块基于网表（焊盘→网络）+ 走线/过孔的静态近似：
1. 找出跨多块子板出现的同名网络 = 拼板伪合并网络；
2. 估算这些伪网络产生的跨板假飞线数量；
3. 从飞线噪声中剔除假项，只输出「单板内疑似真未连接」清单，供人工/DRC 复核。

说明：这是静态网表近似，不替代编辑器 DRC 的几何连通判定；真机校准时可用
CLI 导出的实际飞线清单做交叉验证。
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from typing import Dict, List

from ..engine import BaseCheck, CheckResult, Issue
from ..model import Project


class RatlineDenoiseCheck(BaseCheck):
    name = "ratlines"
    description = "分离拼板假飞线，输出单板内疑似真未连接清单"

    def run(self, project: Project, **kwargs) -> CheckResult:
        # 每个网络 -> 每块板的焊盘数
        net_board_pads: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for net in project.nets.values():
            for board_id, _ in net.member_pads:
                net_board_pads[net.name][board_id] += 1

        # 每块板实际有走线/过孔的网络集合（近似连通存在）
        routed: Dict[str, set] = defaultdict(set)
        for t in project.tracks:
            if t.net_name:
                routed[t.board_id].add(t.net_name)
        for v in project.vias:
            if v.net_name:
                routed[v.board_id].add(v.net_name)

        fake_rows: List[Dict] = []
        real_rows: List[Dict] = []
        total_fake = 0

        for net_name, per_board in sorted(net_board_pads.items()):
            boards = sorted(per_board.keys())
            if len(boards) > 1:
                # 跨板同名 → 伪合并；不同板焊盘两两之间都是假飞线
                counts = [per_board[b] for b in boards]
                fake_pairs = sum(counts[i] * counts[j]
                                 for i in range(len(counts)) for j in range(i + 1, len(counts)))
                total_fake += fake_pairs
                fake_rows.append({
                    "net": net_name, "boards": ";".join(boards),
                    "pad_counts": ",".join(str(c) for c in counts),
                    "estimated_fake_ratlines": fake_pairs,
                })
            # 单板内：该板有多个焊盘却无该网络走线/过孔 → 疑似真未连接
            for b in boards:
                if per_board[b] >= 2 and net_name not in routed.get(b, set()):
                    real_rows.append({
                        "board": b, "net": net_name, "pads": per_board[b],
                        "reason": "板内多焊盘但该板无此网络走线/过孔",
                    })

        issues = [Issue(
            severity="warning", code="CROSS_BOARD_NET_MERGE",
            message=f"{len(fake_rows)} 个同名网络跨板伪合并，估算 {total_fake} 条假飞线淹没真 DRC",
            detail={"nets": [r["net"] for r in fake_rows]},
        )] if fake_rows else []

        def to_csv(rows, fields):
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
            return buf.getvalue()

        total_real = len(real_rows)
        denoise_rate = round(total_fake / max(1, total_fake + total_real), 3)
        return CheckResult(
            name=self.name,
            passed=True,
            issues=issues,
            metrics={
                "cross_board_merged_nets": len(fake_rows),
                "estimated_fake_ratlines": total_fake,
                "suspect_real_unconnected": total_real,
                "denoise_rate": denoise_rate,
            },
            artifacts={
                "fake_ratlines.csv": to_csv(fake_rows, ["net", "boards", "pad_counts", "estimated_fake_ratlines"]),
                "real_unconnected_candidates.csv": to_csv(real_rows, ["board", "net", "pads", "reason"]),
            },
        )
