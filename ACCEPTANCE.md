# PanelGuard 目标验收表（载流温升求解器主线）

| 编号 | 验收目标 | 验证方式 | 状态 |
|---|---|---|---|
| A1 | 正确解析 `.eprj3` JSON 索引 + V3 日志最终一致性（ticket 大者胜 / client 小者胜 / 原子删除 / keyed NET id） | `tests/test_core.py` 5 个单元测试 | 已通过 |
| A2 | 按 `.eprj3` 的 `profile` 区分真实 PCB/SCH_PAGE 与内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档，按 `profile.boards` 板级隔离 | `test_1_index_distinguishes_design_documents_from_embedded_libs` 等 | 已通过 |
| A3 | 经 `PAD_NET` 精确关联 100% 元件引脚，消除假重复位号与假飞线 | `test_2_padnet_full_pin_coverage_no_fake_duplicates` | 已通过 |
| A4 | 从 `LAYER_PHYS` 解析真实铜厚（GPS v1 实测 1 oz），从 `LINE/VIA/POUR` 提取板级几何 | `test_2_real_board_power_paths`；`solver.copper_oz_from_doc` | 已通过 |
| A5 | 经 CLI `open --headless` + `openDocument` 激活画布 + `getAllPinsByPrimitiveId` 读取真实焊盘板坐标，不自行推算封装旋转 | `tests/test_solver.py::TestCliBridge`：148/148 焊盘、`U1:1/J1:1/M1:2` 精确对应；`probe_board` 工程树就绪轮询 | 已通过 |
| A6 | 调用 EDA 原生 `pcb_Drc.checkDetailed` 取得基线结果（GPS v1：`state=passed, totalCount=0`） | `TestCliBridge.test_cli_pads_and_native_drc` | 已通过 |
| A7 | 最小电阻路径（Dijkstra）+ IPC-2221 逐段温升与反解，定位瓶颈段；电流由用户显式给出，绝不猜测 | `TestThermalSolver.test_1` / `test_2`；`VBAT 1A`（U1:1→J1:1）13 段 9.58 mΩ / 8.81 ℃，`3A` 40.08 ℃、瓶颈 20 mil → 建议 197.0 mil | 已通过 |
| A8 | 同一网络多连续走线分量如实识别，只在同一连续铜内求解，不臆造跨分量连接 | GPS v1 `VBAT` 实测 3 个分量并显式提示；`solve_path` 分量判据 | 已通过 |
| A9 | 静态间距上限估算（对方半宽 + clearance + 余量）与按记录 id 精确写回隔离副本，仅改目标行 `width` | `TestThermalSolver.test_3` / `test_5`；逐字节对比仅 1 行变化 | 已通过 |
| A10 | CLI `format validate` 复验 + 原生 DRC 反馈迭代折减 + 门禁：未过 DRC 禁止标为可直接采用 | `TestThermalSolver.test_4`；真板实测 197mil→19项，31.26mil→4项，迭代至21.2mil仍未收敛并如实报告 | 已通过 |
| A11 | 自包含可视化 HTML：板级 SVG 温升路径图、源/汇/瓶颈标注、逐段明细、热目标 vs 工艺约束、DRC 迭代记录 | `thermal_report.py`；`TestThermalSolver.test_4` 校验报告内容 | 已通过 |
| A12 | 11 个真实工程适配性：5 块有电源走线的板求解成功；4 个纯原理图、空 PCB、走线不连通均诚实拒绝编造 | `solver.py` 11 工程实测（1A：37–169 mΩ、5.8–20.5 ℃）；`BREATH-555` GND 不连通明确报错 | 已通过 |
| A13 | GitHub 公开仓库、中文 README、目标验收表、≥3 个可运行测试案例与连续 Commit | 本地 27+ 连续真实 Commit、48 个 unittest、中文 README 与测试预期表；**公开仓库推送待本人账号执行** | 待本人账号执行 |
| A14 | 演示视频（含 `#嘉立创EDA AI生态热身赛` 话题） | 现有 `demo/panelguard_demo.mp4` 为旧版复刻体检演示（12 章节真实运行）；**主线切换后的新版演示视频待录制与发布** | 待重录 |
| A15 | 赛事页实名报名立项与作品提交 | 文案见 `demo/SUBMISSION.md`；**须本人嘉立创账号完成** | 待本人账号执行 |
| A16 | 新手可发现性：统一主入口 `python -m panelguard` 与探查命令 `python -m panelguard.inspect`，无需先猜板 UUID/网络名 | `tests/test_ai_advisor.py::TestInspect`；BREATH-555 上直接探查并求解出 89 焊盘、70.233 mΩ、5.16 ℃ | 已通过 |
| A17 | 模型解读层与兼容性实测记录：模型只解读确定性证据，输出须过 5 项验收；同一版本同一组 2 样例留厂商/版本/命令/预期结果 | `benchmarks/model_compatibility.json`：`qwen3:8b`、`llama3.1:8b` 均 2/2 通过（2 家厂商），`qwen2.5vl:3b` 1/2 不计入；`tests/test_ai_advisor.py` | 已通过 |

## 诚实边界

- **物理近似**：IPC-2221 为经验公式，未建模多负载并联分流、过孔载流、铜皮散热与热瞬态；建议线宽是保守上界，不等于量产可用值。
- **电流来源**：必须由用户显式给出；工具不会从工程或网络名推断电流。
- **DRC 门禁**：写回副本未通过原生 DRC 时，报告中明确标注「未收敛 / 禁止直接采用」；不把失败包装成通过。
- **CLI 依赖**：焊盘精确校准与原生 DRC 依赖本机嘉立创 EDA 专业版 4.1.140+；无客户端时仍可离线做静态求解，但改用走线端点估计并显式提示。
- **适用范围**：嘉立创 EDA 专业版 V3 文件夹工程（`.eprj3` + `.epcb2`/`.esch2`）；不替代 EDA DRC/ERC、工厂审核与实板热测试。
- **模型解读边界**：模型只把求解器数值整理成中文工程判断，不参与物理计算；确定性验收器能拦截数值矛盾、臆造电流和虚假承诺，但不能保证每句语义都无误（例如基线 DRC 成因仍须结合工程判断）。当前 2 家厂商（Qwen、Meta）通过同一组样例，未虚报其他厂商兼容。
- **旧底座真值**：`benchmarks/ground_truth.json` 的 64/64 属于早期复刻体检底座，仅代表人工核验的 64 条断言，不代表任意工程泛化准确率。
