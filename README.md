# PanelGuard · 开源硬件复刻体检引擎

#嘉立创EDA AI生态热身赛

> **让每一份开源硬件设计，都真正复刻得成。**

在立创开源广场（OSHWHub）上，有海量优秀的开源电路设计。但新手真正下单前才会撞上一堆坑：**压缩包解压后找不到工程在哪、一个工程里有两三块板不知道该做哪块、BOM 只有一半有立创编号、作者 BOM 和当前板对不上、打样参数散落在文档里、元器件接反或不可替换的提醒根本没看见**。

PanelGuard 直接读取嘉立创 EDA 专业版真实 `.eprj3` 工程（JSON 索引 + `pcb/*.epcb2` + `sch/*/*.esch2`），按板隔离属性并读取工程附近的作者文档，输出一份**双击就能看的《复刻指南.html》**：告诉新手该做哪块板、这块板全部要买哪些料、缺的料怎么找、打样页填什么、作者原文里有哪些接反就坏/不可替换的坑；同时提供面向进阶用户的 CSV / JSON 明细。

## 新手怎么用（不会命令行也能用）

1. 在 OSHWHub / GitHub 下载开源工程压缩包并**解压**；
2. Windows 双击本目录的 **`一键体检.bat`**（macOS / Linux 运行 `./start_here.sh`）；
3. 工具会自动在当前目录及子目录递归找到 `.eprj3`；找到多个时列编号让你选；
4. 自动打开 **`复刻指南输出/复刻指南.html`**——一份大白话、可照着做的采购与打样手册。

> 也可以把下载的工程文件夹**直接拖到 `一键体检.bat` 上**，或运行 `python -m panelguard.quickstart "<工程目录>"`。
> 唯一前置条件是 Python 3.10+（安装时勾选 Add Python to PATH），无需先学会嘉立创 EDA 命令行，也无需分析客户端即可分析已有工程。

《复刻指南.html》包含 6 步：

| 步骤 | 新手能看到什么 |
|---|---|
| 先看这一句 | **明确推荐先做哪块板**及依据（作者 BOM 命中、作者文档提及），并直说「现在还不能直接下单买齐」、还差几项 |
| 第 1 步 | 打开工程、导出 Gerber + 钻孔 / BOM / 贴片坐标的菜单路径 |
| 第 2 步 | **完整采购表**（不只是 C 号）：位号、是什么、型号、候选 C 号及来源、封装、状态、作者备注 |
| 第 3 步 | 没有 C 号的器件逐个给出**可复制的搜索词与核对方法** |
| 第 4 步 | **打样下单页照抄表**（只列工程真实读到的值，未定义项明确标「非工程数据」），附作者文档打样参数原文 |
| 第 5 步 | **作者原文避坑摘录**（附文件名与行号），如「BMP280 不可换 BME280」「R5/R6 接反电量偏高」「天线净空」「必须 3.3V 版」 |
| 第 6 步 | 位号 / C 号 / 封装 / Gerber / mil 等术语大白话词典 + 诚实边界 |

## 真实工程样例：`nrf52840 gps tracker`

作者工程同时含 v1（prototype）与 v2.1（PCB1）两块 PCB，是检验防错料能力的真实样本：

| 复刻者关心的问题 | PanelGuard 给出的真实答案 |
|---|---|
| 我该做哪一块板？ | **推荐 v1 prototype**：作者 `BOM.csv` 13/13 精确对应它，作者 README 有完整装配说明、外壳与 3D STEP；v2.1 是迭代版，作者 BOM 不对应、缺装配文档 |
| 这块板一共要买哪些料？ | 13 项完整采购表；其中 3 项有候选 C 号，10 项需按型号/参数自行找料并核对封装；**明确提示「现在还不能直接下单买齐」** |
| 多板会不会买错料？ | 按 `profile.boards` 隔离原理图属性；v2.1 的 `C2` 是 10uF/C0805、v1 的 `C2` 是 nRF52840 核心板模块/26 焊盘，v2.1 的 `R5` 是 1MΩ、v1 的 `R5` 是 200kΩ 分压电阻，互不串味 |
| 候选 C 号能直接下单吗？ | **不能照单直接买**：`lcsc_order_list.csv` 只是工程历史记录的候选编号表，不含无 C 号器件，不查实时库存价格，须逐项核对在售、封装与作者备注 |
| 打样参数是什么？ | 推荐板实测 **2 层**（按实际走线/铺铜层 ID 统计，与作者 README「2 层」一致）、最小线宽 10 mil、最小过孔 24/12 mil；板厚等工程未定义项明确标「非工程数据」，并附作者原文「不要勾选阻抗控制」「陶瓷天线净空」 |
| 工程信息完整度 | 76/100 — 信息不完整，需补齐缺料后再下单；分数只用于横向比较，**不是能否下单的通行证** |

面向进阶用户的产物（全部 CSV 带 UTF-8 BOM，Windows Excel 双击不乱码）：
- `复刻指南.html` — 面向零基础新手的双击即看手册
- `bom_replication.csv` — 分板、分档采购清单，含作者 BOM 描述/型号/C 号/选型备注与异常标记
- `lcsc_order_list.csv` — 按「板 + 候选立创编号」合并数量的**候选表**（附「下单前必做」列）
- `author_bom_diff.csv` — 作者 BOM 与工程逐位号差异
- `sch_pcb_diff.csv` / `net_issues.csv` — 位号差异、单脚与异常网络
- `fabrication_profile.json` — 每块板的层数、走线/过孔统计、最小线宽/过孔（mil 与 mm）、铺铜网络、结构化叠层
- `replication_report.md` + `report.json` — 中文体检报告与机器可读结果

## 适配性验证：11 个真实工程，不是自造样例

本项目开发过程中**反复被真实工程证伪并重写**，最终全部基于公开真实工程验证：

1. 最初自造 `.eprj3` zip 样例 → 装客户端 4.1.140 后发现 `.eprj3` 是 JSON 索引、源码在父目录；
2. 旧解析器跑 11 个真实开源工程 → **全部读出 0 个图元**；按真实格式重写；
3. 把内嵌库文档和多版本原理图误判成"不同的板" → 改由 `.eprj3` 索引 `profile` 划分真实设计文档；
4. 只扫 PCB 属性误报器件信息不足 → 按板合并 `SCH_PAGE` 属性；
5. 基于 FOOTPRINT 模板 PAD 反查误报单脚网络 → 改用 `PAD_NET` 精确关联；
6. **跨板合并原理图属性造出错料 BOM** → 按 `profile.boards` 建立板级绑定，作者 BOM 真相（13/13 对应 v1）浮出水面；
7. **把 `LAYER` 表里的 `PLANE` 定义算成铜层，把 2 层板误报成 3 层** → 改为按实际有走线/铺铜的层 ID 统计，与作者 README 一致；
8. **把多工程集合仓库的总 README 串给单个工程当「作者避坑」** → 文档与 BOM 上溯遇到多工程集合目录即停止；
9. **纯原理图/无器件工程仍渲染空采购表、全无 C 号工程出现「还有 0 项没有 C 号」** → 按工程形态分别给诚实结论，绝不编造。

`benchmarks/fetch_benchmarks.py` 一键拉取 11 个公开真实 `.eprj3` 工程；`benchmarks/run_benchmark.py` 对照 `benchmarks/ground_truth.json` 中 **64 条人工核验真值**（依据原作者 README、BOM.csv 与源码逐项核对）自动判定，`tests/test_adaptability.py` 对 11 个工程逐一验证新手指南不崩、不串、不误导：

```
11 个真实工程 / 64 条真值断言 / 命中 64 条 / 准确率 1.0000
35 个 unittest 全部通过（含 7 个跨工程适配性回归）
```

> 诚实说明：100% 仅指**本次人工核验的 64 条断言**，不代表任意工程的泛化准确率；本工具是静态工程体检，不替代 EDA 的 DRC/ERC 与工厂审核，也不查询立创商城实时库存与价格。

## 安装与运行

需要 Python 3.10+，仅用标准库，无需安装嘉立创客户端即可分析已有 `.eprj3` 工程。
Windows 用 `python`（或 `py -3`），macOS / Linux 用 `python3`；下面统一以 `python` 为例。

```bash
# 新手一键入口（自动找工程并打开《复刻指南.html》）
python -m panelguard.quickstart
python -m panelguard.quickstart "<下载解压的工程目录>"

# 拉取真实基准工程（仅复现评测时需要）
python benchmarks/fetch_benchmarks.py

# 探测本机嘉立创 EDA CLI（可选，不影响 .eprj3 静态体检）
python -m panelguard.cli --doctor

# 列出能力 / 体检一个真实工程
python -m panelguard.cli --list
python -m panelguard.cli "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" -o out

# 跑 11 个真实工程基准评测与全部测试
python benchmarks/run_benchmark.py
python -m unittest discover -s tests -v
```

如需安装为全局命令可执行 `python -m pip install -e .`，之后直接运行 `panelguard "<工程>.eprj3" -o out`（若提示找不到命令，把 Python 安装目录下的 `Scripts` 加入 PATH，或始终用 `python -m panelguard.cli`）。

### 可运行测试案例与预期结果

| 案例 | 运行命令 | 预期结果 |
|---|---|---|
| 1 · 解析核心 | `python -m unittest tests.test_core -v` | 5 个测试 OK：V3 最终一致性、按 `profile` 区分真实设计文档与内嵌库、`PAD_NET` 全元件引脚覆盖、按板隔离合并 SCH 属性、异常网络判定 |
| 2 · 真实工程 | `python -m unittest tests.test_real_projects -v` | 6 个测试 OK：GPS Tracker 76/100、工程内 C 号 33/48、单脚网络与作者 README 吻合、纯原理图 20/100 与空 PCB 45/100、11 工程 64/64 真值 |
| 3 · 基准评测 | `python benchmarks/run_benchmark.py` | `11 个真实工程 / 64 条真值断言 / 命中 64 条 / 准确率 1.0000` |
| 4 · CLI 端到端 | `python -m panelguard.cli "<GPS工程>.eprj3" -o out` | 打印 `PCB 2 / SCH页 5 / 元件 48`、`能力 5 通过 5`，生成 9 个产物（含 `复刻指南.html`） |
| 5 · 使用者场景 | `python -m unittest tests.test_usability -v` | 9 个测试 OK：中文报错与退出码、非法输入不产伪报告、Excel CSV 编码、评分构成透明、输出目录安全清理、包入口 |
| 6 · 多板防错料 | `python -m unittest tests.test_multi_board -v` | 8 个测试 OK：同名位号不串味、作者 BOM 归属、候选编号清单、阻断错误封顶 59、制造参数双单位 |
| 7 · 适配性回归 | `python -m unittest tests.test_adaptability -v` | 7 个测试 OK：11 工程全部生成指南且无误导措辞、作者文档不跨工程串味、无 PCB/无器件诚实拒绝编造 BOM、铜层数与作者 README 一致、全无 C 号工程提示全部需选型、一键入口可定位解压工程 |

### 演示视频

`demo/panelguard_demo.mp4` 展示真实使用场景、新手一键入口与《复刻指南.html》、CLI 操作、多板防错料、异常与条件变化处理、11 工程适配性与 64/64 真值评测；所有终端画面来自真实运行，原始输出保存在 `demo/demo_run.log`，录制脚本为 `demo/record_demo.py`（可独立复现），视频简介模板见 `demo/DEMO.md`。

## 使用者视角走查：实测发现并修复的问题

以「第一次使用本工具的零基础新手」从下载压缩包开始走查，实测发现并修复了三轮共 14 类真实问题（配套 28 个回归测试）：

**第一轮 · 正常使用链路**：作者 BOM 子串误判（`C1` 命中 `C15134`）、非工程文件被静默当空工程、路径不存在抛 Traceback、`--only` 拼错静默跳过、CSV 无 BOM 致 Excel 乱码、重跑产物混杂、报告 dump 原始 dict 与评分不透明、安装后无命令入口。

**第二轮 · 会不会买错料**：多板跨板属性串味导致 v1 `C2` 被覆写成贴片电容、作者 BOM 归属误判、缺少按 C 号合并清单、空值占位符混入、阻断错误仍可能给出高分。

**第三轮 · 新手能不能真的做出来、换工程会不会翻车**
| 实测问题 | 修复 |
|---|---|
| 只有命令行、8 个技术 CSV/JSON，新手看不懂也无从下手 | 新增 `一键体检.bat` / `start_here.sh` / `quickstart.py` 与《复刻指南.html》：选板、完整采购表、缺料找法、打样照抄表、作者原文避坑、术语词典 |
| 「可直接下单(C号)」「直接拿下单清单按板下单」误导新手以为买齐了 | 全部改为「候选编号」并写明下单前核对在售/封装；评分改名「工程信息完整度」，明确不是下单通行证 |
| 推荐板算在两块板混合的覆盖率上，没回答「该做哪块板」 | 按作者 BOM 归属 + 作者文档证据推荐板，并列出每块板的依据，证据不足时明确无法判断 |
| `LAYER` 表的 `PLANE` 定义被当成铜层，2 层板误报 3 层 | 按实际有走线/铺铜的层 ID 统计，与作者 README 一致 |
| 多工程集合仓库的总 README 被串到每个单工程当「作者避坑」 | 文档与 BOM 上溯遇到多工程集合目录即停止 |
| 纯原理图/无器件工程仍渲染空采购表；全无 C 号工程出现「还有 0 项没有 C 号」 | 按工程形态给诚实结论，绝不编造 BOM 或打样参数 |

## 五项能力（可插拔底座）

`Engine` + `BaseCheck`，新增能力只需继承注册，不动解析核心：

| 能力 | 解决什么 |
|---|---|
| `bom_readiness` | 按板隔离合并 SCH/PCB 属性，算真实立创编号/型号覆盖率，输出分板采购清单与候选编号表，按板核对并补充作者 BOM |
| `sch_pcb_consistency` | 原理图↔PCB 位号一致性、同板重号、PCB 有而原理图无、未布板状态 |
| `net_integrity` | 单脚悬空网络、`$` 异常网络名、未连接焊盘统计 |
| `fabrication_profile` | 按实际布线层统计铜层数、走线/过孔统计、最小线宽与过孔孔径（mil/mm）、铺铜网络、叠层材质厚度 |
| `replication_report` | 0–100 工程信息完整度评分（阻断错误封顶 59）、中文报告与面向新手的《复刻指南.html》 |

## 目录结构

```
panelguard/
  panelguard/eprj3.py              # .eprj3 索引 + V3 日志解析 + 板级关联链装配
  panelguard/model.py              # 与具体字段解耦的统一中间表示
  panelguard/engine.py             # 可插拔能力底座
  panelguard/checks/replication.py # 五项复刻体检能力
  panelguard/newbie.py             # 面向零基础新手的《复刻指南.html》生成
  panelguard/quickstart.py         # 一键入口：自动找工程 → 体检 → 打开指南
  panelguard/report.py / cli.py    # 产物输出与命令行
  一键体检.bat / start_here.sh     # 双击/一键启动器
  benchmarks/                      # 一键拉取脚本、人工核验真值、评测脚本
  tests/                           # 5 核心 + 6 真实工程 + 9 使用者 + 8 多板 + 7 适配性 = 35 测试
  demo/                            # 演示视频、真实运行日志、录制脚本、报名与推送材料
  ACCEPTANCE.md                    # 目标验收表
```

## 适用范围与边界

- 适用于嘉立创 EDA 专业版 V3 文件夹工程（`.eprj3` 索引 + `.epcb2`/`.esch2`/`.epan2`）。
- 解析核心严格遵循官方最终一致性（ticket 大者胜、client 小者胜、原子删除 `||""`）。
- 只做静态工程体检；电气正确性、机械干涉、实时器件库存与报价须以 EDA DRC/ERC 与立创商城为准。
- 候选 C 号与作者 BOM 备注是工程历史记录，可能停产、涨价或封装不符；实际采购以商城器件参数为准。

## 参赛信息

- 赛道：工具生态赛道
- 话题：`#嘉立创EDA AI生态热身赛`
- 开源协议：Apache-2.0
