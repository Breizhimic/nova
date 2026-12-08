"""
Garde-fou de la langue de sortie (bascule francais -> anglais).

Nova ECOUTE du francais et REPOND en anglais. La bascule a demande de traduire
~290 chaines reparties sur trois couches, dont une invisible depuis les outils
(core/text_utils.py, qui injecte du vocabulaire juste avant la synthese).

Le risque n'est pas de se tromper une fois : c'est qu'une phrase francaise
oubliee passe inapercue parce qu'elle n'apparait que dans un cas rare — un
outil qui echoue, un quota atteint, un dossier introuvable. Une voix anglaise
qui dit une phrase francaise s'entend immediatement, mais seulement le jour ou
ce cas se produit.

Ce test balaie donc les chaines RENVOYEES par les outils et signale ce qui reste
francais. Il connait les exceptions voulues, et c'est la sa seconde utilite :
la liste ci-dessous documente pourquoi ces mots-la doivent rester francais.

Limite assumee : on n'inspecte que les corps de fonctions (pas les constantes de
module) et on ne suit pas une chaine assemblee morceau par morceau a travers
plusieurs variables. C'est un filet, pas une preuve.
"""

import ast
import glob
import os
import re
import unittest

import _bootstrap  # noqa: F401

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Ces chaines DOIVENT rester en francais. Chacune pour une raison differente,
# et chacune casserait quelque chose si on la traduisait.
TOLERE = {
    # --- Noms de dossiers IMAP cherches sur un serveur francais -------------
    # Sans eux, trouver_dossier() ne trouve plus la Corbeille — et la regle
    # absolue « jamais d'EXPUNGE sans COPY prealable » ne tient plus.
    "corbeille", "éléments supprimés", "courrier indésirable",
    "tous les messages", "archives",
    # --- Mots ENTENDUS, pas dits -------------------------------------------
    # L'utilisateur parle toujours francais : ce sont des valeurs comparees a
    # sa parole, pas des phrases prononcees.
    "démarre", "arrête", "paramètres", "ville météo",
}

# Le francais se reconnait a ses accents ; a defaut, a quelques mots outils que
# l'anglais n'a pas. On evite les mots ambigus (« information », « note »...).
_ACCENTS = re.compile(r"[éèêëàâçîïôûùœ]", re.IGNORECASE)
_MOTS_FR = re.compile(
    r"\b(je|tu|le|la|les|des|une|est|dans|pour|avec|sur|pas|plus|aucun|aucune"
    r"|quelle|quel|rien|deja|ouvert|trouve|precise)\b", re.IGNORECASE)


def _francais(txt):
    if not txt or len(txt) < 5:
        return False
    if txt in TOLERE:
        return False
    return bool(_ACCENTS.search(txt)) or len(_MOTS_FR.findall(txt)) >= 2


def _texte(n):
    """Texte source d'un noeud chaine (f-string comprise), ou None."""
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        return "".join(p.value for p in n.values if isinstance(p, ast.Constant))
    return None


def _chaines_de_sortie(chemin):
    """Chaines renvoyees par les fonctions du fichier, hors docstrings."""
    src = open(chemin, encoding="utf-8").read()
    arbre = ast.parse(src, chemin)

    # Le bloc SCHEMAS de _builtin_impl part au MODELE, pas a la voix, et
    # tests/_schema_snapshot.json le verrouille au caractere pres. Hors sujet ici.
    interdit = set()
    for n in ast.walk(arbre):
        if isinstance(n, ast.Assign) and any(
                getattr(c, "id", "") == "SCHEMAS" for c in n.targets):
            interdit.update(range(n.lineno, (n.end_lineno or n.lineno) + 1))
        if isinstance(n, ast.Call) and (
                getattr(n.func, "attr", "") or getattr(n.func, "id", "")) == "make_schema":
            interdit.update(range(n.lineno, (n.end_lineno or n.lineno) + 1))

    out = []
    for fn in ast.walk(arbre):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        docstring = ast.get_docstring(fn, clean=False)
        for n in ast.walk(fn):
            if not isinstance(n, ast.Return) or n.value is None:
                continue
            for sous in ast.walk(n.value):
                if getattr(sous, "lineno", None) in interdit:
                    continue
                txt = _texte(sous)
                if txt and txt != docstring:
                    out.append((fn.name, sous.lineno, txt))
    return out


class TestLangueDeSortie(unittest.TestCase):
    """Les phrases dites par les outils doivent etre en anglais."""

    def test_aucune_phrase_francaise_renvoyee_par_un_outil(self):
        """Scenario reel : un outil qui n'echoue qu'une fois par mois garde sa
        phrase francaise, et le jour venu une voix americaine la prononce."""
        restes = []
        for chemin in sorted(glob.glob(os.path.join(RACINE, "core", "tools", "**", "*.py"),
                                       recursive=True)):
            for fonction, ligne, txt in _chaines_de_sortie(chemin):
                if _francais(txt):
                    rel = os.path.relpath(chemin, RACINE).replace("\\", "/")
                    restes.append(f"{rel}:{ligne} ({fonction}) : {txt[:70]!r}")
        self.assertEqual(restes, [], "\n  ".join(["Français restant :"] + restes))

    def test_le_detecteur_reconnait_bien_du_francais(self):
        """Un test qui ne peut pas echouer ne prouve rien : on verifie que le
        detecteur repere ce qu'il est cense reperer, et laisse passer l'anglais."""
        self.assertTrue(_francais("J'ai ouvert le fichier."))
        self.assertTrue(_francais("Aucune application précisée."))
        self.assertFalse(_francais("Opened the file."))
        self.assertFalse(_francais("No application specified."))
        # Les exceptions voulues ne doivent pas etre signalees
        self.assertFalse(_francais("éléments supprimés"))
        self.assertFalse(_francais("ville météo"))


class _ReponseWttr:
    """Doublure de wttr.in, fidele au vrai service : le champ lang_fr n'existe
    QUE si l'URL demande lang=fr, et weatherDesc est toujours en anglais (avec
    l'espace final que wttr.in laisse parfois, ex. « Overcast »)."""

    def __init__(self, url):
        courant = {"temp_C": "14", "FeelsLikeC": "8", "humidity": "50",
                   "windspeedKmph": "25", "weatherDesc": [{"value": "Sunny"}]}
        if "lang=fr" in url:
            courant["lang_fr"] = [{"value": "Ensoleillé"}]
        heures = [{"weatherDesc": [{"value": "Overcast "}]} for _ in range(8)]
        self._data = {"current_condition": [courant],
                      "weather": [{"mintempC": "11", "maxtempC": "16", "hourly": heures},
                                  {"mintempC": "9", "maxtempC": "14", "hourly": heures}]}

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


class TestMeteoEnAnglais(unittest.TestCase):
    """Le balayage statique ci-dessus ne voit pas ce que renvoie une API.

    Scenario reel : « Sky: Ensoleillé » au milieu d'une phrase anglaise. La
    voix anglaise a ecorche le seul mot francais. Puis « et demain ? » est
    parti en recherche web, qui n'a rien trouve : l'outil ne donnait qu'aujourd'hui.
    """

    def _meteo(self):
        from unittest import mock
        from core.tools import _builtin_impl as impl
        with mock.patch("requests.get", side_effect=lambda url, **k: _ReponseWttr(url)):
            return impl._get_weather("Nanterre")

    def test_ciel_en_anglais(self):
        phrase = self._meteo()
        self.assertNotRegex(phrase, _ACCENTS, phrase)
        self.assertIn("Sky: Sunny.", phrase)

    def test_donne_demain(self):
        phrase = self._meteo()
        self.assertIn("Tomorrow: 9 to 14 degrees, overcast at midday.", phrase)


if __name__ == "__main__":
    unittest.main()
