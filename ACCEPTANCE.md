# PanelGuard 目标验收表

| 编号 | 验收目标 | 验证方式 | 状态 |
|---|---|---|---|
| A1 | 正确解析 V3 日志式 `.eprj3` 文件夹工程（DOCHEAD 分档、ticket 大者胜／client 小者胜、原子删除、ATTR Designator、keyed NET id） | `TestV3Parser` 5 个测试 | 已通过 |
| A2 | 检测跨板重复位号并生成全局唯一重映射，剩余冲突为 0 | `test_refdes_detects_duplicates_and_remaps_to_zero` | 已通过 |
| A3 | 按料号聚合生成混合 BOM，标出缺立创编号项 | `test_bom_merges_and_flags_missing_part` | 已通过 |
| A4 | 分离拼板假飞线，输出真未连接候选与降噪率 | `test_ratlines_denoise` | 已通过 |
| A5 | 检测差分对异常命名/不成对与内电层覆盖失效 | `test_diffpair_and_inner_plane_conflicts` | 已通过 |
| A6 | 汇总阻断项并输出可下单评分 | `test_preflight_blocks` | 已通过 |
| A7 | 检测→修复→复验闭环，评分提升且位号冲突清零 | `test_fix_resolves_refdes_and_raises_score`（44→72） | 已通过 |
| A8 | 干净工程全能力通过、判定可下单 | `test_clean_project_passes_all` | 已通过 |
| A9 | CLI 端到端与 `--doctor/--list/--fix` | 命令行实测 | 已通过 |
| A10 | ≥3 个可运行测试案例 | 13 个 unittest 全部通过 | 已通过 |
| A11 | 客户端真实格式校准 | 嘉立创 EDA 专业版 4.1.140：`lceda-pro doctor` ok；`lceda-pro format validate` 校验 4 份源码 0 error / 0 warning；`lceda-pro open` 成功加载 `.eprj3` 文件夹工程 | 已通过 |
| A12 | 演示视频（含 `#嘉立创EDA AI生态热身赛` 话题） | 录制 CLI 检测→修复→复验过程 | 待办 |
| A13 | 用户自有真实设计项目的业务校准 | 在用户自己画的多板工程上核对差异并微调 `FIELD_MAP` | 待办 |

## 诚实边界

- 样例工程已通过官方 `format validate` 与客户端 `open` 加载验证，但仍是**构造的验证工程**，不是用户自己设计的真实产品板；A13 完成前不宣称覆盖所有真实工程变体。
- `ratlines` 为基于网表+走线的静态近似，不替代编辑器 DRC 的几何连通判定；真机可用 CLI 导出的实际飞线清单交叉验证。
- 真实工程字段命名在不同 V3.x 版本有差异，集中在 `eprj3.FIELD_MAP`，后续校准只改映射表、不动解析核心。
