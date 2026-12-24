"""按嘉立创 EDA V3 官方日志格式生成真实结构的 .eprj3 样例工程。

每行记录：{"type","id","ticket"}||{内层}|  + LF
DOCHEAD 行声明 docType / uuid / client（16 位小写十六进制）。
用于测试解析器与全部能力，无需安装客户端即可复现真实文件结构。
"""
from __future__ import annotations

import json
import os
import zipfile


def line(outer: dict, inner: dict) -> str:
    return json.dumps(outer, separators=(",", ":")) + "||" + json.dumps(inner, separators=(",", ":")) + "|"


def doclines(doc_type: str, uuid: str, client: str, prims: list) -> str:
    out = [line({"type": "DOCHEAD", "ticket": 1},
                {"docType": doc_type, "client": client, "uuid": uuid})]
    ticket = 2
    for ptype, pid, attrs in prims:
        out.append(line({"type": ptype, "id": pid, "ticket": ticket}, attrs))
        ticket += 1
    return "\n".join(out) + "\n"


def make_panel_project() -> bytes:
    """构造一个「两块不同 PCB 手工混拼」的 .eprj3：
    - 两板都有 C1 / R1（位号重复）
    - 两板都有 GND / +3V3（跨板同名网络 → 假飞线）
    - 差分对 USB_D+_$4IFO 异常命名
    - 仅 A 板有内电层 → B 板内电层失效
    - R1 缺立创编号 → 备料阻断
    """
    ca, cb = "1a00000000000001", "1a00000000000002"
    doc_a = doclines("PCB", "aa00000000000001", "bb00000000000001", [
        ("CANVAS", "CANVAS", {"unit": "mil", "originX": 0, "originY": 0}),
        ("COMPONENT", "comp_a1", {"designator": "C1", "value": "100nF", "supplierPart": "C14663", "footprint": "0603"}),
        ("COMPONENT", "comp_a2", {"designator": "R1", "value": "10k", "supplierPart": "C25804", "footprint": "0603"}),
        ("PAD", "pad_a1", {"component": "comp_a1", "number": "1", "netName": "GND", "centerX": 100, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_a2", {"component": "comp_a1", "number": "2", "netName": "+3V3", "centerX": 120, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_a3", {"component": "comp_a2", "number": "1", "netName": "USB_D+_$4IFO", "centerX": 140, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_a4", {"component": "comp_a2", "number": "2", "netName": "GND", "centerX": 160, "centerY": 100, "layerId": "1"}),
        ("TRACK", "trk_a1", {"netName": "+3V3", "layerId": "1", "width": 10, "pointList": [120, 100, 130, 100]}),
        ("PLANEZONE", "pl_a1", {"netName": "GND", "layerId": "2"}),
    ])
    doc_b = doclines("PCB", "aa00000000000002", "bb00000000000001", [
        ("CANVAS", "CANVAS", {"unit": "mil", "originX": 0, "originY": 0}),
        ("COMPONENT", "comp_b1", {"designator": "C1", "value": "100nF", "supplierPart": "C14663", "footprint": "0603"}),
        ("COMPONENT", "comp_b2", {"designator": "R1", "value": "10k", "supplierPart": "", "footprint": "0603"}),
        ("PAD", "pad_b1", {"component": "comp_b1", "number": "1", "netName": "GND", "centerX": 100, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_b2", {"component": "comp_b1", "number": "2", "netName": "+3V3", "centerX": 120, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_b3", {"component": "comp_b2", "number": "1", "netName": "GND", "centerX": 140, "centerY": 100, "layerId": "1"}),
    ])
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("boardA/PCB.json", doc_a)
        zf.writestr("boardB/PCB.json", doc_b)
    return buf.getvalue()


def make_clean_project() -> bytes:
    """构造一个已修复、位号唯一、料号齐全、网络不跨板的干净单板 .eprj3。"""
    doc = doclines("PCB", "aa00000000000003", "bb00000000000001", [
        ("CANVAS", "CANVAS", {"unit": "mil", "originX": 0, "originY": 0}),
        ("COMPONENT", "comp_c1", {"designator": "C1", "value": "100nF", "supplierPart": "C14663", "footprint": "0603"}),
        ("COMPONENT", "comp_c2", {"designator": "R1", "value": "10k", "supplierPart": "C25804", "footprint": "0603"}),
        ("PAD", "pad_c1", {"component": "comp_c1", "number": "1", "netName": "GND", "centerX": 100, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_c2", {"component": "comp_c1", "number": "2", "netName": "+3V3", "centerX": 120, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_c3", {"component": "comp_c2", "number": "1", "netName": "SIG", "centerX": 140, "centerY": 100, "layerId": "1"}),
        ("PAD", "pad_c4", {"component": "comp_c2", "number": "2", "netName": "GND", "centerX": 160, "centerY": 100, "layerId": "1"}),
        ("TRACK", "trk_c1", {"netName": "+3V3", "layerId": "1", "width": 10, "pointList": [120, 100, 130, 100]}),
        ("PLANEZONE", "pl_c1", {"netName": "GND", "layerId": "2"}),
    ])
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("clean/PCB.json", doc)
    return buf.getvalue()


def main(out_dir: str = None):
    out_dir = out_dir or os.path.dirname(os.path.abspath(__file__))
    for name, fn in [("panel_mixed.eprj3", make_panel_project), ("single_clean.eprj3", make_clean_project)]:
        p = os.path.join(out_dir, name)
        with open(p, "wb") as f:
            f.write(fn())
        print("wrote", p)


if __name__ == "__main__":
    main()
