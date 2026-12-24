# PanelGuard · 开源硬件复刻体检引擎｜演示视频简介

#嘉立创EDA AI生态热身赛

> 让每一份开源硬件设计，都真正复刻得成。

**赛道**：工具生态赛道　|　**仓库**：https://github.com/（待绑定公开仓库）　|　**协议**：Apache-2.0

## 视频内容（所有终端画面均为真实运行输出）

1. **使用场景**：立创开源广场（OSHWHub）复刻者下单前，查清「能不能买齐料、SCH/PCB 对不对得上、网络有没有断、制造参数是什么」。
2. **真实工程体检**：对 `Enter-tainer/gps_tracker` 的真实 `.eprj3` 工程运行 `panelguard`，48 个元件中 37 个有立创 C 号（77.1%）、2 个可按型号检索、9 个需自行选型；与作者 `BOM.csv` 按位号列精确核对匹配率 29.5%（13/44）；检出 `ANT` 位号差异、`BUSY/IRQ/RXEN` 单脚网络与 `$1N427/$1N7062` 异常网络名；可复刻性 79/100，生成 6 个产物文件。
3. **条件变化与异常处理**：纯原理图工程诚实给出 20/100，`BREATH-555` 因无立创编号/型号给出 60/100，并逐条列出 `net_issues.csv` 与 `sch_pcb_diff.csv` 明细，不虚报「可直接下单」。
4. **使用者视角走查**：路径不存在、非工程文件、能力名拼错等真实误操作均给出中文提示与退出码 2，不产出伪报告；实测修复作者 BOM 子串误判（36.4%→29.5%）、Excel 中文 CSV 编码、评分构成透明等 8 类问题。
5. **可核验结果与复现**：11 个公开真实工程、64 条人工核验真值基准评测 64/64；19 个 unittest 全部通过（含 8 个使用者场景回归测试）；原始运行日志见 `demo/demo_run.log`，录制脚本 `demo/record_demo.py` 可独立复现。

## 诚实边界

- 64/64 仅代表本次人工核验的 64 条真值断言，不等于任意工程泛化准确率。
- 本工具是静态工程体检，不替代嘉立创 EDA 的 DRC/ERC 与工厂审核，也不查询立创商城实时库存与价格。

## 复现命令

```bash
python3 benchmarks/fetch_benchmarks.py
python3 -m unittest discover -s tests -v
python3 benchmarks/run_benchmark.py
python3 -m panelguard.cli "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" -o out
```
