"""嘉立创 EDA V3 真实文件格式解析器（按 4.1.140 客户端与官方 easyeda-format-skill 校准）。

权威依据：
- 安装目录 docs/easyeda-format.md：epro2=zip 归档，eprj3=解包文件夹工程；
  每行 `外层{type,id,ticket}||内层原子数据|`；最终一致性 ticket 大者胜，
  ticket 相同则文档头 client 小者胜；删除为 `||""` 或 `DELETE_DOC`。
- 安装目录 docs/cli-for-ai.md 与 `lceda-pro doc format` / `format validate` 实测。
- 官方真实行格式：位号在 ATTR 的 `key:"Designator"` / `parentId` 关联 COMPONENT；
  网络在 `NET` 的 keyed id `["NET","GND"]` 与 `PAD`/`LINE`/`VIA`/`POUR` 的 `netName`；
  `PAD_NET` 的 keyed id `["PAD_NET","U1","1","pad1"]` 给出位号-引脚-网络映射；
  `LAYER` 的 keyed id `["LAYER",1]` 与 `layerType`；`PANELIZE` 为拼板参数。
"""
from __future__ import annotations

import json
import os
import zipfile
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

from .model import (
    BoardInstance, Component, Document, Net, Pad, PlaneZone, Primitive, Project, Track, Via,

)

class InvalidProjectError(ValueError):
    """输入不是有效的嘉立创 EDA .eprj3 工程。"""


def count_projects_near(dir_path: str, max_depth: int = 3, limit: int = 20) -> int:
    """统计目录子树（限深）内的 .eprj3 工程数，用于识别多工程集合目录。"""
    if not dir_path or not os.path.isdir(dir_path):
        return 0
    found = 0

    def walk(d: str, depth: int):
        nonlocal found
        if found >= limit or depth > max_depth:
            return
        try:
            entries = os.listdir(d)
        except OSError:
            return
        for name in entries:
            p = os.path.join(d, name)
            if os.path.isdir(p):
                if depth + 1 <= max_depth:
                    walk(p, depth + 1)
            elif str(name).lower().endswith(".eprj3"):
                found += 1
                if found >= limit:
                    return

    walk(dir_path, 0)
    return found


FIELD_MAP: Dict[str, Tuple[str, ...]] = {
    "designator": ("designator", "Designator", "reference", "ref"),
    "value": ("value", "Value"),
    "supplier_part": ("supplierPart", "supplierCode", "lcscPart", "lcscId",
                      "cNumber", "supplier", "Supplier Part", "LCSC Part", "C Number"),
    "manufacturer_part": ("manufacturerPart", "mpn", "manufacturerNumber", "Manufacturer Part"),
    "footprint": ("footprint", "footprintName", "package", "Footprint"),
    "net_name": ("netName", "padNet", "net", "netname"),
    "layer_id": ("layerId", "layer", "layerid"),
    "pin_number": ("num", "number", "pinNumber", "pin"),
    "x": ("centerX", "startX", "x", "posX"),
    "y": ("centerY", "startY", "y", "posY"),
    "width": ("width", "lineWidth"),
    "component_ref": ("component", "componentId", "componentUuid", "parentId", "owner"),
    "points": ("pointList", "points", "path", "trackPoints"),
}

SOURCE_EXTS = (".epcb2", ".esch2", ".epan2", ".epla2", ".epart2")


def _get(attrs: Dict, key: str, default=None):
    for k in FIELD_MAP.get(key, (key,)):
        if k in attrs and attrs[k] not in (None, ""):
            return attrs[k]
    return default


def _fnum(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _keyed_id(outer_id: str) -> List[str]:
    """解析 keyed element id，如 '["NET","GND"]'；普通 id 原样返回。"""
    if outer_id.startswith("["):
        try:
            arr = json.loads(outer_id)
            if isinstance(arr, list):
                return [str(x) for x in arr]
        except json.JSONDecodeError:
            pass
    return [outer_id]


def _parse_line(line: str) -> Optional[Tuple[Dict, object, bool]]:
    """解析一行 V3 日志，返回 (外层, 内层 dict 或 None, 是否整文档删除)。"""
    line = line.rstrip("\r\n")
    if not line or "||" not in line:
        return None
    outer_s, inner_s = line.split("||", 1)
    if inner_s.endswith("|"):
        inner_s = inner_s[:-1]
    inner_s = inner_s.strip()
    try:
        outer = json.loads(outer_s)
    except json.JSONDecodeError:
        return None
    if not isinstance(outer, dict):
        return None
    delete_doc = outer.get("type") == "DELETE_DOC"
    if inner_s in ("", '""'):
        return outer, None, delete_doc
    try:
        inner = json.loads(inner_s)
    except json.JSONDecodeError:
        return None
    if not isinstance(inner, dict):
        return None
    return outer, inner, delete_doc


def parse_source(text: str, source_name: str = "") -> List[Document]:
    """解析 V3 日志源码文本，返回按 DOCHEAD/DOCTYPE 分组的文档列表。"""
    docs: Dict[str, Document] = {}
    # (doc_uuid, type, id) -> (ticket, client, Primitive, deleted)
    winners: Dict[Tuple[str, str, str], Tuple[int, str, Primitive, bool]] = {}
    current: Optional[Document] = None

    for raw in text.splitlines():
        parsed = _parse_line(raw)
        if parsed is None:
            continue
        outer, inner, delete_doc = parsed
        otype = str(outer.get("type", ""))

        if otype in ("DOCHEAD", "DOCTYPE"):
            d = inner or {}
            doc_type = str(d.get("docType") or d.get("type") or "")
            uuid = str(d.get("uuid") or source_name or "")
            client = str(d.get("client", ""))
            doc = Document(doc_type=doc_type, uuid=uuid, client=client)
            docs[uuid] = doc
            current = doc
            continue

        if current is None:
            current = Document(doc_type=os.path.splitext(source_name)[1].lstrip(".").upper() or "UNKNOWN",
                               uuid=source_name or "__implicit__", client="")
            docs[current.uuid] = current

        if delete_doc:
            # 整文档删除：清空该文档的判优缓存
            for k in [k for k in winners if k[0] == current.uuid]:
                del winners[k]
            continue

        ticket = int(outer.get("ticket", 0) or 0)
        pid = str(outer.get("id", otype))
        deleted = inner is None
        prim = Primitive(
            type=otype, id=pid, ticket=ticket,
            doc_type=current.doc_type, doc_uuid=current.uuid,
            client=current.client, attrs=inner or {},
        )
        key = (current.uuid, otype, pid)
        prev = winners.get(key)
        # 官方最终一致性：ticket 大者胜；ticket 相同则 client 小者胜
        if prev is None or ticket > prev[0] or (ticket == prev[0] and current.client < prev[1]):
            winners[key] = (ticket, current.client, prim, deleted)

    for doc in docs.values():
        doc.primitives = [p for (u, _, _), (_, _, p, deleted) in winners.items()
                          if u == doc.uuid and not deleted]
        doc.primitives.sort(key=lambda p: (p.ticket, p.id))
    return list(docs.values())


def _iter_source_files(folder: str) -> Iterable[str]:
    """按官方 eprj3 目录布局遍历源码文件（跳过客户端自动备份目录）。"""
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.endswith("_backup") and not d.startswith(".")]
        for fn in sorted(files):
            if fn.lower().endswith(SOURCE_EXTS):
                yield os.path.join(root, fn)


def load_index(path: str) -> Dict:
    """读取 .eprj3 工程索引 JSON（真实工程为纯 JSON 索引文件，源码在其父目录）。

    返回索引 dict；若不是索引文件则返回 {}。
    """
    if os.path.isdir(path):
        candidates = [os.path.join(path, fn) for fn in sorted(os.listdir(path))
                      if fn.lower().endswith(".eprj3") and os.path.isfile(os.path.join(path, fn))]
        for c in candidates:
            try:
                with open(c, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                if isinstance(obj, dict) and ("profile" in obj or "format" in obj):
                    return obj
            except (json.JSONDecodeError, OSError):
                continue
        return {}
    if not path.lower().endswith(".eprj3") or not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def load_eprj3(path: str) -> List[Document]:
    """加载真实 .eprj3 工程 / 工程目录 / .epro2 zip / 单个源码文件。

    真实工程布局（gps_tracker、清平调基准均验证）：
        project/
          project.eprj3      <- 纯 JSON 索引，含 profile.boards/schematics/sheets/pcbs
          pcb/*.epcb2
          sch/<Sheet>/*.esch2
          panel/*.epan2
    传索引文件路径或工程根目录均可；索引用于把源码文件关联到正确的板名/文档名。
    """
    if not os.path.exists(path):
        raise InvalidProjectError(f"找不到工程路径：{path}")
    if os.path.isdir(path):
        all_docs: List[Document] = []
        for fp in _iter_source_files(path):
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                ds = parse_source(f.read(), os.path.relpath(fp, path).replace("\\", "/"))
            all_docs.extend(ds)
        return all_docs

    if zipfile.is_zipfile(path):
        all_docs: List[Document] = []
        with zipfile.ZipFile(path, "r") as zf:
            for name in zf.namelist():
                if name.endswith("/") or not name.lower().endswith(SOURCE_EXTS):
                    continue
                try:
                    text = zf.read(name).decode("utf-8")
                except UnicodeDecodeError:
                    continue
                if "||" in text:
                    all_docs.extend(parse_source(text, name))
        return all_docs

    if path.lower().endswith(".eprj3"):
        # 真实 .eprj3 是 JSON 索引：源码在同级目录的 pcb/ sch/ panel/ 下
        root = os.path.dirname(os.path.abspath(path))
        all_docs: List[Document] = []
        for fp in _iter_source_files(root):
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                ds = parse_source(f.read(), os.path.relpath(fp, root).replace("\\", "/"))
            all_docs.extend(ds)
        if all_docs:
            return all_docs
        # 旧 fixture：单个 .eprj3 内含日志行
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return parse_source(f.read(), os.path.basename(path))

    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return parse_source(f.read(), os.path.basename(path))


def _attr_index(docs: List[Document]) -> Dict[Tuple[str, str], Dict[str, str]]:
    """按 (doc_uuid, parentId) 隔离收集 ATTR 属性表，避免不同文档同名 id 互相覆盖。"""
    idx: Dict[Tuple[str, str], Dict[str, str]] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type != "ATTR":
                continue
            parent = str(p.attrs.get("parentId", "") or "")
            part = str(p.attrs.get("partId", "") or "")
            key = str(p.attrs.get("key", "") or "")
            value = str(p.attrs.get("value", "") or "")
            if key and parent:
                idx.setdefault((doc.uuid, parent), {})[key] = value
            if key and part:
                idx.setdefault((doc.uuid, part), {})[key] = value
    return idx


NULL_TOKENS = {"", "none", "null", "undefined", "n/a", "#n/a", "nan", "—", "-", "--"}


def _clean_attr(v) -> str:
    """过滤日志/导出中常见的空值占位符，避免把 'None' 或 '—' 当成真实立创编号。"""
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() in NULL_TOKENS else s


def _attr_get(attrs: Dict[str, str], *keys: str) -> str:
    low = {k.lower(): v for k, v in attrs.items()}
    for key in keys:
        if key.lower() in low:
            cleaned = _clean_attr(low[key.lower()])
            if cleaned:
                return cleaned
    return ""


def _component_id_to_designator(docs: List[Document]) -> Dict[Tuple[str, str], str]:
    """建立 (doc_uuid, 图元 id) -> 位号 的映射，供 PAD 关联所属元件。"""
    attr_idx = _attr_index(docs)
    mapping: Dict[Tuple[str, str], str] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                des = str(_get(p.attrs, "designator", "") or "")
                if not des:
                    des = _attr_get(attr_idx.get((doc.uuid, p.id), {}),
                                    "Designator", "Reference", "Ref")
                if des:
                    mapping[(doc.uuid, p.id)] = des
                    mapping[(doc.uuid, f"{doc.uuid}::{p.id}")] = des
    return mapping


def build_project(docs: List[Document], name: str = "") -> Project:
    """把解析后的文档装配为统一中间表示 Project。"""
    proj = Project(name=name or "unnamed", documents=docs)
    comp_map = _component_id_to_designator(docs)
    attr_idx = _attr_index(docs)
    comps_by_key: Dict[Tuple[str, str], Component] = {}

    # 真实工程关联链（经 gps_tracker / 清平调真实 .eprj3 逐字段验证）：
    #   COMPONENT(doc=PCB, id="e1")
    #     ├─ ATTR(parentId="e1", key="Designator") = "U10"
    #     ├─ ATTR(parentId="e1", key="Footprint")  = "<FOOTPRINT doc uuid>"
    #     └─ PAD_NET id=["PAD_NET","e1","1","e26"] -> pad_id="e26", padNet="CS"
    #          └─ FOOTPRINT doc(uuid=...) 内 PAD id="e26"
    comp_info: Dict[Tuple[str, str], Dict[str, str]] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type not in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                continue
            a = dict(attr_idx.get((doc.uuid, p.id), {}))
            nested = p.attrs.get("attrs")
            if isinstance(nested, dict):
                for k, v in nested.items():
                    a.setdefault(k, str(v))
            des = str(_get(p.attrs, "designator", "") or "") or \
                _attr_get(a, "Designator", "Reference", "Ref")
            comp_info[(doc.uuid, p.id)] = {
                "designator": des,
                "footprint_uuid": _attr_get(a, "Footprint", "Package"),
                "value": _attr_get(a, "Value") or str(_get(p.attrs, "value", "") or ""),
                "supplier_part": _attr_get(a, "Supplier Part", "LCSC Part", "C Number", "SupplierPart") or
                                 str(_get(p.attrs, "supplier_part", "") or ""),
                "manufacturer_part": _attr_get(a, "Manufacturer Part", "MPN") or
                                     str(_get(p.attrs, "manufacturer_part", "") or ""),
                "footprint": _attr_get(a, "Footprint", "Package") or
                             str(_get(p.attrs, "footprint", "") or ""),
            }

    def board_of(prim: Primitive) -> str:
        # 真实格式中 partitionId 标识板子分区，如 "R.1"；否则用文档名
        part = str(prim.attrs.get("partitionId", "") or "")
        if part:
            return part
        return prim.doc_uuid

    def ensure_component(des: str, bid: str, source_id: str = "") -> Component:
        key = (bid, des)
        c = comps_by_key.get(key)
        if c is None:
            c = Component(designator=des, board_id=bid, source_id=source_id)
            comps_by_key[key] = c
            proj.components.append(c)
        return c

    # PAD_NET 直接给出权威的「元件-引脚-网络」映射：
    #   ["PAD_NET", "<comp_id>", "<pin>", "<footprint pad_id>"] + padNet
    # 多个元件共用同一 FOOTPRINT 模板，因此 pad_id 会重复，不能靠 PAD 实体反查元件。
    pad_link: Dict[Tuple[str, str], Tuple[str, str, str, str]] = {}
    pad_link_local: Dict[Tuple[str, str], Tuple[str, str, str, str]] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type != "PAD_NET":
                continue
            parts = _keyed_id(p.id)
            net = str(p.attrs.get("padNet", "") or "")
            if len(parts) >= 3:
                comp_doc, comp_id, pin = doc.uuid, parts[1], parts[2]
                pad_id = parts[3] if len(parts) >= 4 else ""
                fp_uuid = comp_info.get((comp_doc, comp_id), {}).get("footprint_uuid", "")
                if fp_uuid and pad_id:
                    pad_link[(fp_uuid, pad_id)] = (comp_doc, comp_id, pin, net)
                pad_link_local[(comp_doc, pad_id)] = (comp_doc, comp_id, pin, net)
                des = comp_info.get((comp_doc, comp_id), {}).get("designator", "") or \
                    comp_map.get((comp_doc, comp_id), "")
                if des:
                    c = ensure_component(des, comp_doc, comp_id)
                    c.pads.append(Pad(
                        designator=des, pin_number=pin, net_name=net,
                        board_id=comp_doc, source_id=pad_id,
                    ))
                    if net:
                        proj.nets.setdefault(net, Net(name=net)).member_pads.append((comp_doc, f"{des}:{pin}"))

    for doc in docs:
        for p in doc.primitives:
            t = p.type
            bid = board_of(p)
            a = attr_idx.get((doc.uuid, p.id), {})
            # 真实 COMPONENT 行内层常无 designator，属性在 ATTR(parentId=p.id) 中
            comp_attrs = dict(a)
            for k, v in (p.attrs.get("attrs") or {}).items() if isinstance(p.attrs.get("attrs"), dict) else []:
                comp_attrs.setdefault(k, str(v))

            if t in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                info = comp_info.get((doc.uuid, p.id), {})
                des = info.get("designator", "")
                if not des or des.endswith("?"):
                    # 跳过符号库定义里的占位位号（如 "R?"、"OLED?"）
                    continue
                c = ensure_component(des, bid, p.id)
                c.value = info.get("value", "")
                c.supplier_part = info.get("supplier_part", "")
                c.manufacturer_part = info.get("manufacturer_part", "")
                c.footprint = info.get("footprint", "")

            elif t in ("PAD", "PCB_PAD"):
                # 真实工程的引脚-网络已由 PAD_NET 全量生成；此处仅兼容带 component_ref 的旧式 PAD
                cref = str(_get(p.attrs, "component_ref", "") or "")
                if not cref:
                    continue
                des = comp_map.get((doc.uuid, cref), comp_map.get((doc.uuid, f"{doc.uuid}::{cref}"), cref))
                if not des:
                    continue
                pin = str(_get(p.attrs, "pin_number", "") or "")
                net = str(_get(p.attrs, "net_name", "") or "")
                pad = Pad(
                    designator=des, pin_number=pin, net_name=net,
                    layer_id=str(_get(p.attrs, "layer_id", "") or ""),
                    x=_fnum(_get(p.attrs, "x")), y=_fnum(_get(p.attrs, "y")),
                    board_id=bid, source_id=p.id,
                )
                c = ensure_component(des, bid, cref)
                c.pads.append(pad)
                if net:
                    proj.nets.setdefault(net, Net(name=net)).member_pads.append((bid, f"{des}:{pin}"))

            elif t in ("TRACK", "LINE", "PCB_LINE", "ARC"):
                net = str(_get(p.attrs, "net_name", "") or "")
                if not net and t not in ("TRACK", "PCB_LINE"):
                    continue
                pts = _get(p.attrs, "points", [])
                if not pts and "startX" in p.attrs:
                    pts = [p.attrs.get("startX"), p.attrs.get("startY"),
                           p.attrs.get("endX"), p.attrs.get("endY")]
                proj.tracks.append(Track(
                    net_name=net,
                    layer_id=str(_get(p.attrs, "layer_id", "") or ""),
                    width=_fnum(_get(p.attrs, "width"), 0.0) or None,
                    points=[_fnum(x) for x in pts] if isinstance(pts, (list, tuple)) else [],
                    board_id=bid, source_id=p.id,
                ))

            elif t in ("VIA", "PCB_VIA"):
                proj.vias.append(Via(
                    net_name=str(_get(p.attrs, "net_name", "") or ""),
                    x=_fnum(_get(p.attrs, "x")), y=_fnum(_get(p.attrs, "y")),
                    board_id=bid, source_id=p.id,
                ))

            elif t in ("PLANEZONE", "COPPER_AREA", "FILL", "POUR", "POURED", "LAYER_FILL"):
                proj.planes.append(PlaneZone(
                    net_name=str(_get(p.attrs, "net_name", "") or ""),
                    layer_id=str(_get(p.attrs, "layer_id", "") or ""),
                    board_id=bid, source_id=p.id,
                ))

            elif t in ("DIFF_PAIR", "DIFFERENTIAL_PAIR"):
                net = str(_get(p.attrs, "net_name", "") or "")
                if net:
                    proj.nets.setdefault(net, Net(name=net)).diff_pair = True

            elif t == "NET":
                parts = _keyed_id(p.id)
                net_name = parts[1] if len(parts) >= 2 else str(p.attrs.get("net", "") or "")
                if net_name:
                    n = proj.nets.setdefault(net_name, Net(name=net_name))
                    if p.attrs.get("differentialName"):
                        n.diff_pair = True
                        n.diff_group = str(p.attrs["differentialName"])

            elif t == "BOARD":
                proj.boards.append(BoardInstance(
                    board_id=p.id, name=str(p.attrs.get("name", p.id)),
                ))

    # 标注差分对分组（网络名含 _P/_N 或 _+/_-）
    for net in proj.nets.values():
        if net.name.endswith(("_P", "_N", "_+", "_-")):
            net.diff_pair = True
            net.diff_group = net.name.rsplit("_", 1)[0]

    return proj


def load_project(path: str) -> Project:
    """一站式加载真实 .eprj3 工程（索引 + 源码 + 中间表示）。

    索引 profile 提供权威的板/原理图/页清单，避免把内嵌 SYMBOL/FOOTPRINT/DEVICE
    库文档或多版本原理图误判为独立板卡。
    """
    if not path or not os.path.exists(path):
        raise InvalidProjectError(f"找不到工程路径：{path}")
    idx = load_index(path)
    if not idx or not (isinstance(idx.get("profile"), dict) or idx.get("format")):
        raise InvalidProjectError(
            f"不是有效的嘉立创 EDA .eprj3 工程索引：{path}\n"
            "请传入 .eprj3 索引文件（或含 .eprj3 索引的工程目录）；"
            "真实 .eprj3 是 JSON 索引，源码位于同级 pcb/ 与 sch/ 目录。")
    if os.path.isdir(path):
        cands = [os.path.join(path, fn) for fn in sorted(os.listdir(path))
                 if fn.lower().endswith(".eprj3") and os.path.isfile(os.path.join(path, fn))]
        if cands:
            path = cands[0]
    docs = load_eprj3(path)
    proj = build_project(docs, name=str(idx.get("name") or os.path.basename(path)))
    prof = idx.get("profile") or {}
    proj.index = idx
    proj.source_path = path
    proj.pcb_titles = {k: str(v.get("title", k)) for k, v in (prof.get("pcbs") or {}).items()}
    proj.sheet_titles = {k: str(v.get("title", k)) for k, v in (prof.get("sheets") or {}).items()}
    proj.schematic_titles = {k: str(v.get("name", k)) for k, v in (prof.get("schematics") or {}).items()}
    proj.board_titles = {k: str(v.get("title", k)) for k, v in (prof.get("boards") or {}).items()}
    proj.sheet_board = {k: str(v.get("schematic_uuid", "")) for k, v in (prof.get("sheets") or {}).items()}
    # 板级权威绑定：pcb_doc -> logical board；sheet -> schematic -> logical board
    proj.pcb_board = {k: str(v.get("board", "") or k) for k, v in (prof.get("pcbs") or {}).items()}
    proj.sheet_schematic = {k: str(v.get("schematic_uuid", "") or "") for k, v in (prof.get("sheets") or {}).items()}
    proj.schematic_board = {k: str(v.get("board", "") or k) for k, v in (prof.get("schematics") or {}).items()}
    # FOOTPRINT 子文档的 META.title 是真实可读封装名；COMPONENT.ATTR.Footprint 存的是其 uuid
    foot_titles: Dict[str, str] = {}
    for doc in docs:
        if doc.doc_type == "FOOTPRINT":
            for p in doc.primitives:
                if p.type == "META" and p.attrs.get("title"):
                    foot_titles[doc.uuid] = str(p.attrs["title"])
    for c in proj.components:
        if c.footprint in foot_titles:
            c.footprint = foot_titles[c.footprint]

    # 真实工程的料号/参数常只写在 SCH_PAGE 的 ATTR 里（PCB ATTR 常缺 Value/Supplier Part）。
    # 关键：同一 .eprj3 可含多块板（如 v1 与 v2.1），同名位号在不同板可能是完全不同的器件
    # （v1 的 C2 是 nRF52840 核心板模块，v2.1 的 C2 是 10uF 电容）。必须按 board 隔离属性，
    # 严禁按位号跨板合并，否则会直接产出买错料的 BOM。
    sch_attrs: Dict[Tuple[str, str], Dict[str, Counter]] = {}
    for doc in proj.sch_docs:
        lb = proj.schematic_board.get(proj.sheet_schematic.get(doc.uuid, ""), "")
        # 按 (doc_uuid, parentId) 汇聚属性，再取 Designator
        local: Dict[str, Dict[str, str]] = {}
        for p in doc.primitives:
            if p.type == "ATTR" and p.attrs.get("parentId"):
                local.setdefault(str(p.attrs["parentId"]), {})[str(p.attrs.get("key", ""))] = \
                    _clean_attr(p.attrs.get("value", ""))
        for a in local.values():
            des = a.get("Designator", "")
            if not des or des.endswith("?"):
                continue
            slot = sch_attrs.setdefault((lb, des), {})
            for key in ("Value", "Supplier Part", "Manufacturer Part", "Footprint", "LCSC Part Name"):
                val = _clean_attr(a.get(key))
                if val:
                    slot.setdefault(key, Counter())[val] += 1

    # 记录跨板同名位号属性差异，供上层输出「勿混料」提醒
    per_des: Dict[str, Dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for (lb, des), slot in sch_attrs.items():
        for key, cnt in slot.items():
            per_des[des][key].update(cnt.keys())
    proj.attr_conflicts = [
        {"designator": des, "key": key, "values": sorted(vals)}
        for des, keys in sorted(per_des.items())
        for key, vals in keys.items()
        if len(vals) > 1
    ]

    for c in proj.pcb_components:
        lb = proj.pcb_board.get(c.board_id, "")
        slot = sch_attrs.get((lb, c.designator), {}) if lb else {}
        def pick(attr_field: str, sch_key: str) -> str:
            cnt = slot.get(sch_key)
            return cnt.most_common(1)[0][0] if cnt else ""
        if not c.value:
            c.value = pick("value", "Value")
        if not c.supplier_part:
            c.supplier_part = pick("supplier_part", "Supplier Part")
        if not c.manufacturer_part:
            c.manufacturer_part = pick("manufacturer_part", "Manufacturer Part")
        if not c.footprint or c.footprint in foot_titles:
            fp = pick("footprint", "Footprint")
            if fp:
                c.footprint = foot_titles.get(fp, fp)

    # 无索引时（旧 fixture / 单源码文件）回退到按 docType 归类
    if not proj.pcb_titles:
        proj.pcb_titles = {d.uuid: d.uuid for d in docs if d.doc_type == "PCB"}
    if not proj.sheet_titles:
        proj.sheet_titles = {d.uuid: d.uuid for d in docs if d.doc_type == "SCH_PAGE"}
    return proj
