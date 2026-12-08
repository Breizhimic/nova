"""
Plugin MÉDIA — deezer_control (catégorie E).

Utilise l'API publique Deezer (api.deezer.com, sans clé) pour CHERCHER un
titre/album/playlist/artiste, l'ouvre dans l'APPLICATION Deezer et lance la
lecture. Pause, piste suivante/précédente : media_control (touches média).

Scénario réel (nova.log, 25/10) : « mets Bigflo et Oli » ouvrait la PAGE de
l'artiste dans le navigateur, sans rien jouer ; l'outil disait « Opened », et
le modèle a répondu « playing now ». Désormais :
  - lien deezer:// (l'appli du Store déclare ce protocole) avec autoplay ;
  - la lecture est VÉRIFIÉE dans le lecteur de Windows (SMTC), relancée si
    l'appli s'est arrêtée sur la page, et l'outil dit la vérité sinon ;
  - « mes coups de cœur » : la playlist des titres aimés de ton profil.
"""

import os
import subprocess
import urllib.parse

from core.tools.plugin_api import Tool, make_schema

# Lit (et, si demandé, relance) la session Deezer du lecteur multimédia de
# Windows. Paramètres par variables d'environnement : aucune valeur venant du
# modèle n'est jamais collée dans le code PowerShell.
#   NOVA_DZ_ATTENDU  sous-chaîne attendue dans « artiste - titre » (minuscules) ;
#                    vide = n'importe quel changement par rapport à NOVA_DZ_AVANT
#   NOVA_DZ_SECONDES durée max d'attente (0 = une seule lecture de l'état)
#   NOVA_DZ_JOUER    "1" = lancer la lecture si la cible est là mais en pause
# Sortie : « CIBLE|Playing|artiste - titre » si la cible joue, sinon le dernier
# état vu, « AUTRE|Paused|... » — « Playing » seul ne prouve rien : c'était
# peut-être la musique d'avant (vu en essai). Rien du tout = pas de session.
_PS_LECTEUR = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$g = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $g.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime] | Out-Null
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$attendu = "$env:NOVA_DZ_ATTENDU"; $avant = "$env:NOVA_DZ_AVANT"
$fin = (Get-Date).AddSeconds([int]"0$env:NOVA_DZ_SECONDES"); $relance = $false; $etat = ""
do {
  foreach ($s in $mgr.GetSessions()) {
    if ($s.SourceAppUserModelId -notlike "Deezer*") { continue }
    $p = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
    $info = "$($p.Artist) - $($p.Title)"; $st = "$($s.GetPlaybackInfo().PlaybackStatus)"
    $etat = "AUTRE|$st|$info"
    $cible = if ($attendu) { $info.ToLower().Contains($attendu) } else { $info -ne $avant }
    if ($cible -and $st -eq "Playing") { "CIBLE|$st|$info"; exit }
    if ($cible -and -not $relance -and $env:NOVA_DZ_JOUER -eq "1") { Await ($s.TryPlayAsync()) ([bool]) | Out-Null; $relance = $true }
  }
  if ((Get-Date) -lt $fin) { Start-Sleep -Milliseconds 500 }
} while ((Get-Date) -lt $fin)
$etat
"""


def _lecteur(attendu="", avant="", secondes=0, jouer=False):
    """État de Deezer dans le lecteur de Windows : (cible_qui_joue, statut,
    « artiste - titre »), ou None s'il est illisible (PowerShell absent,
    Deezer fermé...)."""
    env = dict(os.environ, NOVA_DZ_ATTENDU=(attendu or "").lower(), NOVA_DZ_AVANT=avant or "",
               NOVA_DZ_SECONDES=str(int(secondes)), NOVA_DZ_JOUER="1" if jouer else "")
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_LECTEUR],
            capture_output=True, text=True, env=env, timeout=secondes + 15,
            # Nova tourne souvent sans console : pas de fenêtre PowerShell qui clignote.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ligne = (r.stdout or "").strip().splitlines()
        if not ligne or ligne[-1].count("|") < 2:
            return None
        marque, statut, info = ligne[-1].split("|", 2)
        return marque == "CIBLE", statut.strip(), info.strip()
    except Exception:
        return None


def _ouvrir(chemin):
    """Ouvre www.deezer.com/<chemin> dans l'APPLICATION Deezer (lien deezer://,
    lecture automatique), ou dans le navigateur si l'appli n'est pas là."""
    try:
        os.startfile(f"deezer://www.deezer.com/{chemin}?autoplay=true")
        return True
    except OSError:
        import webbrowser
        webbrowser.open(f"https://www.deezer.com/{chemin}?autoplay=true")
        return False


def _profil_deezer():
    """Identifiant du profil Deezer de l'utilisateur (config.yaml > deezer >
    profil), sous forme de nombre ou de lien de profil. '' s'il manque."""
    try:
        from core.config import load_config
        valeur = str(((load_config().get("deezer") or {}).get("profil")) or "").strip()
    except Exception:
        return ""
    chiffres = [m for m in valeur.replace("?", "/").split("/") if m.isdigit()]
    return chiffres[-1] if chiffres else ""


def _coups_de_coeur(requests):
    """(id, titre) de la playlist « Coups de cœur » du profil, ou un message d'échec."""
    profil = _profil_deezer()
    if not profil:
        return None, ("FAILED: I don't know your Deezer profile. Add its link under "
                      "deezer > profil in config.yaml, then ask again.")
    r = requests.get(f"https://api.deezer.com/user/{profil}/playlists",
                     params={"limit": 100}, timeout=8)
    for p in (r.json() or {}).get("data", []):
        if p.get("is_loved_track"):
            return (p["id"], p.get("title") or "your favourites"), None
    return None, ("FAILED: I couldn't find your favourites playlist on Deezer. "
                  "Is your profile public?")


def _deezer_control(args, ctx):
    query = (args.get("query") or "").strip()
    kind = (args.get("type") or "track").strip().lower()
    import requests
    try:
        if kind in ("favorites", "favoris", "coups de coeur", "coups de cœur"):
            trouve, erreur = _coups_de_coeur(requests)
            if erreur:
                return erreur
            chemin, libelle, attendu = f"playlist/{trouve[0]}", "your favourites", ""
        else:
            if not query:
                return "What do you want to listen to on Deezer?"
            endpoint = {"track": "track", "titre": "track", "album": "album",
                        "playlist": "playlist", "artist": "artist",
                        "artiste": "artist"}.get(kind, "track")
            r = requests.get(f"https://api.deezer.com/search/{endpoint}",
                             params={"q": query, "limit": 1},
                             headers={"User-Agent": "Nova-Assistant/1.0"}, timeout=8)
            data = (r.json() or {}).get("data", [])
            if not data:
                # repli : recherche générique (titres)
                endpoint = "track"
                r = requests.get("https://api.deezer.com/search",
                                 params={"q": query, "limit": 1}, timeout=8)
                data = (r.json() or {}).get("data", [])
            if not data:
                return f"FAILED: I found nothing on Deezer for '{query}'."
            item = data[0]
            titre = item.get("title") or item.get("name") or query
            artiste = (item.get("artist") or {}).get("name", "")
            chemin = f"{endpoint}/{item.get('id', '')}"
            libelle = titre + (f" by {artiste}" if artiste else "")
            # Ce qui doit apparaître dans le lecteur une fois la lecture lancée :
            # le titre pour un morceau, l'artiste pour un artiste ou un album.
            attendu = titre if endpoint == "track" else (
                artiste or titre if endpoint in ("artist", "album") else "")
    except Exception as e:
        try:
            _ouvrir(f"search/{urllib.parse.quote(query)}")
            return f"FAILED: Deezer search error ({e}). I opened the Deezer search instead."
        except Exception:
            return f"FAILED: Deezer error: {e}"

    avant = _lecteur()
    dans_appli = _ouvrir(chemin)
    if not dans_appli:
        return f"I opened {libelle} in your browser; the Deezer app isn't installed."
    etat = _lecteur(attendu=attendu, avant=avant[2] if avant else "", secondes=10, jouer=True)
    if etat is None:
        # Lecteur de Windows illisible : on ne PRÉTEND pas que ça joue.
        return f"I opened {libelle} in Deezer."
    cible, statut, info = etat
    if cible:
        return f"Playing {libelle} on Deezer."
    return (f"FAILED: I opened {libelle} in Deezer, but it is NOT playing "
            f"(Deezer shows: {info or 'nothing'}, {statut.lower() or 'stopped'}).")


TOOLS = [
    Tool("deezer_control", make_schema(
        "deezer_control",
        "Cherche un titre/album/playlist/artiste sur Deezer, l'ouvre dans l'appli et "
        "LANCE la lecture. type=favorites pour les coups de coeur de l'utilisateur "
        "(sans query). Pause/suivant ensuite : media_control.",
        {"type": "object", "properties": {
            "query": {"type": "string", "description": "Ce qu'on veut écouter"},
            "type": {"type": "string",
                     "enum": ["track", "album", "playlist", "artist", "favorites"]}},
         "required": []}),
        _deezer_control),
]
