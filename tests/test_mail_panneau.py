"""
Panneau de tri des mails et lecture de la boite, sans aucune vraie boite.

Deux regles absolues etaient violees : tout decocher puis dire « vas-y »
deplacait TOUTES les publicites (une selection vide retombait sur « tout »),
et read_emails marquait les mails comme lus (FETCH BODY sans PEEK).
"""

import unittest
from unittest import mock

import _bootstrap  # noqa: F401
from core.tools.plugins import comms, mail_panneau
from core.ui_bridge import UIBridge


class TestSelectionDuPanneau(unittest.TestCase):
    def _trie(self, coches):
        mails = [{"cle": f"0:{i}", "supprimable": i < 3} for i in range(4)]
        partis = []

        def _deplace(cles, genre):
            partis.extend(cles)
            return len(cles), "", "Corbeille"

        with mock.patch.dict(mail_panneau._DERNIER, {"mails": mails}), \
                mock.patch.object(mail_panneau, "ui") as ui, \
                mock.patch.object(mail_panneau.mail_tri, "move_to", side_effect=_deplace):
            ui.panel_selection.return_value = coches
            dit = mail_panneau._mail_cleanup({}, None)
        return partis, dit

    def test_tout_decoche_ne_deplace_rien(self):
        partis, dit = self._trie([])
        self.assertEqual(partis, [])
        self.assertIn("didn't move anything", dit)

    def test_seul_ce_qui_reste_coche_part(self):
        self.assertEqual(self._trie(["0:1"])[0], ["0:1"])

    def test_sans_panneau_tout_ce_qui_etait_propose_part(self):
        self.assertEqual(self._trie(None)[0], ["0:0", "0:1", "0:2"])

    def test_un_mail_jamais_propose_ne_part_pas(self):
        self.assertEqual(self._trie(["0:3"])[0], [])


class TestLectureDeLaSelection(unittest.TestCase):
    def _lit(self, reponse):
        pont = UIBridge()
        pont._window = type("_Fenetre", (), {"evaluate_js": lambda self, code: reponse})()
        return pont.panel_selection()

    def test_vide_et_inconnue_sont_distinctes(self):
        self.assertEqual(self._lit("[]"), [])
        self.assertIsNone(self._lit("null"))
        self.assertIsNone(self._lit(None))
        self.assertEqual(self._lit('["0:1"]'), ["0:1"])
        self.assertIsNone(UIBridge().panel_selection())


class TestLireSansMarquerLu(unittest.TestCase):
    def test_read_emails_en_lecture_seule(self):
        boite = mock.MagicMock()
        boite.search.return_value = ("OK", [b"1 2"])
        boite.fetch.return_value = ("OK", [(b"", b"From: a@example.com\r\nSubject: Hi\r\n\r\n")])
        conf = {"imap": "imap.example.com", "addr": "a@example.com", "pwd": "x"}
        with mock.patch.object(comms, "_pick_account", return_value=conf), \
                mock.patch("imaplib.IMAP4_SSL", return_value=boite):
            comms._read_emails({}, None)
        boite.select.assert_called_once_with("INBOX", readonly=True)
        for appel in boite.fetch.call_args_list:
            self.assertIn("BODY.PEEK[", appel.args[1])


if __name__ == "__main__":
    unittest.main()
