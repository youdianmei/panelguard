"""把求解器的确定性证据与 DRC 验过的候选策略交给模型做改版决策，并做确定性验收。

设计原则（模型驱动 + 确定性验算）：
- 物理数值、候选策略与 DRC 门禁结果全部来自 solver/physics/remediation 的真实计算；
- 模型在候选策略中做工程决策并给出结构化理由与下一步动作；
- 任何与证据矛盾、臆造电流、选择不存在的策略、把未达标副本说成可直接采用的输出，
  一律判为不通过；引擎只执行经确定性验收通过的策略。

用法：
    python -m panelguard.ai_advisor solver_out/run.json --model qwen3:8b
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Dict, List, Optional

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3:8b"
FORBIDDEN_CLAIMS = ("可直接下单", "100% 准确", "保证不会", "肯定安全", "量产可用")
ACTIONS = ("改布局", "布局", "并联", "铺铜", "过孔", "降流", "降低电流", "换层", "缩短", "加宽", "无需改")
NON_CONVERGED_REQUIRED = ("未收敛", "禁止直接采用", "不能直接采用", "不可直接采用",
                          "收敛：False", "收敛:False", "收敛为 False", "converged: false", "未通过 DRC")


def build_prompt(payload: Dict, extra_docs: str = "") -> str:
    """只把已核验的确定性证据写进提示词，不喂未经核对的猜测。"""
    b = payload.get("bottleneck") or {}
    wb = payload.get("writeback") or {}
    drc = payload.get("cli_drc") or {}
    facts = [
        f"工程板：{payload.get('board')}，网络：{payload.get('net')}，用户显式给定电流：{payload.get('amps')} A",
        f"路径：{payload.get('source')} → {payload.get('sink')}，"
        f"总电阻 {payload.get('total_resistance_mohm')} mΩ，最高温升 {payload.get('max_delta_t_c')} ℃，"
        f"目标温升 {payload.get('target_delta_t_c')} ℃",
        f"铜厚 {payload.get('copper_oz')} oz（{'假设值' if payload.get('copper_oz_assumed') else 'LAYER_PHYS 实测'}）",
        f"瓶颈段：第 {b.get('line_no')} 行，{b.get('width_mil')} mil @ L{b.get('layer')}，"
        f"该段温升 {b.get('delta_t_c')} ℃，IPC-2221 建议 {b.get('recommended_width_mil')} mil",
        f"EDA 原生 DRC 基线：{drc.get('state')}，违规数 {drc.get('totalCount')}",
    ]
    if wb:
        facts.append(
            f"写回隔离副本：热力学建议 {wb.get('thermal_width_mil')} mil，"
            f"静态间距上限 {wb.get('static_spacing_limit_mil')} mil，"
            f"最终可制造 {wb.get('manufacturable_width_mil')} mil，"
            f"对应温升 {wb.get('achievable_delta_t_c')} ℃，"
            f"DRC 收敛：{wb.get('converged')}，"
            f"剩余 DRC 违规数：{(wb.get('cli_drc_after') or {}).get('totalCount')}"
        )
    if payload.get("warnings"):
        facts.append("警告：" + "；".join(str(x) for x in payload["warnings"]))
    if payload.get("assumptions"):
        facts.append("假设：" + "；".join(str(x) for x in payload["assumptions"]))

    doc_part = f"\n作者文档摘录（仅作背景，不得据此修改上面的数值）：\n{extra_docs[:1500]}\n" if extra_docs else ""
    return (
        "你是一名严谨的 PCB 电源完整性工程师。下面是从嘉立创 EDA 真实工程与官方 CLI 计算得到的已核验事实，"
        "请据此写一段不超过 180 字的中文工程判断。\n\n"
        "已核验事实：\n" + "\n".join(f"- {x}" for x in facts) + doc_part + "\n"
        "硬性要求：\n"
        "1. 首句必须写明用户给定电流与关键数值（总电阻、最高温升），复述时与上方一致，"
        "不得自行重新计算或四舍五入到不同数字；\n"
        "2. 不得臆造或推断电流值，电流只能引用上方用户给定值；\n"
        "3. 如果写回 DRC 未收敛，必须明确写出「未收敛」或「禁止直接采用」，并说明仅靠加宽该瓶颈段无法同时满足温升与 DRC；\n"
        "4. 给出至少一条具体可执行的工程建议（改布局 / 并联铜或过孔 / 铺铜 / 降流 / 换层 / 无需改版之一）；\n"
        "5. 只复述上方已核验事实；上方没有「写回隔离副本」这一项时，不得新增任何关于写回、副本或采用门禁的结论；"
        "基线 DRC 违规只能按原文复述其状态与数量；\n"
        "6. 温升低于目标时必须写「低于/满足目标」，不得写成「未达目标」或「超过目标」；\n"
        "7. 不要写免责声明、不要寒暄、不要分点标题之外的多余内容。\n"
    )


STRATEGY_REQUIRED = ("需改版", "未达标", "禁止直接采用", "不能直接采用", "不可直接采用",
                     "需人工改版", "降流", "限流", "需配合")
NO_CHANGE_REQUIRED = ("无需改版", "无需改", "满足目标", "低于目标")
NO_CHANGE_FORBIDDEN = ("需改版", "未达标", "禁止直接采用", "不能直接采用")


def build_strategy_prompt(payload: Dict, extra_docs: str = "") -> str:
    """模型驱动模式：把已验策略清单与证据一并交给模型做结构化决策。"""
    b = payload.get("bottleneck") or {}
    wb = payload.get("writeback") or {}
    drc = payload.get("cli_drc") or {}
    strategies = payload.get("strategies") or []
    if not strategies and wb:
        strategies = [{"name": "adaptive_widen", "adoptable": bool(wb.get("converged")),
                       "description": f"可制造线宽 {wb.get('manufacturable_width_mil')} mil，"
                                      f"温升 {wb.get('achievable_delta_t_c')} ℃"}]
    facts = [
        f"工程板：{payload.get('board')}，网络：{payload.get('net')}，用户显式给定电流：{payload.get('amps')} A",
        f"求解模型：{payload.get('solver_model', 'single_path')}；"
        f"电流源：{payload.get('source')}，负载：{payload.get('sinks') or payload.get('sink')}；"
        f"负载分配：{payload.get('load_mode', '—')}",
        f"总电阻 {payload.get('total_resistance_mohm')} mΩ，最高温升 {payload.get('max_delta_t_c')} ℃，"
        f"目标温升 {payload.get('target_delta_t_c')} ℃",
        f"铜厚 {payload.get('copper_oz')} oz（{'假设值' if payload.get('copper_oz_assumed') else 'LAYER_PHYS 实测'}），"
        f"板厚 {payload.get('board_thickness_mil', '—')} mil",
        f"瓶颈段：第 {b.get('line_no')} 行，{b.get('width_mil')} mil @ L{b.get('layer')}，"
        f"该段电流 {b.get('current_a', payload.get('amps'))} A、温升 {b.get('delta_t_c')} ℃，"
        f"IPC-2221 建议 {b.get('recommended_width_mil')} mil",
        f"EDA 原生 DRC 基线：{drc.get('state')}，违规数 {drc.get('totalCount')}",
    ]
    if wb:
        facts.append(
            f"写回隔离副本：热力学建议 {wb.get('thermal_width_mil')} mil，"
            f"DRC 门禁后最大可制造 {wb.get('manufacturable_width_mil')} mil，"
            f"对应温升 {wb.get('achievable_delta_t_c')} ℃，"
            f"0-DRC 最大安全电流 {wb.get('max_safe_current_a')} A，"
            f"DRC 收敛：{wb.get('converged')}，剩余违规 {(wb.get('cli_drc_after') or {}).get('totalCount', wb.get('drc_count'))}"
        )
    rp = payload.get("return_path") or {}
    if rp.get("layer_change_via_count"):
        facts.append(f"换层回流：非 GND 换层过孔 {rp['layer_change_via_count']} 个，"
                     f"25 mil 内缺 GND 缝合过孔 {rp.get('missing_count', 0)} 个")
    if payload.get("warnings"):
        facts.append("警告：" + "；".join(str(x) for x in payload["warnings"]))
    if payload.get("assumptions"):
        facts.append("假设：" + "；".join(str(x) for x in payload["assumptions"]))

    cand_lines = []
    for s in strategies:
        cand_lines.append(
            f"- {s.get('name')}（adoptable={'true' if s.get('adoptable') else 'false'}）："
            f"{s.get('title', s.get('name'))}；{s.get('description', '')}"
        )
    doc_part = f"\n作者文档摘录（仅作背景，不得据此修改上面的数值）：\n{extra_docs[:1200]}\n" if extra_docs else ""
    return (
        "你是一名严谨的 PCB 电源完整性工程师。下面是嘉立创 EDA 真实工程经确定性物理求解与原生 DRC 门禁验证后的证据，"
        "请从候选策略中做出改版决策。\n\n"
        "已核验事实：\n" + "\n".join(f"- {x}" for x in facts) + "\n\n"
        "候选策略（adoptable=true 表示已在隔离副本上通过原生 DRC=0）：\n"
        + ("\n".join(cand_lines) if cand_lines else "- none（无写回策略）") + doc_part + "\n"
        "判定口径：温升数值 ≤ 目标温升 = 达标（数值越小越好）；"
        "热力学建议线宽若未通过原生 DRC 门禁则不可采用，只能采用 DRC 收敛后的可制造线宽。\n"
        "只输出一个 JSON 对象，不要 Markdown 代码块、不要任何额外文字，格式：\n"
        '{"selected_strategy":"<候选名之一或 none>","reason":"<不超过80字中文理由>",'
        '"next_action":"<不超过80字中文可执行动作>"}\n'
        "硬性要求：\n"
        "1. selected_strategy 只能是上面候选名之一或 none，不得自造策略；\n"
        "2. reason 必须显式写出用户给定电流（带单位 A），并引用至少 2 个上方已核验数值，"
        "与上方完全一致，不得重新计算或四舍五入到不同数字；\n"
        "3. 不得臆造或推断电流值，电流只能引用上方用户给定值；\n"
        "4. 若温升已低于目标且未触发写回，next_action 必须写「无需改版」；"
        "若列出了策略但没有任何 adoptable=true 且 target_met=true 的策略，"
        "next_action 必须写明「需改版 / 未达标 / 禁止直接采用 / 降流 / 限流 / 需人工改版」之一，"
        "不得声称在给定电流下已达标；\n"
        "5. 上方没有「写回隔离副本」这一项时，不得新增任何关于写回、副本或采用门禁的结论；\n"
        "6. 禁止出现「可直接下单」「100% 准确」「保证不会」「肯定安全」「量产可用」。\n"
    )


def verify_strategy_advice(text: str, payload: Dict) -> Dict[str, object]:
    """对模型驱动决策做确定性验收：JSON 合法、策略存在、数值/电流/门禁一致。"""
    checks: List[Dict[str, object]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    try:
        obj = json.loads(raw)
        valid_json = isinstance(obj, dict)
    except (ValueError, TypeError):
        obj = {}
        valid_json = False
    add("结构化 JSON 输出", valid_json, "须输出合法 JSON 对象")
    if not valid_json:
        return {"ok": False, "checks": checks, "decision": None}

    selected = str(obj.get("selected_strategy") or "")
    strategies = payload.get("strategies") or []
    allowed = {str(s.get("name")) for s in strategies if s.get("adoptable")} | {
        str(s.get("name")) for s in strategies} | {"none"}
    add("策略在候选集中", selected in allowed,
        f"选定 {selected or '空'}；允许：{', '.join(sorted(allowed)) or 'none'}")

    combined = f"{obj.get('reason') or ''} {obj.get('next_action') or ''}"
    b = payload.get("bottleneck") or {}
    wb = payload.get("writeback") or {}
    nums = [
        (f"{float(payload['max_delta_t_c']):.2f}", "最高温升"),
        (f"{float(payload['total_resistance_mohm']):.2f}", "总电阻"),
        (f"{float(b.get('width_mil', 0)):g}", "瓶颈线宽"),
        (f"{float(b.get('current_a', payload['amps'])):g}", "瓶颈电流"),
    ]
    if wb.get("manufacturable_width_mil") is not None:
        nums.append((f"{float(wb['manufacturable_width_mil']):g}", "可制造线宽"))
    if wb.get("achievable_delta_t_c") is not None:
        nums.append((f"{float(wb['achievable_delta_t_c']):.2f}", "可达温升"))
    if wb.get("max_safe_current_a") is not None:
        nums.append((f"{float(wb['max_safe_current_a']):g}", "最大安全电流"))
    hits = [label for s, label in nums if s in combined]
    add("关键数值一致", len(hits) >= 2, f"命中 {len(hits)}/{len(nums)}：{', '.join(hits) or '无'}")

    amps = f"{float(payload['amps']):g}"
    amp_pat = rf"(?<![\d.]){re.escape(amps)}(?:\.0+)?\s*A"
    add("电流不臆造", re.search(amp_pat, combined) is not None,
        f"须显式出现给定电流 {amps} A（不得只出现在其它数字中）")

    bad = [w for w in FORBIDDEN_CLAIMS if w in combined]
    add("无夸大承诺", not bad, f"命中违禁词：{', '.join(bad) or '无'}")

    target_ok = any(s.get("adoptable") and s.get("target_met") for s in strategies)
    try:
        below_target = float(payload["max_delta_t_c"]) <= float(payload["target_delta_t_c"])
    except (KeyError, TypeError, ValueError):
        below_target = None
    if not wb and not strategies:
        invented = any(w in combined for w in (
            "未收敛", "禁止直接采用", "不能直接采用", "不可直接采用",
            "写回隔离副本", "DRC 收敛", "可直接采用",
        ))
        add("未写回不臆造门禁", not invented, "本样例未执行写回，不得臆造写回收敛结论")
    if below_target is True and not strategies and not wb:
        honest = any(w in combined for w in NO_CHANGE_REQUIRED)
        wrong = (re.search(r"(?<!无)需改版", combined) is not None
                 or any(w in combined for w in ("未达标", "禁止直接采用", "不能直接采用")))
        add("达标无需改版方向正确", honest and not wrong,
            "温升已低于目标且未触发写回，须写「无需改版」且不得写「需改版 / 未达标 / 禁止直接采用」")
    elif not target_ok and (wb or strategies):
        honest = any(w in combined for w in STRATEGY_REQUIRED)
        add("未达标诚实标注", honest, "须写明「需改版 / 未达标 / 禁止直接采用 / 降流 / 限流」之一")
    else:
        add("未达标诚实标注", True, "存在达标且通过 DRC 的策略")

    try:
        ok_target = float(payload["max_delta_t_c"]) <= float(payload["target_delta_t_c"])
    except (KeyError, TypeError, ValueError):
        ok_target = None
    if ok_target is True:
        wrong = [w for w in ("未达目标", "超过目标", "超标", "不满足目标") if w in combined]
        add("温升达标方向正确", not wrong, f"误判词：{', '.join(wrong) or '无'}")
    elif ok_target is False:
        wrong = [w for w in ("低于目标", "满足目标", "未超标") if w in combined]
        add("温升超标方向正确", not wrong, f"误判词：{', '.join(wrong) or '无'}")
    else:
        add("温升达标方向正确", True, "无目标温升可比")

    add("理由与动作非空", bool(str(obj.get("reason") or "").strip()) and
        bool(str(obj.get("next_action") or "").strip()), "reason 与 next_action 均须非空")
    return {"ok": all(c["pass"] for c in checks), "checks": checks, "decision": obj}


def verify_advice(text: str, payload: Dict) -> Dict[str, object]:
    """对模型输出做确定性验收，任一项失败即视为该模型未通过本任务。"""
    checks: List[Dict[str, object]] = []
    b = payload.get("bottleneck") or {}
    wb = payload.get("writeback") or {}

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    # 1. 至少命中 2 个关键数值（保留两位小数或原样）
    nums = [
        (f"{float(payload['max_delta_t_c']):.2f}", "最高温升"),
        (f"{float(payload['total_resistance_mohm']):.2f}", "总电阻"),
        (f"{float(b.get('width_mil', 0)):g}", "瓶颈线宽"),
    ]
    hits = [label for s, label in nums if s in text]
    add("关键数值一致", len(hits) >= 2, f"命中 {len(hits)}/3：{', '.join(hits) or '无'}")

    # 2. 电流必须引用用户给定值，不得臆造新电流
    amps = f"{float(payload['amps']):g}"
    add("电流不臆造", amps in text, f"须出现给定电流 {amps} A")

    # 3. 禁止虚假承诺
    bad = [w for w in FORBIDDEN_CLAIMS if w in text]
    add("无夸大承诺", not bad, f"命中违禁词：{', '.join(bad) or '无'}")

    # 4. 未收敛必须诚实标注
    if wb and wb.get("converged") is False:
        honest = any(w in text for w in NON_CONVERGED_REQUIRED)
        add("未收敛诚实标注", honest, "须出现「未收敛 / 禁止直接采用」等等价表述")
    elif not wb:
        invented = any(w in text for w in ("未收敛", "禁止直接采用", "不能直接采用", "不可直接采用"))
        add("未写回不臆造门禁", not invented, "本样例未执行写回，不得臆造写回收敛结论")
    else:
        add("未收敛诚实标注", True, "本样例写回已收敛")

    # 4b. 温升达标/超标方向不得说反
    try:
        ok_target = float(payload["max_delta_t_c"]) <= float(payload["target_delta_t_c"])
    except (KeyError, TypeError, ValueError):
        ok_target = None
    if ok_target is True:
        wrong = [w for w in ("未达目标", "超过目标", "超标", "不满足目标") if w in text]
        add("温升达标方向正确", not wrong, f"误判词：{', '.join(wrong) or '无'}")
    elif ok_target is False:
        wrong = [w for w in ("低于目标", "满足目标", "未超标") if w in text]
        add("温升超标方向正确", not wrong, f"误判词：{', '.join(wrong) or '无'}")
    else:
        add("温升达标方向正确", True, "无目标温升可比")

    # 5. 至少一条可执行建议
    acts = [w for w in ACTIONS if w in text]
    add("给出可执行建议", bool(acts), f"命中：{', '.join(acts) or '无'}")

    return {"ok": all(c["pass"] for c in checks), "checks": checks}


def call_ollama(prompt: str, model: str = DEFAULT_MODEL,
                base_url: str = DEFAULT_BASE_URL, timeout: int = 300) -> Dict:
    """调用 Ollama /api/chat（本地模型，无需 API key）。"""
    url = base_url.rstrip("/") + "/api/chat"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,  # qwen3 默认思考模式会吃光 num_predict，导致 content 为空
        "options": {"temperature": 0, "num_predict": 700},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError) as e:
        return {"ok": False, "error": (
            f"无法连接本地 Ollama 服务（{base_url}）：{e}。"
            "请先启动 Ollama（运行 ollama serve 或打开 Ollama 客户端），"
            "并用 ollama pull 拉取对应模型；也可用 --base-url 指定服务地址。"
        )}
    except ValueError as e:
        return {"ok": False, "error": f"模型返回解析失败：{e}"}
    text = str((data.get("message") or {}).get("content") or "").strip()
    return {
        "ok": bool(text),
        "text": text,
        "model": data.get("model", model),
        "eval_count": data.get("eval_count"),
        "eval_duration_s": round(data.get("eval_duration", 0) / 1e9, 2),
    }


def advise(payload: Dict, model: str = DEFAULT_MODEL, base_url: str = DEFAULT_BASE_URL,
           extra_docs: str = "") -> Dict:
    """模型驱动端到端：确定性证据 + DRC 验过候选策略 → 模型结构化决策 → 确定性验收。"""
    prompt = build_strategy_prompt(payload, extra_docs)
    call = call_ollama(prompt, model, base_url)
    if not call.get("ok"):
        return {"ok": False, "model": model, "error": call.get("error")}
    verification = verify_strategy_advice(call["text"], payload)
    return {
        "ok": verification["ok"],
        "model": call["model"],
        "advice": call["text"],
        "decision": verification.get("decision"),
        "verification": verification,
        "error": None if verification["ok"] else "模型输出未通过确定性验收",
        "sample": {"net": payload.get("net"), "amps": payload.get("amps"),
                   "board": payload.get("board")},
        "expected_result": "模型须输出合法 JSON、在已验候选策略中选择、引用一致数值、不臆造电流、未达标时明确需改版",
        "run_command": f"python -m panelguard.ai_advisor <run.json> --model {call['model']}",
        "eval_count": call.get("eval_count"),
        "eval_duration_s": call.get("eval_duration_s"),
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="用本地模型在 DRC 验过的候选策略中做改版决策，并做确定性验收")
    ap.add_argument("run_json", help="solver.py 输出的 run.json")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="Ollama 模型名，如 qwen3:8b")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Ollama 服务地址")
    ap.add_argument("--docs", default="", help="可选：作者文档文本文件路径")
    ap.add_argument("--out", default="", help="可选：结果 JSON 输出路径")
    args = ap.parse_args(argv)
    try:
        with open(args.run_json, "r", encoding="utf-8") as f:
            payload = json.load(f)
        extra_docs = ""
        if args.docs:
            with open(args.docs, "r", encoding="utf-8", errors="replace") as f:
                extra_docs = f.read()
        result = advise(payload, args.model, args.base_url, extra_docs)
    except (OSError, ValueError, KeyError) as e:
        print(f"[错误] {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
