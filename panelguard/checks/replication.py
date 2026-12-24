"""面向「开源硬件复刻」的五项真实体检能力。

每一项的指标都来自真实 .eprj3 工程（.eprj3 索引 + pcb/*.epcb2 + sch/*/*.esch2），
不使用预设结果，不把内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档当成设计板卡。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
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
        with open(path, "r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            rows = list(csv.reader(f))
    except OSError:
        return {}
    if not rows:
        return {}
    # 定位位号列（通常是第一列 Reference / Designator / 位号）
    header = [c.strip().lower() for c in rows[0]]
    ref_idx = 0
    for i, h in enumerate(header):
        if h in ("reference", "designator", "ref", "位号"):
            ref_idx = i
            break
    author_des = set()
    for row in rows[1:]:
        if len(row) <= ref_idx:
            continue
        cell = row[ref_idx].strip()
        if cell.lower() in ("reference", "designator", "位号"):
            continue
        for token in re.split(r"[,;/|\s]+", cell):
            if token:
                author_des.add(token)
    board_des = {c.designator for c in comps}
    found = board_des & author_des
    return {"file": os.path.basename(path), "board_designators": len(board_des),
            "matched_in_author_bom": len(found),
            "match_rate": round(len(found) / len(board_des), 4) if board_des else 0.0,
            "method": "按 CSV 位号列精确匹配（避免 C1 误命中 C10/C15134）"}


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
                "units": {"length": "mil", "permittivity": "relative (Er)"},
                "layers": copper_layers,
                "layer_count": len(copper_layers),
                "components": len([c for c in project.pcb_components if c.board_id == doc.uuid]),
                "tracks": len(by_type["LINE"]),
                "vias": len(by_type["VIA"]),
                "min_track_width_mil": min(line_widths) if line_widths else None,
                "max_track_width_mil": max(line_widths) if line_widths else None,
                "min_via_diameter_mil": min(via_diams) if via_diams else None,
                "min_via_hole_mil": min(via_holes) if via_holes else None,
                "pour_nets": pour_nets,
                "stackup": [{"material": str(x[0]), "thickness_mil": x[1], "permittivity": x[2]}
                            for x in phys],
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
        score, breakdown = _score_breakdown(results)
        level = "可直接复刻下单" if score >= 85 else ("需补料/核对后下单" if score >= 60 else "需人工处理后再下单")

        issues: List[Issue] = []
        if score < 60:
            issues.append(Issue("warning", "REPLICATION_BLOCKED",
                                f"可复刻性评分 {score}/100：{level}"))
        metrics = {"replication_score": score, "level": level,
                   "pcbs": len(project.pcb_docs), "sch_pages": len(project.sch_docs),
                   "components": len(project.pcb_components),
                   "pads": sum(len(c.pads) for c in project.pcb_components),
                   "score_breakdown": [{"item": a, "max": b, "got": c, "reason": d}
                                       for a, b, c, d in breakdown]}
        return CheckResult(self.name, True, issues, metrics,
                           {"replication_report.md": _render_markdown(project, metrics, results)})


def _score_breakdown(results: Dict[str, CheckResult]) -> Tuple[int, List[Tuple[str, int, int, str]]]:
    """评分单一来源：报告中的构成表与最终分数均由本函数生成。"""
    fab = results.get("fabrication_profile")
    cons = results.get("sch_pcb_consistency")
    bom = results.get("bom_readiness")
    net = results.get("net_integrity")
    rows: List[Tuple[str, int, int, str]] = []
    score = 0

    def add(item: str, max_pt: int, got: int, reason: str):
        nonlocal score
        score += got
        rows.append((item, max_pt, got, reason))

    if fab:
        add("制造参数可提取", 25, 25 if fab.passed else 0, "识别到 PCB 铜层/线宽/过孔/叠层定义")
    if cons:
        rate = cons.metrics.get("consistency_rate", 0)
        add("原理图↔PCB 位号一致", 25, int(25 * rate), f"位号一致率 {rate * 100:.1f}%")
    if bom:
        cov = bom.metrics.get("identifiable_coverage", 0)
        add("器件可采购覆盖", 30, int(30 * cov), f"有立创 C 号或厂商型号占比 {cov * 100:.1f}%")
        unknown = int(bom.metrics.get("unidentified", 0))
        if unknown:
            add("既无 C 号也无型号的器件扣分", 0, -min(10, unknown),
                f"{unknown} 个器件需人工查原理图选型，最多扣 10 分")
    if net:
        single = int(net.metrics.get("single_pad_nets", 0))
        add("单脚悬空网络控制", 20, int(20 * (1 - min(1.0, single / 20))),
            f"检出 {single} 个单脚网络，达到 20 个时该项归零")
    return max(0, min(100, score)), rows


CHECK_TITLES = {
    "bom_readiness": "BOM 可采购性",
    "sch_pcb_consistency": "原理图↔PCB 一致性",
    "net_integrity": "网络完整性",
    "fabrication_profile": "制造参数",
    "replication_report": "可复刻性评分",
}

METRIC_LABELS = {
    "components": "板上元件数", "with_lcsc": "有立创 C 号", "with_mpn_only": "仅厂商型号",
    "unidentified": "无编号无型号", "lcsc_coverage": "C 号覆盖率",
    "identifiable_coverage": "可识别覆盖率", "pcb_docs": "PCB 数", "sch_pages": "原理图页数",
    "pcb_designators": "PCB 位号数", "sch_designators": "原理图位号数",
    "only_pcb": "仅 PCB 有位号", "only_sch": "仅原理图有位号", "consistency_rate": "位号一致率",
    "pcb_pads": "焊盘总数", "nets": "网络数", "single_pad_nets": "单脚网络数",
    "abnormal_net_names": "异常网络名数", "unconnected_pads": "未分配网络焊盘",
    "unconnected_rate": "未分配网络比例", "boards": "板数", "total_tracks": "走线总数",
    "total_vias": "过孔总数", "author_bom_crosscheck": "作者 BOM 核对",
}


def _fmt_metric(k: str, v) -> str:
    if isinstance(v, float) and 0.0 <= v <= 1.0 and ("rate" in k or "coverage" in k):
        return f"{v * 100:.1f}%"
    if isinstance(v, dict) and "match_rate" in v:
        part = f"{v['matched_in_author_bom']}/{v['board_designators']} 位号一致（{v['match_rate'] * 100:.1f}%）"
        return part + (f"，来源 `{v['file']}`" if v.get("file") else "")
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


def _render_markdown(proj: Project, metrics: Dict, results: Dict[str, CheckResult]) -> str:
    score = metrics["replication_score"]
    level = metrics["level"]
    bom = results.get("bom_readiness")
    cons = results.get("sch_pcb_consistency")
    net = results.get("net_integrity")

    lines = [
        f"# {proj.name} · 开源硬件复刻体检报告",
        "",
        f"**可复刻性评分：{score}/100 — {level}**",
        "",
        f"- PCB：{metrics['pcbs']} 块 | 原理图页：{metrics['sch_pages']} 页",
        f"- 板上元件：{metrics['components']} 个 | 焊盘：{metrics['pads']} 个",
        "",
        "## 评分怎么来的",
        "",
        "| 评分项 | 满分 | 实得 | 依据 |",
        "|---|---:|---:|---|",
    ]
    for row in metrics.get("score_breakdown", []):
        lines.append(f"| {row['item']} | {row['max']} | {row['got']} | {row['reason']} |")
    lines += ["", "> 85 分及以上为「可直接复刻下单」，60–84 为「需补料/核对后下单」，低于 60 为「需人工处理后再下单」。", ""]

    lines += ["## 逐项体检", ""]
    for name, r in results.items():
        if name == "replication_report":
            continue
        lines.append(f"### {CHECK_TITLES.get(name, name)} — {'通过' if r.passed else '需处理'}")
        if name == "fabrication_profile":
            lines.append("- 详细板级数据（层数、最小线宽/过孔、铺铜、叠层，单位 mil）见 `fabrication_profile.json`")
        for k, v in r.metrics.items():
            if k == "author_bom_crosscheck" and not v:
                continue
            lines.append(f"- {METRIC_LABELS.get(k, k)}：{_fmt_metric(k, v)}")
        for i in r.issues:
            lines.append(f"- 【{'阻断' if i.severity == 'error' else '提醒'}】{i.message}")
        lines.append("")

    # 直接把异常明细写进报告，复刻者不必逐个打开 CSV
    net_art = (net.artifacts.get("net_issues.csv") if net else "") or ""
    diff_art = (cons.artifacts.get("sch_pcb_diff.csv") if cons else "") or ""
    for title, csv_text in (("网络异常明细（同 `net_issues.csv`）", net_art),
                            ("位号差异明细（同 `sch_pcb_diff.csv`）", diff_art)):
        rows = [r for r in csv.reader(io.StringIO(csv_text)) if r]
        if len(rows) > 1:
            lines += [f"## {title}", "", "| " + " | ".join(rows[0]) + " |",
                      "|" + "|".join(["---"] * len(rows[0])) + "|"]
            for row in rows[1:]:
                lines.append("| " + " | ".join(row) + " |")
            lines.append("")

    lines += ["## 复刻者下一步", ""]
    steps = []
    if bom:
        m = bom.metrics
        steps.append(f"打开 `bom_replication.csv`：{m.get('with_lcsc', 0)} 个器件有立创 C 号可直接下单；"
                     f"{m.get('with_mpn_only', 0)} 个可按厂商型号检索；{m.get('unidentified', 0)} 个需查原理图选型。")
    if diff_art.strip().count("\n") > 1:
        steps.append("对照 `sch_pcb_diff.csv` 确认位号差异是否属于作者改版遗留。")
    if net_art.strip().count("\n") > 1:
        steps.append("对照 `net_issues.csv` 确认单脚/异常网络是预留还是漏连。")
    steps.append("对照 `fabrication_profile.json` 核对层数、最小线宽/过孔与叠层参数（单位 mil）。")
    steps.append("本工具只做静态工程体检，不替代嘉立创 EDA 的 DRC/ERC 与工厂审核；"
                 "C 号表示工程内已记录立创编号，实际供货以立创商城为准。")
    for i, s in enumerate(steps, 1):
        lines.append(f"{i}. {s}")
    lines.append("")
    return "\n".join(lines)


REPLICATION_CHECKS = [
    BomReadinessCheck,
    SchPcbConsistencyCheck,
    NetIntegrityCheck,
    FabricationProfileCheck,
]
