# PanelGuard · 板级电流场求解与 DRC 约束改版闭环

#嘉立创EDA AI生态热身赛

> **不只是「线宽够不够」，而是算出「多少度、哪里最热、能加到多宽、回流过孔打在哪、DRC 会不会炸」。**

参赛赛道：**工具生态赛道**（CLI / SDK / MCP / CI 脚本），并接入本地开源模型做**策略决策**。
以嘉立创 EDA 专业版 4.1.140 CLI 与 `.eprj3` 工程文件为唯一真实数据来源，提供**多负载树状电流场求解 + 参考平面回流分析 + 原生 DRC 门禁改版闭环 + 模型驱动决策**。

## 解决什么真实问题

电源路径烧线、凭经验加宽撞到隔壁线导致原生 DRC 爆红、改完线宽忘了重铺铜导致假违规、换层过孔附近没有回流过孔——这些是真实改版中反复出现的问题。市面大量工具只回答「有没有违例」，PanelGuard 回答的是：

- 给定 `VBAT = 3 A`，从真实电源入口焊盘到全部负载焊盘的最小电阻供电树怎么走？各段按电流守恒分到几安培、压降多少、逐段温升多少度？
- 瓶颈段按 IPC-2221 要加宽到多少 mil 才能压到 10 ℃？重建铺铜后原生 DRC 允许的最大可制造线宽是多少？达不到目标时最大安全电流是多少？
- 非 GND 换层过孔附近有没有 GND 缝合过孔？没有的话，缝合过孔该打在哪几个具体坐标，写回后原生 DRC 是否仍为 0？
- 模型在引擎已验证的候选策略中做选择，输出结构化改版决策；任何与数值矛盾、臆造电流、把未达标说成可用的输出，确定性验收器直接判失败。

电流必须由用户显式给出（`--amps`），**绝不猜测**；未指定各负载电流时按均分假设并显式声明，可用 `--load-map` 给真实分配。

## 快速开始

前置：Python 3.10+，嘉立创 EDA 专业版 4.1.140+（焊盘坐标校准、铺铜重建与原生 DRC 需要；静态求解只用标准库）。

```bash
# 1. 拉取 11 个公开真实 .eprj3 基准工程
python benchmarks/fetch_benchmarks.py

# 2. 先探查：板、网络、走线数；--cli 读出精确位号:引脚与板坐标
python -m panelguard.inspect "<工程>.eprj3"
python -m panelguard.inspect "<工程>.eprj3" --net VBAT --cli

# 3. 完整闭环：多负载树求解 → 重建铺铜 + 二分 DRC 门禁 → 改版策略 → HTML 报告
python -m panelguard \
  "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" \
  --board 6c5a30410389ff37 --net VBAT --amps 3 --source J1:1 --out solver_out

# 4. 换层回流分析与缝合过孔坐标建议（可写回隔离副本过原生 DRC）
python -m panelguard.return_path \
  "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" \
  --board 6c5a30410389ff37 --out solver_out

# 5. 本地模型在已验候选策略中做改版决策（先启动 Ollama 并拉取模型）
#    ollama serve   # 若客户端未常驻；ollama pull qwen3:8b
python -m panelguard.ai_advisor solver_out/run.json --model qwen3:8b

# 6. 快速离线模式（无客户端也能跑，按走线端点估计）
python -m panelguard "<工程>.eprj3" --net VBAT --amps 3 --no-cli
```

常用参数：`--source J1:1 --sinks C1:2,U1:1,U1:3`、`--load-map C1:2=1,U1:1=1,U1:3=1`、`--target-dt 10`、`--single-path`（回退旧单路径模型）、`--no-writeback`。

输出：`solver_out/载流温升报告.html`（板级 SVG 温升图 + 逐段电流/压降明细 + 多负载树 + 过孔载流 + 铺铜/参考平面元信息 + 缝合过孔坐标 + 改版策略清单 + DRC 二分收敛记录）、`solver_out/run.json`、`solver_out/<板>.epcb2`（隔离副本，原工程零改动）。

## 真实工程实测

### 1. `Enter-tainer/gps_tracker` v1 · `VBAT = 3 A`

| 环节 | 实测结果 |
|---|---|
| CLI 焊盘校准 | `open --headless` → 工程树就绪轮询 → `openDocument(pcbUuid)` → `getAllPinsByPrimitiveId`，读出 **148/148** 精确 `位号:引脚 + 板坐标 + 网络` |
| 原生 DRC 基线 | `state=passed, totalCount=0`；`LAYER_PHYS` 实测 1 oz 铜厚、62.4 mil 板厚、4 个 GND POUR（L1×3、L2×1） |
| 多负载供电树 | `J1:1` 为电流源 → `C1:2 / U1:1 / U1:3` 三个负载，均分 1 A/路（显式假设）；旧单路径模型把全部 3 A 压在 `U1:1` 的 20 mil 细颈上属于瓶颈误判 |
| 真实瓶颈 | 30 mil 干线 `449963ae14084738` 承载 3 A，总电阻 9.576 mΩ、最高温升 **31.34 ℃**，IPC-2221 建议 **197.05 mil** |
| 关键 EDA 实践 ① | 修改 line width 后必须保留原文件行尾/末尾换行状态，否则 EDA 误报 2 项 L2 `No Connection` |
| 关键 EDA 实践 ② | 铺铜填充 `POURED` 是旧几何，必须先 `rebuildAllCopperRegions()` 再 DRC；197.05 mil 直写触发 **12 项** Safe Spacing |
| 二分 DRC 门禁收敛 | 9 次二分后得到 **82.85 mil / 原生 DRC 0 违规**，最高温升降至 **16.92 ℃**（降幅 46%）；该布局下 10 ℃ 目标的最大安全电流 **2.049 A** |
| 改版策略清单 | `adaptive_widen`（可采用，0-DRC）、`derate_current`（可采用，≤2.049 A）、`parallel_copper_or_layout_rework`（需人工改版、不可直接采用，附真实阻挡对象与坐标） |
| 换层回流 | 58 个 GND 缝合过孔、14 个非 GND 换层过孔，25 mil 内均缺 GND 回流过孔；给出避障坐标，写回 5 个缝合过孔后 `format validate` 不增错误、原生 DRC **passed / 0** |

**诚实结论**：这块板在现有布局下，单纯加宽单段最多到 82.85 mil（16.92 ℃ / 3 A），无法靠加宽单独达到 10 ℃；正确对策是降流至 2.049 A 以下，或做并联铜/改布局。工具给出可执行策略并拒绝把未达标副本标成可直接采用。

### 2. `BREATH-555` · `VBUS = 0.5 A`

同一条命令直接试用，无需预设参数：CLI 读出 89 个精确焊盘；多负载树 `C1:1` → 6 个负载均分 0.25 A/路，总电阻 50.044 mΩ、最高温升 **1.98 ℃**（低于 10 ℃ 目标，无需改版）；铜厚未标明则显式警告「按 1 oz 假设」；作者工程自带的 1 项原生 `Netlist Error` 如实转述。

### 11 个真实工程适配性

3 块含真实 PCB 元件与走线的板中，gps_tracker v1 与 BREATH-555 完成多负载供电树求解，rc_filter_demo 无走线报「无走线」；4 个纯原理图工程诚实报「没有 PCB 文档」；4 个仅含空 PCB（0 元件）的工程不编造走线与改版建议；不连通网络报「走线不连通，可能未布线或被分割」；走线分属多个不相连分量时明确报告分量数，不臆造跨分量连接。

## 架构与能力

| 模块 | 职责 |
|---|---|
| `panelguard/eprj3.py` / `model.py` | `.eprj3`（JSON 索引）+ `pcb/*.epcb2` / `sch/*/*.esch2` V3 日志解析；最终一致性（ticket/client）；按 `profile.boards` 严格板级隔离；`PAD_NET` 精确关联 |
| `panelguard/physics.py` | 多负载最小电阻供电树 + 电流守恒分配、过孔孔壁电阻（ρL/πdt）与 IPC-2221 等效截面温升、POUR/参考平面元信息统计、板厚解析 |
| `panelguard/solver.py` | 几何建模、单路径回退模型、报告编排、CLI 主入口；按记录 id 精确写回且保留原始行尾 |
| `panelguard/remediation.py` | 重建铺铜 + 二分搜索「原生 DRC = 0」最大可制造线宽、可达温升、0-DRC 最大安全电流、多策略清单 |
| `panelguard/return_path.py` | 换层过孔回流连续性分析、缝合过孔避障坐标建议、插入式写回（避开 EOF 解析器坑）+ 原生 DRC 门禁 |
| `panelguard/cli_bridge.py` | `open --headless` → 工程树就绪轮询 → `openDocument` → `getAllPinsByPrimitiveId` 精确焊盘坐标；`pcb_PrimitivePour.rebuildAllCopperRegions()` + `pcb_Drc.checkDetailed`；瞬态错误自动重试 |
| `panelguard/thermal_report.py` | 自包含 HTML：SVG 温升图、逐段电流/压降/温升、多负载树、过孔载流、铺铜/回流分析、改版策略与 DRC 收敛记录 |
| `panelguard/ai_advisor.py` | 模型驱动决策层：模型在引擎已验候选策略中输出结构化 JSON，确定性验收器检查策略合法性、数值一致、不臆造电流、未达标诚实标注 |
| `panelguard/inspect.py` / `__main__.py` | 探查入口与统一主入口 `python -m panelguard` |
| `panelguard/engine.py` / `checks/` / `newbie.py` | 早期复刻体检底座（BOM/网络/制造参数五项能力）仍保留并可运行 |

## 安装与测试

```bash
python -m pip install -e .          # 可选，注册 panelguard 命令
python -m unittest discover -s tests -v
python benchmarks/run_benchmark.py  # 11 工程 / 64 条底座真值基准
python benchmarks/model_compatibility.py  # 模型兼容性实测
```

## 模型驱动与兼容性实测（本地 Ollama，无需 API key）

引擎先用真实工程与原生 DRC 验出候选策略，模型只做策略选择与工程判断，输出必须是合法 JSON；验收器检查策略是否在候选集中、关键数值是否一致、是否臆造电流、未达标时是否诚实标注。实测中 `gemma3:4b` 把 1.98 ℃ 说成「远高于目标 10 ℃」、把未过 DRC 的 197.05 mil 说成「0 违规」，被验收器直接拦截。

同一作品版本、同一组 2 个真实工程样例（`benchmarks/fixtures/`）实测记录见 `benchmarks/model_compatibility.json`：

| 厂商 / 模型 | 结果 | 说明 |
|---|---|---|
| 阿里巴巴 · 通义千问 `qwen3:8b` | **2/2 通过** | 计入兼容性实测通过厂商 |
| Meta `llama3.1:8b` | **2/2 通过** | 计入兼容性实测通过厂商 |
| Google `gemma3:4b` | 0/2 通过 | 温升方向与 DRC 结论均与证据矛盾，**不计入** |
| 阿里巴巴 · 通义千问 `qwen2.5vl:3b` | 1/2 通过 | 漏报给定电流，**不计入** |

复现：`python benchmarks/model_compatibility.py`（自动测试本机全部 Ollama 模型；无模型时可用 `--check-only` 校验样例与验收器）。当前实测通过 **2 家厂商**（Qwen、Meta），同一家厂商只计一次；未虚报其他厂商。

### 可运行测试案例与预期结果（共 57 个）

| 案例 | 命令 | 预期结果 |
|---|---|---|
| 1 · 物理公式 | `python -m unittest tests.test_physics_and_return.TestPhysicsFormulas -v` | 过孔电阻/温升随孔径增大而下降；最大安全电流反解回代目标温升误差 < 1e-6；写回保留 CRLF 与末尾换行状态 |
| 2 · 多负载树 | `python -m unittest tests.test_physics_and_return.TestRealBoardPhysics.test_2_multi_load_tree_distribution -v` | GPS v1 VBAT 3A 均分 3 路、总电流守恒、瓶颈为 30 mil 干线 3A；`load_map` 与均分一致时结果一致，非法分配报错 |
| 3 · 回流与缝合过孔 | `python -m unittest tests.test_physics_and_return -v` | 58 个 GND 过孔 / 14 个换层过孔；新 VIA 插入已有 VIA 之间而非 EOF；隔离副本原生 DRC passed/0 |
| 4 · 模型驱动决策 | `python -m unittest tests.test_ai_advisor -v`；`PANELGUARD_TEST_MODEL=qwen3:8b python -m unittest tests.test_ai_advisor -v` | 验收器拦截非法 JSON、不存在的策略、臆造电流、夸大承诺、未达标误标；设环境变量后真机调用本地 Qwen3 全过 |
| 5 · 求解器与底座回归 | `python -m unittest discover -s tests -v` | 57 个测试全部 OK（含 35 个底座、8 个求解器、9 个模型/探查、5 个物理与回流） |

## 诚实边界

- IPC-2221 是**保守经验公式**，求解器为静态近似：多负载默认均分（可 `--load-map` 指定真实值）；过孔按典型 1 mil 镀铜壁与 LAYER_PHYS 板厚估算；POUR 实际填充宽度需 EDA 重算，仅做元信息统计与保守提示，**不折算虚假的铜皮散热收益**；不做阻抗/EMI 场仿真，不判定参考平面被走线割裂。
- 换层回流分析以「非 GND 换层过孔 25 mil 内是否有 GND 缝合过孔」为工程判据，给出避障坐标并以原生 DRC 门禁复验，不等同于 SI/EMI 达标。
- 电流必须由用户给出；未指定源/汇时在最大连续走线分量内自动选取，并在报告假设中逐条写明。
- 改版隔离副本只有在重建铺铜 + 原生 DRC 0 违规时才标为「可采用」；未达标时明确给出降流上限与改布局方向，不隐藏、不粉饰。
- 本工具不替代嘉立创 EDA 的 DRC/ERC、工厂审核与实板热测试；不查询立创商城实时库存与价格。
- 64/64 真值属于早期复刻体检底座的水平，不代表任意新工程泛化 100%；求解器以 11 工程实测 + 真机 CLI 校准为验收依据。

## 参赛信息

- 赛道：工具生态赛道
- 话题：`#嘉立创EDA AI生态热身赛`
- 接入模型厂商（已实测）：阿里巴巴 · 通义千问 `qwen3:8b`、Meta `llama3.1:8b`（本地 Ollama，各 2/2 样例通过）
- 开源协议：Apache-2.0
- 主线演示视频：`demo/panelguard_main_demo.mp4`（112 秒图形动画版，分镜见 `demo/DEMO.md`，录制脚本 `demo/record_visual_demo.py`）
- 立项与提交文案见 `demo/SUBMISSION.md`，验收表见 `ACCEPTANCE.md`
