# PanelGuard · 多板制造一致性引擎

> 参赛话题：`#嘉立创EDA AI生态热身赛`（工具生态赛道 · 自选题）

从嘉立创 EDA 专业版 `.eprj3` 真实工程出发，检测并修复**多板混拼 / 量产交付**中的一致性痛点，产出位号全局唯一、可直接提交 JLC SMT 的混合 BOM 与生产数据。以**可插拔能力底座**组织，可持续横向扩展，而非单点检测器。

## 为什么做这个（真实痛点）

立创官方论坛（jlc-bbs）上，多板混拼是高频且至今无成熟工具解决的痛点：

- 手动拼板（`Ctrl+Shift+V`）保留子板位号 → 位号重复（两块板都有 `C1`、`R1`）→ **JLC SMT 备料无法下单**；
- 多块子板使用相同网络名（`GND`、`+3V3`）→ 拼板后产生大量**假飞线**，把真正的 DRC 错误淹没，工程师只能逐块删板做 DRC 再撤销；
- 拼板后差分对命名变成 `D+_$4IFO`、`D-_$4IFO` **无法保存**，DRC 误报线宽；
- 带内电层的板手动拼板后**内电层失效、网络无法继承**；
- EDA 导出的 BOM 价格与 SMT 实际下单价格不一致、相同器件分散多行难以合并。

官方灵感库 23 个方向与扩展广场现有插件均未覆盖「多板混拼 → 可直接下单生产包」这一整条链路，属自选题、不撞车。

## 核心特点

1. **真接入，不造假**：解析符合官方《嘉立创EDA文件格式 V3》的 `.eprj3` 日志源码（zip → 逐行 `外层||内层|` → DOCHEAD 分档 → 最终一致性 ticket 判优 → 原子删除）。字段映射集中在 `eprj3.FIELD_MAP`，装好客户端后可直接对真实工程校准。
2. **平台底座，能力可横向生长**：所有能力以 `BaseCheck` 插件挂载 `Engine`，新增能力只需继承并注册，不动解析核心。
3. **检测 → 修复 → 复验闭环**：不止报错，还能把位号重映射应用回工程，量化展示可下单评分提升。
4. **纯标准库、可离线运行**：核心引擎与样例工程无需安装客户端即可跑通与测试；`adapter_cli.py` 提供可插拔的官方 CLI 适配器。

## 内置能力

| 能力 | 解决什么 | 量化指标 |
|---|---|---|
| `refdes` | 跨板重复位号 → 全局唯一重映射（`C1`→`C1_1`/`C1_2`） | 重复位号数、剩余冲突数 |
| `bom` | 按料号聚合生成 SMT 可下单的混合 BOM | 合并压缩比、缺料号数 |
| `ratlines` | 分离拼板同名网络造成的假飞线，输出真未连接候选 | 假飞线数、降噪率 |
| `diffpair` | 差分对异常命名/不成对、内电层覆盖失效 | 异常命名数、缺内电层板数 |
| `preflight` | 汇总阻断项，输出 SMT 可下单评分 | 可下单评分、阻断项数 |
| `--fix` | 应用位号修复并复验 | 修复前后评分对比 |

## 安装与运行

无需第三方依赖（Python 3.9+）：

```bash
# 探测嘉立创 EDA CLI 环境
python3 -m panelguard.cli --doctor

# 列出全部能力
python3 -m panelguard.cli --list

# 生成一个符合 V3 格式的样例工程并检测
python3 fixtures/make_fixtures.py
python3 -m panelguard.cli fixtures/panel_mixed.eprj3 -o out

# 执行检测→修复→复验闭环
python3 -m panelguard.cli fixtures/panel_mixed.eprj3 --fix -o out_fixed

# 跑全部测试（11 个）
python3 -m unittest discover -s tests -v
```

对真实工程：把 `.eprj3` 路径传给 `project` 参数即可；如需通过官方 CLI 导出，先用 `adapter_cli.detect_cli()` 确认客户端已安装（V4.1.70+）。

## 输出产物

- `refdes_mapping.csv` — 位号全局重映射表
- `merged_bom.csv` — SMT 可下单的混合 BOM
- `fake_ratlines.csv` / `real_unconnected_candidates.csv` — 假飞线与真未连接候选
- `report.json` — 各能力指标与问题清单

## 目标验收与诚实边界

见 [ACCEPTANCE.md](ACCEPTANCE.md)。离线样例按官方 V3 格式规范构造，可完整复现解析与全部能力；**真实 `.eprj3` 的字段映射与 CLI 导出链路需在装好嘉立创 EDA 专业版客户端后用真工程校准**（这是待办项，不伪称已完成）。

## 许可证

Apache-2.0
