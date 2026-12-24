"""板级载流温升可视化报告（自包含 HTML，无外部依赖）。"""
from __future__ import annotations

import html
import os
from typing import Dict, List, Optional

from .solver import BoardGeometry, PathResult


def _heat_color(dt: float, target: float) -> str:
    r = dt / max(target, 1e-6)
    if r < 0.5:
        return "#2e9e5b"
    if r < 1.0:
        return "#d9a02b"
    return "#d64545"


def render_thermal_report(geo: BoardGeometry, result: PathResult,
                          payload: Optional[Dict] = None) -> str:
    """生成双栏工程报告：左侧板级走线温升图，右侧逐段明细与复验结论。"""
    result_seg_ids = {s.record_id for s in result.segments}
    bottleneck_id = result.bottleneck.record_id if result.bottleneck else ""
    pts = []
    for s in geo.segments:
        pts.extend([(s["x1"], s["y1"]), (s["x2"], s["y2"])])
    for p in geo.pads_of(result.net):
        pts.append(p["xy"])
    pts.append(result.source_xy)
    pts.append(result.sink_xy)
    min_x = min(p[0] for p in pts) - 60
    max_x = max(p[0] for p in pts) + 60
    min_y = min(p[1] for p in pts) - 60
    max_y = max(p[1] for p in pts) + 60
    span_x, span_y = max(max_x - min_x, 1), max(max_y - min_y, 1)
    W, H = 900, 620
    scale = min((W - 80) / span_x, (H - 80) / span_y)
    ox = (W - span_x * scale) / 2 - min_x * scale
    oy = (H - span_y * scale) / 2 + max_y * scale

    def tx(x: float) -> float:
        return x * scale + ox

    def ty(y: float) -> float:
        return oy - y * scale

    svg: List[str] = [
        f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="板级电流路径温升图">',
        '<rect width="100%" height="100%" fill="#f6f8fb"/>',
    ]
    # 背景走线（按层灰度区分）
    for s in geo.segments:
        if s["id"] in result_seg_ids:
            continue
        color = "#c8d1dc" if s["layer"] == 1 else "#dce3ec"
        svg.append(
            f'<line x1="{tx(s["x1"]):.1f}" y1="{ty(s["y1"]):.1f}" '
            f'x2="{tx(s["x2"]):.1f}" y2="{ty(s["y2"]):.1f}" '
            f'stroke="{color}" stroke-width="{max(0.8, min(3.0, s["width"] * scale / 4)):.1f}" '
            'stroke-linecap="round"/>'
        )
    # 过孔
    for v in geo.vias[:200]:
        if v["net"] == result.net:
            svg.append(f'<circle cx="{tx(v["x"]):.1f}" cy="{ty(v["y"]):.1f}" r="2.4" fill="#6b7a8f"/>')
    # 路径段（温升着色）
    for seg in result.segments:
        color = _heat_color(seg.delta_t_c, result.target_delta_t_c)
        w = max(3.0, min(12.0, seg.width_mil * scale / 2.5))
        extra = ' stroke="#7f1d1d" stroke-width="1.5"' if seg.record_id == bottleneck_id else ""
        svg.append(
            f'<line x1="{tx(seg.x1):.1f}" y1="{ty(seg.y1):.1f}" '
            f'x2="{tx(seg.x2):.1f}" y2="{ty(seg.y2):.1f}" '
            f'stroke="{color}" stroke-width="{w:.1f}" stroke-linecap="round"{extra}/>'
        )
    # 源/汇
    for xy, label, color in ((result.source_xy, result.source_label, "#1d7a4c"),
                             (result.sink_xy, result.sink_label, "#2364aa")):
        cx, cy = tx(xy[0]), ty(xy[1])
        svg.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="{color}" stroke="#fff" stroke-width="2"/>')
        svg.append(f'<text x="{cx + 9:.1f}" y="{cy - 8:.1f}" font-size="13" font-weight="700" fill="{color}">{html.escape(label)}</text>')
    if result.bottleneck:
        b = result.bottleneck
        bx, by = tx((b.x1 + b.x2) / 2), ty((b.y1 + b.y2) / 2)
        svg.append(f'<text x="{bx + 10:.1f}" y="{by + 16:.1f}" font-size="13" font-weight="700" fill="#a32222">'
                   f'瓶颈 {b.delta_t_c:.1f}℃ · {b.width_mil:g}mil</text>')
    svg.append('</svg>')

    rows = []
    for i, s in enumerate(result.segments, 1):
        flag = ' class="bottleneck"' if s.record_id == bottleneck_id else ''
        rows.append(
            f'<tr{flag}><td>{i}</td><td>L{s.layer}</td>'
            f'<td>{s.x1:.1f},{s.y1:.1f} → {s.x2:.1f},{s.y2:.1f}</td>'
            f'<td>{s.length_mil:.1f}</td><td>{s.width_mil:g}</td>'
            f'<td>{s.resistance_mohm:.3f}</td>'
            f'<td style="color:{_heat_color(s.delta_t_c, result.target_delta_t_c)};font-weight:700">{s.delta_t_c:.2f}</td>'
            f'<td>{s.recommended_width_mil:.1f}</td></tr>'
        )

    wb = (payload or {}).get("writeback") or {}
    drc = (payload or {}).get("cli_drc")
    if drc:
        drc_text = (f'{drc.get("state")} · 违规 {drc.get("totalCount", "?")} 项 · '
                    f'失败规则 {drc.get("failedItems", "?")} 项')
    else:
        drc_text = "未执行（本机无 CLI 或已禁用）"
    drc_gate = wb.get("cli_drc_no_new_violations")
    if drc_gate is True:
        gate = "通过：隔离副本原生 DRC 未新增违规"
    elif drc_gate is False:
        gate = "未通过：隔离副本原生 DRC 新增违规，建议线宽不可直接写回"
    elif wb.get("output_file"):
        gate = "未对比：CLI 原生 DRC 未能执行（" + html.escape(str(wb.get("cli_drc_error") or "未知原因")) + "）"
    else:
        gate = "未超温，无需加宽"

    def li(items: List[str]) -> str:
        return "".join(f"<li>{html.escape(x)}</li>" for x in items)

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>载流温升求解报告 · {html.escape(result.net)}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;font:14px/1.6 "Microsoft YaHei",system-ui,sans-serif;color:#1f2937;background:#eef2f7}}
.wrap{{max-width:1440px;margin:0 auto;padding:24px}}
h1{{font-size:22px;margin:0 0 4px}}h2{{font-size:16px;margin:22px 0 10px}}
.sub{{color:#64748b;margin-bottom:18px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin-bottom:18px}}
.card{{background:#fff;border:1px solid #dce3ec;border-radius:10px;padding:12px 14px;box-shadow:0 1px 2px #0001}}
.card .k{{color:#64748b;font-size:12px}}.card .v{{font-size:20px;font-weight:700}}
.bad{{color:#c62828}}.ok{{color:#1d7a4c}}
.panel{{background:#fff;border:1px solid #dce3ec;border-radius:10px;padding:16px;box-shadow:0 1px 2px #0001}}
.grid{{display:grid;grid-template-columns:1.35fr 1fr;gap:16px}}
@media(max-width:1000px){{.grid{{grid-template-columns:1fr}}}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
th,td{{border-bottom:1px solid #e5eaf1;padding:7px 6px;text-align:left;white-space:nowrap}}
th{{background:#f1f5f9;color:#475569;position:sticky;top:0}}
tr.bottleneck{{background:#fff1f1}}
.legend{{display:flex;gap:14px;align-items:center;font-size:12px;color:#475569;margin-top:6px}}
.dot{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:4px}}
ul{{margin:6px 0;padding-left:20px}}li{{margin:4px 0}}
.note{{background:#fffbeb;border-left:4px solid #d9a02b;padding:10px 12px;border-radius:4px;color:#78550c}}
</style></head><body><div class="wrap">
<h1>板级载流温升求解报告 · {html.escape(result.net)}</h1>
<div class="sub">嘉立创 EDA 专业版 .eprj3 · 板 {html.escape(result.board)} · {html.escape(result.source_label)} → {html.escape(result.sink_label)} · 电流由用户显式给出</div>
<div class="cards">
<div class="card"><div class="k">输入电流</div><div class="v">{result.amps:g} A</div></div>
<div class="card"><div class="k">铜厚（LAYER_PHYS）</div><div class="v">{result.copper_oz:g} oz{'' if not result.copper_oz_assumed else '（假设）'}</div></div>
<div class="card"><div class="k">路径总电阻</div><div class="v">{result.total_resistance_mohm:.2f} mΩ</div></div>
<div class="card"><div class="k">最高温升 / 目标</div><div class="v {'bad' if result.max_delta_t_c > result.target_delta_t_c else 'ok'}">{result.max_delta_t_c:.1f} / {result.target_delta_t_c:g} ℃</div></div>
<div class="card"><div class="k">瓶颈段线宽</div><div class="v">{result.bottleneck.width_mil:g} mil</div></div>
<div class="card"><div class="k">建议加宽至</div><div class="v">{result.bottleneck.recommended_width_mil:.1f} mil</div></div>
</div>
<div class="grid">
<div class="panel"><h2>板级电流路径与温升分布（灰色为同板其它走线）</h2>{''.join(svg)}
<div class="legend"><span><i class="dot" style="background:#2e9e5b"></i>&lt;50% 目标</span>
<span><i class="dot" style="background:#d9a02b"></i>50–100%</span>
<span><i class="dot" style="background:#d64545"></i>超目标</span>
<span><i class="dot" style="background:#1d7a4c"></i>源</span>
<span><i class="dot" style="background:#2364aa"></i>汇</span>
<span>坐标单位 mil，Y 轴已翻转以匹配常规视图</span></div></div>
<div class="panel"><h2>逐段明细（{len(result.segments)} 段）</h2>
<div style="max-height:470px;overflow:auto"><table><thead><tr><th>#</th><th>层</th><th>起→止 (mil)</th><th>长</th><th>线宽</th><th>mΩ</th><th>ΔT℃</th><th>建议宽</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<h2>热目标与工艺约束</h2>
<p>IPC-2221 热力学建议线宽：<b>{result.bottleneck.recommended_width_mil:.1f} mil</b>；
静态间距折算上限：<b>{wb.get('static_spacing_limit_mil', '—')} mil</b>；
DRC 收敛后可直接采用线宽：<b>{wb.get('manufacturable_width_mil', '—')} mil</b>
（该宽度下预计温升 <b>{wb.get('achievable_delta_t_c', '—')} ℃</b>）
{'，仍高于目标，需改布局或增加并联铜/散热过孔' if (wb.get('achievable_delta_t_c') or 0) > result.target_delta_t_c else ''}</p>
{wb.get('iterations') and '<p>DRC 迭代收敛：' + ' → '.join(f"{it['width_mil']:g}mil / {it['drc_count']}项" for it in wb['iterations']) + '</p>' or ''}
<h2>CLI 复验与门禁</h2>
<p>原生 DRC：<b>{html.escape(drc_text)}</b><br>写回门禁：{html.escape(gate)}</p>
{wb.get('output_file') and '<p>隔离副本：<code>' + html.escape(wb['output_file']) + '</code></p>' or ''}
<div class="note"><b>诚实边界</b>：IPC-2221 为保守经验公式，建议线宽是保守上界，未计入铜皮散热、多负载并联分流与过孔载流；不能当作「照抄即可」的量产结论，也不替代 EDA DRC/ERC 与热仿真。</div>
<h2>求解假设</h2><ul>{li(result.assumptions)}</ul>
{result.warnings and '<h2>提示</h2><ul class="bad">' + li(result.warnings) + '</ul>' or ''}
</div></div></div></body></html>"""
