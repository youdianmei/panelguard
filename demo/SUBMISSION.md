# 赛事报名立项与提交文案（可直接复制）

#嘉立创EDA AI生态热身赛

> 说明：本文件提供报名立项与作品提交所需的原文案。GitHub 建仓推送和赛事页实名报名须由参赛者本人账号完成，推送脚本见 `demo/publish_github.py`。

## 一、报名立项填写内容

- **参赛赛道**：工具生态赛道
- **项目名称**：PanelGuard · 开源硬件复刻体检引擎
- **项目目标**（可直接粘贴）：

> 面向立创开源广场（OSHWHub）零基础复刻者，开发一款真正降低入门门槛、能跨真实工程适配的开源硬件复刻助手。用户下载开源工程压缩包解压后，Windows 双击 `一键体检.bat`（macOS/Linux 运行 `start_here.sh`）即可自动递归定位嘉立创 EDA 专业版 `.eprj3` 工程，并打开一份双击即看的《复刻指南.html》：明确推荐该做哪一块板及依据、列出这块板全部需要确认的器件（不只是有 C 号的部分）、为没有 C 号的器件给出可复制的找料搜索词、把工程真实读到的打样参数与作者文档原文并列成下单照抄表、摘录作者原文中「不可替换 / 接反 / 净空 / 方向」等装配避坑提醒，并附大白话术语词典与诚实边界。工具按 `.eprj3` 的 `profile.boards` 严格隔离各板原理图属性，铜层数按实际有走线/铺铜的层 ID 统计，作者文档与 BOM 上溯遇到多工程集合目录即停止，防止跨板、跨工程串味；所有 C 号均标注为「候选编号」并提示逐项核对在售与封装，绝不以分数或「可直接下单」误导新手。同时输出面向进阶用户的分板采购清单、候选编号表、作者 BOM 差异、位号差异、网络异常明细、制造参数 JSON（mil/mm 双单位）与中文体检报告。以 11 个公开真实 `.eprj3` 工程、64 条人工核验真值与 35 个可运行测试（含 7 个跨工程适配性回归）作为可复现验收基准，配套真实操作演示视频；明确不替代 DRC/ERC 与实时库存查询的边界。

## 二、作品提交信息

- **GitHub 仓库**：`https://github.com/<你的用户名>/panelguard`（推送后填写实际链接）
- **演示视频**：`demo/panelguard_demo.mp4`（117.7 秒，1280×720，12 章节，真实运行录制，含新手一键入口与《复刻指南.html》、多板防错料、11 工程适配性回归；发布到 B 站/视频号/抖音等平台时在发布话题或简介中完整保留 `#嘉立创EDA AI生态热身赛`）
- **演示视频发布简介**：直接复制 `demo/DEMO.md`
- **验收表**：`ACCEPTANCE.md`（A1–A15，含诚实边界）
- **真实运行日志**：`demo/demo_run.log`（与视频逐条对应）

## 三、本人操作步骤

1. **GitHub 公开仓库与推送**（本机尚未登录 GitHub，需提供一次本人凭据）：
   ```bash
   # 方式 A：在 GitHub 网页新建空公开仓库 panelguard 后，仅执行推送
   cd "E:/work buddy/2026-12-24-11-22-22/panelguard"
   git branch -M main
   git remote add origin https://github.com/<你的用户名>/panelguard.git
   git push -u origin main

   # 方式 B：自动建公开仓库并推送（需要具有 repo 权限的 Personal Access Token）
   python3 demo/publish_github.py --user <你的用户名> --token <PAT>
   ```
   全部 17+ 个连续真实 Commit 与时间戳将原样保留，不做 squash 或改写。
2. **赛事报名立项**：本人登录嘉立创账号，打开 <https://oshwhub.com/activities/ai-hardware-tool-ecosystem> → 点击【报名立项】→ 选择「工具生态赛道」→ 粘贴上方项目名称与项目目标 → 按页面提示扫码进群 → 等待官方审核。
3. **提交作品**：审核通过后，在同一赛事页提交 GitHub 仓库链接与演示视频链接，确认 README 与视频简介均保留 `#嘉立创EDA AI生态热身赛`。

## 四、复现验证（评委可按此逐条核对）

Windows 用 `python`（或 `py -3`），macOS / Linux 用 `python3`：

```bash
python3 benchmarks/fetch_benchmarks.py
python3 -m unittest discover -s tests -v
python3 benchmarks/run_benchmark.py
python3 -m panelguard.cli "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" -o out
python3 demo/record_demo.py
```
