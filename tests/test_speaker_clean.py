import unittest
import _bootstrap  # noqa: F401

# speaker.py n'importe rien de lourd au niveau module (les deps audio sont
# importees dans les methodes) : on peut donc creer une instance "vide" sans
# charger Kokoro, juste pour tester les methodes de texte.
from core.speaker import KokoroSpeaker


def _bare():
    return KokoroSpeaker.__new__(KokoroSpeaker)  # pas de __init__ (pas de modele)


class TestCleanForSpeech(unittest.TestCase):
    def setUp(self):
        self.s = _bare()

    def test_markdown_retire(self):
        out = self.s._clean_for_speech("Voici **un test** avec du `code`.")
        self.assertNotIn("*", out)
        self.assertNotIn("`", out)
        self.assertIn("un test", out)

    def test_url_remplacee(self):
        out = self.s._clean_for_speech("Va voir https://exemple.com/page")
        self.assertIn("the link", out)


class TestSplitSentences(unittest.TestCase):
    def setUp(self):
        self.s = _bare()

    def test_decoupe_basique(self):
        parts = self.s._split_sentences("Bonjour. Comment vas-tu aujourd'hui ? Il fait beau !")
        self.assertGreaterEqual(len(parts), 2)

    def test_texte_court_reste_entier(self):
        parts = self.s._split_sentences("Oui")
        self.assertEqual(parts, ["Oui"])

    def test_pas_de_fragment_vide(self):
        parts = self.s._split_sentences("A.  B.   C.")
        self.assertTrue(all(p.strip() for p in parts))


if __name__ == "__main__":
    unittest.main()
