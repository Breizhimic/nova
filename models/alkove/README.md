# Modèles Alkove embarqués

Utilisés par le barge-in de Nova (`core/voiceprint.py`) :

| Fichier | Rôle |
|---|---|
| `alkove-focus-1-preview.alk` | garde **ta** voix (empreinte) et retire l'écho de Nova |
| `alkove-cue-1-preview.alk` | requis par Alkove dès que Focus est chargé |
| `alkove-timbre-1-preview.alk` | empreinte vocale : est-ce bien toi qui parles ? |

Versionnés ici plutôt que téléchargés au premier lancement : la chaîne audio de
Nova ne dépend d'aucun réseau, et ça doit rester vrai. Ils correspondent à
`alkove==0.3.2` (épinglé dans `requirements.txt`) : Alkove vérifie le sha256 de
chaque fichier au chargement et refuse ceux d'une autre version. **Changer de
version d'Alkove = remplacer ces fichiers**, puis refaire l'enrôlement
(`python enroll_voice.py`) : une empreinte Timbre ne vaut que pour sa version.

Licence : Apache-2.0 (`LICENSE`), avec les mentions de `NOTICE` — à garder avec
les fichiers si tu les redistribues.
