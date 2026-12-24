"""一键拉取 11 个真实开源 .eprj3 工程（评委复现用）。

所有工程均来自公开 GitHub 仓库，不使用任何预设/伪造数据：
- Enter-tainer/gps_tracker：真实开源硬件社区项目，含作者手写 BOM.csv 与复刻说明
- 2160763843a-cpu/qingpingdiao-eda：9 个真实电路基准 + 1 个示例工程
"""
from __future__ import annotations

import os
import subprocess
import sys
import tarfile
import urllib.request

REPOS = [
    ("gps_tracker", "https://github.com/Enter-tainer/gps_tracker/archive/refs/heads/master.tar.gz"),
    ("qingpingdiao", "https://github.com/2160763843a-cpu/qingpingdiao-eda/archive/refs/heads/main.tar.gz"),
]


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "data")
    os.makedirs(out, exist_ok=True)
    for name, url in REPOS:
        dst = os.path.join(out, name)
        if os.path.isdir(dst):
            print(f"[skip] {dst}")
            continue
        tgz = os.path.join(out, name + ".tar.gz")
        print(f"[fetch] {url}")
        urllib.request.urlretrieve(url, tgz)
        os.makedirs(dst, exist_ok=True)
        with tarfile.open(tgz, "r:gz") as tf:
            tf.extractall(dst, filter="data")
        extracted = os.path.join(dst, os.listdir(dst)[0])
        for item in os.listdir(extracted):
            os.replace(os.path.join(extracted, item), os.path.join(dst, item))
        os.rmdir(extracted)
        os.remove(tgz)
    print("ready:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
