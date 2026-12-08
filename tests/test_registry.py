import json
import os
import unittest
import _bootstrap  # noqa: F401

# registry importe les modules d'outils (pyautogui...). Si une dependance
# "lourde" manque (ex: environnement sans pyautogui), on saute proprement.
try:
    from core.tools import registry
    _HAVE_REGISTRY = True
    _SKIP_REASON = ""
except Exception as e:  # ImportError et autres
    _HAVE_REGISTRY = False
    _SKIP_REASON = f"registry indisponible ({type(e).__name__}: {e})"

# Le registre thin s'importe meme sans pyautogui, mais les outils built-in
# (plugins/builtins.py) ont besoin de pyautogui & co. On ne lance les tests
# registry que si ces outils ont bien ete charges.
# Un registre incomplet a DEUX causes possibles, et l'ancien message n'en
# nommait qu'une : il accusait pyautogui alors que la vraie cause etait une
# doublure de test laissee dans sys.modules par un module importe avant celui-ci
# (cf. le sys.modules.pop de test_brain_chaining.py). Le message dit maintenant
# les deux, et donne le compte reel pour trancher.
_TOOLS_LOADED = _HAVE_REGISTRY and any(
    t["function"]["name"] == "remember" for t in registry.TOOL_SCHEMAS)
if _HAVE_REGISTRY and not _TOOLS_LOADED:
    _SKIP_REASON = (
        f"registre incomplet ({len(registry.TOOL_SCHEMAS)} outils, 'remember' absent) : "
        "soit une dependance lourde manque (ex: pyautogui), soit une doublure de "
        "test occupe sys.modules['core.tools.registry']")

# _builtin_impl est leger (pas de pyautogui) : importable meme en CI.
from core.tools import _builtin_impl as impl


class TestBuiltinImpl(unittest.TestCase):
    def test_get_datetime(self):
        self.assertIn("It is", impl._get_datetime())

    def test_format_duree(self):
        self.assertIn("minute", impl._format_duree(90))

    def test_schemas_present(self):
        self.assertEqual(len(impl.SCHEMAS), 46)


@unittest.skipUnless(_TOOLS_LOADED, _SKIP_REASON)
class TestRegistry(unittest.TestCase):
    def test_is_destructive(self):
        self.assertTrue(registry.is_destructive("close_app", {}))
        self.assertTrue(registry.is_destructive("create_file", {"path": "x"}))
        self.assertTrue(registry.is_destructive("press_key", {"key": "alt+f4"}))
        self.assertFalse(registry.is_destructive("press_key", {"key": "enter"}))
        self.assertFalse(registry.is_destructive("get_weather", {}))
        self.assertTrue(registry.is_destructive("send_message", {"text": "x"}))
        self.assertTrue(registry.is_destructive("power_action", {"action": "shutdown"}))
        self.assertFalse(registry.is_destructive("power_action", {"action": "lock"}))

    def test_schemas_sans_doublon_et_complets(self):
        names = [t["function"]["name"] for t in registry.TOOL_SCHEMAS]
        self.assertEqual(len(names), len(set(names)), "noms d'outils en double")
        for n in ["remember", "recall", "system_status", "media_control",
                  "set_volume", "read_clipboard", "manage_window", "flip_coin"]:
            self.assertIn(n, names)

    def test_plugins_charges(self):
        names = [t["function"]["name"] for t in registry.TOOL_SCHEMAS]
        self.assertIn("flip_coin", names)
        self.assertIn("roll_dice", names)
        self.assertNotIn("Outil inconnu", registry.execute_tool("flip_coin", {}))

    def test_tous_les_schemas_sont_routables(self):
        # Chaque schema declare doit avoir un handler enregistre (aucun orphelin).
        for t in registry.TOOL_SCHEMAS:
            name = t["function"]["name"]
            self.assertIn(name, registry._HANDLERS, f"{name} n'est pas route")

    def test_non_regression_schemas(self):
        # Les 46 outils built-in doivent etre STRICTEMENT identiques a l'avant-migration.
        snap_path = os.path.join(os.path.dirname(__file__), "_schema_snapshot.json")
        with open(snap_path, encoding="utf-8") as f:
            snapshot = json.load(f)
        current = {t["function"]["name"]: t for t in registry.TOOL_SCHEMAS}
        for old in snapshot:
            name = old["function"]["name"]
            self.assertIn(name, current, f"outil disparu : {name}")
            self.assertEqual(current[name], old, f"schema modifie : {name}")


if __name__ == "__main__":
    unittest.main()
