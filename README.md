# PanelGuard · 板级载流温升与工艺约束快速求解器

#嘉立创EDA AI生态热身赛

> **不只是「线宽够不够」，而是算出「多少度、哪里最热、能加到多宽、DRC 会不会炸」。**

参赛赛道：**工具生态赛道**（EDA 插件 / CLI·SDK·MCP / CI 脚本 / 转换器；不强制接入大模型）。
以嘉立创 EDA 专业版 CLI 与 `.eprj3` 工程文件为起点，面向真实电源/大电流走线场景，提供**确定性物理近似求解 + 原生 DRC 约束闭环**。

## 解决什么真实问题

开源硬件和自研板上，电源路径烧线、走线发烫、改版时凭经验加宽结果撞到隔壁线导致 DRC 爆红，是新手和资深工程师都会踩的坑。现有大量工具只做「规则检查 / 验收 / 契约」，回答的是**有没有违例**；PanelGuard 回答的是另一类问题：

- 给定 `VBAT = 3 A`，从真实焊盘到真实焊盘的电流路径是哪几段、总电阻多少、逐段温升多少度？
- 瓶颈段按 IPC-2221 要加宽到多少 mil 才能压到 10 ℃？
- 按同层异网铜的真实几何间距，最多能加宽到多少？
- 把加宽方案写进**完整工程的隔离副本**，跑嘉立创 EDA 原生 DRC，会不会新增违规？若会，按 DRC 反馈折减并给出「可制造线宽 + 对应温升」，**不把过不了 DRC 的方案包装成可用结论**。

电流必须由用户显式给出（`--amps`），**绝不猜测**；所有几何、铜厚、焊盘坐标、DRC 结果全部来自真实工程与官方 CLI，不使用预设假结果。

## 快速开始

前置：Python 3.10+，嘉立创 EDA 专业版 4.1.140+（仅焊盘坐标校准与原生 DRC 需要；纯静态求解只用标准库）。

```bash
# 1. 拉取 11 个公开真实 .eprj3 基准工程
python benchmarks/fetch_benchmarks.py

# 2. 完整闭环：CLI 焊盘校准 → 载流温升求解 → 间距约束 → 写回隔离副本 → 原生 DRC 复验 → HTML 报告
python -m panelguard.solver \
  "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" \
  --board 6c5a30410389ff37 --net VBAT --amps 3 --out solver_out

# 3. 快速离线模式（无客户端也能跑，源/汇按走线端点估计）
python -m panelguard.solver "<工程>.eprj3" --net VBAT --amps 3 --no-cli
```

可选参数：`--source U1:1 --sink J1:1`（CLI 校准后按真实位号:引脚精确指定）、`--target-dt 10`（目标温升 ℃）、`--no-writeback`（只求解不改文件）。

输出：`solver_out/载流温升报告.html`（自包含板级 SVG 温升图 + 逐段明细 + DRC 迭代记录）、`solver_out/run.json`（机器可读结果）、`solver_out/<板>.epcb2`（隔离副本，原工程零改动）。

## 真实工程实测：`Enter-tainer/gps_tracker` v1

| 环节 | 实测结果 |
|---|---|
| CLI 焊盘校准 | `open --headless` → `openDocument(pcbUuid)` → `getAllPinsByPrimitiveId`，读出 **148/148** 精确 `位号:引脚 + 板坐标 + 网络**（如 `U1:1 / J1:1 / M1:2`）；未自行推算焊盘变换 |
| 原生 DRC 基线 | `pcb_Drc.checkDetailed` → `state=passed, totalCount=0` |
| 铜厚 | `LAYER_PHYS` 解析 `Outer layer thickness 1oz`，非假设 |
| `VBAT = 1 A` | `U1:1 → J1:1`，13 段、总电阻 9.58 mΩ、最高温升 8.81 ℃（低于 10 ℃ 目标） |
| `VBAT = 3 A` | 同路径总电阻 9.58 mΩ、最高温升 40.08 ℃；瓶颈段 20 mil，IPC-2221 建议 **197.0 mil** 才能压到 10 ℃ |
| 热力学建议直接写回 | 原生 DRC **19 项 Safe Spacing 违规** → 门禁拦截 |
| 静态间距折算（31.26 mil） | 原生 DRC **4 项违规** |
| DRC 反馈迭代折减（31.26 → 21.20 mil） | 仍剩 1 项与 SMD Pad 间距差 0.25 mil + 2 项 L2 `No Connection`，**未收敛** |

**诚实结论**：这块板在现有布局下，**无法靠单纯加宽这一瓶颈段同时满足 10 ℃ 与原生 DRC**。正确工程对策是调整布局、增加并联铜/过孔或降低电流。工具给出这个结论并拒绝把未过 DRC 的副本标为「可直接采用」——这正是闭环校验的价值，而不是输出一张好看的报告。

### 11 个真实工程适配性

- 5 块有电源走线的板全部求解成功（1 A 下总电阻 37–169 mΩ、最高温升 5.8–20.5 ℃）；
- 4 个纯原理图工程诚实报「没有 PCB 文档」；空 PCB 报「无走线」；
- `BREATH-555` 的 GND 走线不连通时报「走线不连通，可能未布线或被分割」，不崩溃、不编造；
- 同一网络被铜皮/元件引脚分成多个连续走线分量时，明确报告分量数，只在同一连续铜内求解，不臆造跨分量连接。

## 架构与能力

| 模块 | 职责 |
|---|---|
| `panelguard/eprj3.py` / `model.py` | `.eprj3`（JSON 索引）+ `pcb/*.epcb2` / `sch/*/*.esch2` V3 日志解析；最终一致性（ticket 大者胜、client 小者胜、原子删除）；按 `.eprj3` 的 `profile.boards` 严格板级隔离；`PAD_NET` 精确关联 |
| `panelguard/solver.py` | 几何建模、最小电阻路径（Dijkstra）、IPC-2221 逐段温升与反解、静态间距上限估算、按记录 id 精确写回隔离副本、DRC 反馈迭代收敛、CLI `format validate` 复验 |
| `panelguard/cli_bridge.py` | `open --headless` → 工程树就绪轮询 → `openDocument` 激活画布 → `getAllPinsByPrimitiveId` 精确焊盘板坐标 + `pcb_Drc.checkDetailed` 原生 DRC |
| `panelguard/thermal_report.py` | 自包含 HTML：板级 SVG 温升路径图（按温升着色、源/汇/瓶颈标注）、逐段明细、热目标 vs 工艺约束、DRC 迭代记录 |
| `panelguard/engine.py` / `checks/` / `newbie.py` | 早期复刻体检底座（BOM/网络/制造参数五项能力）仍保留并可运行，作为工程信息抽取与下游输出 |

## 安装与测试

```bash
python -m pip install -e .          # 可选，注册 panelguard 命令
python -m unittest discover -s tests -v
python benchmarks/run_benchmark.py  # 11 工程 / 64 条复刻体检真值基准（底座回归）
```

### 可运行测试案例与预期结果（共 42 个）

| 案例 | 命令 | 预期结果 |
|---|---|---|
| 1 · 物理公式 | `python -m unittest tests.test_solver.TestThermalSolver.test_1_ipc2221_formula_and_inverse -v` | 温升随线宽增大而下降、内层高于外层；反解线宽回代目标温升误差 < 1e-6 |
| 2 · 真板路径求解 | `python -m unittest tests.test_solver.TestThermalSolver.test_2_real_board_power_paths -v` | VBAT 1A / 3.3V_AON 0.3A / 3.3V_SW 1A 均定位瓶颈段，电阻与温升为正且合理 |
| 3 · 写回与门禁 | `python -m unittest tests.test_solver.TestThermalSolver.test_3_writeback_and_cli_gate -v` | 仅 1 行 `width` 改变、其余逐字节一致；CLI `format validate` 问题数不增加 |
| 4 · 端到端与 HTML | `python -m unittest tests.test_solver.TestThermalSolver.test_4_end_to_end_cli_gate_output -v` | 生成 `载流温升报告.html` 与隔离副本，含「热目标与工艺约束」 |
| 5 · 间距与 DRC 反馈 | `python -m unittest tests.test_solver.TestThermalSolver.test_5_static_spacing_and_drc_guidance -v` | 静态安全上限小于热力学建议；按 DRC 违规量折减线宽 |
| 6 · CLI 真机校准 | `python -m unittest tests.test_solver.TestCliBridge -v` | 148 个精确焊盘、原生 DRC passed/0；`U1:1 → J1:1` 精确求解 |
| 7 · 底座回归 | `python -m unittest discover -s tests -v` | 42 个测试全部 OK（原 35 个解析/复刻底座测试 + 7 个求解器测试） |

## 诚实边界

- IPC-2221 是**保守经验公式**，求解器是静态近似：未做多负载并联分流、过孔载流、铜皮散热与热仿真；建议线宽是保守上界，不是「照抄即可」的量产结论。
- 电流必须由用户给出；未指定源/汇时按最大连续走线分量内最远焊盘对估计，并在报告假设中逐条写明。
- DRC 未收敛时，隔离副本**不是可直接采用的改版文件**；工具明确标注门禁失败和剩余违规，不隐藏、不粉饰。
- 本工具不替代嘉立创 EDA 的 DRC/ERC、工厂审核与实板热测试；不查询立创商城实时库存与价格。
- 基准工程的 64/64 真值属于早期复刻体检底座的水平，不代表任意新工程泛化 100%；求解器以 11 工程实测 + 真机 CLI 校准为验收依据。

## 参赛信息

- 赛道：工具生态赛道
- 话题：`#嘉立创EDA AI生态热身赛`
- 开源协议：Apache-2.0
- 立项与提交文案见 `demo/SUBMISSION.md`，验收表见 `ACCEPTANCE.md`
