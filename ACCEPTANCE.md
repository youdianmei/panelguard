# PanelGuard 目标验收表（真实工程基准版）

| 编号 | 验收目标 | 验证方式 | 状态 |
|---|---|---|---|
| A1 | 正确解析 V3 日志与最终一致性（ticket 大者胜/client 小者胜/原子删除/keyed NET id） | `tests/test_core.py` 5 个单元测试 | 已通过 |
| A2 | 按 `.eprj3` 索引 profile 区分真实 PCB/SCH_PAGE 与内嵌 SYMBOL/FOOTPRINT/DEVICE 库文档 | `test_1_index_distinguishes_design_docs_from_embedded_libs`（2 PCB / 5 SCH_PAGE，250 个库文档不误判） | 已通过 |
| A3 | 经 `PAD_NET` 精确关联 100% 元件引脚，消除旧版 44 个假重复位号、4107 条假飞线 | `test_2_padnet_full_pin_coverage_no_fake_duplicates`（48/48 元件、250 焊盘、0 假重号） | 已通过 |
| A4 | 按板隔离合并 SCH/PCB 属性后给出真实 BOM 可采购性，并按板核对作者 `BOM.csv` | `test_3_sch_attr_merge_board_isolated_lcsc_coverage`（33/48 C 号 68.75%，含作者 BOM 34/48；12 个需自行选型；作者 BOM 13/13 对应 v1 板） | 已通过 |
| A5 | 检出单脚悬空网络与异常命名，与作者 README 逐项吻合 | `test_4_real_net_issues_match_author_readme`（BUSY/IRQ/RXEN、$1N427/$1N7062） | 已通过 |
| A6 | 对纯原理图 / 空 PCB 工程诚实给出低分，不虚报可下单 | `test_5_unrouted_and_empty_pcb_projects_scored_honestly`（20 / 45 分） | 已通过 |
| A7 | 提取制造参数（层数/最小线宽/过孔/叠层/铺铜） | `fabrication_profile.json` 真实工程核对；铜层数按实际有走线/铺铜的层 ID 统计，`test_4_copper_layers_match_author_readme` 验证两板均为 2 层、与作者 README 一致 | 已通过 |
| A8 | 11 个真实开源工程、64 条人工核验真值基准评测 | `test_6_full_ground_truth_benchmark` / `benchmarks/run_benchmark.py`（64/64） | 已通过 |
| A9 | CLI 端到端（检测 + 9 类产物 + `--doctor/--list`） | 命令行对真实工程实测，含《复刻指南.html》 | 已通过 |
| A10 | ≥3 个可运行测试案例 | 35 个 unittest 全部通过（5 核心 + 6 真实工程 + 9 使用者场景 + 8 多板防错料 + 7 适配性回归） | 已通过 |
| A11 | 基准一键复现 | `benchmarks/fetch_benchmarks.py` 从公开 GitHub 拉取 11 个真实 `.eprj3` 工程，兼容 Python 3.10+ | 已通过 |
| A12 | 演示视频（含 `#嘉立创EDA AI生态热身赛` 话题） | `demo/panelguard_demo.mp4`（117.7 秒，12 章节，真实运行录制）：使用场景 → CLI 探测 → 新手一键入口与《复刻指南.html》→ 真实工程体检 → 多板防错料与按板采购 → 条件变化/异常处理 → 使用者误操作与中文报错 → 64/64 真值 → 11 工程适配性回归 → 35 个测试 → 边界与复现；全部终端画面来自真实运行，日志见 `demo/demo_run.log`，录制脚本 `demo/record_demo.py` | 已通过 |
| A13 | GitHub 公开仓库推送与赛事页报名立项 | 连续真实 commit、中文 README、目标验收表、测试案例与视频简介 `demo/SUBMISSION.md` 已就绪；一键建仓推送脚本 `demo/publish_github.py` 已备妥。因本机无 GitHub/嘉立创账号登录态，须由参赛者本人账号完成推送与实名报名 | 待本人账号执行 |
| A14 | 使用者视角走查与实测优化 | `tests/test_usability.py` 9 个 + `tests/test_multi_board.py` 8 个回归测试：修复作者 BOM 子串误判、中文报错与退出码、Excel CSV 编码、评分构成透明、输出目录清理与包入口；**按板隔离属性杜绝 v1/v2.1 同名位号错料、作者 BOM 按板归属与补料、按 C 号合并下单候选表、阻断错误评分封顶 59、制造参数 mil/mm 双单位** | 已通过 |
| A15 | 零基础新手一键入口与适配性 | `一键体检.bat` / `start_here.sh` / `quickstart.py` 自动递归定位工程并打开《复刻指南.html》；指南含选板依据、完整采购表、缺料找法、打样照抄表、作者原文避坑与术语词典；`tests/test_adaptability.py` 7 个测试覆盖 11 个真实工程：不崩、不串工程文档、不误导「可直接下单」、无 PCB/无器件诚实拒绝编造 BOM、全无 C 号工程明确全需选型 | 已通过 |

## 诚实边界

- **64/64 仅代表本次人工核验的真值断言**，不等于任意工程泛化的 100% 准确率；不同 V3.x 版本或特殊自制封装仍可能有字段变体，集中在 `eprj3.FIELD_MAP` 校准。
- 本工具是**静态工程体检**，只回答「能不能买齐料、SCH/PCB 对不对得上、网络有没有断、制造参数是什么」，**不替代**嘉立创 EDA 的 DRC/ERC 与工厂审核。
- 不查询立创商城实时库存与价格；「候选 C 号」表示工程或作者 BOM 历史记录过立创编号，可能停产、涨价或封装不符，实际供货以商城为准。
- 0–100 分数只衡量工程信息完整度，不是能否下单的通行证；新手应先看 `复刻指南.html` 中「还没确定型号 / 没有 C 号」的项数。
- 多板工程已按 `.eprj3` 的 `profile.boards` 严格隔离属性与作者 BOM；同名位号在不同板可能对应不同器件，复刻者仍须按板分别采购与焊接。
- 真值与基准工程均来自公开仓库，已在 `benchmarks/ground_truth.json` 中标注来源与逐条证据，可独立复核。
