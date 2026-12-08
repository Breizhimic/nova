"""
Outil : ouverture d'applications.

Strategie de resolution robuste (dans l'ordre, on s'arrete au premier succes) :
  1. Alias connu -> commande dediee (gere les cas speciaux : URI, chemins...).
  2. Executable trouvable dans le PATH (shutil.which).
  3. Protocole/URI d'app (spotify:, steam://, com.squirrel...) pour les apps
     qui ne sont PAS dans le PATH (Store/UWP, Electron...).
  4. Repli 'start ""' de Windows, qui sait resoudre beaucoup d'entrees du
     menu Demarrer par leur nom.

Par rapport a la version precedente : couvre les apps hors PATH (Spotify,
Discord, Steam, Opera GX, la suite Office, Blender, Unity...) et renvoie un
message d'echec clair au lieu de faire semblant d'avoir reussi.
"""

import os
import shutil
import subprocess

# La table des applications vit desormais dans un registre UNIQUE
# (core/tools/app_registry.py), partage avec windows_tool.py pour la fermeture.
# KNOWN_APPS y est le dict {nom: (type, payload)} attendu par ce module.
from core.tools.app_registry import KNOWN_APPS, resolve


def _launch_cmd(command: str) -> bool:
    """Tente de lancer une commande. True si le processus a demarre."""
    exe = command.split()[0]
    if shutil.which(exe):
        subprocess.Popen(command, shell=True)
        return True
    return False


def _launch_uri(uri: str) -> bool:
    """Lance un protocole d'application (spotify:, steam://, ms-settings:...)."""
    try:
        # start "" gere les URI de protocole enregistres par les apps
        subprocess.Popen(f'start "" "{uri}"', shell=True)
        return True
    except Exception:
        return False


def _launch_path(candidates) -> bool:
    """Lance le premier chemin existant parmi les candidats (avec variables env)."""
    for cand in candidates:
        # Separe les arguments eventuels (ex: Update.exe --processStart ...)
        parts = os.path.expandvars(cand).split(" --")
        exe = parts[0].strip().strip('"')
        if os.path.exists(exe):
            subprocess.Popen(os.path.expandvars(cand), shell=True)
            return True
    return False


def _launch_start(key: str):
    """Repli 'start' de Windows, en VERIFIANT le resultat.

    Avant, on faisait un Popen sans regarder la suite : pour un nom inconnu,
    cmd affichait « Le systeme ne peut trouver le fichier X » dans la console
    pendant que l'outil renvoyait « J'ai lance X ». Le modele croyait donc
    l'action reussie et enchainait (taper du texte dans une fenetre qui
    n'existait pas). On capture donc la sortie : 'start' rend la main tout de
    suite, il n'y a pas de risque de blocage.

    Renvoie (succes: bool, message_erreur: str).
    """
    try:
        r = subprocess.run(f'start "" "{key}"', shell=True,
                           capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return True, ""          # 'start' a rendu la main : on considere OK
    except Exception as e:
        return False, str(e)
    sortie = ((r.stdout or "") + (r.stderr or "")).strip()
    return (r.returncode == 0 and not sortie), sortie


def open_app(name: str) -> str:
    """Ouvre une application par son nom. Renvoie un message de resultat."""
    if not name:
        return "No application specified."

    # 1. Resolution TOLERANTE du nom prononce (Whisper deforme : « BlockNotes »
    #    pour « bloc-notes »). resolve() ramene au bon alias du registre.
    alias = resolve(name)
    if alias:
        kind, payload = KNOWN_APPS[alias]
        try:
            ok = (_launch_cmd(payload) if kind == "cmd" else
                  _launch_uri(payload) if kind == "uri" else
                  _launch_path(payload))
            if ok:
                return f"Opened {alias}."
        except Exception as e:
            return f"Error opening {alias}: {e}"
        # L'alias existe mais le lancement a echoue : on tente quand meme le repli.

    key = name.strip().lower()

    # 2. Executable direct dans le PATH
    try:
        if _launch_cmd(key):
            return f"Opened {name}."
    except Exception:
        pass

    # 3. Repli universel : start "" "<nom>" (entrees du menu Demarrer)
    ok, erreur = _launch_start(key)
    if ok:
        return f"Launched {name}."
    # ECHEC EXPLICITE : « FAILED » en majuscules, pour que le modele le repere
    # (marqueur en anglais depuis que la sortie de Nova l'est : il est PARLE)
    # et reagisse (redemander le nom, essayer une variante) au lieu d'enchainer.
    detail = f" ({erreur})" if erreur else ""
    return (f"FAILED: no application named '{name}' was found{detail}. "
            f"Do not claim you opened it. Suggest a close name or ask "
            f"the user to clarify.")