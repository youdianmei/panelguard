# 赛事报名立项与提交文案（可直接复制）

#嘉立创EDA AI生态热身赛

> 说明：本文件提供报名立项与作品提交所需的原文案。GitHub 建仓推送、赛事页实名报名、演示视频发布须由参赛者本人账号完成。

## 一、报名立项填写内容

- **参赛赛道**：工具生态赛道
- **项目名称**：PanelGuard · 板级载流温升与工艺约束快速求解器
- **计划接入的全球模型厂商**：阿里巴巴 · 通义千问（Qwen）、Meta（Llama）— 本地 Ollama `qwen3:8b`、`llama3.1:8b` 均按同一组样例实测通过 2/2（详见 `benchmarks/model_compatibility.json`；仅填实际通过的 2 家）

- **项目目标简述**（4 板块完整版，已替换参考框架，可直接粘贴至 2000 字输入框）：

> 1. 场景与痛点：
> 在电源与大电流 PCB 的改版环节，线宽通常靠查表或经验确定：按 IPC-2221 算出目标线宽后直接加宽，很容易撞到相邻网络导致原生 DRC 报 Safe Spacing；反过来为过 DRC 保守不加宽，电源路径在 2–3 A 下又可能发烫。现有规则检查插件只回答「有没有违例」，不回答「这条供电从哪个焊盘到哪个焊盘、逐段温升几度、瓶颈在哪一段、最多能加到多宽、加完会不会触发 DRC」。在开源真实工程 Enter-tainer/gps_tracker v1 上实测：VBAT 3 A 时瓶颈段仅 20 mil，按 10 ℃ 目标需 197.0 mil，直接加宽会立刻触发 19 项原生 DRC 间距违规。本作品要解决的就是「热目标—工艺间距—EDA 原生复验」之间的断层。
>
> 2. 核心功能：
> PanelGuard 是面向嘉立创 EDA 专业版 V3 工程的板级载流温升与工艺约束求解器（工具生态赛道，Python CLI/SDK）。与「检查/验收/审计」类工具的差异是：以确定性物理近似求解加原生 DRC 反馈闭环给出可制造改版建议，而不是只列违例。关键能力：① 解析 .eprj3 JSON 索引与 pcb/*.epcb2 的 V3 日志（ticket/client 最终一致性、按板隔离），从 LAYER_PHYS 读取真实铜厚，从 LINE/VIA 提取走线几何、过孔与网络；② 经 CLI 读取真实焊盘板坐标（不自行推算封装旋转），按用户显式输入的电流构建最小电阻供电路径，Dijkstra 求解 + IPC-2221 逐段温升与瓶颈定位，反解压到目标温升所需线宽，电流绝不猜测；③ 按同层异网铜几何间距估算可制造上限，仅改目标行 width 写回完整工程隔离副本；④ 调用 format validate 与原生 pcb_Drc.checkDetailed 复验，按违规量迭代折减，输出「热力学建议线宽 / 可制造线宽 / 对应温升」及自包含 HTML（板级 SVG 温升图、逐段明细、DRC 迭代记录）；⑤ 提供探查命令先列出板/网络/焊盘，降低新手门槛，并接入本地 Qwen3 模型把已核验数值解读为中文工程判断（模型不做物理计算，输出须过数值一致、不臆造电流、未收敛诚实标注等 5 项确定性验收）。DRC 未收敛时明确标注禁止直接采用，不把失败包装成可用结论。
>
> 3. EDA 接入方案：
> 以嘉立创 EDA 专业版 4.1.140 CLI 为唯一真实数据来源：doctor 探测环境；open --headless 打开 .eprj3 后轮询工程树就绪，用 dmt_EditorControl.openDocument(pcbUuid) 激活 PCB 画布，经 pcb_PrimitiveComponent.getAllPinsByPrimitiveId 读取精确位号:引脚、板坐标与网络；用 pcb_Drc.checkDetailed 取得基线 DRC；写回隔离副本后再经 format validate 与原生 DRC 复验形成反馈闭环。不依赖自造样例或预设结果，不修改用户原工程。模型侧经本地 Ollama 接入通义千问 qwen3:8b，仅对求解器已核验证据做工程解读，不参与电流、电阻、温升与 DRC 的计算；同一作品版本与同一组真实样例的厂商/版本、预期结果、运行命令与通过记录见 benchmarks/model_compatibility.json。
>
> 4. 预期交付与验证：
> 交付开源 Python CLI/SDK（Apache-2.0）、中文 README、目标验收表 ACCEPTANCE.md、至少 3 个可运行测试案例与连续开发记录；输出自包含 HTML 温升报告与机器可读 run.json。拟用 11 个公开真实 .eprj3 工程验证：其中 Enter-tainer/gps_tracker v1 做端到端真机闭环（148/148 焊盘校准、基线 DRC passed/0、VBAT 1 A 为 13 段 9.58 mΩ/8.81 ℃、3 A 为 40.08 ℃ 且瓶颈 20 mil→197.0 mil 热力学建议直写触发 19 项 DRC 违规，间距约束与 DRC 迭代折减至 21.2 mil 仍未收敛并如实报告）；BREATH-555 直接试用读出 89 焊盘、70.233 mΩ/5.16 ℃；其余 5 块有电源走线板求解成功，纯原理图/空 PCB/不连通网络诚实拒绝编造。当前 48 个 unittest 全过；模型兼容性实测 2 家厂商通过（Qwen、Meta）。明确边界：IPC-2221 为保守静态近似，不替代 EDA DRC/ERC、热仿真与实板测试，不查询库存与价格。

## 评分说明核对（照赛事页原文）

- 评审为 AI 评审、社区影响力、大众评审、专家评审四维度综合；**具体评分权重、难度分段及专项加分规则在评审前公布**，当前不能断言任何奖项归属。
- 模型兼容性加分仅统计「使用模型且同一作品版本、同一组测试样例实测通过」的厂商，须注明模型名称与版本、测试样例、预期结果及运行命令；工具生态赛道可按需接入。本作品实测：`qwen3:8b`、`llama3.1:8b` 均 2/2 通过，`qwen2.5vl:3b` 1/2 不计入，故只申报 2 家厂商（阿里巴巴·通义千问、Meta）。其余厂商待本地模型下载完成后用同一脚本 `python benchmarks/model_compatibility.py` 增量验证，未通过不虚报。

## 二、作品提交信息

- **GitHub 仓库**：`https://github.com/<你的用户名>/panelguard`（推送后填写实际链接；推送脚本见 `demo/publish_github.py`）
- **演示视频**：待按主线重录并发布到 B 站/视频号/抖音等平台（发布话题或简介须完整保留 `#嘉立创EDA AI生态热身赛`）。现有 `demo/panelguard_demo.mp4` 为早期复刻体检底座演示，仅作开发过程记录，不作为主线功能演示。
- **验收表**：`ACCEPTANCE.md`（A1–A17，含诚实边界）
- **复现命令**：见 `README.md` 与下文

## 三、本人操作步骤

1. **GitHub 公开仓库与推送**（本机未登录 GitHub，需本人凭据）：
   ```bash
   cd "E:/work buddy/2026-12-24-11-22-22/panelguard"
   git branch -M main
   git remote add origin https://github.com/<你的用户名>/panelguard.git
   git push -u origin main
   ```
   或 `python3 demo/publish_github.py --user <你的用户名> --token <PAT>`。保留全部连续真实 Commit，不做 squash 或改写。
2. **赛事报名立项**：本人登录嘉立创账号，打开 <https://oshwhub.com/activities/ai-hardware-tool-ecosystem> →【报名立项】→ 选「工具生态赛道」→ 粘贴上方项目名称与项目目标 → 按提示扫码进群 → 等待审核。
3. **重录并发布主线演示视频**：展示探查命令、CLI 焊盘校准、VBAT 3A 求解、197 mil 建议直写触发 19 项 DRC 违规、间距约束与 DRC 迭代折减、未收敛的诚实结论、本地 Qwen3 解读与验收、HTML 报告与 48 个测试；发布时保留统一参赛话题。
4. **提交作品**：审核通过后在赛事页提交 GitHub 仓库链接与演示视频链接，确认 README 与视频简介均保留 `#嘉立创EDA AI生态热身赛`。

## 四、复现验证（评委可按此逐条核对）

```bash
python3 benchmarks/fetch_benchmarks.py
python3 -m unittest discover -s tests -v
python3 -m panelguard.inspect "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3"
python3 -m panelguard "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" --board 6c5a30410389ff37 --net VBAT --amps 3 --out solver_out
python3 -m panelguard.ai_advisor solver_out/run.json --model qwen3:8b
python3 benchmarks/model_compatibility.py --check-only   # 本机无 Ollama 时可只校验样例与验收器
```
