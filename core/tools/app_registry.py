"""
Registre d'applications UNIFIE (source unique de verite).

Avant, deux tables vivaient chacune de leur cote :
  - apps.py           : nom -> "recette de lancement" (pour OUVRIR une app)
  - windows_tool.py   : nom -> nom(s) de processus (pour FERMER une app)
Elles pouvaient diverger (une app connue pour l'ouverture mais pas pour la
fermeture, ou l'inverse). Ici tout est decrit UNE fois par entree :

  {
    "aliases":  [noms parles reconnus],
    "launch":   (type, payload)   # comment lancer : "cmd" | "uri" | "path"
    "processes":[noms de .exe]     # comment fermer / repérer
  }

apps.open_app et windows_tool.close_app lisent tous les deux ce fichier, donc
ajouter une app a un seul endroit la rend ouvrable ET fermable.
"""

# type "cmd"  : commande resolue par le PATH ou le menu Demarrer
# type "uri"  : protocole d'application (spotify:, steam://, ms-settings:...)
# type "path" : chemin(s) candidat(s), le 1er existant est lance
APPS = [
    # --- Navigateurs ---
    {"aliases": ["chrome", "google chrome"], "launch": ("cmd", "chrome"), "processes": ["chrome.exe"]},
    {"aliases": ["firefox"], "launch": ("cmd", "firefox"), "processes": ["firefox.exe"]},
    {"aliases": ["edge"], "launch": ("cmd", "msedge"), "processes": ["msedge.exe"]},
    {"aliases": ["opera"], "launch": ("cmd", "opera"), "processes": ["opera.exe"]},
    {"aliases": ["opera gx"],
     "launch": ("path", [r"%LOCALAPPDATA%\Programs\Opera GX\launcher.exe",
                         r"%LOCALAPPDATA%\Programs\Opera GX\opera.exe"]),
     "processes": ["opera.exe", "operagx.exe"]},
    # --- Dev ---
    {"aliases": ["vscode", "vs code", "code"], "launch": ("cmd", "code"), "processes": ["Code.exe"]},
    {"aliases": ["blender"], "launch": ("cmd", "blender"), "processes": ["blender.exe"]},
    {"aliases": ["unity"], "launch": ("cmd", "unity"), "processes": ["Unity.exe"]},
    {"aliases": ["unity hub"], "launch": ("path", [r"%PROGRAMFILES%\Unity Hub\Unity Hub.exe"]),
     "processes": ["Unity Hub.exe"]},
    {"aliases": ["terminal"], "launch": ("cmd", "wt"), "processes": ["WindowsTerminal.exe"]},
    {"aliases": ["powershell"], "launch": ("cmd", "powershell"), "processes": ["powershell.exe"]},
    {"aliases": ["cmd"], "launch": ("cmd", "cmd"), "processes": ["cmd.exe"]},
    # --- Bureautique ---
    {"aliases": ["word"], "launch": ("cmd", "winword"), "processes": ["WINWORD.EXE"]},
    {"aliases": ["excel"], "launch": ("cmd", "excel"), "processes": ["EXCEL.EXE"]},
    {"aliases": ["powerpoint"], "launch": ("cmd", "powerpnt"), "processes": ["POWERPNT.EXE"]},
    {"aliases": ["outlook"], "launch": ("cmd", "outlook"), "processes": ["OUTLOOK.EXE"]},
    {"aliases": ["onenote"], "launch": ("cmd", "onenote"), "processes": ["ONENOTE.EXE"]},
    # --- Communication / media / jeux ---
    {"aliases": ["spotify"], "launch": ("uri", "spotify:"), "processes": ["Spotify.exe"]},
    {"aliases": ["discord"],
     "launch": ("path", [r"%LOCALAPPDATA%\Discord\Update.exe --processStart Discord.exe"]),
     "processes": ["Discord.exe"]},
    {"aliases": ["steam"], "launch": ("uri", "steam://open/main"), "processes": ["steam.exe"]},
    {"aliases": ["vlc"], "launch": ("cmd", "vlc"), "processes": ["vlc.exe"]},
    # --- Systeme Windows ---
    {"aliases": ["explorateur", "explorer"], "launch": ("cmd", "explorer"), "processes": ["explorer.exe"]},
    {"aliases": ["bloc-notes", "bloc notes", "notepad"], "launch": ("cmd", "notepad"), "processes": ["notepad.exe"]},
    {"aliases": ["calculatrice", "calc"], "launch": ("cmd", "calc"),
     "processes": ["CalculatorApp.exe", "Calculator.exe"]},
    {"aliases": ["parametres", "paramètres"], "launch": ("uri", "ms-settings:"), "processes": ["SystemSettings.exe"]},
]


import re
import unicodedata

# --- Index derives (construits une fois a l'import) ---
_LAUNCH = {}
_PROCESS = {}
for _entry in APPS:
    for _alias in _entry["aliases"]:
        _LAUNCH[_alias] = _entry["launch"]
        _PROCESS[_alias] = _entry.get("processes", [])

# Compat : certaines parties du code attendent un dict {nom: (type, payload)}
KNOWN_APPS = dict(_LAUNCH)


def _normalize(text: str) -> str:
    """Forme comparable : minuscules, sans accents, sans espaces ni ponctuation.

    « Bloc-notes », « bloc notes » et « BlockNotes » se ramenent ainsi a
    « blocnotes » / « blocknotes » : plus qu'une faute d'ecart.
    """
    t = (text or "").lower().strip()
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", t)


# Forme normalisee -> alias canonique
_NORM_INDEX = {}
for _alias in _LAUNCH:
    _NORM_INDEX[_normalize(_alias)] = _alias


def resolve(name: str):
    """Alias canonique correspondant au nom PRONONCE, ou None si inconnu.

    Whisper deforme regulierement les noms d'applications : « bloc-notes »
    ressort en « BlockNotes », « VS Code » en « vécé code ». Une comparaison
    exacte echouait, l'app partait dans le repli 'start' de Windows, et Nova
    annoncait un succes pour une application inexistante.

    Trois passes, de la plus sure a la plus permissive :
      1. correspondance exacte sur la forme normalisee ;
      2. alias contenu dans la phrase (« ouvre chrome » -> chrome), le plus
         long d'abord pour que « opera gx » gagne sur « opera » ;
      3. tolerance de 1 a 2 fautes (« blocknotes » -> « bloc-notes »).
    """
    key = _normalize(name)
    if not key:
        return None

    if key in _NORM_INDEX:
        return _NORM_INDEX[key]

    # 2. L'alias apparait dans ce qui a ete dit. Le plus long gagne.
    contenus = [(norm, alias) for norm, alias in _NORM_INDEX.items()
                if len(norm) >= 4 and norm in key]
    if contenus:
        return max(contenus, key=lambda x: len(x[0]))[1]

    # 3. Tolerance aux fautes de transcription (jamais sur un nom trop court :
    #    « code » et « calc » ne doivent pas se confondre).
    if len(key) < 4:
        return None
    from core.wake import _levenshtein
    meilleur, distance_min = None, 99
    for norm, alias in _NORM_INDEX.items():
        if len(norm) < 4:
            continue
        tol = 1 if len(norm) <= 6 else 2
        d = _levenshtein(key, norm)
        if d <= tol and d < distance_min:
            meilleur, distance_min = alias, d
    return meilleur


def launch_recipe(name: str):
    """Renvoie la recette de lancement (type, payload) pour un nom, ou None."""
    alias = resolve(name)
    return _LAUNCH.get(alias) if alias else None


def process_names(name: str):
    """Renvoie la liste des noms de processus pour un nom d'app.
    Repli : '<nom sans espaces>.exe' + le nom brut si l'app est inconnue."""
    alias = resolve(name)
    if alias and alias in _PROCESS:
        return _PROCESS[alias]
    key = (name or "").strip().lower()
    base = key.replace(" ", "")
    return [f"{base}.exe", key]
