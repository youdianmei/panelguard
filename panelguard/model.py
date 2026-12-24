"""PanelGuard 统一数据模型。

把嘉立创 EDA V3 日志式源码解析成与具体图元字段解耦的统一中间表示，
供上层各个「多板制造一致性」能力模块复用。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple


@dataclass
class Primitive:
    """一行 V3 日志解析后的原子图元（外层 + 内层）。"""
    type: str
    id: str
    ticket: int
    doc_type: str
    doc_uuid: str
    client: str
    attrs: Dict = field(default_factory=dict)


@dataclass
class Document:
    """一份文档（SCH_PAGE / PCB / PANEL / PANEL_LIB / DEVICE 等）。"""
    doc_type: str
    uuid: str
    client: str
    primitives: List[Primitive] = field(default_factory=list)

    def by_type(self, type_name: str) -> List[Primitive]:
        return [p for p in self.primitives if p.type == type_name]


@dataclass
class Pad:
    """焊盘（逻辑引脚-网络关系；坐标可选）。"""
    designator: str          # 所属元件位号
    pin_number: str          # 引脚号
    net_name: str            # 网络名，空表示未连接
    layer_id: str = ""
    x: float = 0.0
    y: float = 0.0
    board_id: str = ""
    source_id: str = ""


@dataclass
class Component:
    """元件实例（一个位号）。"""
    designator: str
    value: str = ""
    supplier_part: str = ""   # 立创商城编号 Cxxxxx
    manufacturer_part: str = ""
    footprint: str = ""
    board_id: str = ""
    source_id: str = ""
    pads: List[Pad] = field(default_factory=list)


@dataclass
class Track:
    """走线 / 飞线候选。"""
    net_name: str
    layer_id: str
    width: Optional[float] = None
    points: List[float] = field(default_factory=list)
    board_id: str = ""
    source_id: str = ""


@dataclass
class Via:
    """过孔。"""
    net_name: str
    x: float
    y: float
    layer_ids: List[str] = field(default_factory=list)
    board_id: str = ""
    source_id: str = ""


@dataclass
class PlaneZone:
    """内电层 / 铺铜区。"""
    net_name: str
    layer_id: str
    board_id: str = ""
    source_id: str = ""


@dataclass
class Net:
    """网络。"""
    name: str
    member_pads: List[Tuple[str, str]] = field(default_factory=list)  # (board_id, designator:pin)
    diff_pair: bool = False
    diff_group: str = ""


@dataclass
class BoardInstance:
    """拼板中的一块子板实例（来自 PANEL / PANEL_LIB 或手工粘贴）。"""
    board_id: str
    name: str
    origin_x: float = 0.0
    origin_y: float = 0.0
    rotation: float = 0.0
    mirrored: bool = False


@dataclass
class Project:
    """解析后的完整工程中间表示。"""
    name: str = ""
    documents: List[Document] = field(default_factory=list)
    components: List[Component] = field(default_factory=list)
    tracks: List[Track] = field(default_factory=list)
    vias: List[Via] = field(default_factory=list)
    planes: List[PlaneZone] = field(default_factory=list)
    nets: Dict[str, Net] = field(default_factory=dict)
    boards: List[BoardInstance] = field(default_factory=list)
    # 来自 .eprj3 索引 profile 的权威文档清单（区分真实设计文档与内嵌库资源）
    index: Dict = field(default_factory=dict)
    pcb_titles: Dict[str, str] = field(default_factory=dict)       # doc_uuid -> 板名
    sheet_titles: Dict[str, str] = field(default_factory=dict)     # doc_uuid -> 原理图页名
    schematic_titles: Dict[str, str] = field(default_factory=dict) # schematic_uuid -> 版本名
    board_titles: Dict[str, str] = field(default_factory=dict)     # board_uuid -> 板名
    sheet_board: Dict[str, str] = field(default_factory=dict)      # sheet_uuid -> board_uuid
    # 板级权威绑定：pcb_doc -> logical board -> schematic -> sheet
    pcb_board: Dict[str, str] = field(default_factory=dict)        # pcb_doc_uuid -> board_uuid
    sheet_schematic: Dict[str, str] = field(default_factory=dict)  # sheet_doc_uuid -> schematic_uuid
    schematic_board: Dict[str, str] = field(default_factory=dict)  # schematic_uuid -> board_uuid
    attr_conflicts: List[Dict] = field(default_factory=list)       # 跨板同名位号属性不一致
    source_path: str = ""

    @property
    def board_count(self) -> int:
        return len(self.boards) if self.boards else 1

    @property
    def pcb_docs(self) -> List[Document]:
        return [d for d in self.documents if d.doc_type == "PCB" or d.uuid in self.pcb_titles]

    @property
    def sch_docs(self) -> List[Document]:
        return [d for d in self.documents if d.doc_type == "SCH_PAGE" or d.uuid in self.sheet_titles]

    @property
    def pcb_components(self) -> List[Component]:
        return [c for c in self.components if c.board_id in self.pcb_titles or
                any(d.doc_type == "PCB" and d.uuid == c.board_id for d in self.documents)]

    @property
    def sch_components(self) -> List[Component]:
        return [c for c in self.components if c.board_id in self.sheet_titles or
                any(d.doc_type == "SCH_PAGE" and d.uuid == c.board_id for d in self.documents)]

    def component_by_designator(self, des: str) -> List[Component]:
        return [c for c in self.components if c.designator == des]
