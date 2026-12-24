"""使用者视角走查测试：错误输入、Excel 中文、报告可读性、产物复用与入口。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from benchmarks.run_benchmark import find_projects
from panelguard.cli import main
from panelguard.eprj3 import load_project
from panelguard import default_engine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _gps() -> str:
    for p in find_projects():
        if os.path.basename(p) == "nrf52840 gps tracker.eprj3":
            return p
    raise FileNotFoundError("未找到真实基准工程，请先运行 python benchmarks/fetch_benchmarks.py")


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


class TestUsability(unittest.TestCase):
    def test_1_missing_path_friendly_error(self):
        """路径不存在时给出中文提示与拉取命令，不抛 Traceback。"""
        with tempfile.TemporaryDirectory() as td:
            rc, _, err = _run(["not_exist.eprj3", "-o", td])
        self.assertEqual(rc, 2)
        self.assertIn("找不到工程路径", err)
        self.assertIn("fetch_benchmarks.py", err)
        self.assertNotIn("Traceback", err)

    def test_2_non_project_file_rejected(self):
        """传 README.md 等非工程文件不得被静默当成空工程并产出报告。"""
        with tempfile.TemporaryDirectory() as td:
            rc, _, err = _run([os.path.join(ROOT, "README.md"), "-o", td])
            self.assertEqual(rc, 2)
            self.assertIn("不是有效的", err)
            self.assertFalse(os.path.exists(os.path.join(td, "report.json")))

    def test_3_unknown_check_name_rejected(self):
        """--only 拼错能力名时明确报错并列出可用能力。"""
        rc, _, err = _run([_gps(), "--only", "bom_readines"])
        self.assertEqual(rc, 2)
        self.assertIn("未知能力", err)
        self.assertIn("bom_readiness", err)

    def test_4_csv_has_utf8_bom_for_excel(self):
        """所有 CSV 带 UTF-8 BOM，Windows Excel 双击打开中文不乱码。"""
        with tempfile.TemporaryDirectory() as td:
            rc, _, _ = _run([_gps(), "-o", td])
            self.assertEqual(rc, 0)
            for name in ("bom_replication.csv", "lcsc_order_list.csv", "author_bom_diff.csv",
                         "net_issues.csv", "sch_pcb_diff.csv"):
                with open(os.path.join(td, name), "rb") as f:
                    self.assertEqual(f.read(3), b"\xef\xbb\xbf", name)

    def test_5_author_bom_crosscheck_matches_its_board(self):
        """作者 BOM 按位号精确匹配并按板识别：13/13 对应 v1 prototype，不与 v2.1 混算。"""
        results = default_engine().run(load_project(_gps()))
        cross = results["bom_readiness"].metrics["author_bom_crosscheck"]
        self.assertEqual(cross["board"], "PCB_meshtastic nrf52840 prototype")
        self.assertEqual(cross["matched_in_author_bom"], 13)
        self.assertEqual(cross["board_designators"], 13)
        self.assertAlmostEqual(cross["match_rate"], 1.0, places=4)
        # PCB1 有 4 个位号与作者 BOM 同名（C2/R5/R6/U4），但器件完全不同，
        # 因此按命中率 13/13 可唯一确定作者 BOM 属于 prototype 板
        self.assertEqual(cross["per_board"]["PCB1"]["matched_in_author_bom"], 4)

    def test_6_report_is_human_readable_and_transparent(self):
        """中文报告含评分构成表与异常明细，不再 dump 原始 dict。"""
        with tempfile.TemporaryDirectory() as td:
            _run([_gps(), "-o", td])
            with open(os.path.join(td, "replication_report.md"), encoding="utf-8") as f:
                text = f.read()
            with open(os.path.join(td, "report.json"), encoding="utf-8") as f:
                meta = json.load(f)
        self.assertIn("## 评分怎么来的", text)
        self.assertIn("| 制造参数可提取 | 25 | 25 |", text)
        self.assertIn("| 单脚悬空网络控制 | 20 | 15 |", text)
        self.assertIn("## 网络异常明细", text)
        self.assertNotIn("'author_bom_crosscheck':", text)
        self.assertNotIn("| item | max | got | reason |", text)
        self.assertEqual(meta["project"], "nrf52840 gps tracker")
        self.assertTrue(meta["generated_at"])

    def test_7_rerun_cleans_own_artifacts_only(self):
        """输出到同一目录时清理本工具旧产物，不删除用户自己的文件。"""
        with tempfile.TemporaryDirectory() as td:
            user_file = os.path.join(td, "我的备注.txt")
            with open(user_file, "w", encoding="utf-8") as f:
                f.write("不要删我")
            rc, _, _ = _run([_gps(), "-o", td])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(os.path.join(td, "bom_replication.csv")))
            # 只跑子集，旧 CSV 应被清掉，避免与子集 report.json 混杂
            rc, _, _ = _run([_gps(), "--only", "net_integrity", "-o", td])
            self.assertEqual(rc, 0)
            self.assertFalse(os.path.exists(os.path.join(td, "bom_replication.csv")))
            self.assertTrue(os.path.isfile(os.path.join(td, "net_issues.csv")))
            self.assertTrue(os.path.isfile(user_file))

    def test_8_help_doctor_and_package_entry(self):
        """--help 含示例与话题，--doctor 返回结构化 JSON，包提供 console script。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("#嘉立创EDA AI生态热身赛", out.getvalue())
        self.assertIn("常用示例", out.getvalue())
        rc, out, _ = _run(["--doctor"])
        self.assertEqual(rc, 0)
        doc = json.loads(out)
        self.assertIn("installed", doc)
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as f:
            pyproject = f.read()
        self.assertIn("panelguard = \"panelguard.cli:main\"", pyproject)

    def test_9_out_path_is_file_friendly_error(self):
        """-o 指向已存在文件时给出中文错误，不抛 Traceback。"""
        with tempfile.TemporaryDirectory() as td:
            target = os.path.join(td, "out.txt")
            with open(target, "w", encoding="utf-8") as f:
                f.write("占用")
            rc, _, err = _run([_gps(), "-o", target])
            self.assertEqual(rc, 2)
            self.assertIn("不是目录", err)
            self.assertNotIn("Traceback", err)
            with open(target, encoding="utf-8") as f:
                self.assertEqual(f.read(), "占用")


if __name__ == "__main__":
    unittest.main()
