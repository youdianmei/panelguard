"""嘉立创 EDA CLI 桥接：获取真实焊盘板坐标与原生 DRC 结果。

关键实践（经 4.1.140 真机核验）：
- `open --headless` 后默认没有激活 PCB 标签页，直接调 pcb_* 扩展 API 会报
  「指定的主题消息在对应的画布内没有相关订阅」；
- 必须先 `eda.dmt_EditorControl.openDocument(pcbUuid)` 激活画布；
- 焊盘坐标用 `eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(compId)` 读取，
  不自行根据封装局部坐标与元件旋转推算；
- `eda.pcb_Drc.checkDetailed({})` 返回 state/totalCount/failedItems/violations；
  INCOMPLETE_RESULT 表示检查失败，不能当作通过。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Dict, List, Optional

from .eprj3 import load_project
from .solver import detect_cli_exe

INVOKE_TIMEOUT_MS = 180000


def _extract_json(stdout: str) -> Optional[Dict]:
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
            except (ValueError, TypeError):
                continue
    return None


class CliBridge:
    def __init__(self, exe: str = ""):
        self.exe = exe or detect_cli_exe()
        self.session_id: Optional[str] = None
        self.error: str = ""

    def _run(self, args: List[str], timeout: int = 180) -> Optional[Dict]:
        if not self.exe:
            self.error = "未找到嘉立创 EDA 专业版 CLI（可设置 LCEDA_PRO_EXE）"
            return None
        try:
            r = subprocess.run([self.exe] + args, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout)
        except Exception as e:  # pragma: no cover
            self.error = str(e)
            return None
        return _extract_json(r.stdout)

    def __enter__(self) -> "CliBridge":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def open(self, project_path: str) -> bool:
        payload = self._run(["open", "--path", os.path.abspath(project_path), "--headless"])
        if not payload or not payload.get("ok"):
            self.error = (payload or {}).get("error", {}).get("message", "open 失败")
            return False
        self.session_id = payload["value"]["sessionId"]
        return True

    def invoke_code(self, code: str, timeout_ms: int = INVOKE_TIMEOUT_MS) -> Optional[Dict]:
        """通过 stdin 传入 JS 源码执行，避免命令行长度限制。"""
        if not self.session_id:
            self.error = "会话未打开"
            return None
        if not self.exe:
            self.error = "未找到嘉立创 EDA 专业版 CLI"
            return None
        for attempt in range(2):
            try:
                r = subprocess.run(
                    [self.exe, "invoke", "--session", self.session_id, "--code-file", "-",
                     "--timeout", str(timeout_ms)],
                    input=code, capture_output=True, text=True,
                    encoding="utf-8", errors="replace",
                    timeout=max(180, timeout_ms // 1000 + 30),
                )
            except Exception as e:  # pragma: no cover
                self.error = str(e)
                return None
            payload = _extract_json(r.stdout)
            msg = str((payload or {}).get("error", {}).get("message", ""))
            if attempt == 0 and any(k in msg for k in ("command-space-missing", "command space not ready", "没有相关订阅")):
                time.sleep(2)
                continue
            return payload
        return payload

    def close(self) -> None:
        if self.session_id:
            self._run(["session", "close", self.session_id], timeout=30)
            self.session_id = None


def _designator_map(project_path: str, board_uuid: str) -> Dict[str, str]:
    """COMPONENT 图元 id → 位号（按板隔离）。"""
    proj = load_project(project_path)
    return {c.source_id: c.designator for c in proj.pcb_components
            if c.source_id and c.board_id == board_uuid}


def _wait_project_ready(bridge: CliBridge, board_uuid: str, timeout: float = 60.0) -> Optional[str]:
    """工程树异步刷新：轮询直到目标 PCB 出现，返回标签页 id；超时返回 None。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = bridge.invoke_code(
                'const x = await eda.dmt_Pcb.getAllPcbsInfo(); '
                'return { uuids: x ? x.map(z => z.uuid) : null };', timeout_ms=60000)
            uuids = ((r or {}).get("value") or {}).get("uuids")
            if uuids and board_uuid in uuids:
                tab = bridge.invoke_code(
                    f'const tab = await eda.dmt_EditorControl.openDocument({json.dumps(board_uuid)}); '
                    'return { tab: tab || null };', timeout_ms=120000)
                tab_id = ((tab or {}).get("value") or {}).get("tab")
                if tab_id:
                    return tab_id
        except Exception:  # pragma: no cover - 瞬态 CLI 启动竞态，继续轮询
            pass
        time.sleep(2)
    return None


def drc_with_repour(project_path: str, board_uuid: str, exe: str = "") -> Dict:
    """在已打开的工程副本上重建铺铜后运行原生 DRC。

    改线宽后 .epcb2 里保存的 POURED 填充是旧几何，若直接 DRC 会把「未重铺的
    旧铜皮」误判为新线宽的 Safe Spacing 违规；必须先调用官方
    pcb_PrimitivePour.rebuildAllCopperRegions()，再取 checkDetailed 结果。
    """
    with CliBridge(exe) as bridge:
        if not bridge.open(project_path):
            return {"available": False, "error": bridge.error}
        tab_id = _wait_project_ready(bridge, board_uuid)
        if not tab_id:
            return {"available": False, "error": bridge.error or "等待 PCB 画布就绪超时"}
        code = """
try {
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
} catch (e) {
  return { available: false, error: "重建铺铜失败：" + String(e && e.message || e) };
}
try {
  const r = await eda.pcb_Drc.checkDetailed({});
  return { available: true, state: r.state, totalCount: r.totalCount,
           failedItems: r.failedItems,
           violations: Array.isArray(r.violations) ? r.violations.slice(0, 20) : [] };
} catch (e) {
  return { available: false, error: "DRC 检查失败：" + String(e && e.message || e) };
}
"""
        payload = bridge.invoke_code(code, timeout_ms=INVOKE_TIMEOUT_MS)
        if not payload or not payload.get("ok"):
            return {"available": False, "error": (payload or {}).get("error", {}).get("message", "invoke 失败")}
        val = dict(payload.get("value") or {})
        return val


def probe_board(project_path: str, board_uuid: str, with_drc: bool = True,
                exe: str = "") -> Dict:
    """通过 CLI 获取板级真实焊盘坐标与原生 DRC 结果（只读，不修改工程）。"""
    out: Dict = {"available": False, "board": board_uuid, "pads": [], "drc": None}
    desig = _designator_map(project_path, board_uuid)
    with CliBridge(exe) as bridge:
        if not bridge.open(project_path):
            out["error"] = bridge.error
            return out
        tab_id = _wait_project_ready(bridge, board_uuid)
        if not tab_id:
            out["error"] = bridge.error or "等待工程树与 PCB 画布就绪超时"
            return out
        # 画布订阅建立后，再读取焊盘与 DRC；如尚未就绪则按判据短暂重试
        ids_payload = None
        for _ in range(5):
            ids_payload = bridge.invoke_code(
                'const ids = await eda.pcb_PrimitiveComponent.getAllPrimitiveId(); '
                'return { ids: ids ? ids.map(String) : null };', timeout_ms=120000)
            if ((ids_payload or {}).get("value") or {}).get("ids") is not None:
                break
            time.sleep(2)
        ids = ((ids_payload or {}).get("value") or {}).get("ids") or []
        if not ids:
            out["error"] = (ids_payload or {}).get("error", {}).get("message", "未能读取器件图元")
            return out
        code = f"""
const ids = {json.dumps(ids)};
const pads = [];
for (const cid of ids) {{
  const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid) || [];
  for (const pin of pins) {{
    pads.push({{
      comp_id: cid,
      x: pin.getState_X(),
      y: pin.getState_Y(),
      net: pin.getState_Net ? pin.getState_Net() : "",
      pad_num: pin.getState_PadNumber ? pin.getState_PadNumber() : ""
    }});
  }}
}}
let drc = null;
if ({'true' if with_drc else 'false'}) {{
  try {{
    const r = await eda.pcb_Drc.checkDetailed({{}});
    drc = {{ state: r.state, totalCount: r.totalCount, failedItems: r.failedItems,
             violations: Array.isArray(r.violations) ? r.violations.slice(0, 20) : [] }};
  }} catch (e) {{
    drc = {{ state: "INCOMPLETE_RESULT", error: String(e && e.message || e) }};
  }}
}}
return {{ component_count: ids.length, pads, drc }};
"""
        payload = bridge.invoke_code(code, timeout_ms=180000)
        if not payload or not payload.get("ok"):
            out["error"] = (payload or {}).get("error", {}).get("message", bridge.error or "invoke 失败")
            return out
        val = payload["value"]
        pads: List[Dict] = []
        for p in val.get("pads", []):
            cid = p.get("comp_id", "")
            if cid not in desig:
                continue
            num = str(p.get("pad_num") or "")
            pads.append({
                "designator": desig[cid],
                "pin": num,
                "label": f"{desig[cid]}:{num}" if num else desig[cid],
                "net": str(p.get("net") or ""),
                "x": p.get("x"), "y": p.get("y"),
                "comp_id": cid,
            })
        out.update({
            "available": True,
            "component_count": val.get("component_count", 0),
            "pads": pads,
            "drc": val.get("drc"),
        })
        return out
