"""给零基础复刻者的「照着做」指南。

与面向老手的体检报告不同，本模块不输出技术分数作为可否下单的通行证，
而是回答新手真正会问的四个问题：
  1. 这个工程有好几块板，我该做哪一块？依据是什么？
  2. 这块板一共要买哪些东西？哪些现在根本买不到型号？
  3. 打样下单页该填什么？工程没写的项目明确标出来，不编造。
  4. 作者文档里有哪些「接反就坏 / 不能替换 / 必须净空」的坑？

所有内容来自 .eprj3 解析结果与工程附近作者文档的原文摘录；
不查询商城实时库存，不猜测未定义的制造参数。
"""
from __future__ import annotations

import html
import json
import os
import re
from collections import Counter
from typing import Dict, List

from .eprj3 import count_projects_near
from .checks.replication import (
    _author_bom_board_stats,
    _clean,
    _find_author_bom,
    _load_author_bom,
    _parts_by_board_title,
)
from .model import Component, Project

_E = html.escape

GLOSSARY = [
    ("位号", "板上给每个零件编的号，例如 R5、C2、U1。买料和焊接时都按位号对照。"),
    ("立创编号 / C 号", "立创商城的商品编号，例如 C15850。工程里记录了 C 号只代表作者当时用过这款，不代表现在一定有货、价格合适或封装一致，下单前仍需在商城核对。"),
    ("封装", "零件焊到板子上的外形与焊盘尺寸，例如 0805、SOT-23-5。型号对了但封装不对，板子贴不上。"),
    ("单脚 / 悬空网络", "一根导线只连了一个焊盘，可能是预留接口，也可能是漏连；新手不要自行改线，先问作者。"),
    ("Gerber / 钻孔文件", "打样厂真正用来做板子的文件，需要在嘉立创 EDA 里导出后上传，不是把 .eprj3 直接发给厂家。"),
    ("Pick & Place（贴片坐标）", "交给 SMT 贴片机的零件坐标表；自己手工焊不需要。"),
    ("mil / mm", "长度单位，1 mil = 0.0254 mm。线宽 10 mil ≈ 0.254 mm。"),
]

CAUTION_WORDS = ("不要", "不可", "必须", "务必", "接反", "净空", "注意", "二选一", "不能", "避免", "建议", "确认", "方向", "不可换", "朝")


def _doc_roots(project: Project) -> List[str]:
    """向上追溯单工程专属目录；遇到含多个 .eprj3 的集合目录即停止，防止串工程文档。"""
    base = project.source_path
    if not base:
        return []
    cur = os.path.dirname(base) if os.path.isfile(base) else base
    roots: List[str] = []
    for _ in range(4):
        if not cur or not os.path.isdir(cur):
            break
        roots.append(cur)
        parent = os.path.dirname(cur)
        if not parent or parent == cur:
            break
        if count_projects_near(parent) > 1:
            break  # 父目录是多工程集合，其上层的 README 属于整个仓库，不属于本工程
        cur = parent
    return roots


def _doc_texts(project: Project) -> List[tuple[str, str]]:
    """收集工程附近作者写的说明文档（只读取文本，不臆造内容）。"""
    roots = _doc_roots(project)
    if not roots:
        return []
    found: Dict[str, str] = {}

    def read_text(p: str) -> str:
        with open(p, encoding="utf-8-sig", errors="ignore") as f:
            return f.read()

    candidates = ["README.md", "BOM.md", "ASSEMBLY.md"]
    for d in roots:
        if not d or not os.path.isdir(d):
            continue
        for name in candidates:
            p = os.path.join(d, name)
            if os.path.isfile(p) and p not in found:
                try:
                    found[p] = read_text(p)
                except OSError:
                    pass
        # 常见装配/硬件说明目录
        for sub in ("docs/hardware", "hardware", "hardware/pcb"):
            sd = os.path.join(d, sub)
            if not os.path.isdir(sd):
                continue
            for name in ("assembly.md", "README.md", "pinout.md"):
                p = os.path.join(sd, name)
                if os.path.isfile(p) and p not in found:
                    try:
                        found[p] = read_text(p)
                    except OSError:
                        pass
    return [("/".join(p.replace("\\", "/").split("/")[-2:]), text)
            for p, text in found.items()]


def _caution_lines(project: Project, max_items: int = 18) -> List[tuple[str, int, str]]:
    """从作者文档摘录原文避坑提示，附来源文件名与行号，绝不改写作者原意。"""
    out: List[tuple[str, int, str]] = []
    seen = set()
    for name, text in _doc_texts(project):
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = re.sub(r"<[^>]+>", "", raw).strip()
            if not (12 <= len(line) <= 220):
                continue
            if line.startswith("#") or line.startswith("|"):
                continue
            if not any(w in line for w in CAUTION_WORDS):
                continue
            key = line[:60]
            if key in seen:
                continue
            seen.add(key)
            out.append((name, lineno, line))
            if len(out) >= max_items:
                return out
    return out


def _board_choice(project: Project, author: Dict[str, Dict[str, str]],
                  stats: Dict) -> tuple[str, str, List[str]]:
    """为新手推荐一块板，并给出可核对的依据；证据不足时明确说无法判断。"""
    by_board = _parts_by_board_title(project)
    names = sorted(by_board)
    if not names:
        return "", "工程中还没有 PCB，无法给出复刻建议。", []
    if len(names) == 1:
        return names[0], "工程只有一块 PCB，不必选板。", []

    matched = stats.get("per_board", {})
    docs = _doc_texts(project)
    doc_blob = "\n".join(t for _, t in docs)
    reasons = []
    ranked = []
    for b in names:
        ms = matched.get(b, {})
        m = int(ms.get("matched_in_author_bom", 0))
        rate = float(ms.get("match_rate", 0))
        # 作者文档是否明确提到板名或关键版本词
        tokens = [t for t in re.split(r"[\s_]+", b) if len(t) >= 3 and not t.isdigit()]
        mentioned = sum(1 for t in tokens if t.lower() in doc_blob.lower())
        comps = by_board[b]
        has_c = sum(1 for c in comps if c.supplier_part)
        ranked.append((m >= 3 and rate >= 0.6, mentioned, m, has_c, b))
        reasons.append(
            f"<li><b>{_E(b)}</b>：{len(comps)} 个器件，工程内已记录 C 号 {has_c} 个；"
            f"作者 BOM 精确匹配 {m}/{ms.get('board_designators', len(comps))}"
            f"（{rate * 100:.1f}%），作者说明文档中出现板名关键词 {mentioned} 次。</li>"
        )

    ranked.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    best = ranked[0]
    if best[0] or best[1] > 0:
        why = ("作者 BOM 与该板位号高度吻合，且作者说明文档中提到该板，"
               "新手优先按这块板备料与装配更稳妥；另一块板请先读作者文档确认是否为迭代版。")
    else:
        why = ("无法从工程属性与作者文档判断该做哪一块板，"
               "请先阅读作者 README 或向作者确认，不要凭 BOM 表自行猜测。")
    return best[4], why, reasons


def _purchase_rows(project: Project, board: str, author: Dict[str, Dict[str, str]]):
    """合并推荐板的工程属性与作者 BOM，产出新手采购表（含全部器件，不只 C 号）。"""
    comps = _parts_by_board_title(project).get(board, [])
    rows = []
    for c in sorted(comps, key=lambda x: x.designator):
        ab = author.get(c.designator, {})
        name = _clean(c.value) or ab.get("description", "") or ab.get("model", "")
        model = _clean(c.manufacturer_part) or ab.get("model", "")
        cno = _clean(c.supplier_part) or ab.get("lcsc", "")
        cno_source = "工程属性" if _clean(c.supplier_part) else ("作者BOM" if ab.get("lcsc") else "")
        fp = _clean(c.footprint) or ab.get("footprint", "")
        note = ab.get("notes", "")
        if cno:
            how = f"在立创商城搜索框输入 {_E(cno)}，核对在售与封装"
            status = "已有候选编号"
        elif model:
            how = f"在商城/渠道搜索型号 {_E(model)}，核对封装焊盘数"
            status = "按型号找料"
        elif name:
            how = f"按参数「{_E(name)} {_E(fp)}」搜索并核对封装"
            status = "按参数选型"
        else:
            how = "看作者 BOM 或原理图参数后自行选型"
            status = "还没确定型号"
        rows.append({
            "des": c.designator, "name": name, "model": model, "cno": cno,
            "cno_source": cno_source, "fp": fp, "pads": len(c.pads),
            "status": status, "how": how, "note": note, "qty": 1,
        })
    # 作者 BOM 中存在于本板但工程属性未列出的器件（通常位号带后缀或手工件）
    listed = {r["des"] for r in rows}
    for des, ab in sorted(author.items()):
        if des in listed:
            continue
        rows.append({
            "des": des, "name": ab.get("description", ""), "model": ab.get("model", ""),
            "cno": ab.get("lcsc", ""), "cno_source": "作者BOM" if ab.get("lcsc") else "",
            "fp": ab.get("footprint", ""), "pads": 0, "status": "仅在作者BOM出现",
            "how": "按作者 BOM 描述核对", "note": ab.get("notes", ""), "qty": 1,
        })
    rows.sort(key=lambda x: x["des"])
    return rows


def _fab_table(results: Dict, board: str) -> List[tuple[str, str, str]]:
    """只输出工程真实读到的制造参数；没定义的项目明确标「工程未定义」。"""
    prof = results.get("fabrication_profile")
    raw_text = (prof.artifacts.get("fabrication_profile.json") if prof else "") or "{}"
    try:
        raw = json.loads(raw_text)
    except ValueError:
        raw = {}
    data = raw.get(board) or {}
    out = []
    pairs = [
        ("铜层数", "layer_count", "层", "工程未定义，请查作者说明"),
        ("最小线宽", "min_track_width_mil", "mil", "工程未定义，请查作者说明"),
        ("最小过孔外径", "min_via_diameter_mil", "mil", "工程未定义，请查作者说明"),
        ("最小过孔孔径", "min_via_hole_mil", "mil", "工程未定义，请查作者说明"),
        ("走线条数", "tracks", "条", "0"),
        ("过孔数", "vias", "个", "0"),
    ]
    for label, key, unit, fallback in pairs:
        v = data.get(key)
        if v is None:
            out.append((label, fallback, "非工程数据"))
        else:
            extra = ""
            if key == "min_track_width_mil" and isinstance(v, (int, float)):
                extra = f"（{v * 0.0254:.3f} mm）"
            elif isinstance(v, (int, float)) and "mil" in key:
                extra = f"（{v * 0.0254:.3f} mm）"
            out.append((label, f"{v} {unit}{extra}", "工程读取"))
    stack = data.get("stackup") or []
    if stack:
        desc = "；".join(f"{s.get('material', '')} {s.get('thickness_mil', '')} mil" for s in stack[:6])
        out.append(("叠层", desc, "工程读取"))
    for k, label in (("板厚", "board_thickness"), ("表面处理", "surface_finish"), ("阻焊颜色", "solder_mask")):
        out.append((k, "工程未定义，按打样厂常规或询问作者", "非工程数据"))
    return out


def _doc_fab_lines(project: Project, max_items: int = 6) -> List[tuple[str, int, str]]:
    """摘录作者文档中写明的打样参数原文，供与工程读取值对照。"""
    keys = ("层数", "板厚", "打样", "线宽", "过孔", "Gerber", "尺寸", "阻抗")
    out: List[tuple[str, int, str]] = []
    seen = set()
    for name, text in _doc_texts(project):
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = re.sub(r"<[^>]+>", "", raw).strip()
            if not (10 <= len(line) <= 220) or line[:40] in seen:
                continue
            if not any(k in line for k in keys):
                continue
            seen.add(line[:40])
            out.append((name, lineno, line))
            if len(out) >= max_items:
                return out
    return out


def render_newbie_guide(project: Project, results: Dict) -> str:
    """生成自包含 HTML 新手复刻指南（无外链依赖，双击即看）。"""
    author = _load_author_bom(project)
    stats = _author_bom_board_stats(project, author) if author else {}
    board, why, reasons = _board_choice(project, author, stats)
    rows = _purchase_rows(project, board, author)
    with_c = sum(1 for r in rows if r["cno"])
    need_find = len(rows) - with_c
    fab = _fab_table(results, board)
    fab_cite = _doc_fab_lines(project)
    cautions = _caution_lines(project)
    bom_path = _find_author_bom(project)

    missing_cards = "".join(
        f"<tr><td><b>{_E(r['des'])}</b></td><td>{_E(r['name'] or '（未写名称）')}</td>"
        f"<td>{_E(r['model'] or '—')}</td><td>{_E(r['fp'] or '—')}</td>"
        f"<td>{_E(r['how'])}</td></tr>"
        for r in rows if not r["cno"]
    )
    purchase_rows_html = "".join(
        f"<tr class=\"{'hit' if r['cno'] else 'miss'}\">"
        f"<td><b>{_E(r['des'])}</b></td><td>{_E(r['name'] or '—')}</td>"
        f"<td>{_E(r['model'] or '—')}</td><td>{_E(r['cno'] or '—')}"
        f"{('<span class=src>' + _E(r['cno_source']) + '</span>') if r['cno_source'] else ''}</td>"
        f"<td>{_E(r['fp'] or '—')}</td><td>{_E(r['status'])}</td>"
        f"<td>{_E(r['note'] or '—')}</td></tr>"
        for r in rows
    )
    fab_rows = "".join(
        f"<tr><td>{_E(k)}</td><td>{_E(v)}</td><td><span class=\"{'src' if src == '工程读取' else 'warn'}\">{_E(src)}</span></td></tr>"
        for k, v, src in fab
    )
    caution_rows = "".join(
        f"<li>{_E(line)} <span class=\"src\">— {_E(name)}:{lineno}</span></li>"
        for name, lineno, line in cautions
    ) or "<li>工程附近未发现作者写的装配说明，焊接与选型请直接咨询作者。</li>"
    fab_cite_rows = "".join(
        f"<li>{_E(line)} <span class=\"src\">— {_E(name)}:{lineno}</span></li>"
        for name, lineno, line in fab_cite
    ) or "<li>工程附近未发现作者写明的打样参数，请以 EDA 工程内设置为准。</li>"
    glossary_rows = "".join(f"<li><b>{_E(k)}</b>：{_E(v)}</li>" for k, v in GLOSSARY)
    reason_html = "".join(reasons)
    has_pcb = bool(_parts_by_board_title(project))
    has_parts = bool(project.pcb_components)

    full = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_E(project.name)} · 新手复刻指南</title>
<style>
:root{{--bg:#f6f8fb;--card:#fff;--ink:#1f2937;--muted:#5b6779;--line:#e2e8f0;
--blue:#1d4ed8;--amber:#b45309;--amberbg:#fffbeb;--red:#b91c1c;--redbg:#fef2f2;--green:#15803d;--greenbg:#f0fdf4}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.7 -apple-system,"Microsoft YaHei",sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:24px}}
header{{background:linear-gradient(135deg,#0f172a,#1e3a8a);color:#fff;border-radius:14px;padding:26px 30px}}
header h1{{margin:0 0 6px;font-size:26px}}header p{{margin:0;opacity:.9}}
.tag{{display:inline-block;background:#ffffff22;border:1px solid #ffffff44;border-radius:99px;
padding:2px 10px;font-size:12px;margin-top:10px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px 24px;margin:18px 0}}
h2{{margin:0 0 12px;font-size:19px;border-left:4px solid var(--blue);padding-left:10px}}
h3{{margin:14px 0 6px;font-size:15px}}
.alert{{border-radius:10px;padding:14px 18px;margin:12px 0}}
.alert.red{{background:var(--redbg);border:1px solid #fecaca;color:var(--red)}}
.alert.amber{{background:var(--amberbg);border:1px solid #fde68a;color:var(--amber)}}
.alert.green{{background:var(--greenbg);border:1px solid #bbf7d0;color:var(--green)}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid var(--line);padding:7px 9px;text-align:left;vertical-align:top}}
th{{background:#f1f5f9;white-space:nowrap}}tr.hit td:nth-child(5){{font-weight:600;color:var(--blue)}}
tr.miss{{background:#fffbeb}}
.src{{font-size:11px;color:var(--muted);background:#f1f5f9;border-radius:4px;padding:1px 5px;margin-left:5px}}
.warn{{font-size:11px;color:var(--amber)}}
.scroll{{overflow-x:auto}}ol,ul{{padding-left:22px;margin:8px 0}}
.kpi{{display:flex;gap:12px;flex-wrap:wrap;margin:12px 0}}
.kpi div{{flex:1;min-width:150px;background:#f8fafc;border:1px solid var(--line);border-radius:10px;padding:12px 14px}}
.kpi b{{display:block;font-size:22px;color:var(--blue)}}.kpi span{{font-size:12px;color:var(--muted)}}
code{{background:#f1f5f9;padding:1px 5px;border-radius:4px;font-size:12px}}
footer{{color:var(--muted);font-size:12px;text-align:center;padding:16px}}
</style></head><body><div class="wrap">
<header><h1>{_E(project.name)} · 新手复刻指南</h1>
<p>不是技术体检表，是「照着做」的采购与打样手册 · 由 PanelGuard 从真实工程文件自动整理</p>
<span class="tag">#嘉立创EDA AI生态热身赛</span></header>

<div class="card"><h2>先看这一句：现在还不能直接下单买齐</h2>
<div class="alert red"><b>推荐先做：{_E(board or '（无 PCB）')}</b><br>{_E(why)}</div>
<div class="kpi">
<div><b>{len(rows)}</b><span>这块板共需确认的器件</span></div>
<div><b>{with_c}</b><span>有候选立创 C 号（仍需核对在售/封装）</span></div>
<div><b>{need_find}</b><span>没有 C 号，需按型号/参数自行找料</span></div>
</div>
<div class="alert amber"><b>别只看「有 C 号」的那部分：</b>还有 {need_find} 项没有候选 C 号，
请按下面第 2、3 步逐项找料并核对封装，再去商城逐项核对在售与封装；
本工具<b>不查询实时库存和价格</b>，也不保证这些历史 C 号现在还能买到。</div>
{('<ul>' + reason_html + '</ul>') if reason_html else ''}
</div>

<div class="card"><h2>第 1 步：打开工程，选对板子</h2>
<ol>
<li>安装嘉立创 EDA 专业版（免费），打开 <code>{_E(os.path.basename(project.source_path))}</code>。</li>
<li>本工程包含 {len(_parts_by_board_title(project))} 块 PCB，<b>只做推荐的这一块：</b><code>{_E(board)}</code>。</li>
<li>在 EDA 里导出打样需要的三样文件：<b>Gerber + 钻孔文件</b>、<b>BOM</b>、<b>Pick &amp; Place（手工焊可跳过）</b>。菜单名称随版本变化，一般在「文件 / 制造 → 导出」里。</li>
</ol>
</div>

<div class="card"><h2>第 2 步：完整采购表（不只是 C 号）</h2>
<p>「候选 C 号」来自工程属性或作者 BOM，<span class="src">来源标签</span>标明出处；
标黄的行没有 C 号，需要按型号或参数自己找料。数量按 <b>1 块板</b>计算，做 5 块请自行乘 5 并考虑整包购买。</p>
<div class="scroll"><table><thead><tr><th>位号</th><th>是什么</th><th>型号</th><th>候选 C 号</th>
<th>封装</th><th>状态</th><th>作者备注（重要）</th></tr></thead><tbody>
{purchase_rows_html}
</tbody></table></div></div>

<div class="card"><h2>第 3 步：没有 C 号的器件怎么补</h2>
<p>逐项在立创商城或电商搜索「型号」；没有型号时按「参数 + 封装」搜索，
并用万用表和封装尺寸图核对，<b>不要只看价格或长得像就买</b>。</p>
<div class="scroll"><table><thead><tr><th>位号</th><th>描述</th><th>型号</th><th>封装</th><th>怎么找</th></tr></thead><tbody>
{missing_cards or '<tr><td colspan="5">本板器件都有候选编号，仍需核对在售与封装。</td></tr>'}
</tbody></table></div>
{('<p class="src">作者 BOM 文件：' + _E(os.path.basename(bom_path)) + '（含选型备注，建议打开原文逐条核对）</p>') if bom_path else ''}
</div>

<div class="card"><h2>第 4 步：打样下单页照抄表</h2>
<p>下表只列工程里真实读到的参数；<b>「非工程数据」的项目工程没有定义，别当成作者要求</b>，
按打样厂常规或查作者说明。</p>
<div class="scroll"><table><thead><tr><th>下单项</th><th>值</th><th>依据</th></tr></thead><tbody>{fab_rows}</tbody></table></div>
<div class="alert amber">上传的是导出的 <b>Gerber + 钻孔文件</b>，不是 <code>.eprj3</code> 工程文件。
工程读取值与作者文档若不一致，以作者说明和 EDA 内实际层设置为准。</div>
<h3>作者文档里写明的打样参数（原文摘录，可用来对照上表）</h3>
<ul>{fab_cite_rows}</ul>
</div>

<div class="card"><h2>第 5 步：作者原文里的避坑提醒</h2>
<p>以下为作者说明文档的<b>原文摘录</b>（附文件名与行号），涉及不可替换、接反、方向、净空等，
下单和焊接前请逐条读：</p>
<ul>{caution_rows}</ul>
</div>

<div class="card"><h2>第 6 步：看不懂的词</h2><ul>{glossary_rows}</ul></div>

<div class="card"><h2>诚实边界</h2>
<ol>
<li>本指南由 <code>.eprj3</code> 工程文件与工程附近的作者文档自动整理，<b>不查询立创商城实时库存与价格</b>。</li>
<li>「候选 C 号」是工程历史记录，可能停产、涨价或封装不符，下单前务必自行核对。</li>
<li>本指南不替代嘉立创 EDA 的 DRC / ERC 检查、打样厂工艺审核与实物焊接验证。</li>
<li>如果工程里有多个版本且作者文档不清楚，请直接向作者确认，不要凭分数猜。</li>
</ol></div>
<footer>PanelGuard · 开源硬件复刻体检引擎 · #嘉立创EDA AI生态热身赛</footer>
</div></body></html>
"""

    # 适配性：纯原理图 / 无器件工程不能生成空的采购表与打样表，必须直说不能复刻
    if not has_pcb or not has_parts:
        if not has_pcb:
            title, detail = ("这是纯原理图 / 仿真工程，没有 PCB",
                             "工程内没有 PCB 板文件，不能导出 Gerber 打样，也没有可采购的板上器件清单。"
                             "请阅读作者文档确认是否另有硬件工程，不要据此下单。")
        else:
            title, detail = ("有 PCB，但没有可识别的元器件",
                             "工程内有 PCB 板文件，但未识别到带位号的元器件（常见于仿真/教学基准工程）。"
                             "无法据此生成采购清单，请打开 EDA 核对，或换一个有完整 BOM 的开源工程。")
        short = (f'<div class="card"><h2>结论：{_E(title)}</h2>'
                 f'<div class="alert red">{_E(detail)}</div>'
                 f'<p>文件：<code>{_E(os.path.basename(project.source_path))}</code>；'
                 f'PCB {len(project.pcb_docs)} 块，识别到器件 {len(project.pcb_components)} 个。</p>'
                 f'<p>本工具不会为这种工程编造 BOM 或打样参数。</p></div>')
        start = full.index('<div class="card">')
        end = full.index('<footer>')
        full = full[:start] + short + full[end:]

    # 适配性：全工程都没有 C 号时，不能说「还有 0 项没有候选 C 号」
    if rows and with_c == 0:
        full = full.replace(
            f'<b>别只看「有 C 号」的那部分：</b>还有 {need_find} 项没有候选 C 号，',
            f'<b>本工程没有记录任何候选立创 C 号：</b>全部 {need_find} 项都需要自行选型，')
    return full
