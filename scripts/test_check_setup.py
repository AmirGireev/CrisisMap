"""Tests für check_setup.py (ohne Zusatzpakete).

Aufruf:  python -m unittest discover -s scripts -v
"""
import unittest
from unittest import mock

import check_setup as cs


class ParseVersion(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(cs.parse_version("v22.1.0"), (22, 1))
        self.assertEqual(cs.parse_version("git version 2.45.1.windows.1"), (2, 45))
        self.assertEqual(cs.parse_version("3.11.9"), (3, 11))

    def test_garbage(self):
        self.assertIsNone(cs.parse_version(""))
        self.assertIsNone(cs.parse_version(None))
        self.assertIsNone(cs.parse_version("keine Version"))


class Check(unittest.TestCase):
    def test_missing(self):
        self.assertFalse(cs.check("Git", None)[1])

    def test_too_old(self):
        self.assertFalse(cs.check("Node.js", "v18.19.0", cs.MIN_NODE)[1])
        self.assertFalse(cs.check("Python", "3.10.12", cs.MIN_PYTHON)[1])

    def test_ok(self):
        self.assertTrue(cs.check("Node.js", "v20.0.0", cs.MIN_NODE)[1])
        self.assertTrue(cs.check("Python", "3.12.1", cs.MIN_PYTHON)[1])
        self.assertTrue(cs.check("Git", "git version 2.45.1")[1])


class Main(unittest.TestCase):
    def test_exit_codes(self):
        good = [("A", True, "x")]
        bad = [("A", True, "x"), ("B", False, "fehlt")]
        with mock.patch.object(cs, "collect", return_value=good), mock.patch("builtins.print"):
            self.assertEqual(cs.main(), 0)
        with mock.patch.object(cs, "collect", return_value=bad), mock.patch("builtins.print"):
            self.assertEqual(cs.main(), 1)

    def test_missing_program(self):
        with mock.patch.object(cs.shutil, "which", return_value=None):
            self.assertIsNone(cs.run_version("node"))


if __name__ == "__main__":
    unittest.main()
