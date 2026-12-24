"""嘉立创 EDA 专业版 CLI 适配器（可插拔）。

真实工程接入路径：
1. 用 lceda-pro doctor 探测客户端；
2. 通过 CLI open --headless + invoke 读取 .eprj3 工程并导出网表/BOM/Gerber 等；
3. 把导出的源码/网表喂给 PanelGuard 引擎。

本模块只封装命令与探测（不伪造结果）。未安装客户端时明确返回不可用，
核心引擎与样例工程仍可独立运行、测试。
"""
from __future__ import annotations

import shutil
import subprocess
from typing import Dict, Optional

EXECUTABLES = ("lceda-pro", "easyeda-pro")


def detect_cli() -> Dict:
    for exe in EXECUTABLES:
        path = shutil.which(exe)
        if path:
            out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30)
            return {"available": True, "executable": exe, "path": path,
                    "version": (out.stdout or out.stderr).strip()}
    return {"available": False, "executable": None, "path": None, "version": None}


def doctor() -> Optional[str]:
    d = detect_cli()
    if not d["available"]:
        return None
    r = subprocess.run([d["executable"], "doctor"], capture_output=True, text=True, timeout=60)
    return r.stdout or r.stderr


def export_project(eprj3_path: str, exe: Optional[str] = None) -> Dict:
    """调用 CLI 无头打开工程并导出（真实命令，需在已安装客户端环境执行）。"""
    exe = exe or (detect_cli().get("executable"))
    if not exe:
        return {"ok": False, "reason": "未检测到嘉立创 EDA 专业版 CLI，请先安装 V4.1.70+"}
    cmd = [exe, "open", eprj3_path, "--headless", "true"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return {"ok": r.returncode == 0, "stdout": r.stdout, "stderr": r.stderr, "cmd": " ".join(cmd)}
