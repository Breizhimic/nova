"""
Empreinte vocale du barge-in (core/voiceprint.py, Alkove Timbre).

Ce qui est verrouillé ici, c'est surtout le comportement QUAND ÇA MANQUE.
L'ancienne version (resemblyzer) répondait « oui, c'est toi » dès que la
vérification était indisponible, pour « ne pas bloquer » : le barge-in
retombait alors sur le VAD seul, qui coupe Nova sur sa propre voix dès qu'elle
parle sur haut-parleurs. Désormais : indisponible => non, avec une raison.
"""

import json
import os
import tempfile
import unittest

import _bootstrap  # noqa: F401

import numpy as np

from core import voiceprint as vp

ALKOVE = vp.available()


def _bruit(secondes, graine=0):
    return (np.random.default_rng(graine).standard_normal(int(secondes * vp.SR)) * 0.05
            ).astype(np.float32)


class TestQuandCaManque(unittest.TestCase):
    def test_profil_absent(self):
        emp, raison = vp.load_profile(os.path.join(tempfile.gettempdir(), "aucun_profil_nova.json"))
        self.assertIsNone(emp)
        self.assertIn("enroll_voice.py", raison, "la raison doit dire quoi faire")

    def test_verifier_sans_profil_repond_non(self):
        """Le cœur du correctif : sans empreinte, verify() dit NON, jamais oui."""
        v = vp.Verifier(os.path.join(tempfile.gettempdir(), "aucun_profil_nova.json"))
        self.assertFalse(v.ok)
        self.assertTrue(v.raison)
        self.assertFalse(v.verify(_bruit(3)))

    def test_profil_illisible(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("{pas du json")
        try:
            emp, raison = vp.load_profile(f.name)
            self.assertIsNone(emp)
            self.assertIn("enroll_voice.py", raison)
        finally:
            os.unlink(f.name)


class TestDecisionBargeIn(unittest.TestCase):
    """prepare_barge_in : la règle de sécurité du barge-in.

    Scénario réel : empreinte demandée mais indisponible -> Nova retombait sur
    le VAD seul, qui en test réel l'a coupée sur sa propre voix lors des 2 passes
    où l'utilisateur se taisait. Maintenant : barge-in désactivé, avec la raison."""

    class _V:
        def __init__(self, ok, raison=""):
            self.ok, self.raison = ok, raison

    def test_sans_empreinte_desactive_au_lieu_du_vad_seul(self):
        actif, verif, msg = vp.prepare_barge_in(
            {"enabled": True}, fabrique=lambda p: self._V(False, "pas d'empreinte"))
        self.assertFalse(actif, "repli silencieux sur le VAD seul : Nova se couperait seule")
        self.assertIsNone(verif)
        self.assertIn("pas d'empreinte", msg)

    def test_verificateur_qui_plante_desactive(self):
        def plante(p):
            raise RuntimeError("modèles corrompus")
        actif, verif, msg = vp.prepare_barge_in({"enabled": True}, fabrique=plante)
        self.assertFalse(actif)
        self.assertIn("modèles corrompus", msg)

    def test_empreinte_disponible(self):
        v = self._V(True)
        actif, verif, _ = vp.prepare_barge_in({"enabled": True, "profile": "x.json"},
                                              fabrique=lambda p: v)
        self.assertTrue(actif)
        self.assertIs(verif, v)

    def test_mode_casque_explicite(self):
        """Le VAD seul n'est permis que si TU le demandes (casque)."""
        actif, verif, _ = vp.prepare_barge_in({"enabled": True, "casque": True},
                                              fabrique=lambda p: self._V(False))
        self.assertTrue(actif)
        self.assertIsNone(verif)

    def test_desactive_dans_la_config(self):
        actif, _, _ = vp.prepare_barge_in({"enabled": False}, fabrique=lambda p: self._V(True))
        self.assertFalse(actif)

    def test_chemin_relatif_part_de_la_racine(self):
        """lancer_nova.vbs ne démarre pas forcément dans le dossier du projet."""
        emp, raison = vp.load_profile("profil_qui_n_existe_pas.json")
        self.assertIsNone(emp)
        self.assertIn("profil_qui_n_existe_pas.json", raison)


class TestVoixSeule(unittest.TestCase):
    """L'enrôlement ne doit garder que la PAROLE.

    Scénario réel : une empreinte faite sur des prises brutes (40 % de silence)
    acceptait l'écho de Nova écrasé par Focus à 0,55-0,64 — elle avait appris le
    silence de la pièce. Nova se coupait seule pendant les passes « silence »."""

    @staticmethod
    def _proba_par_niveau(fenetre):
        """VAD factice : « parole » si la fenêtre est forte. Déterministe."""
        return 1.0 if float(np.abs(fenetre).max()) > 0.1 else 0.0

    def test_le_silence_est_retire(self):
        f = vp.FENETRE
        parole = np.full(f * 20, 0.5, dtype=np.float32)
        silence = np.zeros(f * 30, dtype=np.float32)
        x = np.concatenate([silence, parole, silence])
        garde = vp.voix_seule(x, proba=self._proba_par_niveau, marge=0)
        self.assertEqual(len(garde), len(parole))
        self.assertTrue(np.all(garde == 0.5), "du silence est resté dans la voix gardée")

    def test_marge_autour_des_syllabes(self):
        """Quelques fenêtres autour de la parole : les attaques ne sont pas rognées."""
        f = vp.FENETRE
        x = np.concatenate([np.zeros(f * 10, np.float32), np.full(f * 4, 0.5, np.float32),
                            np.zeros(f * 10, np.float32)])
        garde = vp.voix_seule(x, proba=self._proba_par_niveau, marge=2)
        self.assertEqual(len(garde), f * (4 + 2 + 2))

    def test_rien_que_du_silence(self):
        garde = vp.voix_seule(np.zeros(vp.FENETRE * 50, np.float32), proba=self._proba_par_niveau)
        self.assertEqual(len(garde), 0)

    @unittest.skipUnless(ALKOVE, "Alkove ou models/alkove indisponibles")
    def test_enrole_refuse_sans_assez_de_parole(self):
        x = np.concatenate([np.zeros(vp.SR * 5, np.float32),
                            np.full(vp.SR // 2, 0.5, np.float32)])     # 0,5 s de « parole »
        with self.assertRaises(ValueError):
            vp.enrole(x, proba=self._proba_par_niveau)


@unittest.skipUnless(ALKOVE, "Alkove ou models/alkove indisponibles")
class TestAvecAlkove(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.chemin = os.path.join(self.dossier, "voice_profile.json")

    def test_aller_retour_disque(self):
        emp = vp.enrole(_bruit(3), filtrer=False)
        vp.save_profile(emp, self.chemin, duree_s=3.0)
        relu, raison = vp.load_profile(self.chemin)
        self.assertIsNotNone(relu, raison)
        self.assertAlmostEqual(relu.similarity(emp), 1.0, places=3)

    def test_trop_court_pour_enroler(self):
        with self.assertRaises(ValueError):
            vp.enrole(_bruit(1.0), filtrer=False)

    def test_fenetre_trop_courte_repond_non(self):
        """Timbre exige 1,5 s : en dessous, on ne devine pas."""
        vp.save_profile(vp.enrole(_bruit(3), filtrer=False), self.chemin)
        v = vp.Verifier(self.chemin)
        self.assertTrue(v.ok, v.raison)
        self.assertFalse(v.verify(_bruit(1.0)))

    def test_empreinte_d_une_autre_version(self):
        """Une empreinte ne vaut que pour SA version de Timbre : après une mise à
        jour d'Alkove, Nova doit demander un nouvel enrôlement, pas planter."""
        vp.save_profile(vp.enrole(_bruit(3), filtrer=False), self.chemin)
        donnees = json.load(open(self.chemin, encoding="utf-8"))
        donnees["empreinte"]["model"] = "alkove-timbre-9-futur@000000000000"
        json.dump(donnees, open(self.chemin, "w", encoding="utf-8"))
        emp, raison = vp.load_profile(self.chemin)
        self.assertIsNone(emp)
        self.assertIn("enroll_voice.py", raison)

    def test_niveau_strict_par_defaut(self):
        """`balanced` acceptait une voix étrangère à 0,30 sur 1,5 s."""
        self.assertEqual(vp.Verifier(self.chemin).level, "strict")


if __name__ == "__main__":
    unittest.main()
