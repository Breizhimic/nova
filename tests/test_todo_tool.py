import os
import tempfile
import unittest
import _bootstrap  # noqa: F401

from core.tools import todo_tool as td


class TestTodoTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nova_todo_")
        self.path = os.path.join(self.tmp, "todo.json")
        self._orig = td._path
        td._path = lambda: self.path

    def tearDown(self):
        td._path = self._orig

    def test_ajout_et_liste(self):
        td.add_todo("acheter du pain")
        td.add_todo("réviser les probas")
        res = td.list_todos()
        self.assertIn("acheter du pain", res)
        self.assertIn("réviser les probas", res)

    def test_done_par_mot_cle(self):
        td.add_todo("acheter du pain")
        out = td.done_todo("pain")
        self.assertIn("pain", out.lower())
        self.assertNotIn("acheter du pain", td.list_todos())

    def test_done_par_numero(self):
        td.add_todo("tache une")
        td.add_todo("tache deux")
        td.done_todo("1")
        self.assertNotIn("tache une", td.list_todos())
        self.assertIn("tache deux", td.list_todos())

    def test_liste_vide(self):
        self.assertIn("empty", td.list_todos().lower())


if __name__ == "__main__":
    unittest.main()
