import unittest
import _bootstrap  # noqa: F401  (rend 'core' importable)

from core.wake import WakeDetector, _normalize, _levenshtein


class TestNormalize(unittest.TestCase):
    def test_lower_accents_ponctuation(self):
        self.assertEqual(_normalize("Hé,  Nova !"), "he nova")

    def test_levenshtein(self):
        self.assertEqual(_levenshtein("nova", "nova"), 0)
        self.assertEqual(_levenshtein("nova", "novo"), 1)
        self.assertEqual(_levenshtein("nova", "nowa"), 1)


class TestWakeDetect(unittest.TestCase):
    def setUp(self):
        self.det = WakeDetector("Nova",
                                triggers=["hey", "salut", "ok"],
                                extra_variants=["nova", "nofa", "nowa"])

    def test_exact(self):
        self.assertTrue(self.det.detect("nova"))
        self.assertTrue(self.det.detect("dis nova tu m'entends"))

    def test_variante_exacte(self):
        self.assertTrue(self.det.detect("nofa"))

    def test_mot_coupe_en_deux(self):
        self.assertTrue(self.det.detect("no va tu es la"))

    def test_trigger_plus_approche(self):
        # 'nowa' est deja une variante ; on teste une faute apres trigger
        self.assertTrue(self.det.detect("hey novva"))

    def test_negatif(self):
        self.assertFalse(self.det.detect("bonjour tout le monde"))
        self.assertFalse(self.det.detect("il fait beau aujourd'hui"))


if __name__ == "__main__":
    unittest.main()
