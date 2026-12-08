import os
import tempfile
import unittest
import _bootstrap  # noqa: F401

from core.tools import memory_tool as mt


class TestMemoryTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nova_mem_")
        self.path = os.path.join(self.tmp, "mem.json")
        self._orig = mt._memory_path
        mt._memory_path = lambda: self.path      # redirige vers un fichier temporaire

    def tearDown(self):
        mt._memory_path = self._orig

    def test_remember_puis_recall(self):
        self.assertIn("noted", mt.remember("je prefere le the au cafe").lower())
        self.assertIn("the", mt.recall().lower())

    def test_doublon_ignore(self):
        mt.remember("fait unique")
        self.assertIn("knew", mt.remember("fait unique").lower())

    def test_forget(self):
        mt.remember("mon anniversaire est le 3 mai")
        mt.forget("anniversaire")
        self.assertNotIn("anniversaire", mt.recall().lower())

    def test_load_facts_text(self):
        mt.remember("aime les chats")
        self.assertIn("aime les chats", mt.load_facts_text())

    def test_persistance_sur_disque(self):
        mt.remember("fait persiste")
        self.assertTrue(os.path.isfile(self.path))


if __name__ == "__main__":
    unittest.main()
