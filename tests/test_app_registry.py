import unittest
import _bootstrap  # noqa: F401

from core.tools import app_registry as ar


class TestAppRegistry(unittest.TestCase):
    def test_launch_recipe_connu(self):
        self.assertEqual(ar.launch_recipe("chrome"), ("cmd", "chrome"))
        self.assertEqual(ar.launch_recipe("google chrome"), ("cmd", "chrome"))

    def test_launch_recipe_inconnu(self):
        self.assertIsNone(ar.launch_recipe("appli_qui_nexiste_pas"))

    def test_process_names_connu(self):
        self.assertEqual(ar.process_names("word"), ["WINWORD.EXE"])
        self.assertIn("opera.exe", ar.process_names("opera gx"))

    def test_process_names_fallback(self):
        # App inconnue : on retombe sur '<nom>.exe' + le nom brut
        self.assertEqual(ar.process_names("trucbidule"), ["trucbidule.exe", "trucbidule"])

    def test_known_apps_compat(self):
        # apps.py et registry._open_url dependent de ce dict
        self.assertIn("chrome", ar.KNOWN_APPS)
        self.assertIsInstance(ar.KNOWN_APPS["chrome"], tuple)


if __name__ == "__main__":
    unittest.main()
