# 赛事报名立项与提交文案（可直接复制）

#嘉立创EDA AI生态热身赛

> 说明：本文件提供报名立项与作品提交所需的原文案。GitHub 建仓推送、赛事页实名报名、演示视频发布须由参赛者本人账号完成。

## 一、报名立项填写内容

- **参赛赛道**：工具生态赛道
- **项目名称**：PanelGuard · 板级电流场求解与 DRC 约束改版闭环
- **计划接入的全球模型厂商**：阿里巴巴 · 通义千问（Qwen）、Meta（Llama）— 本地 Ollama `qwen3:8b`、`llama3.1:8b` 按同一组样例实测均通过 2/2（详见 `benchmarks/model_compatibility.json`；仅填实际通过的 2 家）

- **项目目标简述**（4 板块完整版，已替换参考框架，可直接粘贴至 2000 字输入框）：

> 1. 场景与痛点：
> 电源与大电流 PCB 改版时，线宽常靠查表或经验确定：按 IPC-2221 算出目标线宽直接加宽，易撞到相邻网络触发原生 DRC Safe Spacing；改完线宽又常忘记重铺铜，导致旧铜皮报假违规；换层过孔附近缺 GND 缝合过孔则回流绕远。现有规则检查插件只回答「有没有违例」，不回答「供电树怎么走、逐段电流与温升几度、重建铺铜后最多能加多宽、缝合过孔打在哪、达不到目标时最大安全电流是多少」。在开源真实工程 Enter-tainer/gps_tracker v1 上，VBAT 3 A 时 30 mil 干线承载全部 3 A、温升 31.34 ℃，按 10 ℃ 需 197.05 mil，直接写回触发 12 项原生 DRC 间距违规。本作品要解决「热目标—工艺间距—铺铜重建—原生 DRC 复验」之间的断层。
>
> 2. 核心功能：
> PanelGuard 是面向嘉立创 EDA 专业版 V3 工程的板级电流场求解与改版闭环工具（工具生态赛道，Python CLI/SDK），以确定性物理求解加原生 DRC 门禁给出可制造改版建议，而非只列违例。能力：① 解析 .eprj3 JSON 索引与 pcb/*.epcb2 V3 日志（ticket/client 最终一致性、按板隔离），从 LAYER_PHYS 读真实铜厚/板厚，从 LINE/VIA/POUR 提取几何；② 经 CLI 读真实焊盘板坐标，按用户显式电流构建多负载最小电阻供电树，电流守恒分配、逐段算电阻/压降/IPC-2221 温升，并建模过孔载流温升，电流绝不猜测；③ 仅改目标行 width 写回完整工程隔离副本，保留原始行尾，先 rebuildAllCopperRegions() 再二分搜索原生 DRC=0 的最大可制造线宽，输出可达温升、最大安全电流与策略清单；④ 按 GND 参考层与真实过孔坐标检出换层回流缺失，给出避障缝合过孔坐标并写回复验；⑤ 本地模型在引擎已验候选策略中输出结构化改版决策，须过策略合法性、数值一致、不臆造电流、未达标诚实标注等确定性验收。未过 DRC 门禁的副本禁止标为可直接采用。
>
> 3. EDA 接入方案：
> 以嘉立创 EDA 专业版 4.1.140 CLI 为唯一真实数据来源：doctor 探测环境；open --headless 打开 .eprj3 后轮询工程树就绪，dmt_EditorControl.openDocument(pcbUuid) 激活画布，pcb_PrimitiveComponent.getAllPinsByPrimitiveId 读取精确位号:引脚与板坐标；pcb_PrimitivePour.rebuildAllCopperRegions() 重建铺铜，pcb_Drc.checkDetailed 取基线与门禁结果；format validate 复验写回源码。不依赖自造样例或预设结果，不修改用户原工程。模型侧经本地 Ollama 接入通义千问 qwen3:8b 与 Meta llama3.1:8b，只做策略选择与工程判断，不参与物理计算；同一版本同一组样例的厂商/版本、预期结果、运行命令与通过记录见 benchmarks/model_compatibility.json。
>
> 4. 预期交付与验证：
> 交付开源 Python CLI/SDK（Apache-2.0）、中文 README、目标验收表 ACCEPTANCE.md、至少 3 个可运行测试案例与连续开发记录；输出自包含 HTML 温升报告与机器可读 run.json。用 11 个公开真实 .eprj3 工程验证：gps_tracker v1 端到端真机闭环（148/148 焊盘校准、基线 DRC passed/0、1 oz 铜厚/62.4 mil 板厚、VBAT 3 A 多负载树从 J1:1 分 3 路各 1 A、瓶颈 30 mil 干线 9.576 mΩ/31.34 ℃、197.05 mil 直写触发 12 项 DRC、二分收敛至 82.85 mil/DRC 0/16.92 ℃、最大安全电流 2.049 A；58 个 GND 缝合过孔、14 个换层过孔，写回 5 个建议缝合过孔后 DRC passed/0）；BREATH-555 直接试用 89 焊盘、6 路均分、50.044 mΩ/1.98 ℃；11 个工程中 4 个纯原理图报「没有 PCB 文档」、4 个仅含空 PCB（0 元件）不编造、rc_filter_demo 无走线报「无走线」，不连通网络报「走线不连通，可能未布线或被分割」，不臆造结果。当前 57 个 unittest 全过，模型兼容性实测 2 家厂商通过（Qwen、Meta）。明确边界：IPC-2221 为保守静态近似，POUR 填充宽度未折算虚假散热收益，不做 SI/EMI 场仿真，不替代 EDA DRC/ERC、热仿真与实板测试，不查询库存与价格。

## 评分说明核对（照赛事页原文）

- 评审为 AI 评审、社区影响力、大众评审、专家评审四维度综合；**具体评分权重、难度分段及专项加分规则在评审前公布**，当前不能断言任何奖项归属。
- 模型兼容性加分仅统计「使用模型且同一作品版本、同一组测试样例实测通过」的厂商，须注明模型名称与版本、测试样例、预期结果及运行命令；工具生态赛道可按需接入。本作品实测：`qwen3:8b`、`llama3.1:8b` 均 2/2 通过，`gemma3:4b` 0/2（温升方向错误与 DRC 幻觉被验收器拦截）、`qwen2.5vl:3b` 1/2 均不计入，故只申报 2 家厂商（阿里巴巴·通义千问、Meta）。其余厂商可用同一脚本 `python benchmarks/model_compatibility.py` 增量验证，未通过不虚报。

## 二、作品提交信息

- **GitHub 仓库**：`https://github.com/<你的用户名>/panelguard`（推送后填写实际链接；推送脚本见 `demo/publish_github.py`）
- **演示视频**：`demo/panelguard_main_demo.mp4` 已录制完成（112 秒图形动画版，1280×720，9 章节真实数据与动画演示）；**发布到 B 站/视频号/抖音等平台须由本人账号完成**，发布话题或简介须完整保留 `#嘉立创EDA AI生态热身赛`。现有 `demo/panelguard_demo.mp4` 为早期复刻体检底座演示，仅作开发过程记录，不作为主线功能演示。
- **验收表**：`ACCEPTANCE.md`（A1–A18，含诚实边界）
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
3. **发布主线演示视频**：`demo/panelguard_main_demo.mp4` 已按主线录制完成并逐章抽帧复验；本人上传至 B 站/视频号/抖音等平台，标题或简介完整保留 `#嘉立创EDA AI生态热身赛`，回填作品链接。
4. **提交作品**：审核通过后在赛事页提交 GitHub 仓库链接与演示视频链接，确认 README 与视频简介均保留 `#嘉立创EDA AI生态热身赛`。

## 四、复现验证（评委可按此逐条核对）

```bash
python3 benchmarks/fetch_benchmarks.py
python3 -m unittest discover -s tests -v
python3 -m panelguard.inspect "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3"
python3 -m panelguard "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" --board 6c5a30410389ff37 --net VBAT --amps 3 --source J1:1 --out solver_out
python3 -m panelguard.return_path "benchmarks/data/gps_tracker/hardware/pcb/nrf52840 gps tracker/nrf52840 gps tracker.eprj3" --board 6c5a30410389ff37 --out solver_out
python3 -m panelguard.ai_advisor solver_out/run.json --model qwen3:8b
python3 benchmarks/model_compatibility.py --check-only   # 本机无 Ollama 时可只校验样例与验收器
```
