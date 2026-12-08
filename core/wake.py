"""
Detection souple du wake word.

Probleme : Whisper transcrit parfois mal le nom de l'agent
(ex: "Nova" -> "nova", "no va", "nofa"...). Une comparaison exacte echoue.

Solution : detection tolerante basee sur la similarite.
  1. On normalise (minuscules, sans accents, sans ponctuation).
  2. On cherche le nom dans le texte avec une tolerance aux fautes
     (distance de Levenshtein sur chaque mot/groupe de mots).

Cela permet de reagir meme si la transcription n'est pas parfaite.
"""

import unicodedata
import re


def _normalize(text: str) -> str:
    """Minuscules, sans accents, sans ponctuation, espaces simples."""
    text = text.lower().strip()
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")  # retire accents
    text = re.sub(r"[^a-z0-9\s]", " ", text)   # retire ponctuation
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _levenshtein(a: str, b: str) -> int:
    """Distance d'edition entre deux chaines."""
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        cur = [i + 1]
        for j, cb in enumerate(b):
            ins = prev[j + 1] + 1
            dele = cur[j] + 1
            sub = prev[j] + (ca != cb)
            cur.append(min(ins, dele, sub))
        prev = cur
    return prev[-1]


def _similar(word: str, target: str) -> bool:
    """True si word correspond a target (correspondance exacte ou 1 faute max)."""
    if word == target:
        return True
    # Pour les noms courts (<=5 lettres), on accepte 1 faute UNIQUEMENT
    # si appele dans un contexte avec trigger (voir detect()).
    # Cette fonction renvoie True si distance <= 1 pour tous les cas.
    tol = 1 if len(target) <= 5 else 2
    return _levenshtein(word, target) <= tol


class WakeDetector:
    def __init__(self, name: str, triggers=None, extra_variants=None):
        """
        name : nom de l'agent (ex: "Nova")
        triggers : mots declencheurs optionnels devant le nom (hey, salut, ok...)
        extra_variants : variantes connues de transcription du nom
        """
        self.name = _normalize(name)
        self.triggers = [_normalize(t) for t in (triggers or
                          ["hey", "salut", "ok", "okay", "bonjour", "eh", "et"])]
        # Variantes supplementaires (au cas ou Whisper deforme souvent le nom)
        self.variants = set([self.name] + [_normalize(v) for v in (extra_variants or [])])

    def _word_is_name(self, word: str) -> bool:
        return any(_similar(word, v) for v in self.variants)

    def detect(self, text: str) -> bool:
        """True si le texte contient le wake word.

        Regles :
        - Correspondance EXACTE du nom (ou d'une variante) : acceptee partout.
        - Correspondance APPROCHEE (1 faute) : acceptee UNIQUEMENT apres un
          mot declencheur (hey, salut...). Evite les faux positifs sur des mots
          du quotidien qui ressemblent au nom par hasard.
        - Fusion de deux mots ("no va" -> "nova") : acceptee si exact.
        """
        norm = _normalize(text)
        if not norm:
            return False
        words = norm.split()

        # Cas 1 : correspondance EXACTE du nom, n'importe ou dans la phrase
        for w in words:
            if any(w == v for v in self.variants):
                return True

        # Cas 2 : le nom est coupe en deux par Whisper ("no va" -> "nova")
        for i in range(len(words) - 1):
            fused = words[i] + words[i + 1]
            if any(fused == v for v in self.variants):
                return True

        # Cas 3 : trigger + nom APPROCHE ("hey nowa", "salut lova"...)
        # La tolerance floue est permise uniquement apres un declencheur.
        for i, w in enumerate(words):
            is_trigger = w in self.triggers
            # Trigger + mot suivant approche
            if is_trigger and i + 1 < len(words):
                if any(_similar(words[i + 1], v) for v in self.variants):
                    return True
            # Trigger colle au nom ("heynova", "salnova"...)
            for t in self.triggers:
                if w.startswith(t) and len(w) > len(t):
                    rest = w[len(t):]
                    if any(_similar(rest, v) for v in self.variants):
                        return True

        return False