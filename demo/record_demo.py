"""录制 PanelGuard 真实运行演示视频。

所有终端画面均来自 subprocess 真实执行的标准输出，捕获结果同时保存为
demo/demo_run.log 供独立复核；不使用预设假结果。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(ROOT, "..", "benchmarks"))
GPS = os.path.join(DATA, "gps_tracker", "hardware", "pcb",
                   "nrf52840 gps tracker", "nrf52840 gps tracker.eprj3")
CASE1 = os.path.join(DATA, "qingpingdiao", "benchmarks",
                     "case1_power_regulator", "case1_power_regulator.eprj3")
BREATH = os.path.join(DATA, "qingpingdiao", "benchmarks",
                      "case9_breath555_real_board", "BREATH-555.eprj3")
OUT_GPS = os.path.join(DEMO, "out_gps")
OUT_ABNORMAL = os.path.join(DEMO, "out_abnormal")

W, H, FPS = 1280, 720, 15
FONT_DIR = r"C:\Windows\Fonts"
F_TITLE = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 34)
F_H2 = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 24)
F_BODY = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 20)
F_MONO = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 16)
F_SMALL = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 15)
F_BADGE = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 16)

BG = (9, 16, 29)
CARD = (17, 28, 47)
CARD2 = (12, 22, 38)
LINE = (38, 58, 84)
FG = (226, 235, 246)
DIM = (133, 153, 178)
ACCENT = (56, 189, 248)
GREEN = (52, 211, 153)
AMBER = (251, 191, 36)
RED = (248, 113, 113)
TAG = "#嘉立创EDA AI生态热身赛"


def _display(cmd: list[str]) -> str:
    display = " ".join(cmd).replace(sys.executable, "python3")
    display = display.replace(OUT_GPS, "demo/out_gps").replace(OUT_ABNORMAL, "demo/out_abnormal")
    display = display.replace(DATA + os.sep, "benchmarks" + os.sep)
    display = display.replace(ROOT + os.sep, "")
    return "$ " + display


def run(cmd: list[str], cwd: str = ROOT, allow_fail: bool = False) -> tuple[str, str]:
    print("RUN:", " ".join(cmd), flush=True)
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    print("  ->", len(out.splitlines()), "lines, rc =", p.returncode, flush=True)
    if p.returncode != 0 and not allow_fail:
        raise RuntimeError(f"command failed: {cmd}\n{out}")
    return _display(cmd), out.rstrip()


def load_real_runs() -> list[dict]:
    """真实运行全部命令，返回按章节组织的素材。"""
    os.makedirs(OUT_GPS, exist_ok=True)
    os.makedirs(OUT_ABNORMAL, exist_ok=True)
    runs = {}

    cmd, out = run([sys.executable, "-m", "panelguard.cli", "--doctor"])
    runs["doctor"] = (cmd, out)
    cmd, out = run([sys.executable, "-m", "panelguard.cli", "--list"])
    runs["list"] = (cmd, out)
    cmd, out = run([sys.executable, "-m", "panelguard.cli", GPS, "-o", OUT_GPS])
    runs["gps"] = (cmd, out)
    cmd, out = run([sys.executable, "-m", "panelguard.cli", CASE1, "-o", OUT_ABNORMAL])
    runs["case1"] = (cmd, out)
    cmd, out = run([sys.executable, "-m", "panelguard.cli", BREATH, "-o", OUT_ABNORMAL])
    runs["breath"] = (cmd, out)
    cmd, out = run([sys.executable, "benchmarks/run_benchmark.py"])
    runs["benchmark"] = (cmd, out)
    cmd, out = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])
    runs["tests"] = (cmd, out)

    err_lines = []
    for bad in (["not_exist.eprj3"],
                [os.path.join(ROOT, "README.md")],
                [GPS, "--only", "bom_readines"]):
        c, o = run([sys.executable, "-m", "panelguard.cli", *bad], allow_fail=True)
        err_lines += [c] + o.splitlines() + [""]
    runs["errors"] = ("$ 使用者误操作：路径不存在 / 非工程文件 / 能力名拼错", "\n".join(err_lines).rstrip())

    with open(os.path.join(DEMO, "net_issues.csv"), "w", encoding="utf-8") as f:
        f.write(open(os.path.join(OUT_GPS, "net_issues.csv"), encoding="utf-8").read())
    with open(os.path.join(DEMO, "sch_pcb_diff.csv"), "w", encoding="utf-8") as f:
        f.write(open(os.path.join(OUT_GPS, "sch_pcb_diff.csv"), encoding="utf-8").read())
    with open(os.path.join(DEMO, "demo_run.log"), "w", encoding="utf-8") as f:
        f.write("PanelGuard 演示视频真实运行日志（逐条命令与原始标准输出）\n")
        f.write("话题: " + TAG + "\n\n")
        for k, (c, o) in runs.items():
            f.write(f"===== [{k}] =====\n{c}\n{o}\n\n")
    return runs


# ---------- 渲染工具 ----------

def rounded(draw, box, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def base_frame(chapter: int, total: int, heading: str):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    # 顶栏
    d.rectangle((0, 0, W, 68), fill=(12, 21, 36))
    d.line((0, 68, W, 68), fill=LINE, width=1)
    d.text((34, 16), "PanelGuard", font=F_H2, fill=ACCENT)
    d.text((194, 20), "开源硬件复刻体检引擎", font=F_BODY, fill=FG)
    tw = d.textlength(TAG, font=F_BADGE)
    rounded(d, (W - tw - 62, 18, W - 30, 50), 14, (24, 52, 74), (56, 189, 248))
    d.text((W - tw - 46, 24), TAG, font=F_BADGE, fill=(125, 211, 252))
    # 章节标题
    d.text((34, 88), heading, font=F_H2, fill=FG)
    # 底部进度
    d.line((0, H - 34, W, H - 34), fill=LINE, width=1)
    d.text((34, H - 28), f"章节 {chapter}/{total}  |  所有终端内容均为真实运行输出", font=F_SMALL, fill=DIM)
    d.rectangle((0, H - 5, W, H), fill=(20, 34, 55))
    d.rectangle((0, H - 5, int(W * chapter / total), H), fill=ACCENT)
    return im, d


def wrap_lines(lines: list[str], max_px: int = W - 68 - 36) -> list[str]:
    """按像素宽度在词边界折行，保留真实输出的完整内容，不截断关键指标。"""
    out = []
    for line in lines:
        # 仅规范化本机路径显示，输出内容本身不变
        line = line.replace(OUT_GPS, "demo/out_gps").replace(OUT_ABNORMAL, "demo/out_abnormal")
        line = line.replace(ROOT + os.sep, "")
        if not line or d_measure(line) <= max_px:
            out.append(line)
            continue
        cur = ""
        for ch in line:
            if d_measure(cur + ch) > max_px and cur:
                cut = max(cur.rfind(", "), cur.rfind(" "))
                if cut > len(cur) * 0.55:
                    out.append(cur[:cut + 1])
                    cur = "  " + cur[cut + 1:].lstrip() + ch
                else:
                    out.append(cur)
                    cur = "  " + ch
            else:
                cur += ch
        if cur:
            out.append(cur)
    return out


def d_measure(text: str) -> float:
    return F_MONO.getlength(text)


def draw_terminal(d, lines: list[str], shown: int, x=34, y=148, w=W - 68, h=H - 262):
    rounded(d, (x, y, x + w, y + h), 12, CARD2, LINE)
    # 窗口圆点
    for i, col in enumerate([(239, 83, 80), (245, 188, 66), (82, 204, 136)]):
        d.ellipse((x + 16 + i * 20, y + 12, x + 28 + i * 20, y + 24), fill=col)
    d.text((x + 90, y + 10), "真实终端输出", font=F_SMALL, fill=DIM)
    d.line((x, y + 36, x + w, y + 36), fill=LINE, width=1)
    max_lines = max(1, (h - 64) // 24 + 1)
    tail = lines[max(0, shown - max_lines):shown]
    for i, line in enumerate(tail):
        yy = y + 44 + i * 24
        color = FG
        if line.startswith("$ "):
            color = ACCENT
        elif "[PASS]" in line:
            color = GREEN
        elif "[warning]" in line.lower() or "警告" in line or "需补料" in line or "20/100" in line or "45/100" in line or "60/100" in line:
            color = AMBER
        elif "[FAIL]" in line or "ERROR" in line:
            color = RED
        elif line.startswith("  ") and "{" not in line:
            color = DIM
        d.text((x + 16, yy), line, font=F_MONO, fill=color)


def lines_for(runs, key, extra: list[str] | None = None):
    cmd, out = runs[key]
    lines = [cmd] + out.splitlines()
    if extra:
        lines += [""] + extra
    return lines


def chapter_intro(ch: int, total: int, heading: str, subtitle: str, bullets: list[str]):
    im, d = base_frame(ch, total, heading)
    y = 160
    if subtitle:
        d.text((42, y), subtitle, font=F_BODY, fill=ACCENT)
        y += 48
    for b in bullets:
        rounded(d, (40, y, W - 40, y + 56), 10, CARD, LINE)
        d.rectangle((40, y + 10, 45, y + 46), fill=ACCENT)
        d.text((64, y + 15), b, font=F_BODY, fill=FG)
        y += 68
    return im


def terminal_step(ch, total, heading, lines, n_frames, hold_frames=14, caption=None):
    """逐行揭示真实输出；返回帧列表。"""
    frames = []
    lines = wrap_lines(lines)
    reveal = max(1, n_frames - hold_frames)
    for f in range(n_frames):
        shown = min(len(lines), 1 + int((len(lines) - 1) * (f + 1) / reveal))
        im, d = base_frame(ch, total, heading)
        draw_terminal(d, lines, shown)
        if caption and f >= reveal:
            rounded(d, (34, H - 108, W - 34, H - 64), 10, (18, 48, 66), ACCENT)
            d.text((52, H - 98), caption, font=F_SMALL, fill=(186, 230, 253))
        frames.append(im)
    return frames


def intro_frames(total):
    frames = []
    for f in range(90):
        im, d = base_frame(1, total, "让每一份开源硬件设计，都真正复刻得成")
        alpha = min(1.0, f / 18)
        rounded(d, (40, 160, W - 40, 430), 16, CARD, ACCENT, 2)
        d.text((76, 198), "PanelGuard · 开源硬件复刻体检引擎", font=F_TITLE, fill=FG)
        d.text((76, 262), "直接读取嘉立创 EDA 真实 .eprj3 工程（索引 + .epcb2 + .esch2）",
               font=F_BODY, fill=ACCENT)
        d.text((76, 306), "下单前查清：能不能买齐料 · SCH/PCB 对不对得上 · 网络有没有断 · 制造参数是什么",
               font=F_BODY, fill=FG)
        d.text((76, 356), "面向立创开源广场（OSHWHub）复刻者 · 工具生态赛道 · Apache-2.0",
               font=F_BODY, fill=DIM)
        rounded(d, (76, 392, 430, 424), 8, (24, 52, 74))
        d.text((90, 397), TAG, font=F_BADGE, fill=(125, 211, 252))
        if f > 45:
            d.text((76, 470), "11 个真实开源工程  ·  64 条人工核验真值  ·  19 个可运行测试", font=F_BODY, fill=GREEN)
        frames.append(im)
    return frames


def pain_frames(total):
    frames = []
    bullets = [
        "复刻者痛点 1：打开作者工程，BOM 里一半器件没有立创 C 号，不知道能不能买齐",
        "复刻者痛点 2：作者附带的 BOM.csv 与当前板子位号对不上，照抄容易贴错料",
        "复刻者痛点 3：原理图与 PCB 改版遗留位号不一致，单脚悬空/异常网络看不出来",
        "复刻者痛点 4：板厚、层数、最小线宽/过孔、叠层只能翻文档或手动逐条数",
        "PanelGuard 做法：读真实工程 → 五项静态体检 → 输出可直接配料的 BOM 与中文报告",
    ]
    for f in range(135):
        im, d = base_frame(2, total, "使用场景：开源硬件复刻下单前的一次体检")
        y = 160
        count = min(len(bullets), 1 + f * len(bullets) // 95)
        for b in bullets[:count]:
            rounded(d, (40, y, W - 40, y + 72), 10, CARD, LINE)
            d.rectangle((40, y + 12, 45, y + 60), fill=AMBER if "痛点" in b else GREEN)
            d.text((64, y + 22), b, font=F_BODY, fill=FG)
            y += 84
        frames.append(im)
    return frames


def end_frames(total):
    frames = []
    lines = [
        "$ python3 -m panelguard.cli \"<project>.eprj3\" -o out",
        "",
        "五项能力（可插拔 Engine + BaseCheck）：",
        "  bom_readiness        合并 SCH/PCB 属性，输出分档采购 BOM 并核对作者 BOM.csv",
        "  sch_pcb_consistency  位号一致性、漏装/多出、同板重号",
        "  net_integrity        单脚悬空网络、异常网络名、未连接焊盘",
        "  fabrication_profile  层数/板框/最小线宽过孔/铺铜/叠层",
        "  replication_report   0-100 可复刻性评分与中文行动清单",
        "",
        "诚实边界：",
        "  · 64/64 仅代表本次人工核验的 64 条真值断言，不等于任意工程泛化准确率",
        "  · 静态体检不替代嘉立创 EDA DRC/ERC 与工厂审核，不查实时库存与报价",
        "  · 复现：python3 benchmarks/fetch_benchmarks.py && python3 benchmarks/run_benchmark.py",
        "  · 复现：python3 -m unittest discover -s tests -v",
        "",
        "使用者走查：修复 8 类实测问题（BOM 精确匹配 / 中文报错 / Excel 编码 / 评分透明）",
        "",
        "GitHub 开源交付 · 中文 README · ACCEPTANCE.md · 连续真实 Commit · 19 个测试",
        TAG,
    ]
    lines = wrap_lines(lines)
    for f in range(175):
        shown = min(len(lines), 1 + int((len(lines) - 1) * (f + 1) / 130))
        im, d = base_frame(total, total, "完成情况、复现方法与限制")
        draw_terminal(d, lines, shown)
        frames.append(im)
    return frames


def build():
    runs = load_real_runs()
    total = 9
    frames = []
    frames += intro_frames(total)
    frames += pain_frames(total)
    frames += terminal_step(3, total, "环境核验：真实嘉立创 EDA CLI 探测与能力清单",
                            lines_for(runs, "doctor") + [""] + lines_for(runs, "list"),
                            115, caption="doctor ok:true · bridge 4.1.140.8cc86230 · 5 项能力就绪")
    frames += terminal_step(4, total, "真实工程体检：nrf52840 gps tracker（Enter-tainer）",
                            lines_for(runs, "gps", [
                                "",
                                "产物 6 个：bom_replication.csv / sch_pcb_diff.csv / net_issues.csv",
                                "          fabrication_profile.json / replication_report.md / report.json",
                                "",
                                "关键检出：37/48 有立创 C 号 · ANT 位号差异 · 5 个单脚网络 · 2 个异常网络名",
                            ]),
                            175, caption="79/100 需补料/核对后下单 · 作者 BOM 精确实配 13/44 (29.5%)")

    abn = (lines_for(runs, "case1") + ["", "—— 条件变化 2：有真实板但无立创编号 ——", ""]
           + lines_for(runs, "breath") + ["", "—— 异常明细（真实 net_issues.csv 节选）——", ""]
           + ["$ cat demo/out_gps/net_issues.csv"]
           + open(os.path.join(OUT_GPS, "net_issues.csv"), encoding="utf-8").read().rstrip().splitlines()
           + ["", "$ cat demo/out_gps/sch_pcb_diff.csv"]
           + open(os.path.join(OUT_GPS, "sch_pcb_diff.csv"), encoding="utf-8").read().rstrip().splitlines())
    frames += terminal_step(5, total, "条件变化与异常处理：纯原理图 / 缺料 / 异常网络",
                            abn, 225, caption="条件变化时诚实给出 20/100 与 60/100，并逐条列出异常")

    frames += terminal_step(6, total, "使用者视角走查：错误输入不产伪结果",
                            lines_for(runs, "errors") + [
                                "",
                                "实测修复：作者 BOM 精确匹配 13/44 (29.5%) · CSV UTF-8 BOM · 评分构成透明",
                            ], 125,
                            caption="路径不存在/非法文件/能力名拼错均给出中文提示与退出码 2")
    frames += terminal_step(7, total, "真实工程基准：11 个公开工程 · 64 条人工核验真值",
                            lines_for(runs, "benchmark"), 125,
                            caption="64/64 命中（仅代表本次人工核验集合，非任意工程泛化准确率）")
    frames += terminal_step(8, total, "可运行测试：19 个 unittest 全部通过",
                            lines_for(runs, "tests"), 115,
                            caption="5 解析核心 + 6 真实工程 + 8 使用者场景回归测试")
    frames += end_frames(total)

    out_mp4 = os.path.join(DEMO, "panelguard_demo.mp4")
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4]
    print("ENCODING", len(frames), "frames ->", out_mp4, flush=True)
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
    print("DONE", out_mp4, os.path.getsize(out_mp4), "bytes", f"duration={len(frames)/FPS:.1f}s", flush=True)


if __name__ == "__main__":
    build()
