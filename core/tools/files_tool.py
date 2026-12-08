"""
Outil : acces aux fichiers, avec permissions strictes par dossier.

Perimetre (configurable via config.yaml > files) :
  - Documents : lecture + ecriture
  - dossier de l'agent : lecture + ecriture
  - Images : lecture seule (pour captures d'ecran)
  - tout le reste : INTERDIT

Securite :
  - Chaque chemin demande est resolu en absolu puis verifie contre les zones
    autorisees. Toute tentative hors perimetre est refusee.
  - Protection contre la remontee de dossier (../../) via resolution reelle.
  - L'ecriture passe par une confirmation (geree en amont par le brain).
"""

import os
import sys
import time

# Rempli par configure() au demarrage
_READ_DIRS = []     # dossiers accessibles en lecture
_WRITE_DIRS = []    # dossiers accessibles en ecriture

# --- Index de fichiers en cache ---
# Evite de refaire un os.walk COMPLET des dossiers autorises a chaque recherche.
# L'index (nom -> chemin) est construit une seule fois puis reutilise ; il est
# reconstruit s'il est plus vieux que _INDEX_TTL, ou invalide apres une creation.
_INDEX = []                 # liste de tuples (nom_minuscule, chemin_complet)
_INDEX_BUILT_AT = 0.0       # horodatage de construction
_INDEX_TTL = 300            # secondes avant reconstruction automatique (5 min)
_INDEX_MAX_FILES = 120000   # garde-fou memoire
# Dossiers ignores a l'indexation (lourds et sans interet pour l'utilisateur)
_SKIP_DIRS = {"node_modules", "venv", ".venv", "__pycache__", ".git",
              "$recycle.bin", "system volume information", ".cache"}


import logging

log = logging.getLogger(__name__)


def configure(read_dirs, write_dirs):
    """Definit les dossiers autorises (appele une fois au demarrage)."""
    global _READ_DIRS, _WRITE_DIRS
    _READ_DIRS = [os.path.realpath(d) for d in read_dirs if d and os.path.isdir(d)]
    _WRITE_DIRS = [os.path.realpath(d) for d in write_dirs if d and os.path.isdir(d)]
    log.info(f"[FILES] Lecture autorisee : {_READ_DIRS}")
    log.info(f"[FILES] Ecriture autorisee : {_WRITE_DIRS}")
    invalidate_index()   # l'index sera (re)construit a la premiere recherche


def _is_within(path, allowed_dirs):
    """True si path est a l'interieur d'un des dossiers autorises."""
    try:
        real = os.path.realpath(path)
    except Exception:
        return False
    for base in allowed_dirs:
        try:
            # commonpath leve une exception si lecteurs differents
            if os.path.commonpath([real, base]) == base:
                return True
        except ValueError:
            continue
    return False


def _check_read(path):
    return _is_within(path, _READ_DIRS)


def _check_write(path):
    return _is_within(path, _WRITE_DIRS)


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
def read_file(path, start_line=None, end_line=None):
    """Lit un fichier texte, ou une plage de lignes (1-indexe, inclusif)."""
    if not _check_read(path):
        return f"Access denied: {path} is outside the allowed folders."
    if not os.path.isfile(path):
        return f"Fichier introuvable : {path}"
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception as e:
        return f"Read error: {e}"

    if start_line is not None:
        s = max(1, int(start_line)) - 1
        e = int(end_line) if end_line else int(start_line)
        e = min(e, len(lines))
        extrait = lines[s:e]
        numerote = "".join(f"{s+i+1}: {l}" for i, l in enumerate(extrait))
        return f"Lignes {s+1} a {e} de {os.path.basename(path)} :\n{numerote}"

    content = "".join(lines)
    if len(content) > 8000:
        content = content[:8000] + "\n... [tronque, fichier trop long]"
    return content


def list_files(path=None):
    """Liste le contenu d'un dossier autorise."""
    if path is None:
        path = _READ_DIRS[0] if _READ_DIRS else "."
    if not _check_read(path):
        return f"Access denied: {path} is outside the allowed folders."
    if not os.path.isdir(path):
        return f"Dossier introuvable : {path}"
    try:
        entries = os.listdir(path)
    except Exception as e:
        return f"Error: {e}"
    dossiers = sorted(e for e in entries if os.path.isdir(os.path.join(path, e)))
    fichiers = sorted(e for e in entries if os.path.isfile(os.path.join(path, e)))
    out = f"Contenu de {path} :\n"
    for d in dossiers:
        out += f"  [dossier] {d}\n"
    for f in fichiers:
        out += f"  {f}\n"
    return out or "(vide)"


def invalidate_index():
    """Marque l'index comme perime (il sera reconstruit a la prochaine recherche)."""
    global _INDEX_BUILT_AT
    _INDEX_BUILT_AT = 0.0


def _build_index():
    """Parcourt UNE fois les dossiers autorises et memorise (nom, chemin)."""
    global _INDEX, _INDEX_BUILT_AT
    idx = []
    for base in _READ_DIRS:
        for dirpath, dirs, filenames in os.walk(base):
            # Elague les dossiers lourds/inutiles : modifier dirs en place fait
            # que os.walk ne descend pas dedans (gros gain de temps).
            dirs[:] = [d for d in dirs if d.lower() not in _SKIP_DIRS]
            for fn in filenames:
                idx.append((fn.lower(), os.path.join(dirpath, fn)))
            if len(idx) >= _INDEX_MAX_FILES:
                break
    _INDEX = idx
    _INDEX_BUILT_AT = time.time()
    log.info(f"[FILES] Index de recherche construit : {len(idx)} fichiers.")


def _ensure_index():
    """(Re)construit l'index s'il est vide ou perime (TTL)."""
    if not _INDEX or (time.time() - _INDEX_BUILT_AT) > _INDEX_TTL:
        _build_index()


def _lev(a, b):
    """Distance d'edition, reutilise l'implementation de core.wake (pas de duplication)."""
    from core.wake import _levenshtein
    return _levenshtein(a, b)


def search_files(query, folder=None, max_results=10):
    """Cherche des fichiers par nom via l'index en cache (plus de os.walk complet
    a chaque appel). Ordre : correspondances exactes, puis partielles, puis floues
    (1-2 fautes). Si folder est precise, filtre les chemins qui le contiennent."""
    if not query:
        return "No file name given."
    _ensure_index()
    ql = query.lower()
    fl = folder.lower() if folder else None

    exact, partial = [], []
    for name_l, path in _INDEX:
        if fl and fl not in path.lower():
            continue
        if name_l == ql:
            exact.append(path)
        elif ql in name_l:
            partial.append(path)

    found = exact + partial
    # Repli flou UNIQUEMENT si rien trouve (evite un Levenshtein sur tout l'index)
    if not found:
        stem = ql.rsplit(".", 1)[0]
        tol = 1 if len(stem) <= 5 else 2
        fuzzy = []
        for name_l, path in _INDEX:
            if fl and fl not in path.lower():
                continue
            cand = name_l.rsplit(".", 1)[0]
            if abs(len(cand) - len(stem)) <= tol and _lev(cand, stem) <= tol:
                fuzzy.append(path)
        found = fuzzy

    if not found:
        if folder:   # le filtre dossier etait peut-etre trop strict : on reessaie sans
            return search_files(query, folder=None, max_results=max_results)
        return f"No file found for '{query}'."
    if len(found) == 1:
        return f"File found: {found[0]}"
    found = found[:max_results]
    lines = []
    for p in found:
        tag = " [EXACT]" if p in exact else ""
        lines.append(f"  {p}{tag}")
    return "Files found:\n" + "\n".join(lines)


def open_file(path):
    """Ouvre un fichier avec son application par defaut (comme un double-clic).
    Fonctionne pour PDF, Word, Excel, images, etc."""
    if not _check_read(path):
        return f"Access denied: {path} is outside the allowed folders."
    if not os.path.isfile(path):
        return f"Fichier introuvable : {path}"
    # os.startfile = le "double-clic" natif de Windows. On evite volontairement
    # subprocess(["start", "", path], shell=True) : avec shell=True la liste est
    # re-jointe par cmd, donc un chemin contenant &, ^ ou " casse la commande
    # (voire l'ouvre autrement). os.startfile ne passe par aucun shell.
    try:
        if hasattr(os, "startfile"):          # Windows
            os.startfile(path)                # noqa: S606
        else:                                 # Linux/macOS (dev, tests)
            import subprocess
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, path])
        return f"Opened the file: {os.path.basename(path)}"
    except Exception as e:
        return f"Error opening {path}: {e}"


# ---------------------------------------------------------------------------
# Ecriture (la confirmation est geree par le brain avant l'appel)
# ---------------------------------------------------------------------------
def create_file(path, content=""):
    """Cree un nouveau fichier. Refuse d'ecraser un fichier existant."""
    if not _check_write(path):
        return f"Access denied: writing outside the allowed folders ({path})."
    if os.path.exists(path):
        return f"The file already exists: {path}. Edit it instead."
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        invalidate_index()   # le nouveau fichier deviendra trouvable par search_files
        return f"File created: {path}"
    except Exception as e:
        return f"Creation error: {e}"


def edit_file(path, content):
    """Remplace le contenu d'un fichier existant."""
    if not _check_write(path):
        return f"Access denied: writing outside the allowed folders ({path})."
    if not os.path.isfile(path):
        return f"Fichier introuvable : {path}"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"File updated: {path}"
    except Exception as e:
        return f"Edit error: {e}"