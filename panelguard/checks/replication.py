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
from ..eprj3 import count_projects_near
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


NULL_TOKENS = {"", "—", "-", "--", "n/a", "none", "null", "tbd", "?"}


def _clean(v) -> str:
    s = str(v or "").strip()
    return "" if s.lower() in NULL_TOKENS else s


def _parts_by_board(proj: Project) -> Dict[str, List[Component]]:
    out: Dict[str, List[Component]] = defaultdict(list)
    for c in proj.pcb_components:
        out[c.board_id].append(c)
    return dict(out)


def _parts_by_board_title(proj: Project) -> Dict[str, List[Component]]:
    out: Dict[str, List[Component]] = defaultdict(list)
    for c in proj.pcb_components:
        out[_board_label(proj, c.board_id)].append(c)
    return dict(out)


BOM_HEADER = ["板", "位号", "值", "厂商型号", "立创编号", "封装", "焊盘数", "采购状态",
              "作者BOM描述", "作者型号", "作者LCSC", "作者备注"]


def _find_author_bom(project: Project) -> str:
    base = project.source_path
    if not base:
        return ""
    cur = os.path.dirname(base) if os.path.isfile(base) else base
    for _ in range(3):
        if not cur or not os.path.isdir(cur):
            break
        p = os.path.join(cur, "BOM.csv")
        if os.path.isfile(p):
            return p
        parent = os.path.dirname(cur)
        if not parent or parent == cur:
            break
        # 不跨越含多个 .eprj3 的集合目录，避免把仓库总 BOM 串给单个工程
        if count_projects_near(parent) > 1:
            break
        cur = parent
    return ""


def _load_author_bom(project: Project) -> Dict[str, Dict[str, str]]:
    """读取作者附带 BOM.csv，按位号返回完整字段（含描述/型号/LCSC/备注）。"""
    path = _find_author_bom(project)
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            rows = list(csv.reader(f))
    except OSError:
        return {}
    if not rows:
        return {}
    header = [c.strip().lower() for c in rows[0]]
    def col(*names):
        for n in names:
            for i, h in enumerate(header):
                if h == n:
                    return i
        return -1
    ref = col("reference", "designator", "ref", "位号")
    if ref < 0:
        ref = 0
    fields = {
        "qty": col("qty", "quantity", "数量"),
        "description": col("description", "描述", "说明"),
        "model": col("part / model", "part/model", "model", "part", "型号"),
        "footprint": col("footprint", "封装"),
        "lcsc": col("lcsc", "立创编号", "c number"),
        "notes": col("notes", "note", "备注"),
    }
    out: Dict[str, Dict[str, str]] = {}
    for row in rows[1:]:
        if len(row) <= ref:
            continue
        cell = row[ref].strip()
        if cell.lower() in ("reference", "designator", "位号"):
            continue
        for token in re.split(r"[,;/|\s]+", cell):
            token = token.strip()
            if not token:
                continue
            out[token] = {k: _clean(row[idx]) if 0 <= idx < len(row) else ""
                          for k, idx in fields.items()}
    return out


def _author_bom_board_stats(project: Project, author: Dict[str, Dict[str, str]]) -> Dict:
    """按板核对作者 BOM：识别它实际对应哪一块板（避免拿 v1 BOM 去核对 v2.1）。"""
    per_board = {}
    for title, comps in _parts_by_board_title(project).items():
        des = {c.designator for c in comps}
        hit = sorted(des & set(author))
        per_board[title] = {
            "board_designators": len(des),
            "matched_in_author_bom": len(hit),
            "match_rate": round(len(hit) / len(des), 4) if des else 0.0,
            "missing_in_author_bom": sorted(des - set(author)),
        }
    if not per_board:
        return {}
    best = max(per_board, key=lambda b: (per_board[b]["match_rate"], per_board[b]["matched_in_author_bom"]))
    # 命中率过低时不臆测作者 BOM 归属，避免把无关 BOM 混进采购表
    confident = per_board[best]["match_rate"] >= 0.4
    return {
        "file": os.path.basename(_find_author_bom(project)),
        "board": best if confident else "",
        "matched_in_author_bom": per_board[best]["matched_in_author_bom"] if confident else 0,
        "board_designators": per_board[best]["board_designators"],
        "match_rate": per_board[best]["match_rate"] if confident else 0.0,
        "best_board": best,
        "best_match_rate": per_board[best]["match_rate"],
        "ambiguous": not confident,
        "per_board": per_board,
        "author_only_designators": sorted(set(author) - {c.designator for c in project.pcb_components}),
        "method": "按 CSV 位号列精确匹配并按板分别核对（命中率低于 40% 不认定归属）",
    }


def _multi_board_issues(project: Project, issues: List[Issue]) -> None:
    """多板工程的防混料告警：同名位号在不同板可能是完全不同的器件。"""
    boards = _parts_by_board_title(project)
    if len(boards) <= 1:
        return
    by_des: Dict[str, List[Component]] = defaultdict(list)
    for c in project.pcb_components:
        by_des[c.designator].append(c)
    shared = []
    for des, cs in sorted(by_des.items()):
        titles = {_board_label(project, c.board_id) for c in cs}
        if len(titles) > 1:
            sigs = {(c.value, c.footprint, c.supplier_part, len(c.pads)) for c in cs}
            if len(sigs) > 1:
                detail = "; ".join(
                    f"{_board_label(project, c.board_id)}: {c.value or '无值'}/{c.footprint or '无封装'}/{len(c.pads)}脚"
                    for c in cs)
                shared.append(f"{des}（{detail}）")
    issues.append(Issue(
        "warning", "MULTI_BOARD_DESIGN",
        f"工程含 {len(boards)} 块 PCB，请按板分别配料，切勿把两版 BOM 混在一起下单",
        {"boards": sorted(boards)}))
    if shared:
        issues.append(Issue(
            "warning", "CROSS_BOARD_SAME_DESIGNATOR",
            f"{len(shared)} 个同名位号在不同板对应不同器件，例如：{shared[0]}；全部见 bom_replication.csv",
            {"examples": shared[:10], "count": len(shared)}))
        for c in project.pcb_components:
            if c.designator in {s.split("（", 1)[0] for s in shared} and \
                    re.match(r"^[CRL]\d", c.designator) and len(c.pads) > 2:
                issues.append(Issue(
                    "warning", "REFDES_FOOTPRINT_SUSPECT",
                    f"{_board_label(project, c.board_id)} 的 {c.designator} 是 {len(c.pads)} 焊盘封装"
                    f"（{c.footprint or '未知'}），与两脚被动器件位号不符，通常为模块占位，请按作者 BOM 核对",
                    {"board": _board_label(project, c.board_id), "designator": c.designator,
                     "footprint": c.footprint, "pads": len(c.pads)}))
                break


def _order_list(project: Project, comps: List[Component], author: Dict[str, Dict[str, str]],
                matched_board: str) -> str:
    """按板 + 立创编号合并数量的候选清单；仅表示工程历史记录，不代表在售或可买齐。"""
    groups: Dict[Tuple[str, str], Dict] = {}
    for c in comps:
        b = _board_label(project, c.board_id)
        a = author.get(c.designator, {}) if b == matched_board else {}
        cno = c.supplier_part or a.get("lcsc", "")
        if not cno:
            continue
        key = (b, cno)
        g = groups.setdefault(key, {"qty": 0, "refs": [], "values": set(), "fps": set(), "src": set()})
        g["qty"] += 1
        g["refs"].append(c.designator)
        if c.value or a.get("description"):
            g["values"].add(c.value or a["description"])
        if c.footprint:
            g["fps"].add(c.footprint)
        g["src"].add("工程属性" if c.supplier_part else "作者BOM")
    rows = []
    for (b, cno), g in sorted(groups.items()):
        rows.append([b, cno, g["qty"], ", ".join(sorted(g["refs"], key=lambda x: (x[0], int(re.search(r"\d+", x).group()) if re.search(r"\d+", x) else 0))),
                     " / ".join(sorted(g["values"])), " / ".join(sorted(g["fps"])), " + ".join(sorted(g["src"]))])
    return _csv_text(["板", "候选立创编号", "板上数量", "位号", "值/描述", "封装", "来源", "下单前必做"],
                     [r + ["逐项核对商城在售、价格、封装与作者备注；本表不含无C号器件"] for r in rows])


def _author_bom_diff(project: Project, comps: List[Component], author: Dict[str, Dict[str, str]]) -> str:
    """作者 BOM 与工程的逐位号差异清单，帮助复刻者判断该补哪些、信哪份。"""
    by_des = {c.designator: c for c in comps}
    boards = {c.designator: _board_label(project, c.board_id) for c in comps}
    rows = []
    for des in sorted(set(author) | set(by_des)):
        c = by_des.get(des)
        a = author.get(des, {})
        if c and a:
            state = "两边都有"
        elif a:
            state = "仅作者BOM有"
        else:
            state = "仅工程有"
        rows.append([boards.get(des, ""), des, state,
                     c.value if c else "", c.supplier_part if c else "",
                     a.get("description", ""), a.get("model", ""), a.get("lcsc", ""), a.get("notes", "")])
    return _csv_text(["板", "位号", "状态", "工程值", "工程C号", "作者描述", "作者型号", "作者LCSC", "作者备注"], rows)


class BomReadinessCheck(BaseCheck):
    name = "bom_readiness"
    description = "BOM 可采购性：分板采购清单、立创编号覆盖率、作者 BOM 补料与差异"

    def run(self, project: Project, **kwargs) -> CheckResult:
        comps = project.pcb_components
        issues: List[Issue] = []
        if not project.pcb_docs:
            issues.append(Issue("error", "NO_PCB", "工程尚无 PCB，不能进入备料与打样阶段"))
            return CheckResult(self.name, False, issues,
                               {"components": 0, "lcsc_coverage": 0.0, "mpn_coverage": 0.0},
                               {"bom_replication.csv": _csv_text(BOM_HEADER, [])})

        author = _load_author_bom(project)
        cross = _author_bom_board_stats(project, author) if author else {}
        matched_board = cross.get("board", "")
        _multi_board_issues(project, issues)

        with_lcsc = [c for c in comps if c.supplier_part]
        with_mpn = [c for c in comps if c.manufacturer_part and not c.supplier_part]
        unknown = [c for c in comps if not c.supplier_part and not c.manufacturer_part]

        rows = []
        for c in sorted(comps, key=lambda x: (_board_label(project, x.board_id), x.designator)):
            b = _board_label(project, c.board_id)
            a = author.get(c.designator, {}) if b == matched_board else {}
            if c.supplier_part:
                status = "工程内已记录C号(下单前核对在售/封装)"
            elif a.get("lcsc"):
                status = "作者BOM记录C号(下单前核对在售/封装)"
            elif c.manufacturer_part or a.get("model"):
                status = "可按型号检索"
            elif c.value or a.get("description"):
                status = "需按参数选型"
            else:
                status = "信息不足(需查原理图)"
            rows.append([b, c.designator, c.value, c.manufacturer_part, c.supplier_part,
                         c.footprint, len(c.pads), status,
                         a.get("description", ""), a.get("model", ""), a.get("lcsc", ""), a.get("notes", "")])

        n = len(comps)
        cov_lcsc = round(len(with_lcsc) / n, 4) if n else 0.0
        cov_mpn = round((len(with_lcsc) + len(with_mpn)) / n, 4) if n else 0.0
        with_author_cno = sum(1 for c in comps
                              if c.supplier_part or
                              (_board_label(project, c.board_id) == matched_board and
                               author.get(c.designator, {}).get("lcsc")))
        cov_with_author = round(with_author_cno / n, 4) if n else 0.0

        if unknown:
            issues.append(Issue(
                "warning", "UNIDENTIFIED_PARTS",
                f"{len(unknown)} 个器件既无立创编号也无厂商型号，复刻时需逐个查原理图/作者 BOM 选型",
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
        if cross:
            if matched_board:
                issues.append(Issue(
                    "info", "AUTHOR_BOM_BOARD",
                    f"作者 BOM 对应板「{matched_board}」：{cross['matched_in_author_bom']}/{cross['board_designators']} "
                    f"位号一致（{cross['match_rate'] * 100:.1f}%）；其余板需独立配料",
                    {"board": matched_board, "per_board": cross["per_board"]}))
            else:
                issues.append(Issue(
                    "warning", "AUTHOR_BOM_BOARD_UNCLEAR",
                    f"作者 BOM `{cross['file']}` 与任一板位号命中率均低于 40%"
                    f"（最高「{cross['best_board']}」{cross['best_match_rate'] * 100:.1f}%），"
                    "未自动并入采购表，请人工核对 author_bom_diff.csv",
                    {"per_board": cross["per_board"]}))

        metrics = {
            "components": n,
            "with_lcsc": len(with_lcsc),
            "with_lcsc_with_author_bom": with_author_cno,
            "lcsc_coverage_with_author_bom": cov_with_author,
            "with_mpn_only": len(with_mpn),
            "unidentified": len(unknown),
            "lcsc_coverage": cov_lcsc,
            "identifiable_coverage": cov_mpn,
            "author_bom_crosscheck": cross,
        }
        artifacts = {
            "bom_replication.csv": _csv_text(BOM_HEADER, rows),
            "lcsc_order_list.csv": _order_list(project, comps, author, matched_board),
        }
        if author:
            artifacts["author_bom_diff.csv"] = _author_bom_diff(project, comps, author)
        return CheckResult(self.name, not any(i.severity == "error" for i in issues),
                           issues, metrics, artifacts)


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
            # 铜层数以「实际有走线或铺铜的铜层 ID」为准；
            # LAYER 表中的 PLANE/SIGNAL 是层定义项而非真实铜层，直接计数会把 2 层板误报成 3 层。
            used_layers = sorted({str(p.attrs.get("layerId")) for p in (by_type["LINE"] + by_type["POUR"])
                                  if str(p.attrs.get("layerId", "")) not in ("", "None", "0")})
            copper_layers = used_layers or [t for t in ("TOP", "BOTTOM", "INNER") if layer_types.get(t)]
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
                "units": {"length": "mil", "length_alt": "mm", "permittivity": "relative (Er)"},
                "layers": copper_layers,
                "layer_count": len(copper_layers),
                "layer_count_method": "按实际有走线/铺铜的铜层 ID 统计（空板回退 TOP/BOTTOM/INNER 定义）",
                "layer_types_raw": dict(layer_types),
                "components": len([c for c in project.pcb_components if c.board_id == doc.uuid]),
                "tracks": len(by_type["LINE"]),
                "vias": len(by_type["VIA"]),
                "min_track_width_mil": min(line_widths) if line_widths else None,
                "min_track_width_mm": round(min(line_widths) * 0.0254, 4) if line_widths else None,
                "max_track_width_mil": max(line_widths) if line_widths else None,
                "max_track_width_mm": round(max(line_widths) * 0.0254, 4) if line_widths else None,
                "min_via_diameter_mil": min(via_diams) if via_diams else None,
                "min_via_diameter_mm": round(min(via_diams) * 0.0254, 4) if via_diams else None,
                "min_via_hole_mil": min(via_holes) if via_holes else None,
                "min_via_hole_mm": round(min(via_holes) * 0.0254, 4) if via_holes else None,
                "pour_nets": pour_nets,
                "stackup": [{"material": str(x[0]), "thickness_mil": x[1],
                             "thickness_mm": round(float(x[1]) * 0.0254, 4)
                             if isinstance(x[1], (int, float)) else None,
                             "permittivity": x[2]}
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
        blocking = sum(1 for r in results.values() for i in r.issues if i.severity == "error")
        # 分数仅衡量工程信息完整度，不是「能否下单」的通行证
        if blocking and score >= 60:
            score = 59
            breakdown.append(("存在阻断级错误，总分封顶", 0, 0,
                              f"{blocking} 项阻断错误未解决，需人工处理后重新体检"))
        level = ("工程信息较完整（仍需逐项核对在售与选型）" if score >= 85 else
                 ("信息不完整，需补齐缺料后再下单" if score >= 60 else
                  "信息严重不足，不建议直接复刻"))

        issues: List[Issue] = []
        if score < 60:
            issues.append(Issue("warning", "REPLICATION_BLOCKED",
                                f"工程信息完整度 {score}/100：{level}"))
        metrics = {"replication_score": score, "level": level,
                   "pcbs": len(project.pcb_docs), "sch_pages": len(project.sch_docs),
                   "components": len(project.pcb_components),
                   "pads": sum(len(c.pads) for c in project.pcb_components),
                   "score_breakdown": [{"item": a, "max": b, "got": c, "reason": d}
                                       for a, b, c, d in breakdown]}
        from ..newbie import render_newbie_guide
        return CheckResult(self.name, True, issues, metrics,
                           {"replication_report.md": _render_markdown(project, metrics, results),
                            "复刻指南.html": render_newbie_guide(project, results)})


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
    "with_lcsc_with_author_bom": "含作者BOM可用C号器件数",
    "lcsc_coverage_with_author_bom": "含作者BOM的C号覆盖率",
}


def _fmt_metric(k: str, v) -> str:
    if isinstance(v, float) and 0.0 <= v <= 1.0 and ("rate" in k or "coverage" in k):
        return f"{v * 100:.1f}%"
    if isinstance(v, dict) and "match_rate" in v:
        if v.get("ambiguous"):
            part = (f"未能确认归属（最高「{v.get('best_board', '')}」"
                    f"{v.get('best_match_rate', 0) * 100:.1f}%，未自动并入采购表）")
        else:
            part = f"对应板「{v.get('board', '未知')}」{v['matched_in_author_bom']}/{v['board_designators']} " \
                   f"位号一致（{v['match_rate'] * 100:.1f}%）"
        if v.get("file"):
            part += f"，来源 `{v['file']}`"
        if v.get("per_board") and len(v["per_board"]) > 1:
            part += "；各板：" + "、".join(
                f"{b} {x['matched_in_author_bom']}/{x['board_designators']}"
                for b, x in v["per_board"].items())
        return part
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
        f"**工程信息完整度：{score}/100 — {level}**",
        "",
        "> **新手请先打开 `复刻指南.html`（双击即可看）**：里面按板推荐了该做哪一块、"
        "这块板全部要买哪些料（含没有 C 号的器件怎么补）、打样下单照抄表、作者原文的装配避坑提醒。"
        "本报告的分数只用于横向比较工程信息完备程度，**不代表能直接下单**。",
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
    lines += ["", "> 分数只衡量工程信息完整度，不是能否下单的通行证；"
                  "存在阻断级错误时最高封顶 59 分。能否配齐一套料，以 `复刻指南.html` 中「还没确定型号」的项数为准。", ""]

    board_titles = sorted({_board_label(proj, c.board_id) for c in proj.pcb_components})
    if len(board_titles) > 1:
        lines += ["## 多板工程 · 防混料提醒", "",
                  f"本工程包含 {len(board_titles)} 块 PCB：" + "、".join(f"「{b}」" for b in board_titles) + "。",
                  "同名位号在不同板上可能是完全不同的器件，属性已按板隔离，请按板分别采购与焊接，切勿混用两版 BOM。", ""]

    lines += ["## 逐项体检", ""]
    for name, r in results.items():
        if name == "replication_report":
            continue
        lines.append(f"### {CHECK_TITLES.get(name, name)} — {'通过' if r.passed else '需处理'}")
        if name == "fabrication_profile":
            lines.append("- 详细板级数据（层数、最小线宽/过孔、铺铜、叠层，单位 mil 与 mm）见 `fabrication_profile.json`")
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
    steps = ["**新手请先双击打开 `复刻指南.html`**：按板选出该做哪一块，照完整采购表逐项补齐缺料，再导出 Gerber 打样。"]
    if bom:
        m = bom.metrics
        cross = m.get("author_bom_crosscheck") or {}
        steps.append(f"`bom_replication.csv`：{m.get('with_lcsc', 0)} 个器件工程内记录了 C 号；"
                     f"{m.get('with_mpn_only', 0)} 个可按厂商型号检索；{m.get('unidentified', 0)} 个还没型号。")
        steps.append("`lcsc_order_list.csv` 只是按板合并的**候选编号表**，不含无 C 号器件；"
                     "下单前须逐项核对商城在售、价格、封装与作者备注，不可照单直接买齐。")
        if cross:
            owner = f"对应「{cross['board']}」" if cross.get("board") else "未能确认对应板"
            steps.append(f"对照 `author_bom_diff.csv` 查看作者 BOM 差异：作者 BOM {owner}，"
                         f"含描述、型号、选型备注（如必须款/不可替换件），可用来补齐工程内缺失的选型信息。")
    if diff_art.strip().count("\n") > 1:
        steps.append("对照 `sch_pcb_diff.csv` 确认位号差异是否属于作者改版遗留。")
    if net_art.strip().count("\n") > 1:
        steps.append("对照 `net_issues.csv` 确认单脚/异常网络是预留还是漏连。")
    steps.append("对照 `fabrication_profile.json` 核对层数、最小线宽/过孔与叠层参数（单位 mil 与 mm）。")
    steps.append("本工具只做静态工程体检，不替代嘉立创 EDA 的 DRC/ERC 与工厂审核；"
                 "C 号表示工程内或作者 BOM 已记录立创编号，实际供货以立创商城为准。")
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
