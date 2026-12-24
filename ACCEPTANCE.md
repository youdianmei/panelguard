# PanelGuard 目标验收表（电流场求解与 DRC 约束改版闭环）

| 编号 | 验收目标 | 验证方式 | 状态 |
|---|---|---|---|
| A1 | 正确解析 `.eprj3` JSON 索引 + V3 日志最终一致性（ticket 大者胜 / client 小者胜 / 原子删除 / keyed NET id） | `tests/test_core.py` 5 个单元测试 | 已通过 |
| A2 | 按 `.eprj3` 的 `profile` 区分真实 PCB/SCH_PAGE 与内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档，按 `profile.boards` 板级隔离 | `test_1_index_distinguishes_design_documents_from_embedded_libs` 等 | 已通过 |
| A3 | 经 `PAD_NET` 精确关联 100% 元件引脚，消除假重复位号与假飞线 | `test_2_padnet_full_pin_coverage_no_fake_duplicates` | 已通过 |
| A4 | 从 `LAYER_PHYS` 解析真实铜厚（GPS v1 实测 1 oz）与板厚（62.4 mil），从 `LINE/VIA/POUR` 提取板级几何 | `test_2_real_board_power_paths`；`physics.board_thickness_mil`；`test_1_layer_phys_and_pour_metadata` | 已通过 |
| A5 | 经 CLI `open --headless` + 工程树就绪轮询 + `openDocument` + `getAllPinsByPrimitiveId` 读取真实焊盘板坐标，不自行推算封装旋转 | `TestCliBridge`：148/148 焊盘、`U1:1/J1:1/M1:2` 精确对应 | 已通过 |
| A6 | 调用 EDA 原生 `pcb_Drc.checkDetailed` 取得基线结果（GPS v1：`state=passed, totalCount=0`） | `TestCliBridge.test_cli_pads_and_native_drc` | 已通过 |
| A7 | 多负载最小电阻供电树 + 电流守恒分配 + 过孔孔壁电阻（ρL/πdt）与 IPC-2221 等效截面温升；总电流由用户显式给出，负载默认均分或 `--load-map` 显式给定 | `TestRealBoardPhysics.test_2_multi_load_tree_distribution`；GPS v1 `VBAT 3A`：`J1:1` → 3 负载各 1 A，瓶颈 30 mil 干线 3 A、9.576 mΩ、31.34 ℃ | 已通过 |
| A8 | 同一网络多连续走线分量如实识别，只在同一连续铜内求解，不臆造跨分量连接 | GPS v1 `VBAT` 实测 3 个分量并显式提示；`solve_path` 分量判据 | 已通过 |
| A9 | 按记录 id 精确写回隔离副本，**保留原始行尾与末尾换行状态**（实测避免 EDA 误报 2 项 L2 `No Connection`） | `TestPhysicsFormulas.test_patch_widths_preserves_exact_eol`；`TestThermalSolver.test_3` 逐字节对比仅 1 行变化 | 已通过 |
| A10 | **重建铺铜 + 二分搜索「原生 DRC = 0」最大可制造线宽** + `format validate` 复验；未达标给出 0-DRC 最大安全电流与基于真实阻挡对象的改版方向 | `remediation.adaptive_widen`；GPS v1 真板：197.05 mil → 12 项违规，二分 9 次收敛至 **82.85 mil / DRC 0**、16.92 ℃、最大安全电流 **2.049 A** | 已通过 |
| A11 | 换层回流连续性分析与缝合过孔坐标建议：从 POUR 元信息识别 GND 参考层，按真实过孔坐标判缺失并避障给坐标，插入已有 VIA 之间写回过原生 DRC | `test_3_return_path_analysis_and_writeback_shape`、`test_4_real_drc_gate_for_stitching_vias`；GPS v1：58 GND 过孔 / 14 换层过孔，写回 5 个缝合过孔后 DRC `passed / 0` | 已通过 |
| A12 | 自包含可视化 HTML：板级 SVG 温升图、逐段电流/压降/温升、多负载树、过孔载流、铺铜/回流分析、改版策略清单与 DRC 二分收敛记录 | `thermal_report.py`；`TestThermalSolver.test_4` 校验报告内容 | 已通过 |
| A13 | 11 个真实工程适配性：3 块含真实 PCB 元件与走线的板中 2 块完成多负载求解、1 块无走线诚实拒绝；4 个纯原理图与 4 个空 PCB（0 元件）均不编造 | `solver.py` 11 工程实测；`BREATH-555` VBUS 0.5 A 多负载树 6 路、50.044 mΩ / 1.98 ℃；GND 不连通明确报错 | 已通过 |
| A14 | 新手可发现性：统一主入口 `python -m panelguard`、探查命令 `python -m panelguard.inspect` 与回流命令 `python -m panelguard.return_path` | `TestInspect`；BREATH-555 上直接探查并求解出 89 焊盘 | 已通过 |
| A15 | **模型驱动策略决策**与兼容性实测：模型在引擎已验候选策略中输出结构化 JSON，确定性验收器检查策略合法性、数值一致、不臆造电流、未达标诚实标注；同一版本同一组 2 样例留厂商/版本/命令/预期结果 | `benchmarks/model_compatibility.json`：`qwen3:8b`、`llama3.1:8b` 均 2/2 通过（2 家厂商）；`gemma3:4b` 0/2（温升方向与 DRC 结论矛盾）被拦截、`qwen2.5vl:3b` 1/2 不计入；`tests/test_ai_advisor.py` | 已通过 |
| A16 | GitHub 公开仓库、中文 README、目标验收表、≥3 个可运行测试案例与连续 Commit | 本地 30+ 连续真实 Commit、**57 个 unittest**、中文 README 与测试预期表；**公开仓库推送待本人账号执行** | 待本人账号执行 |
| A17 | 演示视频（含 `#嘉立创EDA AI生态热身赛` 话题） | `demo/panelguard_main_demo.mp4`：112 秒 1280×720 图形动画版，9 章节（真实板级图推进、电流粒子流、温升条形、9 次二分 DRC 收敛、缝合过孔闭合、模型决策验收、真实 HTML 报告截图），由 `demo/record_visual_demo.py` 从 `demo/main_evidence/` 与 `solver_out/` 真实产物生成并逐章抽帧复验；**平台发布待本人账号执行** | 已成片，待发布 |
| A18 | 赛事页实名报名立项与作品提交 | 文案见 `demo/SUBMISSION.md`；**须本人嘉立创账号完成** | 待本人账号执行 |

## 诚实边界

- **物理近似**：IPC-2221 为保守经验公式；多负载默认均分（可用 `--load-map` 指定真实分配）；过孔按典型 1 mil 镀铜壁与 LAYER_PHYS 板厚估算；POUR 实际填充宽度需 EDA 重算，仅做元信息统计与保守提示，**不折算虚假铜皮散热收益**；不做热瞬态、阻抗或 EMI 场仿真。
- **回流判据**：以「非 GND 换层过孔 25 mil 内是否有 GND 缝合过孔」为工程判据，给出避障坐标并以原生 DRC 门禁复验；不判定参考平面被走线割裂，不等同于 SI/EMI 达标。
- **电流来源**：必须由用户显式给出；工具不会从工程或网络名推断电流。
- **DRC 门禁**：仅重建铺铜后原生 DRC = 0 的隔离副本标为「可采用」；未达标时明确给出降流上限与改布局方向，不隐藏、不粉饰。
- **CLI 依赖**：焊盘精确校准、铺铜重建与原生 DRC 依赖本机嘉立创 EDA 专业版 4.1.140+；无客户端时仍可离线做静态求解，但改用走线端点估计并显式提示。
- **适用范围**：嘉立创 EDA 专业版 V3 文件夹工程（`.eprj3` + `.epcb2`/`.esch2`）；不替代 EDA DRC/ERC、工厂审核与实板热测试。
- **模型边界**：模型只做策略选择与工程判断，不参与物理计算；确定性验收器能拦截数值矛盾、臆造电流、非法策略与虚假承诺（实测已拦截 `gemma3:4b` 的温升方向错误与 DRC 幻觉），但不能保证每句语义都无误。当前 2 家厂商（Qwen、Meta）通过同一组样例，未虚报其他厂商兼容。
- **旧底座真值**：`benchmarks/ground_truth.json` 的 64/64 属于早期复刻体检底座，仅代表人工核验的 64 条断言，不代表任意工程泛化准确率。
