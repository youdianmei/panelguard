"""一键拉取 11 个真实开源 .eprj3 工程（评委复现用）。

所有工程均来自公开 GitHub 仓库，不使用任何预设/伪造数据：
- Enter-tainer/gps_tracker：真实开源硬件社区项目，含作者手写 BOM.csv 与复刻说明
- 2160763843a-cpu/qingpingdiao-eda：9 个真实电路基准 + 1 个示例工程

用法：python benchmarks/fetch_benchmarks.py [输出目录]
默认输出到本脚本同级的 benchmarks/data/。
"""
from __future__ import annotations

import os
import sys
import tarfile
import urllib.error
import urllib.request

REPOS = [
    ("gps_tracker", "https://github.com/Enter-tainer/gps_tracker/archive/refs/heads/master.tar.gz"),
    ("qingpingdiao", "https://github.com/2160763843a-cpu/qingpingdiao-eda/archive/refs/heads/main.tar.gz"),
]


def _extract(tgz: str, dst: str) -> str:
    with tarfile.open(tgz, "r:gz") as tf:
        try:
            tf.extractall(dst, filter="data")  # Python 3.12+
        except TypeError:
            tf.extractall(dst)  # Python 3.10/3.11
    entries = [p for p in os.listdir(dst) if os.path.isdir(os.path.join(dst, p))]
    if not entries:
        raise RuntimeError(f"解压后未找到工程目录：{tgz}")
    return os.path.join(dst, entries[0])


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "data")
    os.makedirs(out, exist_ok=True)
    for name, url in REPOS:
        dst = os.path.join(out, name)
        if os.path.isdir(dst):
            print(f"[skip] {dst}（已存在）")
            continue
        tgz = os.path.join(out, name + ".tar.gz")
        print(f"[fetch] {url}", flush=True)
        try:
            urllib.request.urlretrieve(url, tgz)
            extracted = _extract(tgz, dst)
            for item in os.listdir(extracted):
                os.replace(os.path.join(extracted, item), os.path.join(dst, item))
            os.rmdir(extracted)
            os.remove(tgz)
        except (urllib.error.URLError, OSError, RuntimeError) as e:
            print(f"[错误] 拉取 {name} 失败：{e}", file=sys.stderr)
            print("请检查网络后重试；若已有本地缓存，可直接运行 python benchmarks/run_benchmark.py", file=sys.stderr)
            return 1
    print("ready:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
