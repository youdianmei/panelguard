"""按嘉立创 EDA 专业版 4.1.140 官方格式生成真实结构的 .eprj3 文件夹工程。

依据：客户端 docs/easyeda-format.md、官方 easyeda-format-skill 示例、
`lceda-pro format validate --file <...epcb2>` 逐字段校验通过（0 error）。
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Tuple


def line(outer: dict, inner) -> str:
    return json.dumps(outer, separators=(",", ":")) + "||" + json.dumps(inner, separators=(",", ":")) + "|"


def doc_source(doc_type: str, uuid: str, client: str, prims: List[Tuple[str, str, dict]]) -> str:
    """生成一个完整 V3 日志文档：首行 DOCHEAD，随后原子行。"""
    out = [line({"type": "DOCHEAD", "ticket": 1},
                {"docType": doc_type, "uuid": uuid, "client": client})]
    ticket = 2
    for ptype, pid, attrs in prims:
        out.append(line({"type": ptype, "id": pid, "ticket": ticket}, attrs))
        ticket += 1
    return "\n".join(out) + "\n"


CANVAS_ROW = ("CANVAS", "CANVAS", {
    "originX": 0, "originY": 0, "unit": "mil",
    "gridXSize": 10, "gridYSize": 10, "snapXSize": 1, "snapYSize": 1,
    "altSnapXSize": 0.1, "altSnapYSize": 0.1, "gridType": "NONE",
    "multiGridType": "NONE", "multiGridRatio": 10, "highlightValue": 0.5,
    "layerBrightness": "NORMAL", "locked": True,
})


def _layer(layer_id: int, layer_type: str, name: str) -> Tuple[str, str, dict]:
    return ("LAYER", f'["LAYER",{layer_id}]', {
        "layerId": layer_id, "layerType": layer_type, "layerName": name,
        "use": True, "show": True, "locked": False,
        "activeColor": "#FF0000", "activateTransparency": 0.8,
        "inactiveColor": "#800000", "inactiveTransparency": 0.5,
    })


def _net(net_name: str, diff_name=None) -> Tuple[str, str, dict]:
    return ("NET", json.dumps(["NET", net_name], separators=(",", ":")), {
        "netType": None, "specialColor": None, "retLine": True,
        "differentialName": diff_name, "isPositiveNet": False,
        "equalLengthGroupName": None, "componentId": "", "primitiveId": "", "net": "",
    })


def _component(pid: str, des: str, value: str, supplier: str, footprint: str) -> List[Tuple[str, str, dict]]:
    """真实 COMPONENT + 子 ATTR（位号在 key=Designator 的 ATTR 里）。"""
    rows: List[Tuple[str, str, dict]] = [
        ("COMPONENT", pid, {
            "partitionId": "", "groupId": "0", "x": 100, "y": 100, "rotation": 0,
            "isMirror": False, "attrs": {}, "zIndex": 4, "layerId": 1, "locked": False,
            "angle": 0, "footprintPrimitives": False,
        }),
    ]
    for key, val in [("Designator", des), ("Value", value), ("Footprint", footprint), ("Supplier Part", supplier)]:
        if val:
            rows.append(("ATTR", f"attr_{pid}_{key}", {
                "partitionId": "", "groupId": "0", "parentId": pid, "layerId": 1,
                "x": None, "y": None, "key": key, "value": val,
                "keyVisible": False, "valueVisible": True, "fontFamily": "default",
                "fontSize": 45, "strokeWidth": 6, "bold": False, "italic": False,
                "origin": "LEFT_BOTTOM", "angle": 0, "reverse": False,
                "expansion": 0, "mirror": False, "locked": False, "zIndex": 7,
            }))
    return rows


def _pad(pid: str, num: str, net: str, x: float, y: float, layer: int = 1) -> Tuple[str, str, dict]:
    return ("PAD", pid, {
        "partitionId": "", "groupId": "0", "netName": net, "layerId": layer,
        "num": num, "centerX": x, "centerY": y, "padAngle": 0,
        "hole": {"holeType": "ROUND", "width": 0, "height": 0},
        "defaultPad": {"padType": "ELLIPSE", "width": 80, "height": 80},
        "specialPad": [], "padOffsetX": 0, "padOffsetY": 0, "relativeAngle": 0,
        "plated": True, "padType": "NORMAL",
        "topSolderExpansion": None, "bottomSolderExpansion": None,
        "topPasteExpansion": None, "bottomPasteExpansion": None,
        "locked": False, "zIndex": -1, "connectMode": None,
        "spokeSpace": None, "spokeWidth": None, "spokeAngle": None,
        "unusedInnerLayers": [], "padLen": 0, "attrsMap": {}, "propagationDelay": 0,
    })


def _line(pid: str, net: str, layer: int, x1: float, y1: float, x2: float, y2: float) -> Tuple[str, str, dict]:
    return ("LINE", pid, {
        "partitionId": "", "groupId": "0", "netName": net, "layerId": layer,
        "startX": x1, "startY": y1, "endX": x2, "endY": y2, "width": 10,
        "locked": False, "zIndex": 155,
    })


def _pour(pid: str, net: str, layer: int) -> Tuple[str, str, dict]:
    return ("POUR", pid, {
        "partitionId": "", "groupId": "0", "netName": net, "layerId": layer,
        "width": 0.2, "name": "POUR1", "order": 0,
        "path": [["R", -110, 35, 4115, 3135, 0, 0]],
        "pourType": {"pourType": "SOLID", "fineness": 8},
        "keepIsland": False, "locked": True, "zIndex": 3211,
    })


def _board_rows(board_uuid: str, title: str) -> List[Tuple[str, str, dict]]:
    return [
        ("META", "META", {"board": board_uuid, "parent": "", "title": title, "source": "", "zIndex": None}),
        CANVAS_ROW,
        _layer(1, "TOP", "Top Layer"),
        _layer(2, "INNER", "Inner1"),
        _layer(3, "BOTTOM", "Bottom Layer"),
        ("BOARD", "BOARD", {"path": [["R", -1815, 1640, 1800, 1570, 0, 0]]}),
        _net("GND"),
        _net("+3V3"),
    ]


def _write_project(folder: str, files: Dict[str, str]):
    os.makedirs(folder, exist_ok=True)
    stem = os.path.basename(folder)
    index = line({"type": "DOCHEAD", "ticket": 1},
                 {"docType": "PROJECT", "uuid": "proj000000000001", "client": "fixture"}) + "\n"
    with open(os.path.join(folder, stem + ".eprj3"), "w", encoding="utf-8", newline="\n") as f:
        f.write(index)
    for rel, content in files.items():
        p = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)


def make_panel_project(folder: str):
    """两块不同 PCB 混拼：位号重复、跨板同名网络、差分命名异常、B板缺内电层、R1缺料号。"""
    a_rows = _board_rows("aa00000000000001", "BoardA") + []
    a_rows += _component("comp_a1", "C1", "100nF", "C14663", "0603")
    a_rows += _component("comp_a2", "R1", "10k", "C25804", "0603")
    a_rows += [
        _pad("pad_a1", "1", "GND", 100, 100),
        _pad("pad_a2", "2", "+3V3", 120, 100),
        _pad("pad_a3", "1", "USB_D+_$4IFO", 140, 100),
        _pad("pad_a4", "2", "GND", 160, 100),
        _line("line_a1", "+3V3", 1, 120, 100, 130, 100),
        _pour("pour_a1", "GND", 2),
        ("PANELIZE", "PANELIZE", {
            "on": True, "row": 1, "column": 2, "rowSpacing": 100,
            "columnSpacing": 100, "onlyOutline": False,
            "horizontalStamp": {"on": True, "stampHoleGroupQuantity": 2, "stampHoleDiameter": 20,
                                "stampHoleQuantityPerGroup": 3, "stampHoleSpacing": 50},
            "verticalStamp": {"on": False, "stampHoleGroupQuantity": 0, "stampHoleDiameter": 0,
                              "stampHoleQuantityPerGroup": 0, "stampHoleSpacing": 0},
            "horizontalSize": {"on": True, "sideHeight": 100, "positionHoleDiameter": 30,
                               "markDiameter": 50, "markExpansion": 20, "borderRadius": 0},
            "verticalSize": {"on": False, "sideHeight": 0, "positionHoleDiameter": 0,
                             "markDiameter": 0, "markExpansion": 0, "borderRadius": 0},
            "mirrorBoard": False, "mirrorEvenRow": False, "mirrorEvenCol": False,
            "evenRowRotation": 0, "evenColRotation": 0, "showVCutIndicator": False,
            "vCutLayer": 0, "panelizeVersion": "1.0",
        }),
    ]
    b_rows = _board_rows("aa00000000000002", "BoardB")
    b_rows += _component("comp_b1", "C1", "100nF", "C14663", "0603")
    b_rows += _component("comp_b2", "R1", "10k", "", "0603")  # 缺立创料号
    b_rows += [
        _pad("pad_b1", "1", "GND", 100, 100),
        _pad("pad_b2", "2", "+3V3", 120, 100),
        _pad("pad_b3", "1", "GND", 140, 100),
    ]
    panel_rows = [
        ("META", "META", {"title": "Panel_2x1", "zIndex": None}),
        ("CANVAS", "CANVAS", {
            "material": "FR4", "thickness": "1.6mm", "print": "Top Side",
            "craft": "HASL", "desc": "", "coverColor": "green",
            "width": "200mm", "height": "150mm", "originX": 0, "originY": 0,
            "orderWidth": "200mm", "orderHeight": "150mm", "backgroundColor": "",
        }),
    ]
    _write_project(folder, {
        "pcb/BoardA.epcb2": doc_source("PCB", "aa00000000000001", "bb00000000000001", a_rows),
        "pcb/BoardB.epcb2": doc_source("PCB", "aa00000000000002", "bb00000000000001", b_rows),
        "panel/Panel_2x1.epan2": doc_source("PANEL", "aa00000000000003", "bb00000000000001", panel_rows),
    })


def make_clean_project(folder: str):
    """已修复的干净单板：位号唯一、料号齐全、网络不跨板、内电层完整。"""
    rows = _board_rows("aa00000000000004", "Main")
    rows += _component("comp_c1", "C1", "100nF", "C14663", "0603")
    rows += _component("comp_c2", "R1", "10k", "C25804", "0603")
    rows += [
        _pad("pad_c1", "1", "GND", 100, 100),
        _pad("pad_c2", "2", "+3V3", 120, 100),
        _pad("pad_c3", "1", "SIG", 140, 100),
        _pad("pad_c4", "2", "GND", 160, 100),
        _line("line_c1", "+3V3", 1, 120, 100, 130, 100),
        _pour("pour_c1", "GND", 2),
    ]
    _write_project(folder, {
        "pcb/Main.epcb2": doc_source("PCB", "aa00000000000004", "bb00000000000001", rows),
    })


def main(out_dir: str = None):
    out_dir = out_dir or os.path.dirname(os.path.abspath(__file__))
    make_panel_project(os.path.join(out_dir, "panel_mixed.eprj3"))
    make_clean_project(os.path.join(out_dir, "single_clean.eprj3"))
    print("wrote official eprj3 folder fixtures in", out_dir)


if __name__ == "__main__":
    main()
