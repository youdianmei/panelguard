"""新手一键入口：自动找 .eprj3 工程 → 体检 → 打开《复刻指南.html》。

Windows 用户双击「一键体检.bat」即可；macOS / Linux 运行 ./start_here.sh。
也可把下载的工程文件夹直接拖到该脚本上，或传入工程路径。
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import List

from . import default_engine
from .eprj3 import InvalidProjectError, load_project
from .report import write_report

OUT_DIR = "复刻指南输出"
MAX_SCAN_DEPTH = 5


def find_projects(start: str, max_depth: int = MAX_SCAN_DEPTH) -> List[str]:
    """在 start 目录树内查找 .eprj3 工程索引（不扫描系统目录）。"""
    out: List[str] = []
    if os.path.isfile(start) and start.lower().endswith(".eprj3"):
        return [start]
    if not os.path.isdir(start):
        return []
    base_depth = start.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(start):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        depth = root.rstrip(os.sep).count(os.sep) - base_depth
        if depth > max_depth:
            dirs[:] = []
            continue
        for f in sorted(files):
            if f.lower().endswith(".eprj3"):
                out.append(os.path.join(root, f))
    return sorted(out)


def open_in_browser(path: str) -> bool:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


def main(argv: List[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    no_open = "--no-open" in argv
    argv = [a for a in argv if a != "--no-open"]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if argv:
        target = argv[0]
        if not os.path.exists(target):
            print(f"[提示] 找不到：{target}")
            return 2
        found = find_projects(target)
    else:
        # 先看当前工作目录，再看本工具所在目录及上一级常见的下载/基准位置
        candidates = [os.getcwd(), here, os.path.dirname(here)]
        found = []
        for c in candidates:
            found = find_projects(c)
            if found:
                break

    if not found:
        print("=" * 60)
        print("还没找到嘉立创 EDA 工程（.eprj3）。")
        print("请把下载的开源工程压缩包解压，然后把工程文件夹放到本工具目录，")
        print("或者把 .eprj3 文件直接拖到「一键体检.bat」上运行。")
        print("若只是想看示例，先运行：python benchmarks/fetch_benchmarks.py")
        print("=" * 60)
        return 1

    if len(found) == 1:
        chosen = found[0]
    else:
        print(f"找到 {len(found)} 个工程，请输入编号选择（输入 q 退出）：")
        for i, p in enumerate(found, 1):
            print(f"  {i}. {os.path.relpath(p, os.getcwd())}")
        ans = input("编号 > ").strip().lower()
        if ans in ("q", "exit", ""):
            return 0
        try:
            chosen = found[int(ans) - 1]
        except (ValueError, IndexError):
            print("[提示] 编号无效。")
            return 2

    print(f"\n正在体检：{chosen}")
    try:
        proj = load_project(chosen)
        results = default_engine().run(proj)
    except InvalidProjectError as e:
        print(f"[提示] 无法解析该工程：{e}")
        return 2
    summary = default_engine().summary(results)
    out_dir = os.path.join(os.getcwd(), OUT_DIR)
    written = write_report(results, summary, out_dir,
                           project_name=proj.name, source_path=chosen)
    guide = os.path.join(out_dir, "复刻指南.html")
    print(f"完成：{len(written)} 个文件 -> {out_dir}")
    print(f"新手指南：{guide}")
    if not no_open and os.path.isfile(guide) and open_in_browser(guide):
        print("已在浏览器打开《复刻指南.html》；若未自动弹出，请双击该文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
