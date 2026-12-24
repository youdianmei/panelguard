"""创建 GitHub 公开仓库并推送 PanelGuard 全部真实连续 Commit。

用法（需要具有 repo 权限的 GitHub Personal Access Token）：
    python3 demo/publish_github.py --user <你的GitHub用户名> --token <PAT>
或使用环境变量 GITHUB_USER / GITHUB_TOKEN：
    python3 demo/publish_github.py

推送完成后会把 remote URL 还原为不含 token 的 https 地址，避免凭据落盘。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "panelguard"
DESC = ("PanelGuard · 开源硬件复刻体检引擎：直接读取嘉立创 EDA 真实 .eprj3 工程，"
        "下单前查清 BOM 可采购性、SCH/PCB 一致性、网络完整性与制造参数。"
        "#嘉立创EDA AI生态热身赛")


def api(method: str, url: str, token: str, payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "PanelGuard-Submission",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"GitHub API {method} {url} failed: {e.code} {e.read().decode('utf-8', 'replace')}")


def git(*args, cwd=ROOT, check=True):
    print("git", " ".join(args), flush=True)
    return subprocess.run(["git", *args], cwd=cwd, check=check,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default=os.environ.get("GITHUB_USER", ""))
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    ap.add_argument("--repo", default=REPO)
    args = ap.parse_args()
    if not args.user or not args.token:
        ap.error("需要 --user/--token 或环境变量 GITHUB_USER/GITHUB_TOKEN")

    # 先确认账号与 token 有效
    me = api("GET", "https://api.github.com/user", args.token)
    user = me.get("login")
    if user.lower() != args.user.lower():
        raise RuntimeError(f"token 属于 {user}，与 --user {args.user} 不一致")

    # 创建公开仓库；若已存在则复用
    try:
        repo = api("POST", "https://api.github.com/user/repos", args.token, {
            "name": args.repo,
            "description": DESC,
            "public": True,
            "has_issues": True,
            "has_wiki": False,
        })
        print("已创建公开仓库:", repo["html_url"])
    except RuntimeError as e:
        if "422" in str(e):
            repo = api("GET", f"https://api.github.com/repos/{user}/{args.repo}", args.token)
            print("复用已有仓库:", repo["html_url"])
        else:
            raise

    if not repo.get("public", True):
        raise RuntimeError("目标仓库不是 public，请先在 GitHub 设为公开")

    # 提交所有已就绪文件（保留真实连续历史，不 rewrite）
    git("status", "--short")
    git("add", "-A")
    st = git("status", "--short").stdout.strip()
    if st:
        git("commit", "-m", "docs: 补充可运行测试预期结果、演示视频与真实运行日志")
    git("branch", "-M", "main")

    auth = f"https://{user}:{args.token}@github.com/{user}/{args.repo}.git"
    git("remote", "remove", "origin", check=False)
    git("remote", "add", "origin", auth)
    try:
        git("push", "-u", "origin", "main")
    finally:
        git("remote", "set-url", "origin", f"https://github.com/{user}/{args.repo}.git")

    commits = git("rev-list", "--count", "HEAD").stdout.strip()
    print(f"\n完成：{repo['html_url']} | 公开 | {commits} 个连续真实 Commit")


if __name__ == "__main__":
    main()
