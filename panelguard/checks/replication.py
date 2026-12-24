"""面向「开源硬件复刻」的五项真实体检能力。

每一项的指标都来自真实 .eprj3 工程（.eprj3 索引 + pcb/*.epcb2 + sch/*/*.esch2），
不使用预设结果，不把内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档当成设计板卡。
"""
from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter, defaultdict
from typing import Dict, List, Set, Tuple

from ..engine import BaseCheck, CheckResult, Issue
from ..model import Component, Document, Primitive, Project


def _csv_text(header: List[str], rows: List[List]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()


def _board_label(proj: Project, doc_uuid: str) -> str:
    if doc_uuid in proj.pcb_titles:
        return proj.pcb_titles[doc_uuid]
    if doc_uuid in proj.sheet_titles:
        return proj.sheet_titles[doc_uuid]
    return doc_uuid


def _parts_by_board(proj: Project) -> Dict[str, List[Component]]:
    out: Dict[str, List[Component]] = defaultdict(list)
    for c in proj.pcb_components:
        out[c.board_id].append(c)
    return dict(out)


class BomReadinessCheck(BaseCheck):
    name = "bom_readiness"
    description = "BOM 可采购性：立创编号/型号覆盖率、需自行选型器件清单"

    def run(self, project: Project, **kwargs) -> CheckResult:
        comps = project.pcb_components
        issues: List[Issue] = []
        if not project.pcb_docs:
            issues.append(Issue("error", "NO_PCB", "工程尚无 PCB，不能进入备料与打样阶段"))
            return CheckResult(self.name, False, issues,
                               {"components": 0, "lcsc_coverage": 0.0, "mpn_coverage": 0.0},
                               {"bom_replication.csv": _csv_text(
                                   ["板", "位号", "值", "厂商型号", "立创编号", "封装", "焊盘数", "采购状态"], [])})

        with_lcsc = [c for c in comps if c.supplier_part]
        with_mpn = [c for c in comps if c.manufacturer_part and not c.supplier_part]
        unknown = [c for c in comps if not c.supplier_part and not c.manufacturer_part]

        rows = []
        for c in sorted(comps, key=lambda x: (x.board_id, x.designator)):
            if c.supplier_part:
                status = "可直接下单(C号)"
            elif c.manufacturer_part:
                status = "可按型号检索"
            elif c.value:
                status = "需按参数选型"
            else:
                status = "信息不足(需查原理图)"
            rows.append([_board_label(project, c.board_id), c.designator, c.value,
                         c.manufacturer_part, c.supplier_part, c.footprint, len(c.pads), status])

        n = len(comps)
        cov_lcsc = round(len(with_lcsc) / n, 4) if n else 0.0
        cov_mpn = round((len(with_lcsc) + len(with_mpn)) / n, 4) if n else 0.0

        if unknown:
            issues.append(Issue(
                "warning", "UNIDENTIFIED_PARTS",
                f"{len(unknown)} 个器件既无立创编号也无厂商型号，复刻时需逐个查原理图选型",
                {"designators": [c.designator for c in unknown[:30]], "count": len(unknown)}))
        if with_lcsc and len(with_lcsc) < n:
            issues.append(Issue(
                "warning", "PARTIAL_LCSC",
                f"立创编号覆盖率 {cov_lcsc * 100:.1f}%（{len(with_lcsc)}/{n}），其余 {n - len(with_lcsc)} 个需自行配料",
                {"with_lcsc": len(with_lcsc), "total": n, "coverage": cov_lcsc}))
        if not with_lcsc:
            issues.append(Issue(
                "error", "NO_LCSC_PART",
                f"全部 {n} 个器件均无立创编号，无法一键 SMT 备料",
                {"total": n}))

        # 交叉核对工程附近作者附带的 BOM.csv（若存在）
        cross = _cross_check_author_bom(project, comps)
        metrics = {
            "components": n,
            "with_lcsc": len(with_lcsc),
            "with_mpn_only": len(with_mpn),
            "unidentified": len(unknown),
            "lcsc_coverage": cov_lcsc,
            "identifiable_coverage": cov_mpn,
            "author_bom_crosscheck": cross,
        }
        return CheckResult(self.name, not any(i.severity == "error" for i in issues),
                           issues, metrics,
                           {"bom_replication.csv": _csv_text(
                               ["板", "位号", "值", "厂商型号", "立创编号", "封装", "焊盘数", "采购状态"], rows)})


def _cross_check_author_bom(project: Project, comps: List[Component]) -> Dict:
    """若工程目录或其上级有作者附带的 BOM.csv，统计可核对的位号比例。"""
    base = project.source_path
    if not base:
        return {}
    root = os.path.dirname(base) if os.path.isfile(base) else base
    candidates = []
    for d in (root, os.path.dirname(root), os.path.dirname(os.path.dirname(root))):
        p = os.path.join(d, "BOM.csv")
        if os.path.isfile(p):
            candidates.append(p)
    if not candidates:
        return {}
    path = candidates[0]
    try:
        with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
            text = f.read()
    except OSError:
        return {}
    board_des = {c.designator for c in comps}
    found = {d for d in board_des if d and d in text}
    return {"file": os.path.basename(path), "board_designators": len(board_des),
            "matched_in_author_bom": len(found),
            "match_rate": round(len(found) / len(board_des), 4) if board_des else 0.0}


class SchPcbConsistencyCheck(BaseCheck):
    name = "sch_pcb_consistency"
    description = "SCH↔PCB 位号一致性：漏装/多出/同板重号、未布板状态"

    def run(self, project: Project, **kwargs) -> CheckResult:
        issues: List[Issue] = []
        rows: List[List] = []
        if not project.pcb_docs:
            issues.append(Issue("error", "PCB_NOT_STARTED",
                                f"工程只有 {len(project.sch_docs)} 页原理图，尚无 PCB，不能打样"))
            return CheckResult(self.name, False, issues,
                               {"pcb_docs": 0, "sch_pages": len(project.sch_docs)},
                               {"sch_pcb_diff.csv": _csv_text(
                                   ["范围", "问题", "位号"], rows)})

        pcb_des = {c.designator for c in project.pcb_components}
        sch_des = {c.designator for c in project.sch_components}
        only_pcb = sorted(pcb_des - sch_des)
        only_sch = sorted(sch_des - pcb_des)

        # 同一块 PCB 内的重复位号才是真正错误（不同板允许同名）
        for bid, comps in _parts_by_board(project).items():
            cnt = Counter(c.designator for c in comps)
            dups = {k: v for k, v in cnt.items() if v > 1}
            if dups:
                issues.append(Issue(
                    "error", "DUPLICATE_REFDES_ON_BOARD",
                    f"板 {_board_label(project, bid)} 有 {len(dups)} 个重复位号",
                    {"board": _board_label(project, bid), "designators": sorted(dups)}))
                for d in sorted(dups):
                    rows.append([_board_label(project, bid), "同板重复位号", d])

        if only_pcb:
            issues.append(Issue("warning", "PCB_WITHOUT_SCH",
                                f"{len(only_pcb)} 个位号在 PCB 上但原理图没有（可能为改版遗留或手工放置）",
                                {"designators": only_pcb}))
            for d in only_pcb:
                rows.append(["工程", "PCB有原理图无", d])
        if only_sch:
            issues.append(Issue("warning", "SCH_WITHOUT_PCB",
                                f"{len(only_sch)} 个位号在原理图但 PCB 上未体现",
                                {"designators": only_sch[:30], "count": len(only_sch)}))
            for d in only_sch:
                rows.append(["工程", "原理图有PCB无", d])

        metrics = {
            "pcb_docs": len(project.pcb_docs),
            "sch_pages": len(project.sch_docs),
            "pcb_designators": len(pcb_des),
            "sch_designators": len(sch_des),
            "only_pcb": len(only_pcb),
            "only_sch": len(only_sch),
            "consistency_rate": round(len(pcb_des & sch_des) / len(pcb_des | sch_des), 4)
            if (pcb_des | sch_des) else 0.0,
        }
        return CheckResult(self.name, not any(i.severity == "error" for i in issues),
                           issues, metrics,
                           {"sch_pcb_diff.csv": _csv_text(["范围", "问题", "位号"], rows)})


class NetIntegrityCheck(BaseCheck):
    name = "net_integrity"
    description = "网络完整性：单脚悬空网络、异常命名、未连接焊盘"

    def run(self, project: Project, **kwargs) -> CheckResult:
        issues: List[Issue] = []
        rows: List[List] = []
        pad_nets: Dict[str, List[str]] = defaultdict(list)
        unconnected = 0
        total_pads = 0
        for c in project.pcb_components:
            for pad in c.pads:
                total_pads += 1
                if pad.net_name:
                    pad_nets[pad.net_name].append(f"{c.designator}:{pad.pin_number}")
                else:
                    unconnected += 1

        single = {k: v for k, v in pad_nets.items() if len(v) == 1}
        # 合法网络名允许字母数字及 _ . + - /；带 $ 自动生成/拼板后缀或空格视为异常
        allowed = set("_.-+/")
        abnormal = [k for k in pad_nets if "$" in k or " " in k or
                    not all(ch.isalnum() or ch in allowed for ch in k)]
        for k, v in sorted(single.items()):
            rows.append(["单脚网络", k, v[0]])
        for k in sorted(abnormal):
            rows.append(["异常网络名", k, ""])

        if single:
            issues.append(Issue("warning", "SINGLE_PAD_NET",
                                f"{len(single)} 个网络只连了 1 个焊盘（可能为预留/悬空，复刻前需确认）",
                                {"nets": sorted(single)}))
        if abnormal:
            issues.append(Issue("warning", "ABNORMAL_NET_NAME",
                                f"{len(abnormal)} 个网络名含异常字符，可能影响改版与 DRC",
                                {"nets": sorted(abnormal)}))
        if unconnected:
            issues.append(Issue("info", "UNCONNECTED_PADS",
                                f"{unconnected}/{total_pads} 个焊盘未分配网络（含机械定位孔属正常）",
                                {"unconnected": unconnected, "total": total_pads}))

        metrics = {
            "pcb_pads": total_pads,
            "nets": len(pad_nets),
            "single_pad_nets": len(single),
            "abnormal_net_names": len(abnormal),
            "unconnected_pads": unconnected,
            "unconnected_rate": round(unconnected / total_pads, 4) if total_pads else 0.0,
        }
        return CheckResult(self.name, not any(i.severity == "error" for i in issues),
                           issues, metrics,
                           {"net_issues.csv": _csv_text(["问题", "网络", "关联焊盘"], rows)})


class FabricationProfileCheck(BaseCheck):
    name = "fabrication_profile"
    description = "制造参数自动提取：层数、板框、最小线宽/过孔、铺铜与叠层"

    def run(self, project: Project, **kwargs) -> CheckResult:
        issues: List[Issue] = []
        profiles: Dict[str, Dict] = {}
        for doc in project.pcb_docs:
            by_type: Dict[str, List[Primitive]] = defaultdict(list)
            for p in doc.primitives:
                by_type[p.type].append(p)
            layer_types = Counter()
            for p in by_type["LAYER"]:
                lt = str(p.attrs.get("layerType", ""))
                if lt:
                    layer_types[lt] += 1
            copper_layers = [t for t in ("TOP", "BOTTOM", "INNER", "PLANE") if layer_types.get(t)]
            line_widths = [float(p.attrs["width"]) for p in by_type["LINE"]
                           if isinstance(p.attrs.get("width"), (int, float)) and p.attrs["width"] > 0]
            via_diams = [float(p.attrs["viaDiameter"]) for p in by_type["VIA"]
                         if isinstance(p.attrs.get("viaDiameter"), (int, float)) and p.attrs["viaDiameter"] > 0]
            via_holes = [float(p.attrs["holeDiameter"]) for p in by_type["VIA"]
                         if isinstance(p.attrs.get("holeDiameter"), (int, float)) and p.attrs["holeDiameter"] > 0]
            pour_nets = sorted({str(p.attrs.get("netName", "")) for p in by_type["POUR"]
                                if p.attrs.get("netName")})
            phys = sorted({(p.attrs.get("material"), p.attrs.get("thickness"), p.attrs.get("permittivity"))
                           for p in by_type["LAYER_PHYS"] if p.attrs.get("material")},
                          key=lambda x: str(x[0]))
            profiles[_board_label(project, doc.uuid)] = {
                "layers": copper_layers,
                "layer_count": len(copper_layers),
                "components": len([c for c in project.pcb_components if c.board_id == doc.uuid]),
                "tracks": len(by_type["LINE"]),
                "vias": len(by_type["VIA"]),
                "min_track_width": min(line_widths) if line_widths else None,
                "max_track_width": max(line_widths) if line_widths else None,
                "min_via_diameter": min(via_diams) if via_diams else None,
                "min_via_hole": min(via_holes) if via_holes else None,
                "pour_nets": pour_nets,
                "stackup_materials": [list(x) for x in phys],
            }
            if not copper_layers:
                issues.append(Issue("warning", "NO_COPPER_LAYER",
                                    f"板 {_board_label(project, doc.uuid)} 未识别到铜层定义"))

        if not profiles:
            issues.append(Issue("error", "NO_PCB_PROFILE", "工程无 PCB，无法提取制造参数"))
        return CheckResult(self.name, not any(i.severity == "error" for i in issues),
                           issues, {"boards": len(profiles),
                                    "total_tracks": sum(v["tracks"] for v in profiles.values()),
                                    "total_vias": sum(v["vias"] for v in profiles.values())},
                           {"fabrication_profile.json": json.dumps(profiles, ensure_ascii=False, indent=2)})


class ReplicationReportCheck(BaseCheck):
    name = "replication_report"
    description = "汇总可复刻性评分与面向复刻者的中文行动清单"

    def run(self, project: Project, results: Dict[str, CheckResult] = None, **kwargs) -> CheckResult:
        results = results or {}
        bom = results.get("bom_readiness")
        cons = results.get("sch_pcb_consistency")
        net = results.get("net_integrity")
        fab = results.get("fabrication_profile")

        score = 0
        if fab and fab.passed:
            score += 25
        if cons:
            score += int(25 * cons.metrics.get("consistency_rate", 0))
        if bom:
            score += int(30 * bom.metrics.get("identifiable_coverage", 0))
            score -= min(10, int(bom.metrics.get("unidentified", 0)))
        if net:
            score += int(20 * (1 - min(1.0, net.metrics.get("single_pad_nets", 0) / 20)))
        score = max(0, min(100, score))
        level = "可直接复刻下单" if score >= 85 else ("需补料/核对后下单" if score >= 60 else "需人工处理后再下单")

        issues: List[Issue] = []
        if score < 60:
            issues.append(Issue("warning", "REPLICATION_BLOCKED",
                                f"可复刻性评分 {score}/100：{level}"))
        metrics = {"replication_score": score, "level": level,
                   "pcbs": len(project.pcb_docs), "sch_pages": len(project.sch_docs),
                   "components": len(project.pcb_components),
                   "pads": sum(len(c.pads) for c in project.pcb_components)}
        return CheckResult(self.name, True, issues, metrics,
                           {"replication_report.md": _render_markdown(project, metrics, results)})


def _render_markdown(proj: Project, metrics: Dict, results: Dict[str, CheckResult]) -> str:
    lines = [
        f"# {proj.name} · 开源硬件复刻体检报告",
        "",
        f"**可复刻性评分：{metrics['replication_score']}/100 — {metrics['level']}**",
        "",
        f"- PCB：{metrics['pcbs']} 块 | 原理图页：{metrics['sch_pages']} 页",
        f"- 板上元件：{metrics['components']} 个 | 焊盘：{metrics['pads']} 个",
        "",
        "## 逐项体检",
        "",
    ]
    for name, r in results.items():
        if name == "replication_report":
            continue
        lines.append(f"### {name} — {'通过' if r.passed else '需处理'}")
        for k, v in r.metrics.items():
            lines.append(f"- {k}: {v}")
        for i in r.issues:
            lines.append(f"- [{i.severity}] {i.code}: {i.message}")
        lines.append("")
    lines += [
        "## 复刻者下一步",
        "",
        "1. 打开 `bom_replication.csv`，按「采购状态」列区分可直接下单(C号)与需自行选型器件。",
        "2. 对照 `sch_pcb_diff.csv` 确认位号差异是否属于作者改版遗留。",
        "3. 对照 `net_issues.csv` 与 `fabrication_profile.json` 核对单脚网络与板厚/层数/线宽等制造参数。",
        "4. 本工具只做静态工程体检，不替代嘉立创 EDA 的 DRC/ERC 与工厂审核。",
        "",
    ]
    return "\n".join(lines)


REPLICATION_CHECKS = [
    BomReadinessCheck,
    SchPcbConsistencyCheck,
    NetIntegrityCheck,
    FabricationProfileCheck,
]
