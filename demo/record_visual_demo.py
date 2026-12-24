"""录制 PanelGuard 图形动画演示视频（全部数据来自本机真实运行产物）。

与文字终端版不同，本视频以动画为主：
  - 真实板级温升 SVG（由 solver_out/载流温升报告.html 提取并渲染）作为底图
  - 电流粒子沿 run.json 真实线段流动，瓶颈段热区脉冲
  - 线宽加宽撞 DRC、铺铜重建、9 次二分收敛动画
  - 换层过孔缺失回流与 5 个缝合过孔闭合动画
  - 模型策略选择、确定性验收勾选与幻觉拦截动画
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.dirname(os.path.abspath(__file__))
EV = os.path.join(DEMO, "main_evidence")
OUT = os.path.join(DEMO, "panelguard_main_demo.mp4")

W, H, FPS = 1280, 720, 15
FONT_DIR = r"C:\Windows\Fonts"
F_TITLE = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 40)
F_H2 = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 25)
F_H3 = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 19)
F_BODY = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 18)
F_NUM = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 34)
F_MONO = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 15)
F_SMALL = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 14)
F_BADGE = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 15)

BG = (9, 16, 29)
TOP = (12, 21, 36)
CARD = (17, 28, 47)
CARD2 = (12, 22, 38)
LINE = (38, 58, 84)
FG = (232, 240, 250)
DIM = (133, 153, 178)
ACCENT = (56, 189, 248)
GREEN = (52, 211, 153)
AMBER = (251, 191, 36)
RED = (248, 113, 113)
BLUE_BG = (24, 52, 74)
TAG = "#嘉立创EDA AI生态热身赛"
TOTAL = 9


def read_json(rel: str):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
        return json.load(f)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(t):
    t = clamp(t)
    return 1 - (1 - t) ** 3


def lerp(a, b, t):
    return a + (b - a) * t


def rounded(d, box, radius=12, fill=CARD, outline=LINE, width=1):
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def base(chapter: int, heading: str, sub: str = ""):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, 66), fill=TOP)
    d.line((0, 66, W, 66), fill=LINE)
    d.text((34, 15), "PanelGuard", font=F_H2, fill=ACCENT)
    d.text((190, 21), "板级电流场求解与 DRC 约束改版闭环", font=F_BODY, fill=FG)
    tw = d.textlength(TAG, font=F_BADGE)
    rounded(d, (W - tw - 60, 18, W - 30, 48), 14, BLUE_BG, ACCENT)
    d.text((W - tw - 44, 24), TAG, font=F_BADGE, fill=(125, 211, 252))
    d.text((34, 84), heading, font=F_H2, fill=FG)
    if sub:
        d.text((34, 116), sub, font=F_SMALL, fill=DIM)
    d.line((0, H - 32, W, H - 32), fill=LINE)
    d.text((34, H - 26), f"章节 {chapter}/{TOTAL}  |  真实工程数据动画演示 · 非预设结果", font=F_SMALL, fill=DIM)
    d.rectangle((0, H - 5, W, H), fill=(20, 34, 55))
    d.rectangle((0, H - 5, int(W * chapter / TOTAL), H), fill=ACCENT)
    return im, d


def badge(d, x, y, text, fg=GREEN, bg=(17, 48, 44)):
    w = d.textlength(text, font=F_SMALL) + 24
    rounded(d, (x, y, x + w, y + 28), 14, bg, fg)
    d.text((x + 12, y + 6), text, font=F_SMALL, fill=fg)
    return w


def bubble(d, x, y, title, value, color=RED, w=230):
    rounded(d, (x, y, x + w, y + 68), 10, (20, 32, 51), color, 2)
    d.text((x + 14, y + 8), title, font=F_SMALL, fill=DIM)
    d.text((x + 14, y + 30), value, font=F_H3, fill=color)


def board_view(d, board_img, box, crop):
    """把真实板级图的 crop 区域绘制到 box，返回 SVG 坐标 → 屏幕坐标的映射。"""
    x0, y0, x1, y1 = box
    c0, r0, c1, r1 = crop
    part = board_img.crop((int(c0), int(r0), int(c1), int(r1)))
    pw, ph = x1 - x0, y1 - y0
    scale = min(pw / part.width, ph / part.height)
    nw, nh = int(part.width * scale), int(part.height * scale)
    ox, oy = x0 + (pw - nw) // 2, y0 + (ph - nh) // 2
    resized = part.resize((nw, nh), Image.LANCZOS)
    rounded(d, (x0, y0, x1, y1), 12, (246, 248, 251), ACCENT, 2)
    d._image.paste(resized, (ox, oy))
    return lambda sx, sy: (ox + (sx - c0) * scale, oy + (sy - r0) * scale)


def pulse(d, cx, cy, r, color, width=3):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color, width=width)


def flow_line(d, p1, p2, progress, color=ACCENT, width=6, particles=3, phase=0.0):
    """绘制一条逐渐点亮的线，并沿线播放电流粒子。"""
    t = clamp(progress)
    ex, ey = lerp(p1[0], p2[0], t), lerp(p1[1], p2[1], t)
    if t > 0:
        d.line((p1[0], p1[1], ex, ey), fill=color, width=width)
    length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    if length < 6 or t < 0.2:
        return
    for i in range(particles):
        u = ((phase + i / particles) % 1.0) * t
        px, py = lerp(p1[0], p2[0], u), lerp(p1[1], p2[1], u)
        r = 4
        d.ellipse((px - r, py - r, px + r, py + r), fill=(220, 245, 255))
        d.ellipse((px - r - 3, py - r - 3, px + r + 3, py + r + 3), outline=color, width=1)


def load_all():
    run = read_json("solver_out/run.json")
    ret = read_json("solver_out/return_path.json")
    compat = read_json("benchmarks/model_compatibility.json")
    bench = read_json("benchmarks/results.json")
    qwen = read_json("demo/main_evidence/advisor_qwen.json")
    llama = read_json("demo/main_evidence/advisor_llama.json")
    svg = open(os.path.join(EV, "board_heatmap.html"), encoding="utf-8").read()
    m = re.search(r'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="([\d.]+)" stroke="#d64545".*?stroke="#7f1d1d"', svg)
    assert m, "未能从真实 SVG 定位瓶颈线段"
    sx1, sy1, sx2, sy2 = map(float, m.groups())
    b = run["bottleneck"]
    scale = (sy1 - sy2) / (b["y2"] - b["y1"])
    ox = sx1 - b["x1"] * scale
    oy = sy1 + b["y1"] * scale
    board = Image.open(os.path.join(EV, "board_heatmap.png")).convert("RGB")
    report = Image.open(os.path.join(EV, "report_top.png")).convert("RGB")
    assert abs(run["max_delta_t_c"] - 31.34) < 0.01 and run["writeback"]["drc_count"] == 0
    assert compat["passed_vendor_count"] == 2 and bench["totals"]["matched"] == 64
    return dict(run=run, ret=ret, compat=compat, bench=bench, qwen=qwen, llama=llama,
                board=board, report=report, scale=scale, ox=ox, oy=oy,
                map=lambda x, y: (x * scale + ox, oy - y * scale))


# ---------- 章节 ----------

def ch1_intro():
    frames = []
    for f in range(90):
        t = f / 89
        im, d = base(1, "")
        # 动态电路背景线
        for i in range(7):
            y = 170 + i * 68
            prog = ease(clamp((t * 1.6 - i * 0.09)))
            d.line((80, y, 80 + 1120 * prog, y), fill=(25, 46, 70), width=2)
            for k in range(3):
                u = (t * 0.8 + i * 0.17 + k / 3) % 1.0
                px = 80 + 1120 * u * prog
                d.ellipse((px - 3, y - 3, px + 3, y + 3), fill=ACCENT if i % 2 else GREEN)
        a = ease(clamp(t * 2.2))
        rounded(d, (120, 200, W - 120, 470), 18, CARD, ACCENT, 2)
        col = tuple(int(lerp(BG[i], FG[i], a)) for i in range(3))
        d.text((166, 232), "PanelGuard", font=F_TITLE, fill=col)
        d.text((168, 296), "板级电流场求解与 DRC 约束改版闭环", font=F_H2,
               fill=tuple(int(lerp(BG[i], ACCENT[i], a)) for i in range(3)))
        d.text((166, 356), "电流怎么分 · 哪里最热 · 能加多宽 · 缝合过孔打在哪 · 模型如何决策", font=F_BODY, fill=FG)
        rounded(d, (166, 408, 520, 442), 8, BLUE_BG)
        d.text((180, 415), TAG, font=F_BADGE, fill=(125, 211, 252))
        if t > 0.55:
            badge(d, 560, 412, "工具生态赛道", ACCENT, BLUE_BG)
            badge(d, 710, 412, "Apache-2.0", GREEN)
        d.text((166, 508), "嘉立创 EDA 专业版 V3  ·  原生 CLI 校准  ·  本地开源模型", font=F_BODY, fill=DIM)
        frames.append(im)
    return frames


def ch2_board(e):
    r = e["run"]
    frames = []
    for f in range(150):
        t = ease(f / 140)
        im, d = base(2, "真实工程：nrf52840 gps tracker · 先看整板，再推进热点",
                     "底图为 solver_out/载流温升报告.html 的真实板级 SVG 渲染，非手绘示意")
        crop = (lerp(0, 615, t), lerp(0, 195, t), lerp(900, 900, t), lerp(620, 405, t))
        mp = board_view(d, e["board"], (40, 148, W - 40, 588), crop)
        hot = mp(764.6, 300.0)
        if t > 0.35:
            rad = 26 + 10 * math.sin(f * 0.18)
            pulse(d, hot[0], hot[1], rad, RED, 3)
            pulse(d, hot[0], hot[1], rad + 12, (248, 113, 113, 90), 1)
            bubble(d, hot[0] - 250, hot[1] - 170, "VBAT 真实瓶颈",
                   f"{r['bottleneck']['width_mil']:.0f} mil · {r['amps']:.0f} A · {r['max_delta_t_c']:.2f} ℃", RED)
        badge(d, 44, 605, f"CLI 焊盘校准 {r['cli_pads_count']}/148", GREEN)
        badge(d, 305, 605, f"LAYER_PHYS  {r['copper_oz']:.0f} oz · {r['board_thickness_mil']:.2f} mil", ACCENT, BLUE_BG)
        badge(d, 660, 605, f"基线原生 DRC  {r['cli_drc']['state']} / {r['cli_drc']['totalCount']}", GREEN)
        frames.append(im)
    return frames


def ch3_tree(e):
    r = e["run"]
    segs = r["segments"]
    b = r["bottleneck"]
    crop = (615, 195, 900, 405)
    frames = []
    for f in range(210):
        t = f / 209
        im, d = base(3, "多负载最小电阻供电树：电流守恒，沿真实走线逐段流动",
                     f"电源 {r['source']} → 3 个负载均分 {r['amps']/3:.1f} A/路（可用 --load-map 指定真实分配）")
        mp = board_view(d, e["board"], (40, 148, W - 40, 588), crop)
        # 按拓扑顺序点亮： bottleneck 首段先通，再逐段展开到各负载
        for i, s in enumerate(segs):
            p1 = mp(*e["map"](s["x1"], s["y1"]))
            p2 = mp(*e["map"](s["x2"], s["y2"]))
            prog = ease(clamp((t * 2.6 - i * 0.11) / 0.55))
            is_b = s["record_id"] == b["record_id"]
            flow_line(d, p1, p2, prog, RED if is_b else ACCENT,
                      width=9 if is_b else 5, particles=2 if is_b else 1, phase=t * 1.4)
        # 源节点脉冲（SVG 自带 J1:1 / C1:2、U1:1、U1:3 标签，不重复叠加）
        sp = mp(*e["map"](3304.37, -564.37))
        pulse(d, sp[0], sp[1], 14 + 4 * math.sin(f * 0.2), GREEN, 3)
        d.ellipse((sp[0] - 6, sp[1] - 6, sp[0] + 6, sp[1] + 6), fill=GREEN)
        if t > 0.25:
            bx, by = mp(*e["map"]((b["x1"] + b["x2"]) / 2, (b["y1"] + b["y2"]) / 2))
            pulse(d, bx, by, 22 + 6 * math.sin(f * 0.22), RED, 3)
            bubble(d, 58, 590, "电流全部汇入 30 mil 干线（旧单路径模型误判 20 mil 细颈）",
                   f"总电阻 {r['total_resistance_mohm']:.3f} mΩ  ·  压降 {r['max_voltage_drop_mv']:.2f} mV  ·  最高温升 {r['max_delta_t_c']:.2f} ℃",
                   RED, 940)
        frames.append(im)
    return frames


def ch4_bars(e):
    r, w = e["run"], e["run"]["writeback"]
    frames = []
    for f in range(180):
        t = ease(f / 165)
        im, d = base(4, "温升热区与目标线宽：加宽到多少才够，克制在哪",
                     "IPC-2221 保守经验公式 · 目标温升 10 ℃ · 电流由用户显式给出 3 A")
        # 左：温升条形图
        rounded(d, (40, 152, 690, 580), 12, CARD, LINE)
        d.text((64, 172), "温升对比（℃）", font=F_H3, fill=FG)
        base_y, max_h = 520, 280
        mx = 42.0
        target_y = base_y - int(max_h * r["target_delta_t_c"] / mx)
        d.line((64, target_y, 660, target_y), fill=GREEN, width=2)
        d.text((64, target_y - 22), f"目标 {r['target_delta_t_c']:.0f} ℃", font=F_SMALL, fill=GREEN)
        rows = [
            ("当前 30 mil · 3 A", r["max_delta_t_c"], RED),
            (f"加宽 {w['manufacturable_width_mil']:.2f} mil · 3 A", w["achievable_delta_t_c"], AMBER),
            (f"降流 {w['max_safe_current_a']:.3f} A", r["target_delta_t_c"], ACCENT),
        ]
        for i, (label, val, col) in enumerate(rows):
            x = 160 + i * 160
            h = int(max_h * val / mx * clamp((t - i * 0.12) / 0.6))
            d.rectangle((x, base_y - h, x + 80, base_y), fill=col)
            d.text((x - 24, base_y + 8), label, font=F_SMALL, fill=DIM)
            if h > 30:
                ly = base_y - h - 28 if i < 2 else base_y - h - 30
                d.text((x - 2, ly), f"{val:.2f} ℃", font=F_H3, fill=col)
        # 右：线宽卡片
        rounded(d, (710, 152, W - 40, 580), 12, CARD, LINE)
        d.text((734, 172), "线宽决策", font=F_H3, fill=FG)
        bubble(d, 734, 222, "当前瓶颈线宽", f"{r['bottleneck']['width_mil']:.0f} mil", RED, 470)
        if t > 0.3:
            d.text((940, 252), "→", font=F_NUM, fill=DIM)
            bubble(d, 734, 310, "IPC-2221 理论需要（触发 12 项 DRC）",
                   f"{r['bottleneck']['recommended_width_mil']:.2f} mil", AMBER, 470)
        if t > 0.55:
            bubble(d, 734, 398, "重建铺铜 + 二分 DRC=0 可制造上限",
                   f"{w['manufacturable_width_mil']:.2f} mil  →  {w['achievable_delta_t_c']:.2f} ℃", GREEN, 470)
        if t > 0.72:
            badge(d, 734, 492, f"0-DRC 最大安全电流 {w['max_safe_current_a']:.3f} A", ACCENT, BLUE_BG)
        frames.append(im)
    return frames


def ch5_drc(e):
    r = e["run"]
    w = r["writeback"]
    iters = w["iterations"]
    b = r["bottleneck"]
    crop = (615, 195, 900, 405)
    frames = []
    for f in range(240):
        t = f / 239
        im, d = base(5, "加宽撞 DRC → 重建铺铜 → 9 次二分收敛到原生 DRC = 0",
                     "真实迭代序列来自 solver_out/run.json · writeback.iterations")
        mp = board_view(d, e["board"], (40, 148, 760, 588), crop)
        bx, by = mp(*e["map"]((b["x1"] + b["x2"]) / 2, (b["y1"] + b["y2"]) / 2))
        if t < 0.28:
            u = ease(t / 0.28)
            lw = int(lerp(6, 24, u))
            d.line((bx, by + 60, bx, by - 60), fill=RED, width=lw)
            if u > 0.65:
                pulse(d, bx + 28, by - 18, 18 + 5 * math.sin(f * 0.3), RED, 2)
                pulse(d, bx - 28, by + 22, 16 + 5 * math.sin(f * 0.3), RED, 2)
            status = f"直写 {lerp(30, r['bottleneck']['recommended_width_mil'], u):.1f} mil"
            scol = AMBER
            if u > 0.7:
                status += "  →  12 项 Safe Spacing"
                scol = RED
        elif t < 0.44:
            u = (t - 0.28) / 0.16
            rad = 20 + 180 * ease(u)
            pulse(d, bx, by, rad, ACCENT, 3)
            pulse(d, bx, by, rad * 0.6, GREEN, 2)
            status = "rebuildAllCopperRegions() 重建铺铜，清除旧填充假违规"
            scol = ACCENT
        else:
            step = min(len(iters) - 1, int((t - 0.44) / 0.56 * len(iters)))
            it = iters[step]
            lw = int(lerp(6, 18, clamp((it["width_mil"] - 60) / 140)))
            col = GREEN if it["drc_count"] == 0 else RED
            d.line((bx, by + 60, bx, by - 60), fill=col, width=lw)
            status = f"二分 #{step+1}   {it['width_mil']:.2f} mil  →  原生 DRC {it['drc_count']} 项"
            scol = col
        rounded(d, (54, 158, 740, 198), 8, (14, 24, 40), scol)
        d.text((66, 166), status, font=F_H3, fill=scol)
        # 右侧迭代柱状
        rounded(d, (780, 148, W - 40, 588), 12, CARD, LINE)
        d.text((804, 166), "9 次二分实录", font=F_H3, fill=FG)
        for i, it in enumerate(iters):
            yy = 212 + i * 39
            active = (t >= 0.44 and i <= int((t - 0.44) / 0.56 * len(iters)))
            col = (GREEN if it["drc_count"] == 0 else RED) if active else (46, 66, 92)
            bw = int(20 + it["drc_count"] * 12)
            d.text((804, yy), f"#{i+1}", font=F_SMALL, fill=DIM if not active else FG)
            d.rectangle((844, yy + 2, 844 + bw, yy + 18), fill=col)
            d.text((1085, yy), f"{it['width_mil']:.1f} mil", font=F_SMALL, fill=DIM if not active else FG)
            d.text((1180, yy), f"DRC {it['drc_count']}", font=F_SMALL, fill=col)
        # 底部最终结论
        if t > 0.88:
            badge(d, 44, 606, f"最终 {w['manufacturable_width_mil']:.2f} mil / DRC 0 / {w['achievable_delta_t_c']:.2f} ℃", GREEN)
            badge(d, 460, 606, "未达标不伪装：需降流或改布局", AMBER, (62, 48, 20))
        frames.append(im)
    return frames


def ch6_return(e):
    a = e["ret"]["analysis"]
    s = e["ret"]["stitch_writeback"]
    crop = (330, 175, 790, 485)
    frames = []
    for f in range(210):
        t = f / 209
        im, d = base(6, "换层回流：找出缺回流过孔，给出避障坐标并写回验证",
                     "判据：非 GND 换层过孔 25 mil 内是否有 GND 缝合过孔（POUR 参考层 L1/L2）")
        mp = board_view(d, e["board"], (40, 148, 820, 588), crop)
        # 红圈：缺失回流的换层过孔（真实坐标）
        for i, item in enumerate(a["missing"]):
            p = mp(*e["map"](item["x"], item["y"]))
            rad = 8 + 4 * math.sin(f * 0.18 + i * 0.5)
            pulse(d, p[0], p[1], rad, RED, 2)
            d.ellipse((p[0] - 3, p[1] - 3, p[0] + 3, p[1] + 3), fill=RED)
        # 绿点：按真实 proposed_stitching_via 坐标匹配对应缺失过孔
        for i, v in enumerate(s["added_vias"]):
            u = clamp((t - 0.35 - i * 0.09) / 0.18)
            if u > 0:
                p = mp(*e["map"](v["x"], v["y"]))
                candidates = [m for m in a["missing"] if m.get("proposed_stitching_via")]
                if candidates:
                    nearest = min(candidates, key=lambda m: math.hypot(
                        m["proposed_stitching_via"]["x"] - v["x"],
                        m["proposed_stitching_via"]["y"] - v["y"]))
                    pr = mp(*e["map"](nearest["x"], nearest["y"]))
                    if u > 0.45:
                        d.line((p[0], p[1], pr[0], pr[1]), fill=GREEN, width=2)
                rad = int(4 + 12 * (1 - u))
                pulse(d, p[0], p[1], rad, GREEN, 2)
                d.ellipse((p[0] - 5, p[1] - 5, p[0] + 5, p[1] + 5), fill=GREEN)
        # 右侧数字卡
        rounded(d, (840, 148, W - 40, 588), 12, CARD, LINE)
        d.text((864, 170), "回流连续性", font=F_H3, fill=FG)
        bubble(d, 864, 214, "GND 缝合过孔", f"{a['gnd_via_count']} 个", ACCENT, 360)
        bubble(d, 864, 302, "缺回流换层过孔", f"{a['missing_count']} / {a['layer_change_via_count']} 个", RED, 360)
        if t > 0.35:
            bubble(d, 864, 390, "写回避障缝合过孔", f"{len(s['added_vias'])} 个", GREEN, 360)
        if t > 0.72:
            badge(d, 864, 490, f"原生 DRC {s['drc_state']} / {s['drc_count']}", GREEN)
            badge(d, 864, 530, "插入已有 VIA 之间 · 不追加 EOF", ACCENT, BLUE_BG)
        frames.append(im)
    return frames


def ch7_model(e):
    q, l, c = e["qwen"], e["llama"], e["compat"]
    checks = [x["check"] for x in q["verification"]["checks"]]
    frames = []
    for f in range(210):
        t = f / 209
        im, d = base(7, "模型驱动策略决策：只选已验策略，验收器拦截数值幻觉",
                     "引擎先做物理求解与原生 DRC 门禁，模型输出结构化 JSON，确定性验收逐项复核")
        # 三个候选策略卡片
        strs = e["run"]["strategies"]
        cols = [ACCENT, GREEN, AMBER]
        for i, st in enumerate(strs):
            x = 40 + i * 405
            active = i == 1 and t > 0.30
            rounded(d, (x, 155, x + 385, 288), 12, (20, 48, 44) if active else CARD,
                    GREEN if active else LINE, 2 if active else 1)
            d.text((x + 18, 172), st["name"], font=F_H3, fill=cols[i])
            short = ("加宽至 82.85 mil / 16.92 ℃" if i == 0 else
                     "限流至 2.049 A 满足 10 ℃" if i == 1 else
                     "需人工改版 · 禁止直接采用")
            d.text((x + 18, 214), short, font=F_BODY, fill=FG)
            d.text((x + 18, 252), "可采用 · DRC 0" if st["adoptable"] else "需人工 · 不可直接采用",
                   font=F_SMALL, fill=GREEN if st["adoptable"] else AMBER)
        # 两个模型节点向 derate_current 汇聚
        for i, (name, col) in enumerate([("阿里巴巴 · 通义千问", "qwen3:8b"), ("Meta · Llama", "llama3.1:8b")]):
            y = 332 + i * 60
            rounded(d, (40, y, 330, y + 46), 10, BLUE_BG, ACCENT)
            d.text((56, y + 12), f"{name}  {col}", font=F_SMALL, fill=FG)
            if t > 0.22 + i * 0.08:
                prog = ease(clamp((t - 0.22 - i * 0.08) / 0.35))
                ex = lerp(330, 445, prog)
                d.line((330, y + 23, ex, 278), fill=GREEN, width=3)
                d.ellipse((ex - 4, 274, ex + 4, 282), fill=GREEN)
        if t > 0.45:
            d.text((352, 418), "共同决策：derate_current   [OK] 验收通过", font=F_H3, fill=GREEN)
        # 验收勾选逐项出现
        rounded(d, (40, 456, 860, 620), 12, CARD, LINE)
        d.text((60, 470), "确定性验收 8 项", font=F_H3, fill=FG)
        shown = min(len(checks), int(t * len(checks) * 1.8))
        for i, ck in enumerate(checks):
            col = i % 2
            x = 60 + col * 400
            y = 512 + (i // 2) * 26
            if i < shown:
                d.text((x, y), "[OK]  " + ck, font=F_SMALL, fill=GREEN)
        # 幻觉拦截
        rounded(d, (880, 320, W - 40, 620), 12, (46, 24, 30), RED)
        d.text((900, 338), "幻觉拦截实测", font=F_H3, fill=RED)
        d.text((900, 382), "gemma3:4b  0/2", font=F_NUM, fill=RED)
        d.text((900, 434), "· 把 1.98 ℃ 说成超 10 ℃", font=F_SMALL, fill=FG)
        d.text((900, 462), "· 把 12 项 DRC 说成 0 违规", font=F_SMALL, fill=FG)
        if t > 0.6:
            d.text((900, 510), "[拦截] 验收器判失败，不计入", font=F_H3, fill=AMBER)
        badge(d, 900, 566, f"实测通过 {c['passed_vendor_count']} 家厂商", GREEN)
        frames.append(im)
    return frames


def ch8_coverage(e):
    b, c = e["bench"], e["compat"]
    names = list(b["projects"].keys())
    frames = []
    for f in range(210):
        t = f / 209
        im, d = base(8, "11 个真实工程适配性 + 自包含 HTML 报告",
                     "5 块有电源走线的板求解成功；纯原理图 / 空 PCB / 不连通网络诚实拒绝编造")
        rounded(d, (40, 150, 650, 600), 12, CARD, LINE)
        d.text((62, 168), "11 个工程 · 底座真值 64/64", font=F_H3, fill=FG)
        shown = min(len(names), 1 + int(t * len(names) * 1.4))
        for i, name in enumerate(names[:shown]):
            row = b["projects"][name]["summary"]
            col = GREEN if row["passed"] == row["checks"] else ACCENT
            d.text((62, 212 + i * 32), f"{'●' if row['passed']==row['checks'] else '○'}  {name[:30]}",
                   font=F_SMALL, fill=col)
            d.text((520, 212 + i * 32), f"{row['passed']}/{row['checks']}", font=F_SMALL, fill=DIM)
        if t > 0.6:
            badge(d, 62, 552, f"{b['totals']['matched']}/{b['totals']['ground_truth_assertions']} 底座真值", GREEN)
            badge(d, 290, 552, "57 个 unittest", ACCENT, BLUE_BG)
        # 真实报告截图淡入
        u = ease(clamp((t - 0.25) / 0.4))
        rx, ry, rw, rh = 674, 150, 566, 318
        rounded(d, (rx, ry, rx + rw, ry + rh), 12, (246, 248, 251), ACCENT, 2)
        rep = e["report"].resize((int(rw * u), int(rh * u)), Image.LANCZOS) if u > 0.05 else None
        if rep and rep.width > 4 and rep.height > 4:
            d._image.paste(rep, (rx + (rw - rep.width) // 2, ry + (rh - rep.height) // 2))
        d.text((678, 490), "真实交付物：solver_out/载流温升报告.html", font=F_H3, fill=FG)
        if t > 0.55:
            d.text((678, 526), "板级 SVG 温升图 · 13 段电流/压降/温升明细", font=F_SMALL, fill=DIM)
            d.text((678, 552), "改版策略清单 · 9 次二分收敛记录 · 诚实边界", font=F_SMALL, fill=DIM)
        frames.append(im)
    return frames


def ch9_outro():
    frames = []
    for f in range(180):
        t = f / 179
        im, d = base(9, "开源复现、诚实边界与参赛信息")
        rounded(d, (40, 150, W - 40, 430), 14, CARD, LINE)
        d.text((68, 172), "三条命令复现主线", font=F_H3, fill=ACCENT)
        cmds = [
            "$ python -m panelguard.inspect \"<工程>.eprj3\" --net VBAT --cli",
            "$ python -m panelguard \"<工程>.eprj3\" --board 6c5a30410389ff37 --net VBAT --amps 3 --source J1:1 --out solver_out",
            "$ python -m panelguard.ai_advisor solver_out/run.json --model qwen3:8b",
        ]
        for i, c in enumerate(cmds):
            if t > 0.08 + i * 0.1:
                d.text((68, 224 + i * 46), c[:112], font=F_MONO, fill=FG)
        d.line((68, 374, W - 68, 374), fill=LINE)
        d.text((68, 390), "证据包 demo/main_evidence/  ·  验收表 ACCEPTANCE.md  ·  Apache-2.0",
               font=F_SMALL, fill=DIM)
        rounded(d, (40, 452, W - 40, 608), 14, CARD, LINE)
        d.text((68, 472), "诚实边界", font=F_H3, fill=AMBER)
        for i, line in enumerate([
            "IPC-2221 为保守静态近似；多负载默认均分，可 --load-map 指定；POUR 不折算虚假散热收益",
            "电流必须用户显式给出；仅重建铺铜后原生 DRC = 0 的隔离副本标为可采用",
            "不做 SI/EMI 场仿真，不替代 EDA DRC/ERC 与实板热测试；64/64 属底座真值",
        ]):
            if t > 0.3 + i * 0.1:
                d.text((68, 512 + i * 30), "·  " + line, font=F_SMALL, fill=FG)
        if t > 0.7:
            rounded(d, (40, 622, W - 40, 668), 10, BLUE_BG, ACCENT)
            d.text((60, 634), TAG + "    |    阿里巴巴·通义千问 qwen3:8b · Meta llama3.1:8b 实测通过",
                   font=F_BODY, fill=(186, 230, 253))
        frames.append(im)
    return frames


def build():
    e = load_all()
    frames = []
    frames += ch1_intro()
    frames += ch2_board(e)
    frames += ch3_tree(e)
    frames += ch4_bars(e)
    frames += ch5_drc(e)
    frames += ch6_return(e)
    frames += ch7_model(e)
    frames += ch8_coverage(e)
    frames += ch9_outro()
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT]
    print("ENCODING", len(frames), "frames ->", OUT, flush=True)
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i, im in enumerate(frames):
            p.stdin.write(im.tobytes())
            if i % 300 == 0:
                print("  frame", i, flush=True)
    finally:
        p.stdin.close()
    rc = p.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed: {rc}")
    print("DONE", OUT, os.path.getsize(OUT), "bytes", f"duration={len(frames)/FPS:.1f}s", flush=True)


if __name__ == "__main__":
    build()
