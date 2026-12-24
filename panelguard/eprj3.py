"""嘉立创 EDA V3 (.eprj3) 真实文件格式解析器。

严格依据官方《嘉立创EDA文件格式 V3》规范实现：
- .eprj3 本质是 zip 包，内部为日志式源码文件；
- 每行记录由「外层 {type,id,ticket}」+「||」+「内层原子数据」+「行尾 |」构成，LF 换行；
- DOCHEAD 行声明 docType / uuid / client，决定后续记录归属；
- 增删改只追加，最终一致性按 (doc, id) 保留 ticket 最大者，ticket 相同比 client 字典序大者；
- 内层置空代表删除该原子。

字段名映射集中放在 FIELD_MAP，便于在装好客户端后用真实工程校准，而不用改解析核心。
"""
from __future__ import annotations

import json
import zipfile
from typing import Dict, Iterable, List, Optional, Tuple

from .model import (
    BoardInstance, Component, Document, Net, Pad, PlaneZone, Primitive, Project, Track, Via,
)

# 不同 V3.x 版本字段命名存在差异，集中映射到统一口径；真机校准时只改这里
FIELD_MAP: Dict[str, Tuple[str, ...]] = {
    "designator": ("designator", "Designator", "prefix", "name", "reference", "ref"),
    "value": ("value", "Value", "device", "name"),
    "supplier_part": ("supplierPart", "supplierCode", "lcscPart", "lcscId", "cNumber", "supplier"),
    "manufacturer_part": ("manufacturerPart", "mpn", "manufacturerNumber"),
    "footprint": ("footprint", "footprintName", "package"),
    "net_name": ("netName", "net", "netname"),
    "layer_id": ("layerId", "layer", "layerid"),
    "pin_number": ("number", "pinNumber", "pin"),
    "x": ("centerX", "x", "posX"),
    "y": ("centerY", "y", "posY"),
    "width": ("width", "lineWidth"),
    "component_ref": ("component", "componentId", "componentUuid", "groupId", "parentId", "owner"),
    "points": ("pointList", "points", "path", "trackPoints"),
}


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


def _parse_line(line: str) -> Optional[Tuple[Dict, Dict, bool]]:
    """解析一行 V3 日志，返回 (外层, 内层, 是否删除)。空内层代表原子删除。"""
    line = line.rstrip("\r\n")
    if not line or "||" not in line:
        return None
    outer_s, inner_s = line.split("||", 1)
    if inner_s.endswith("|"):
        inner_s = inner_s[:-1]
    deleted = inner_s.strip() == ""
    try:
        outer = json.loads(outer_s)
        inner = json.loads(inner_s) if not deleted else {}
    except json.JSONDecodeError:
        return None
    if not isinstance(outer, dict) or not isinstance(inner, dict):
        return None
    return outer, inner, deleted


def parse_source(text: str, source_name: str = "") -> List[Document]:
    """解析 V3 日志源码文本，返回按 DOCHEAD 分组的文档列表。"""
    docs: Dict[str, Document] = {}
    # 最终一致性判优缓存: (doc_uuid, normalized_id) -> (ticket, client, Primitive, deleted)
    winners: Dict[Tuple[str, str], Tuple[int, str, Primitive, bool]] = {}
    current: Optional[Document] = None

    for raw in text.splitlines():
        parsed = _parse_line(raw)
        if parsed is None:
            continue
        outer, inner, deleted = parsed
        otype = outer.get("type", "")

        if otype == "DOCHEAD":
            doc_type = inner.get("docType", "")
            uuid = inner.get("uuid", "")
            client = inner.get("client", "")
            doc = Document(doc_type=doc_type, uuid=uuid, client=client)
            docs[uuid] = doc
            current = doc
            continue

        if current is None:
            # 没有 DOCHEAD 时建一个隐式文档，容错
            current = Document(doc_type="UNKNOWN", uuid="__implicit__", client="")
            docs[current.uuid] = current

        ticket = int(outer.get("ticket", 0) or 0)
        pid = str(outer.get("id", otype))  # 单例行省略 id，用 type 作归一化 id
        prim = Primitive(
            type=otype, id=pid, ticket=ticket,
            doc_type=current.doc_type, doc_uuid=current.uuid,
            client=current.client, attrs=inner,
        )
        key = (current.uuid, pid)
        prev = winners.get(key)
        if prev is None or ticket > prev[0] or (ticket == prev[0] and current.client > prev[1]):
            winners[key] = (ticket, current.client, prim, deleted)

    for doc in docs.values():
        doc.primitives = [p for (u, _), (_, _, p, deleted) in winners.items()
                          if u == doc.uuid and not deleted]
        doc.primitives.sort(key=lambda p: (p.ticket, p.id))
    return list(docs.values())


def load_eprj3(path: str) -> List[Document]:
    """从 .eprj3 (zip) 或纯日志源码文件加载并解析文档。"""
    if zipfile.is_zipfile(path):
        all_docs: List[Document] = []
        with zipfile.ZipFile(path, "r") as zf:
            for name in zf.namelist():
                if name.endswith("/"):
                    continue
                data = zf.read(name)
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                if "DOCHEAD" in text or "||" in text:
                    ds = parse_source(text, name)
                    for d in ds:
                        d.uuid = f"{name}::{d.uuid}"
                    all_docs.extend(ds)
        return all_docs
    with open(path, "r", encoding="utf-8") as f:
        return parse_source(f.read(), path)


def _component_id_to_designator(docs: List[Document]) -> Dict[str, str]:
    """建立 图元 id -> 位号 的映射，供 PAD 关联所属元件。"""
    mapping: Dict[str, str] = {}
    for doc in docs:
        for p in doc.primitives:
            if p.type in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                des = _get(p.attrs, "designator")
                if des:
                    mapping[p.id] = str(des)
                    mapping[f"{doc.uuid}::{p.id}"] = str(des)
    return mapping


def build_project(docs: List[Document], name: str = "") -> Project:
    """把解析后的文档装配为统一中间表示 Project。"""
    proj = Project(name=name or "unnamed", documents=docs)
    comp_map = _component_id_to_designator(docs)
    comps_by_key: Dict[Tuple[str, str], Component] = {}

    def board_of(prim: Primitive) -> str:
        # 子板归属：优先用文档 uuid，PANEL 场景由上层 board 实例覆盖
        return prim.doc_uuid

    for doc in docs:
        for p in doc.primitives:
            t = p.type
            bid = board_of(p)

            if t in ("COMPONENT", "PART", "DEVICE_INSTANCE", "SCH_COMPONENT"):
                des = str(_get(p.attrs, "designator", "") or "")
                if not des:
                    continue
                key = (bid, des)
                c = comps_by_key.get(key)
                if c is None:
                    c = Component(
                        designator=des,
                        value=str(_get(p.attrs, "value", "") or ""),
                        supplier_part=str(_get(p.attrs, "supplier_part", "") or ""),
                        manufacturer_part=str(_get(p.attrs, "manufacturer_part", "") or ""),
                        footprint=str(_get(p.attrs, "footprint", "") or ""),
                        board_id=bid, source_id=p.id,
                    )
                    comps_by_key[key] = c
                    proj.components.append(c)

            elif t in ("PAD", "PCB_PAD"):
                cref = str(_get(p.attrs, "component_ref", "") or "")
                des = comp_map.get(cref, comp_map.get(f"{doc.uuid}::{cref}", cref))
                net = str(_get(p.attrs, "net_name", "") or "")
                pin = str(_get(p.attrs, "pin_number", "") or "")
                pad = Pad(
                    designator=des, pin_number=pin, net_name=net,
                    layer_id=str(_get(p.attrs, "layer_id", "") or ""),
                    x=_fnum(_get(p.attrs, "x")), y=_fnum(_get(p.attrs, "y")),
                    board_id=bid, source_id=p.id,
                )
                key = (bid, des)
                c = comps_by_key.get(key)
                if c is None and des:
                    c = Component(designator=des, board_id=bid, source_id="")
                    comps_by_key[key] = c
                    proj.components.append(c)
                if c is not None:
                    c.pads.append(pad)
                if net:
                    net_obj = proj.nets.setdefault(net, Net(name=net))
                    net_obj.member_pads.append((bid, f"{des}:{pin}"))

            elif t in ("TRACK", "LINE", "PCB_LINE", "ARC"):
                net = str(_get(p.attrs, "net_name", "") or "")
                if not net and t not in ("TRACK", "PCB_LINE"):
                    continue
                pts = _get(p.attrs, "points", [])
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

            elif t in ("PLANEZONE", "COPPER_AREA", "FILL"):
                proj.planes.append(PlaneZone(
                    net_name=str(_get(p.attrs, "net_name", "") or ""),
                    layer_id=str(_get(p.attrs, "layer_id", "") or ""),
                    board_id=bid, source_id=p.id,
                ))

            elif t in ("DIFF_PAIR", "DIFFERENTIAL_PAIR"):
                net = str(_get(p.attrs, "net_name", "") or "")
                if net:
                    proj.nets.setdefault(net, Net(name=net)).diff_pair = True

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
