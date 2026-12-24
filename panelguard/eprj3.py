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
from typing import Dict, Iterable, List, Optional, Tuple

from .model import (
    BoardInstance, Component, Document, Net, Pad, PlaneZone, Primitive, Project, Track, Via,
)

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
    """按官方 eprj3 目录布局遍历源码文件。"""
    for root, _dirs, files in os.walk(folder):
        for fn in sorted(files):
            if fn.lower().endswith(SOURCE_EXTS):
                yield os.path.join(root, fn)


def load_eprj3(path: str) -> List[Document]:
    """加载 .eprj3 文件夹工程 / .epro2 zip / 单个源码文件，或兼容旧 zip fixture。"""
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

    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return parse_source(f.read(), os.path.basename(path))


def _attr_index(docs: List[Document]) -> Dict[str, Dict[str, str]]:
    """按 ATTR.parentId 收集属性表：parent_id -> {key: value}。"""
    idx: Dict[str, Dict[str, str]] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type != "ATTR":
                continue
            parent = str(p.attrs.get("parentId", "") or "")
            key = str(p.attrs.get("key", "") or "")
            value = str(p.attrs.get("value", "") or "")
            if parent and key:
                idx.setdefault(parent, {})[key] = value
    return idx


def _attr_get(attrs: Dict[str, str], *keys: str) -> str:
    low = {k.lower(): v for k, v in attrs.items()}
    for key in keys:
        if key.lower() in low and low[key.lower()]:
            return low[key.lower()]
    return ""


def _component_id_to_designator(docs: List[Document]) -> Dict[str, str]:
    """建立 图元 id -> 位号 的映射，供 PAD 关联所属元件。"""
    attr_idx = _attr_index(docs)
    mapping: Dict[str, str] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                des = str(_get(p.attrs, "designator", "") or "")
                if not des:
                    des = _attr_get(attr_idx.get(p.id, {}), "Designator", "Reference", "Ref")
                if des:
                    mapping[p.id] = des
                    mapping[f"{doc.uuid}::{p.id}"] = des
    return mapping


def build_project(docs: List[Document], name: str = "") -> Project:
    """把解析后的文档装配为统一中间表示 Project。"""
    proj = Project(name=name or "unnamed", documents=docs)
    comp_map = _component_id_to_designator(docs)
    attr_idx = _attr_index(docs)
    comps_by_key: Dict[Tuple[str, str], Component] = {}

    # PAD_NET 的 keyed id: ["PAD_NET","U1","1","pad1"] -> (designator, pin) = padNet
    pad_net_map: Dict[Tuple[str, str], str] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type == "PAD_NET":
                parts = _keyed_id(p.id)
                net = str(p.attrs.get("padNet", "") or "")
                if len(parts) >= 3 and net:
                    pad_net_map[(parts[1], parts[2])] = net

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

    for doc in docs:
        for p in doc.primitives:
            t = p.type
            bid = board_of(p)
            a = attr_idx.get(p.id, {})

            if t in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                des = str(_get(p.attrs, "designator", "") or "") or _attr_get(a, "Designator", "Reference", "Ref")
                if not des:
                    continue
                c = ensure_component(des, bid, p.id)
                c.value = _attr_get(a, "Value") or str(_get(p.attrs, "value", "") or "")
                c.supplier_part = _attr_get(a, "Supplier Part", "LCSC Part", "C Number", "SupplierPart") or \
                    str(_get(p.attrs, "supplier_part", "") or "")
                c.manufacturer_part = _attr_get(a, "Manufacturer Part", "MPN") or \
                    str(_get(p.attrs, "manufacturer_part", "") or "")
                c.footprint = _attr_get(a, "Footprint", "Package") or \
                    str(_get(p.attrs, "footprint", "") or "")

            elif t in ("PAD", "PCB_PAD"):
                cref = str(_get(p.attrs, "component_ref", "") or "")
                des = comp_map.get(cref, comp_map.get(f"{doc.uuid}::{cref}", cref))
                pin = str(_get(p.attrs, "pin_number", "") or "")
                net = str(_get(p.attrs, "net_name", "") or "") or pad_net_map.get((des, pin), "")
                pad = Pad(
                    designator=des, pin_number=pin, net_name=net,
                    layer_id=str(_get(p.attrs, "layer_id", "") or ""),
                    x=_fnum(_get(p.attrs, "x")), y=_fnum(_get(p.attrs, "y")),
                    board_id=bid, source_id=p.id,
                )
                c = ensure_component(des, bid) if des else None
                if c is not None:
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
