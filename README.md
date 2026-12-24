# PanelGuard · 开源硬件复刻体检引擎

#嘉立创EDA AI生态热身赛

> **让每一份开源硬件设计，都真正复刻得成。**

在立创开源广场（OSHWHub）上，有海量优秀的开源电路设计。但复刻者真正下单前才会撞上一堆坑：**BOM 缺立创编号、器件买不到、多版工程混在一起买错料、作者 BOM 和当前板对不上、位号与原理图对不上、单脚悬空网络、板厚/层数/线宽只知道靠翻作者文档**。评论区常见的「这个料在哪买」「BOM 和原作者一样吗」「打样回来贴不了」，本质是**设计文件到可采购、可打样之间缺少一道自动体检**。

PanelGuard 直接读取嘉立创 EDA 真实 `.eprj3` 工程（索引 + `pcb/*.epcb2` + `sch/*/*.esch2`），按板隔离属性，在复刻者花钱打样之前一次性把这些问题查清楚，并产出**能直接按板下单的采购清单**和**中文复刻体检报告**。

## 它到底有什么用

拿真实开源项目 `nrf52840 gps tracker`（作者工程里同时含 v1 与 v2.1 两块 PCB）举例，跑一次 `panelguard`：

| 复刻者关心的问题 | PanelGuard 给出的真实答案 |
|---|---|
| 这个工程能直接照一份 BOM 买料吗？ | **不能**：含 2 块不同版本的 PCB。工具按 `profile.boards` 隔离原理图属性，输出「多板工程·防混料提醒」与跨板同名位号冲突明细（v2.1 的 `C2` 是 10uF/C0805，v1 的 `C2` 是 nRF52840 核心板模块/26 焊盘；v2.1 的 `R5` 是 1MΩ，v1 的 `R5` 是 200kΩ 分压电阻） |
| 每块板要买哪些料？ | 48 个 PCB 元件，工程内属性得 **33 个立创 C 号 (68.8%)**，加上作者 BOM 补充可达 **34 个 (70.8%)**；3 个可按厂商型号检索，12 个需自行选型（天线/TF 卡座/OLED 等非标件） |
| 作者给的 BOM 靠谱吗？ | 按板精确核对后确认：作者 `BOM.csv` **13/13 对应 v1 prototype 板 (100%)**，与 v2.1 的 PCB1 只有 4 个同名位号但器件完全不同；作者 BOM 的描述/型号/选型备注（如「必须选 3.3V 版」「BMP280 不可换 BME280」）已并入采购表与差异清单 |
| 能不能直接按 C 号下单？ | `lcsc_order_list.csv` 已按「板 + 立创编号」合并数量并列出对应位号，例如 PCB1 的 `C15850 × 4`（C1/C2/C7/C10）、v1 的 `C15134 × 1`（U11，来自作者 BOM） |
| 原理图和 PCB 对得上吗？ | 一致性 97.7%，唯一差异 `ANT`（PCB 有、原理图无） |
| 有没有悬空/异常网络？ | `BUSY`/`IRQ`/`RXEN` 单脚网络（与作者 README「未使用/预留」一致）、`$1N427`/`$1N7062` 异常自动网络名 |
| 打样参数是什么？ | 2 块 PCB、各 3 铜层、最小线宽 9.88/10 mil（0.251/0.254 mm）、最小过孔 24/12 mil（0.610/0.305 mm）、叠层材质与厚度，mil/mm 双单位 |
| 现在能下单吗？ | 可复刻性 **76/100 — 需补料/核对后下单**；若存在阻断级 error，评分封顶 59，绝不会给出「可直接复刻下单」 |

产物（全部 CSV 带 UTF-8 BOM，Windows Excel 双击不乱码）：
- `bom_replication.csv` — 分板、分档采购清单，含作者 BOM 描述/型号/C 号/选型备注与异常标记
- `lcsc_order_list.csv` — 按「板 + 立创编号」合并数量的下单清单
- `author_bom_diff.csv` — 作者 BOM 与工程逐位号差异（两边都有 / 仅工程 / 仅作者 BOM）
- `sch_pcb_diff.csv` — 原理图与 PCB 位号差异
- `net_issues.csv` — 单脚网络与异常网络名
- `fabrication_profile.json` — 每块板的层数、走线/过孔统计、最小线宽/过孔（mil 与 mm）、铺铜网络、结构化叠层
- `replication_report.md` + `report.json` — 中文体检报告（含评分构成表、多板提醒与异常明细）与机器可读结果（含生成时间与工程路径）

## 真实工程基准（不是自造样例）

本项目的开发过程**反复被真实工程证伪并重写**，最终全部基于公开真实工程验证：

1. 最初自造 `.eprj3` zip 样例 → 装客户端 4.1.140 后发现 `.eprj3` 是 JSON 索引、源码在父目录；
2. 用旧解析器跑 11 个真实开源工程 → **全部读出 0 个图元**；按真实格式重写；
3. 修好解析后跑旧能力 → 把内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档和多版本原理图误判成"不同的板"，报出 44 个假重复位号、4107 条假飞线；改由 `.eprj3` 索引 `profile` 划分真实设计文档；
4. 只扫 PCB 属性 → 误报「41 个器件信息不足」；合并 `SCH_PAGE` 的 `ATTR` 后避免假警报；
5. 早期基于 FOOTPRINT 模板 PAD 反查 → 误报 `GPS_ANT`/`GPS_BCKP` 为单脚网络；改用 `PAD_NET` 精确关联后 48/48 元件引脚全覆盖，真实单脚网络与作者 README 吻合；
6. **按位号跨板合并原理图属性 → 会直接造出错料 BOM**：v1 的 `C2`（nRF52840 核心板模块）被 v2.1 的 `10uF / C15850` 覆盖，v1 的 `R5`（200kΩ 分压电阻）被 v2.1 的 `1MΩ / C22935` 覆盖，作者 BOM 也被错误地与 v2.1 混算成 29.5%。改为按 `profile.boards` 建立 PCB↔原理图板级绑定后，v1/v2.1 属性完全隔离，作者 BOM 真相浮出水面：**13/13 精确对应 v1 板**；工程内真实 C 号覆盖率为 **33/48 (68.75%)**（此前 37/48 是跨板串味虚高值，已依作者 `BOM.csv` 与 README 证伪并修正真值）。

**基准评测**：`benchmarks/fetch_benchmarks.py` 一键拉取 11 个公开真实 `.eprj3` 工程（1 个真实社区开源项目 + 清平调 9 个真实电路基准 + 1 个示例），`benchmarks/run_benchmark.py` 对照 `benchmarks/ground_truth.json` 中 **64 条人工核验真值**（依据原作者 README、BOM.csv 与源码逐项核对）自动判定：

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

# 运行全部 28 个可运行测试案例
python -m unittest discover -s tests -v
```

依赖仅 Python 3.10+ 标准库；如需安装为全局命令可执行 `python -m pip install -e .`，之后直接运行 `panelguard "<工程>.eprj3" -o out`（若提示找不到命令，把 Python 安装目录下的 `Scripts` 加入 PATH，或始终用 `python -m panelguard.cli`）。
真实基准工程来自公开仓库，评测前先执行 `python benchmarks/fetch_benchmarks.py`（已在本地缓存则跳过）。

### 可运行测试案例与预期结果

| 案例 | 运行命令 | 预期结果 |
|---|---|---|
| 1 · 解析核心 | `python -m unittest tests.test_core -v` | 5 个测试 OK：V3 最终一致性（ticket/client/原子删除）、按 `profile` 区分真实 PCB/SCH_PAGE 与 250 个内嵌库文档、`PAD_NET` 48/48 元件 250 焊盘全覆盖无假重号、按板隔离合并 SCH 属性、异常网络判定 |
| 2 · 真实工程 | `python -m unittest tests.test_real_projects -v` | 6 个测试 OK：GPS Tracker 报告 76/100、工程内 C 号 33/48 (68.75%)、单脚网络 `BUSY/IRQ/RXEN/$1N427/$1N7062` 与作者 README 吻合、纯原理图 20/100 与空 PCB 45/100 诚实低分、11 工程 64/64 真值断言 |
| 3 · 基准评测 | `python benchmarks/run_benchmark.py` | 输出 `11 个真实工程 / 64 条真值断言 / 命中 64 条 / 准确率 1.0000`，并更新 `benchmarks/results.json` |
| 4 · CLI 端到端 | `python -m panelguard.cli "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" -o out` | 打印 `PCB 2 / SCH页 5 / 元件 48`、`能力 5 通过 5`、`可复刻性 76/100 (需补料/核对后下单)`，生成 8 个产物文件 |
| 5 · 使用者场景 | `python -m unittest tests.test_usability -v` | 9 个测试 OK：中文报错与退出码、非法输入不产伪报告、5 个 CSV UTF-8 BOM、作者 BOM 按板对应 13/13、评分构成透明、重跑清理旧产物且不动用户文件、`--help/--doctor` 与包入口 |
| 6 · 多板防错料 | `python -m unittest tests.test_multi_board -v` | 8 个测试 OK：v1/v2.1 同名位号 C2/R5 不串味、作者 BOM 选型备注、按板合并采购清单、多板与模块占位告警、阻断错误评分封顶 59、制造参数 mil/mm 双单位、空值占位符过滤 |

### 演示视频

`demo/panelguard_demo.mp4` 展示真实使用场景、CLI 操作、多板防错料、异常与条件变化处理、64/64 真值评测与全部测试；所有终端画面来自真实运行，原始输出保存在 `demo/demo_run.log`，录制脚本为 `demo/record_demo.py`（可独立复现），视频简介模板见 `demo/DEMO.md`。

## 使用者视角走查：实测发现并修复的问题

以「第一次使用本工具的复刻者」身份按 README 从零走查，实测发现并修复了两轮共 11 类真实问题（配套 `tests/test_usability.py` 9 个 + `tests/test_multi_board.py` 8 个回归测试）：

**第一轮 · 正常使用链路**
| 实测问题 | 修复 |
|---|---|
| 作者 BOM 核对用子串匹配，`C1` 误命中 `C15134`，匹配率虚高为 16/44 (36.4%) | 改为解析 CSV 位号列精确匹配，并按板识别归属 |
| 传入 `README.md` 等非工程文件被静默当成空工程，产出 20/100 与 6 个"报告" | 校验 `.eprj3` JSON 索引结构，非法输入报错并返回退出码 2，不产出伪报告 |
| 工程路径不存在、`-o` 指向已存在文件直接抛 Python Traceback | 中文错误提示，并引导先运行 `benchmarks/fetch_benchmarks.py` |
| `--only bom_readines` 拼错能力名静默跳过，输出 `可复刻性 None/100` | 校验能力名、列出可用能力并返回退出码 2 |
| CSV 无 UTF-8 BOM，Windows Excel 双击中文乱码 | CSV 统一写 `utf-8-sig`，JSON/MD 保持 `utf-8` |
| 重跑同一输出目录时旧产物与新子集结果混杂 | 仅清理本工具生成的已知产物；`report.json` 记录工程名、源路径与生成时间 |
| `report.md` 直接 dump 原始 dict、评分公式不透明、`fabrication_profile.json` 无单位 | 改为中文报告（评分构成表、指标中文名、异常明细表、动态下一步）；制造参数标注 `mil` 与 `mm` |
| 安装后无 `panelguard` 命令、`python3` 在 Windows 常不可用、`filter="data"` 在 Python 3.10/3.11 报错 | 补 `console_scripts` 入口、README 区分 `python`/`python3`、解压兼容降级 |

**第二轮 · 复刻者能不能真的买对料**
| 实测问题 | 修复 |
|---|---|
| **多板工程按位号跨板合并原理图属性**：v1 的 `C2`（nRF52840 核心板模块/26 焊盘）被 v2.1 的 `10uF / C15850` 覆盖，`R5`（200kΩ 分压）被 `1MΩ` 覆盖，照单下单必买错料 | 按 `.eprj3` `profile.boards` 建立 PCB↔原理图板级绑定，属性严格同板合并；输出多板防混料、同名位号冲突与模块占位告警 |
| 作者 BOM 与两块板混算得 29.5%，看起来"不可靠"，实际是 100% 对应 v1 板；作者描述/型号/选型备注完全没用上 | 按板精确核对并自动识别作者 BOM 归属（命中率 <40% 不臆测）；描述、型号、C 号、备注并入采购表，新增 `author_bom_diff.csv` |
| 复刻者需自己按 C 号数数量、分板下单 | 新增 `lcsc_order_list.csv`：按「板 + 立创编号」合并数量并列出对应位号与来源 |
| `None` / `—` 等空值占位符可能被当成真实 C 号 | 统一过滤空值占位符 |
| 存在阻断级 error 时仍可能判 85+「可直接复刻下单」 | 任一 `error` 未解决时评分封顶 59，等级强制「需人工处理后再下单」 |

## 五项能力（可插拔底座）

`Engine` + `BaseCheck`，新增能力只需继承注册，不动解析核心：

| 能力 | 解决什么 |
|---|---|
| `bom_readiness` | 按板隔离合并 SCH/PCB 属性，算真实立创编号/型号覆盖率，输出分板采购清单与按 C 号合并下单清单，按板核对并补充作者 BOM |
| `sch_pcb_consistency` | 原理图↔PCB 位号一致性、同板重号、PCB 有而原理图无、未布板状态 |
| `net_integrity` | 单脚悬空网络、`$` 异常网络名、未连接焊盘统计 |
| `fabrication_profile` | 层数、走线/过孔统计、最小线宽与过孔孔径（mil/mm）、铺铜网络、叠层材质厚度 |
| `replication_report` | 0–100 可复刻性评分（阻断错误封顶 59）、等级判定与中文行动清单 |

## 目录结构

```
panelguard/
  panelguard/eprj3.py              # .eprj3 索引 + V3 日志解析 + 板级关联链装配
  panelguard/model.py              # 与具体字段解耦的统一中间表示
  panelguard/engine.py             # 可插拔能力底座
  panelguard/checks/replication.py # 五项复刻体检能力
  panelguard/report.py / cli.py    # 产物输出与命令行
  benchmarks/                      # 一键拉取脚本、人工核验真值、评测脚本
  tests/                           # 5 解析核心 + 6 真实工程 + 9 使用者场景 + 8 多板防错料 = 28 个测试
  demo/                            # 演示视频、真实运行日志、录制脚本、报名与推送材料
  ACCEPTANCE.md                    # 目标验收表
```

## 适用范围与边界

- 适用于嘉立创 EDA 专业版 V3 文件夹工程（`.eprj3` 索引 + `.epcb2`/`.esch2`/`.epan2`）。
- 解析核心严格遵循官方最终一致性（ticket 大者胜、client 小者胜、原子删除 `||""`）。
- 只做静态工程体检；电气正确性、机械干涉、实时器件库存与报价须以 EDA DRC/ERC 与立创商城为准。
- 作者 BOM 的型号与备注来自原作者文件，仅作选型参考；实际采购以立创商城器件参数为准。

## 参赛信息

- 赛道：工具生态赛道
- 话题：`#嘉立创EDA AI生态热身赛`
- 开源协议：Apache-2.0
