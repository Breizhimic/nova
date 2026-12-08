"""
Nettoyage du texte des réponses, pour l'ÉCRAN et pour la VOIX.

Les deux nettoyages partageaient ~150 lignes de regex dupliquées entre
`agent.py` (_clean_for_display) et `core/speaker.py` (_clean_for_speech) :
corriger un cas dans l'un ne corrigeait pas l'autre. Tout vit ici désormais,
les deux appelants ne sont plus que des façades.

Deux sorties, un seul pipeline :

  clean_for_display(t)  -> pour la bulle de chat. Convertit le LaTeX en symboles
                           Unicode lisibles, GARDE le markdown (gras, puces,
                           code) que l'interface sait rendre.
  clean_for_speech(t)   -> pour Kokoro. Convertit le LaTeX en mots prononçables,
                           RETIRE tout le markdown, remplace les URL.

Ordre important : les URL et les chemins Windows sont traités AVANT la
conversion des symboles mathématiques. Sinon `=` devient « equals » à l'intérieur
d'une URL (`?v=xyz`) et le motif d'URL ne correspond plus.

LANGUE : les mots produits ici sont PRONONCÉS par une voix anglaise, ils sont
donc en anglais. Les commentaires restent en français, eux ne sont dits par
personne. C'est le piège de ce fichier : il injecte du vocabulaire dans le texte
juste avant la synthèse, sans qu'aucun outil ne le sache — traduire Nova outil
par outil laissait donc « lien web » et « égal » au milieu de phrases anglaises.
`clean_for_display` n'est pas concerné : il ne produit que des symboles Unicode,
neutres.
"""

import re

# --- LaTeX -> symboles Unicode (affichage) ---
_GREEK_DISPLAY = {
    r'\Sigma': 'Σ', r'\sigma': 'σ', r'\mu': 'μ', r'\alpha': 'α',
    r'\beta': 'β', r'\lambda': 'λ', r'\gamma': 'γ', r'\delta': 'δ',
    r'\infty': '∞', r'\leq': '≤', r'\geq': '≥', r'\neq': '≠',
    r'\approx': '≈', r'\times': '×', r'\sqrt': '√',
}

# --- LaTeX -> mots prononçables (voix). Ordre important : les commandes les
# plus longues d'abord, pour que \leq ne soit pas mangé par \le. ---
_GREEK_SPEECH = [
    (r'\\Sigma', 'sigma'), (r'\\sigma', 'sigma'),
    (r'\\mu', 'mu'), (r'\\alpha', 'alpha'),
    (r'\\beta', 'beta'), (r'\\lambda', 'lambda'),
    (r'\\gamma', 'gamma'), (r'\\delta', 'delta'),
    (r'\\infty', 'infinity'), (r'\\leq', 'less than or equal to'),
    (r'\\geq', 'greater than or equal to'), (r'\\neq', 'not equal to'),
    (r'\\approx', 'approximately'), (r'\\times', 'times'),
    (r'\\cdot', 'times'), (r'\\sum', 'sum'),
    (r'\\int', 'integral'), (r'\\le', 'less than or equal to'),
    (r'\\ge', 'greater than or equal to'), (r'\\pm', 'plus or minus'),
]

_RE_MATRIX = re.compile(r'\\begin\{[pbvBV]?matrix\}(.*?)\\end\{[pbvBV]?matrix\}', re.DOTALL)
_RE_ENV = re.compile(r'\\begin\{(\w+)\}(.*?)\\end\{\1\}', re.DOTALL)
_RE_WIN_PATH = re.compile(r'[A-Za-z]:\\[^\s,]+')
_RE_URL = re.compile(r'https?://\S+')


def _basename(match):
    """C:\\Users\\moi\\TD3.pdf -> TD3.pdf (imprononçable autrement).

    L'ancienne version de speaker.py découpait sur '\\\\' (DEUX antislashs)
    alors qu'un chemin n'en contient qu'un : le remplacement ne faisait donc
    jamais rien et Nova lisait le chemin complet à voix haute.
    """
    return match.group().replace("/", "\\").split("\\")[-1]


def _matrix_inner(inner):
    """Contenu d'une matrice LaTeX -> liste de lignes nettoyées."""
    inner = re.sub(r'\\[a-zA-Z]+', ' ', inner)
    inner = re.sub(r'[{}]', '', inner)
    return [r.strip() for r in re.split(r'\\\\', inner) if r.strip()]


def _strip_latex_structure(t, spoken):
    """Matrices, environnements, fractions, exposants, commandes : communs aux
    deux sorties, seule la formulation change."""
    if spoken:
        def matrix(m):
            rows = _matrix_inner(m.group(1))
            if not rows:
                return "matrix"
            return "matrix " + ", ".join(re.sub(r'&', ' ', r).strip() for r in rows)
    else:
        def matrix(m):
            rows = _matrix_inner(m.group(1))
            return '[' + ' | '.join(re.sub(r'\s*&\s*', ', ', r).strip() for r in rows) + ']'
    t = _RE_MATRIX.sub(matrix, t)

    if spoken:
        # Autres environnements (aligned, cases, array...) : on garde le contenu
        def env(m):
            inner = re.sub(r'\\[a-zA-Z]+', ' ', m.group(2))
            inner = re.sub(r'[{}]', '', inner)
            inner = re.sub(r'&', ' ', inner)
            return re.sub(r'\\\\', ', ', inner).strip()
        t = _RE_ENV.sub(env, t)

    t = re.sub(r'\\begin\{[^}]+\}', '', t)
    t = re.sub(r'\\end\{[^}]+\}', '', t)

    if spoken:
        t = re.sub(r'\\frac\{([^}]+)\}\{([^}]+)\}', r'\1 over \2', t)
        t = re.sub(r'\\sqrt\{([^}]+)\}', r'square root of \1', t)
        t = re.sub(r'\^\{([^}]+)\}', r' to the power of \1', t)
        t = re.sub(r'\^(\w)', r' to the power of \1', t)
    else:
        t = re.sub(r'\\frac\{([^}]+)\}\{([^}]+)\}', r'\1/\2', t)
        t = re.sub(r'\^\{([^}]+)\}', r'^\1', t)

    # Indices : jamais utiles à l'oral ni à l'écran
    t = re.sub(r'_\{[^}]+\}', '', t)
    t = re.sub(r'_(\w)', '', t)

    # Commandes avec argument -> on garde le contenu
    t = re.sub(r'\\text\{([^}]+)\}', r'\1', t)
    t = re.sub(r'\\math[a-z]+\{([^}]+)\}', r'\1', t)
    t = re.sub(r'\\textbf\{([^}]+)\}', r'\1', t)
    if spoken:
        t = re.sub(r'\\left[\(\[\{]', '', t)
        t = re.sub(r'\\right[\)\]\}]', '', t)
    return t


def _strip_latex_tail(t):
    """Commandes LaTeX restantes, accolades et délimiteurs maths."""
    t = re.sub(r'\\[a-zA-Z]+\{([^}]*)\}', r'\1', t)
    t = re.sub(r'\\[a-zA-Z]+', '', t)
    t = re.sub(r'[{}]', '', t)
    return t.replace('$$', '').replace('$', '')


# ---------------------------------------------------------------------------
def clean_for_display(text: str) -> str:
    """Texte prêt pour la bulle de chat : LaTeX lisible, markdown conservé."""
    if not text:
        return ""
    # Les chemins Windows d'ABORD : le nettoyage LaTeX retire tout ce qui
    # ressemble à `\commande`, donc `C:\Docs\TD3.pdf` devenait `C:3.pdf`
    # (`\Docs` et `\TD` mangés comme des commandes). C'était le cas avant
    # cette factorisation, dans _clean_for_display comme ici.
    t = _RE_WIN_PATH.sub(_basename, text)
    t = _strip_latex_structure(t, spoken=False)
    for cmd, sym in _GREEK_DISPLAY.items():
        t = t.replace(cmd, sym)
    t = _strip_latex_tail(t)
    # Le markdown (gras, italique, puces, code) est RENDU par l'interface :
    # on ne retire que les '#' de titres, non gérés par le rendu.
    t = re.sub(r'(?m)^\s*#{1,6}\s*', '', t)
    # Espaces multiples uniquement : on ne touche pas aux retours à la ligne,
    # qui portent la mise en forme.
    return re.sub(r'[ \t]+', ' ', t).strip()


def clean_for_speech(text: str) -> str:
    """Texte prêt pour la synthèse vocale : tout devient prononçable."""
    if not text:
        return ""
    t = text
    # 1. URL et chemins AVANT les symboles : sinon `?v=abc` devient
    #    `?v equals abc`, l'URL n'est plus reconnue et Nova épelle l'adresse.
    #    « the link » plutôt que « a link » : ça se lit bien dans les tournures
    #    où une URL apparaît (« more at the link », « check out the link »).
    t = _RE_URL.sub('the link', t)
    t = _RE_WIN_PATH.sub(_basename, t)

    # 2. Blocs de code AVANT le code inline (sinon les ``` sont coupés en deux)
    t = re.sub(r'```[\s\S]*?```', '', t)
    t = re.sub(r'`[^`]+`', '', t)

    # 3. LaTeX -> mots
    t = _strip_latex_structure(t, spoken=True)
    for pattern, repl in _GREEK_SPEECH:
        t = re.sub(pattern, repl, t)
    t = _strip_latex_tail(t)

    # 4. Symboles mathématiques restants ('plus' s'écrit pareil dans les deux
    #    langues, il n'avait rien à changer)
    t = t.replace('=', ' equals ')
    t = re.sub(r'\s*\+\s*', ' plus ', t)
    t = re.sub(r'(?<=\d)\s*-\s*(?=\d)', ' minus ', t)

    # 5. Markdown -> texte nu
    t = re.sub(r'\*\*(.+?)\*\*', r'\1', t)
    t = re.sub(r'__(.+?)__', r'\1', t)
    t = re.sub(r'\*(.+?)\*', r'\1', t)
    t = re.sub(r'#+\s*', '', t)

    # 6. Puces et espacement
    t = re.sub(r'^\s*[-*•]\s+', '', t, flags=re.MULTILINE)
    t = re.sub(r'^\s*\d+\.\s+', '', t, flags=re.MULTILINE)
    t = re.sub(r'\n{3,}', '\n\n', t)
    t = re.sub(r'[ \t]+', ' ', t)
    return t.strip()
