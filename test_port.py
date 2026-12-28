#!/usr/bin/env python3
"""Synthetic unit tests; no device, image, or mount access."""
import os
import tempfile
import unittest

import blockota
import ciltrim
import compose
import interfaces
import layout

class PortTests(unittest.TestCase):
    def test_parse_ranges_validation(self):
        self.assertEqual(blockota.parse_ranges("4,0,2,3,5"), [[0, 2], [3, 5]])
        for spec in ("1 0-1", "1,0,1", "4,0,2,1,3", "4,0,4,5,5"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                blockota.parse_ranges(spec)
    def test_plan_v4_new_zero(self):
        ops = blockota.plan("4\n3\n0\n0\nnew 4,0,1,2,3\nzero 2,4,5\n")
        self.assertEqual(ops, [("new", [[0, 1], [2, 3]]), ("zero", [[4, 5]])])
        for bad in (
            "3\n1\n0\n0\nnew 2,0,1\n",
            "4\n2\n0\n0\nnew 2,0,1\n",
            "4\n1\n1\n0\nnew 2,0,1\n",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                blockota.plan(bad)
    def test_layout_validation(self):
        base = ["remove_all_groups", "add_group main 4096", "add system main",
                "add vendor main", "add product main", "resize system 1024",
                "resize vendor 1024", "resize product 1024"]
        parsed = layout.parse_layout("\n".join(base))
        self.assertEqual(parsed["main"], 4096)
        incomplete = "\n".join(base[:-1])
        over = "\n".join(base).replace("add_group main 4096", "add_group main 2560")
        for bad in (incomplete, over):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                layout.parse_layout(bad)
    def test_layout_report_rejects_non_directory(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "not-dir")
            with open(path, "w") as handle:
                handle.write("x")
            sizes = {"main": 4096, "system": 1024, "vendor": 1024, "product": 1024}
            with self.assertRaises(ValueError):
                layout._report(path, sizes)
    def test_interfaces_multi_xml_missing(self):
        first = ('<manifest type="framework"><system-sdk><version>30</version>'
                 "</system-sdk></manifest>")
        second = ('<manifest type="framework"><system-sdk><version>31</version></system-sdk>'
                  "<vendor-ndk><version>1</version></vendor-ndk></manifest>")
        matrix = ('<compatibility-matrix type="device"><system-sdk><version>30</version>'
                  "<version>31</version><version>32</version></system-sdk>"
                  "<vendor-ndk><version>1</version><version>2</version></vendor-ndk>"
                  "</compatibility-matrix>")
        self.assertEqual(
            interfaces.missing([first, second], matrix),
            {"system-sdk": [32], "vendor-ndk": [2]},
        )
    def test_ciltrim_exact_conflict_keeps_neverallow(self):
        conflict = "(allow shell kernel (system (syslog_read)))"
        never = "(neverallow shell kernel (system (syslog_read)))"
        other = "(allow domain self (file (read)))"
        text = "\n".join([conflict, never, other])
        self.assertEqual(ciltrim.trim(text, "plat"), never + "\n" + other)
        with self.assertRaises(ValueError):
            ciltrim.trim(text, "vendor")
    def test_compose_excluded_prefixes(self):
        for path in ("priv-app/com.qualcomm.location",
                     "priv-app/com.qualcomm.location/lib/a.so",
                     "app/QCC", "etc/init/wfdservice.rc"):
            self.assertTrue(compose.excluded(path), path)
        for path in ("app/QCCX", "priv-app/com.qualcomm.location2",
                     "system/priv-app/com.qualcomm.location",
                     "etc/init/wfdservice.rc.bak"):
            self.assertFalse(compose.excluded(path), path)

if __name__ == "__main__":
    unittest.main()
