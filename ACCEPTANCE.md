# PanelGuard 目标验收表

| 编号 | 验收目标 | 验证方式 | 状态 |
|---|---|---|---|
| A1 | 正确解析 V3 日志式 `.eprj3`（DOCHEAD 分档、最终一致性判优、原子删除） | `TestV3Parser` 3 个测试 | 已通过 |
| A2 | 检测跨板重复位号并生成全局唯一重映射，剩余冲突为 0 | `test_refdes_detects_duplicates_and_remaps_to_zero` | 已通过 |
| A3 | 按料号聚合生成混合 BOM，标出缺立创编号项 | `test_bom_merges_and_flags_missing_part` | 已通过 |
| A4 | 分离拼板假飞线，输出真未连接候选与降噪率 | `test_ratlines_denoise` | 已通过 |
| A5 | 检测差分对异常命名/不成对与内电层覆盖失效 | `test_diffpair_and_inner_plane_conflicts` | 已通过 |
| A6 | 汇总阻断项并输出可下单评分 | `test_preflight_blocks` | 已通过 |
| A7 | 检测→修复→复验闭环，评分提升且位号冲突清零 | `test_fix_resolves_refdes_and_raises_score`（44→72） | 已通过 |
| A8 | 干净工程全能力通过、判定可下单 | `test_clean_project_passes_all` | 已通过 |
| A9 | CLI 端到端与 `--doctor/--list/--fix` | 命令行实测 | 已通过 |
| A10 | ≥3 个可运行测试案例 | 11 个 unittest 全部通过 | 已通过 |
| A11 | 真实 `.eprj3` 字段映射与 CLI 导出校准 | 需在装好嘉立创 EDA 专业版 V4.1.70+ 后，用真实多板工程校准 `FIELD_MAP` 与 `adapter_cli` | 待办（需客户端） |
| A12 | 演示视频（含 `#嘉立创EDA AI生态热身赛` 话题） | 录制 CLI 检测→修复→复验过程 | 待办 |

## 诚实边界

- 样例工程严格按官方 V3 日志格式构造，用于验证解析与全部能力；**不等于**真实 EDA 导出的每一个字段都已核对。
- `ratlines` 为基于网表+走线的静态近似，不替代编辑器 DRC 的几何连通判定；真机可用 CLI 导出的实际飞线清单交叉验证。
- 真实工程字段命名在不同 V3.x 版本有差异，集中在 `eprj3.FIELD_MAP`，真机校准时只改映射表、不动解析核心。
