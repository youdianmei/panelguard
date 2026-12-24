"""解析核心单元测试：最终一致性、原子删除、keyed id、真实 ATTR/PAD_NET 关联链。"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from panelguard.eprj3 import build_project, parse_source


class TestV3Parser(unittest.TestCase):
    def test_final_consistency_keeps_higher_ticket(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"c1"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":2}||{"value":"1k"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":5}||{"value":"10k"}|\n'
        )
        docs = parse_source(src)
        self.assertEqual(docs[0].primitives[0].attrs["value"], "10k")

    def test_final_consistency_tie_keeps_smaller_client(self):
        """官方规则：ticket 相同时文档头 client 小者胜。"""
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"b"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||{"value":"from-b"}|\n'
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"a"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||{"value":"from-a"}|\n'
        )
        docs = parse_source(src)
        self.assertEqual(docs[0].primitives[0].attrs["value"], "from-a")

    def test_atomic_delete_empty_inner(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"c1"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":2}||{"value":"1k"}|\n'
            '{"type":"COMPONENT","id":"c1","ticket":3}||""|\n'
        )
        docs = parse_source(src)
        self.assertEqual(docs[0].primitives, [])

    def test_keyed_net_id_and_diff_pair(self):
        src = (
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"a1","client":"c1"}|\n'
            '{"type":"NET","ticket":2,"id":"[\\"NET\\",\\"USB_D+\\"]"}||{"differentialName":"USB"}|\n'
            '{"type":"NET","ticket":3,"id":"[\\"NET\\",\\"USB_D-\\"]"}||{"differentialName":"USB"}|\n'
        )
        proj = build_project(parse_source(src))
        self.assertIn("USB_D+", proj.nets)
        self.assertTrue(proj.nets["USB_D+"].diff_pair)
        self.assertEqual(proj.nets["USB_D+"].diff_group, "USB")

    def test_real_attr_and_padnet_link(self):
        """真实关联链：COMPONENT + ATTR(Designator/Footprint) + PAD_NET(padNet)。"""
        src = "\n".join([
            '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"pcb1","client":"c1"}|',
            '{"type":"COMPONENT","ticket":10,"id":"e1"}||{"partitionId":"","layerId":1}|',
            '{"type":"ATTR","ticket":11,"id":"a1"}||{"parentId":"e1","key":"Designator","value":"R5"}|',
            '{"type":"ATTR","ticket":12,"id":"a2"}||{"parentId":"e1","key":"Supplier Part","value":"C22935"}|',
            '{"type":"PAD_NET","ticket":13,"id":"[\\"PAD_NET\\",\\"e1\\",\\"1\\",\\"e7\\"]"}||{"padNet":"3V3"}|',
            '{"type":"PAD_NET","ticket":14,"id":"[\\"PAD_NET\\",\\"e1\\",\\"2\\",\\"e8\\"]"}||{"padNet":"GND"}|',
        ])
        proj = build_project(parse_source(src))
        self.assertEqual(len(proj.components), 1)
        c = proj.components[0]
        self.assertEqual(c.designator, "R5")
        self.assertEqual(c.supplier_part, "C22935")
        self.assertEqual(len(c.pads), 2)
        self.assertEqual({p.net_name for p in c.pads}, {"3V3", "GND"})
        self.assertIn("GND", proj.nets)


if __name__ == "__main__":
    unittest.main()
