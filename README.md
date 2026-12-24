# PanelGuard · 开源硬件复刻体检引擎

#嘉立创EDA AI生态热身赛

> **让每一份开源硬件设计，都真正复刻得成。**

在立创开源广场（OSHWHub）上，有海量优秀的开源电路设计。但复刻者真正下单前才会撞上一堆坑：**BOM 缺立创编号、器件买不到、位号与原理图对不上、单脚悬空网络、板厚/层数/线宽只知道靠翻作者文档**。评论区常见的「这个料在哪买」「BOM 和原作者一样吗」「打样回来贴不了」，本质是**设计文件到可采购、可打样之间缺少一道自动体检**。

PanelGuard 直接读取嘉立创 EDA 真实 `.eprj3` 工程（索引 + `pcb/*.epcb2` + `sch/*/*.esch2`），在复刻者花钱打样之前一次性把这些问题查清楚，并产出**能直接拿去配料的 BOM 表**和**中文复刻体检报告**。

## 它到底有什么用

拿真实开源项目 `nrf52840 gps tracker` 举例，跑一次 `panelguard`：

| 复刻者关心的问题 | PanelGuard 给出的真实答案 |
|---|---|
| 这块板要买哪些料？ | 48 个 PCB 元件，合并原理图属性后 **37 个有立创 C 号可直接下单**、2 个可按厂商型号检索、9 个需自行选型（天线/TF 卡座/OLED 等非标件） |
| 作者给的 BOM 靠谱吗？ | 与作者附带 `BOM.csv` 按位号列精确核对：44 个位号仅 13 个能对上（29.5%），提醒不可照搬旧版 BOM |
| 原理图和 PCB 对得上吗？ | 一致性 97.7%，唯一差异 `ANT`（PCB 有、原理图无） |
| 有没有悬空/异常网络？ | `BUSY`/`IRQ`/`RXEN` 单脚网络（与作者 README「未使用/预留」一致）、`$1N427`/`$1N7062` 异常自动网络名 |
| 打样参数是什么？ | 2 块 PCB、各 3 铜层、最小线宽 9.88/10 mil、最小过孔 24/12 mil、叠层材质与厚度 |
| 现在能下单吗？ | 可复刻性 **79/100 — 需补料/核对后下单**，逐项给出下一步 |

产物：
- `bom_replication.csv` — 按「可直接下单(C号) / 可按型号检索 / 需按参数选型 / 信息不足」分好类的采购清单（UTF-8 BOM，Windows Excel 双击不乱码）
- `sch_pcb_diff.csv` — 原理图与 PCB 位号差异
- `net_issues.csv` — 单脚网络与异常网络名
- `fabrication_profile.json` — 每块板的层数、走线/过孔统计、最小线宽/过孔（单位 mil）、铺铜网络、结构化叠层
- `replication_report.md` + `report.json` — 中文体检报告（含评分构成表与异常明细）与机器可读结果（含生成时间与工程路径）

## 真实工程基准（不是自造样例）

本项目的开发过程**反复被真实工程证伪并重写**，最终全部基于公开真实工程验证：

1. 最初自造 `.eprj3` zip 样例 → 装客户端 4.1.140 后发现 `.eprj3` 是 JSON 索引、源码在父目录；
2. 用旧解析器跑 11 个真实开源工程 → **全部读出 0 个图元**；按真实格式重写；
3. 修好解析后跑旧能力 → 把内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档和多版本原理图误判成"不同的板"，报出 44 个假重复位号、4107 条假飞线；改由 `.eprj3` 索引 `profile` 划分真实设计文档；
4. 只扫 PCB 属性 → 误报「41 个器件信息不足」；合并 `SCH_PAGE` 的 `ATTR` 后发现真实立创编号覆盖率是 **37/48 (77.1%)**，避免给复刻者制造假警报；
5. 早期基于 FOOTPRINT 模板 PAD 反查 → 误报 `GPS_ANT`/`GPS_BCKP` 为单脚网络；改用 `PAD_NET` 精确关联后 48/48 元件引脚全覆盖，真实单脚网络与作者 README 吻合。

**基准评测**：`benchmarks/fetch_benchmarks.py` 一键拉取 11 个公开真实 `.eprj3` 工程（1 个真实社区开源项目 + 清平调 9 个真实电路基准 + 1 个示例），`benchmarks/run_benchmark.py` 对照 `benchmarks/ground_truth.json` 中 **64 条人工核验真值**（依据原作者 README 与源码逐项核对）自动判定：

```
11 个真实工程 / 64 条真值断言 / 命中 64 条 / 准确率 1.0000
```

> 诚实说明：100% 仅指**本次人工核验的 64 条断言**，不代表任意工程的泛化准确率；本工具是静态工程体检，不替代 EDA 的 DRC/ERC 与工厂审核，也不查询立创商城实时库存。

## 安装与运行

需要 Python 3.10+，仅用标准库，无需安装嘉立创客户端即可分析已有 `.eprj3` 工程。
Windows 用 `python`（或 `py -3`），macOS / Linux 用 `python3`；下面统一以 `python` 为例。

```bash
# 拉取真实基准工程（仅复现评测时需要）
python benchmarks/fetch_benchmarks.py

# 探测本机嘉立创 EDA CLI（可选，不影响 .eprj3 静态体检）
python -m panelguard.cli --doctor

# 列出能力
python -m panelguard.cli --list

# 体检一个真实工程
python -m panelguard.cli "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" -o out

# 跑 11 个真实工程基准评测
python benchmarks/run_benchmark.py

# 运行全部 19 个可运行测试案例
python -m unittest discover -s tests -v
```

依赖仅 Python 3.10+ 标准库；如需安装为全局命令可执行 `python -m pip install -e .`，之后直接运行 `panelguard "<工程>.eprj3" -o out`（若提示找不到命令，把 Python 安装目录下的 `Scripts` 加入 PATH，或始终用 `python -m panelguard.cli`）。
真实基准工程来自公开仓库，评测前先执行 `python benchmarks/fetch_benchmarks.py`（已在本地缓存则跳过）。

### 可运行测试案例与预期结果

| 案例 | 运行命令 | 预期结果 |
|---|---|---|
| 1 · 解析核心 | `python -m unittest tests.test_core -v` | 5 个测试 OK：V3 最终一致性（ticket/client/原子删除）、按 `profile` 区分真实 PCB/SCH_PAGE 与 250 个内嵌库文档、`PAD_NET` 48/48 元件 250 焊盘全覆盖无假重号、SCH 属性合并得 37/48 C 号、异常网络判定 |
| 2 · 真实工程 | `python -m unittest tests.test_real_projects -v` | 6 个测试 OK：GPS Tracker 报告 79/100、单脚网络 `BUSY/IRQ/RXEN/$1N427/$1N7062` 与作者 README 吻合、纯原理图 20/100 与空 PCB 45/100 诚实低分、11 工程 64/64 真值断言 |
| 3 · 基准评测 | `python benchmarks/run_benchmark.py` | 输出 `11 个真实工程 / 64 条真值断言 / 命中 64 条 / 准确率 1.0000`，并更新 `benchmarks/results.json` |
| 4 · CLI 端到端 | `python -m panelguard.cli "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" -o out` | 打印 `PCB 2 / SCH页 5 / 元件 48`、`能力 5 通过 5`、`可复刻性 79/100 (需补料/核对后下单)`，生成 6 个产物文件 |
| 5 · 使用者场景 | `python -m unittest tests.test_usability -v` | 8 个测试 OK：错误路径/非法文件/`--only` 拼错返回中文提示且不产出伪报告、CSV 带 UTF-8 BOM、作者 BOM 精确匹配 13/44（29.5%）、评分构成透明、重跑清理旧产物且不动用户文件、`--help/--doctor` 与包入口 |

### 演示视频

`demo/panelguard_demo.mp4` 展示真实使用场景、CLI 操作、异常与条件变化处理、64/64 真值评测与全部测试；所有终端画面来自真实运行，原始输出保存在 `demo/demo_run.log`，录制脚本为 `demo/record_demo.py`（可独立复现），视频简介模板见 `demo/DEMO.md`。

## 使用者视角走查：实测发现并修复的问题

以「第一次使用本工具的复刻者」身份按 README 从零操作，实测发现并修复了 8 类真实问题（配套 `tests/test_usability.py` 8 个回归测试）：

| 实测问题 | 修复 |
|---|---|
| 作者 BOM 核对用子串匹配，`C1` 误命中 `C15134`、`C9` 误命中 `C9900040040`、`U1` 误命中 `U11`，匹配率虚高为 16/44 (36.4%) | 改为解析 CSV 位号列精确匹配，真实值 **13/44 (29.5%)**，避免误导复刻者 |
| 传入 `README.md` 等非工程文件被静默当成空工程，产出 20/100 与 6 个"报告" | 校验 `.eprj3` JSON 索引结构，非法输入报错并返回退出码 2，不产出伪报告 |
| 工程路径不存在直接抛 Python Traceback | 中文错误提示，并引导先运行 `benchmarks/fetch_benchmarks.py` |
| `--only bom_readines` 拼错能力名静默跳过，输出 `可复刻性 None/100` | 校验能力名、列出可用能力并返回退出码 2 |
| 三个 CSV 无 UTF-8 BOM，Windows Excel 双击中文乱码 | CSV 统一写 `utf-8-sig`，JSON/MD 保持 `utf-8` |
| 重跑同一输出目录时旧产物与新子集结果混杂 | 仅清理本工具生成的 6 个已知文件；`report.json` 记录工程名、源路径与生成时间 |
| `report.md` 直接 dump 原始 dict、评分公式不透明、`fabrication_profile.json` 无单位 | 改为中文报告（评分构成表、指标中文名、异常明细表、动态下一步）；制造参数标注 `mil` 与结构化叠层 |
| 安装后无 `panelguard` 命令、`python3` 在 Windows 常不可用、`filter="data"` 在 Python 3.10/3.11 报错 | 补 `console_scripts` 入口、README 区分 `python`/`python3`、解压兼容降级 |

## 五项能力（可插拔底座）

`Engine` + `BaseCheck`，新增能力只需继承注册，不动解析核心：

| 能力 | 解决什么 |
|---|---|
| `bom_readiness` | 合并 SCH/PCB 属性，算真实立创编号/型号覆盖率，输出可采购 BOM，交叉核对作者 BOM.csv |
| `sch_pcb_consistency` | 原理图↔PCB 位号一致性、同板重号、PCB 有而原理图无、未布板状态 |
| `net_integrity` | 单脚悬空网络、`$` 异常网络名、未连接焊盘统计 |
| `fabrication_profile` | 层数、走线/过孔统计、最小线宽与过孔孔径、铺铜网络、叠层材质厚度 |
| `replication_report` | 0–100 可复刻性评分、等级判定与中文行动清单 |

## 目录结构

```
panelguard/
  panelguard/eprj3.py              # .eprj3 索引 + V3 日志解析 + 真实关联链装配
  panelguard/model.py              # 与具体字段解耦的统一中间表示
  panelguard/engine.py             # 可插拔能力底座
  panelguard/checks/replication.py # 五项复刻体检能力
  panelguard/report.py / cli.py    # 产物输出与命令行
  benchmarks/                      # 一键拉取脚本、人工核验真值、评测脚本
  tests/                           # 5 解析核心 + 6 真实工程 + 8 使用者场景 = 19 个测试
  demo/                            # 演示视频、真实运行日志、录制脚本、报名与推送材料
  ACCEPTANCE.md                    # 目标验收表
```

## 适用范围与边界

- 适用于嘉立创 EDA 专业版 V3 文件夹工程（`.eprj3` 索引 + `.epcb2`/`.esch2`/`.epan2`）。
- 解析核心严格遵循官方最终一致性（ticket 大者胜、client 小者胜、原子删除 `||""`）。
- 只做静态工程体检；电气正确性、机械干涉、实时器件库存与报价须以 EDA DRC/ERC 与立创商城为准。

## 参赛信息

- 赛道：工具生态赛道
- 话题：`#嘉立创EDA AI生态热身赛`
- 开源协议：Apache-2.0
