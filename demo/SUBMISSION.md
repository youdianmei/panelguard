# 赛事报名立项与提交文案（可直接复制）

#嘉立创EDA AI生态热身赛

> 说明：本文件提供报名立项与作品提交所需的原文案。GitHub 建仓推送、赛事页实名报名、演示视频发布须由参赛者本人账号完成。

## 一、报名立项填写内容

- **参赛赛道**：工具生态赛道
- **项目名称**：PanelGuard · 板级载流温升与工艺约束快速求解器
- **项目目标**（可直接粘贴）：

> 面向嘉立创 EDA 专业版真实 `.eprj3` 工程，开发一款面向电源与大电流走线的确定性物理近似求解与工艺约束闭环工具，解决「线宽够不够」之外更难的问题：给定用户显式输入的网络电流，从 CLI 实测的真实焊盘板坐标出发，构建最小电阻供电路径，按 IPC-2221 逐段计算温升并定位瓶颈段，反解压到目标温升所需线宽；再按同层异网走线/过孔的真实几何间距估算可制造上限，把加宽方案写进完整工程的隔离副本，调用嘉立创 EDA 原生 `pcb_Drc.checkDetailed` 复验，并依据 DRC 间距违规量迭代折减，输出「热力学建议线宽 / 可制造线宽 / 对应温升」以及自包含板级 SVG 温升报告。电流绝不猜测，几何、铜厚、焊盘坐标与 DRC 全部来自真实工程与官方 CLI；DRC 未收敛时明确标注禁止直接采用，不把失败包装成可用结论。以 11 个公开真实 `.eprj3` 工程、42 个可运行测试（含 CLI 真机焊盘校准与原生 DRC）、真实工程完整闭环数据作为可复现验收基准；明确 IPC-2221 静态近似的边界，不替代 EDA DRC/ERC、热仿真与实板测试。

## 二、作品提交信息

- **GitHub 仓库**：`https://github.com/<你的用户名>/panelguard`（推送后填写实际链接；推送脚本见 `demo/publish_github.py`）
- **演示视频**：待按主线重录并发布到 B 站/视频号/抖音等平台（发布话题或简介须完整保留 `#嘉立创EDA AI生态热身赛`）。现有 `demo/panelguard_demo.mp4` 为早期复刻体检底座演示，仅作开发过程记录，不作为主线功能演示。
- **验收表**：`ACCEPTANCE.md`（A1–A15，含诚实边界）
- **复现命令**：见 `README.md` 与下文

## 三、本人操作步骤

1. **GitHub 公开仓库与推送**（本机未登录 GitHub，需本人凭据）：
   ```bash
   cd "E:/work buddy/2026-12-24-11-22-22/panelguard"
   git branch -M main
   git remote add origin https://github.com/<你的用户名>/panelguard.git
   git push -u origin main
   ```
   或 `python3 demo/publish_github.py --user <你的用户名> --token <PAT>`。保留全部连续真实 Commit，不做 squash 或改写。
2. **赛事报名立项**：本人登录嘉立创账号，打开 <https://oshwhub.com/activities/ai-hardware-tool-ecosystem> →【报名立项】→ 选「工具生态赛道」→ 粘贴上方项目名称与项目目标 → 按提示扫码进群 → 等待审核。
3. **重录并发布主线演示视频**：展示 CLI 焊盘校准、VBAT 3A 求解、197 mil 建议直写触发 19 项 DRC 违规、间距约束与 DRC 迭代折减、未收敛的诚实结论、HTML 报告与 42 个测试；发布时保留统一参赛话题。
4. **提交作品**：审核通过后在赛事页提交 GitHub 仓库链接与演示视频链接，确认 README 与视频简介均保留 `#嘉立创EDA AI生态热身赛`。

## 四、复现验证（评委可按此逐条核对）

```bash
python3 benchmarks/fetch_benchmarks.py
python3 -m unittest discover -s tests -v
python3 -m panelguard.solver "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" --board 6c5a30410389ff37 --net VBAT --amps 3 --out solver_out
```
