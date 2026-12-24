# 赛事报名立项与提交文案（可直接复制）

#嘉立创EDA AI生态热身赛

> 说明：本文件提供报名立项与作品提交所需的原文案。GitHub 建仓推送和赛事页实名报名须由参赛者本人账号完成，推送脚本见 `demo/publish_github.py`。

## 一、报名立项填写内容

- **参赛赛道**：工具生态赛道
- **项目名称**：PanelGuard · 开源硬件复刻体检引擎
- **项目目标**（可直接粘贴）：

> 面向立创开源广场（OSHWHub）的开源硬件复刻者，开发一款直接读取嘉立创 EDA 专业版真实 `.eprj3` 工程（JSON 索引 + `pcb/*.epcb2` + `sch/*/*.esch2`）的静态体检 CLI 工具，在复刻者下单打样与配料之前一次性回答五个具体问题：BOM 中哪些器件有立创 C 号可直接下单、哪些需要自行选型；多版本多板工程中同名位号是否为不同器件、如何避免混板买错料；作者附带 BOM 实际对应哪块板、能否用来补齐选型备注；原理图与 PCB 位号是否存在改版遗留差异；网络是否存在单脚悬空或异常命名，以及每块板的层数、最小线宽/过孔、铺铜与叠层参数是什么。工具按 `.eprj3` 的 `profile.boards` 严格隔离各板原理图属性，产出分板采购清单 `bom_replication.csv`、按「板 + 立创编号」合并数量的下单清单 `lcsc_order_list.csv`、作者 BOM 差异与选型备注 `author_bom_diff.csv`、位号差异、网络异常明细、制造参数 JSON（mil/mm 双单位）与中文复刻体检报告，并给出 0–100 可复刻性评分和行动清单；存在阻断级错误时评分封顶 59，绝不虚报「可直接下单」。以 11 个公开真实 `.eprj3` 工程和 64 条人工核验真值作为可复现验收基准，配套 28 个可运行测试案例与真实操作演示视频；明确不替代 DRC/ERC 与实时库存查询的边界。

## 二、作品提交信息

- **GitHub 仓库**：`https://github.com/<你的用户名>/panelguard`（推送后填写实际链接）
- **演示视频**：`demo/panelguard_demo.mp4`（98.3 秒，1280×720，10 章节，真实运行录制，含多板防错料与按板采购章节；发布到 B 站/视频号/抖音等平台时在发布话题或简介中完整保留 `#嘉立创EDA AI生态热身赛`）
- **演示视频发布简介**：直接复制 `demo/DEMO.md`
- **验收表**：`ACCEPTANCE.md`（A1–A14，含诚实边界）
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
