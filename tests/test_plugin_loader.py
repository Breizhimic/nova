import unittest
import _bootstrap  # noqa: F401

from core.tools.plugin_api import Tool, make_schema
from core.tools import plugin_loader


class TestPluginApi(unittest.TestCase):
    def test_make_schema_structure(self):
        s = make_schema("x", "desc")
        self.assertEqual(s["type"], "function")
        self.assertEqual(s["function"]["name"], "x")
        self.assertEqual(s["function"]["description"], "desc")
        self.assertIn("parameters", s["function"])

    def test_tool_fields(self):
        t = Tool("x", make_schema("x", "d"), run=lambda a, c: "ok", destructive=True)
        self.assertEqual(t.name, "x")
        self.assertTrue(t.destructive)
        self.assertEqual(t.run({}, {}), "ok")


class TestPluginLoader(unittest.TestCase):
    def setUp(self):
        self.tools = plugin_loader.load_plugins()
        self.by_name = {t.name: t for t in self.tools}

    def test_exemple_charge(self):
        # Le plugin d'exemple fun.py doit fournir flip_coin et roll_dice
        self.assertIn("flip_coin", self.by_name)
        self.assertIn("roll_dice", self.by_name)

    def test_run_flip_coin(self):
        res = self.by_name["flip_coin"].run({}, {})
        self.assertIn(res, ("Pile !", "Face !"))

    def test_run_roll_dice(self):
        res = self.by_name["roll_dice"].run({"faces": 20}, {})
        self.assertIn("20-sided die", res)

    def test_schemas_valides(self):
        for t in self.tools:
            self.assertEqual(t.schema["type"], "function")
            self.assertEqual(t.schema["function"]["name"], t.name)


if __name__ == "__main__":
    unittest.main()
