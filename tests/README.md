# Tests unitaires de Nova

Petits tests automatiques sur les parties « pures » et risquées du code
(détection du wake word, registre d'apps, recherche de fichiers, nettoyage TTS,
mémoire long terme, outils). Ils vérifient qu'une fonction renvoie le bon
résultat, sans avoir à lancer Nova ni parler dans le micro.

## Lancer les tests

Depuis la racine du projet, venv activé :

```powershell
python -m unittest discover -s tests -v
```

(ou `pytest tests -v` si pytest est installé — les tests sont compatibles.)

## Notes

- Les tests qui dépendent de modules « lourds » (pyautogui, sounddevice…)
  se **désactivent automatiquement** (skip) si la dépendance n'est pas
  disponible : on peut donc les lancer partout, ils ne planteront pas.
- Aucun test n'écrit dans tes vrais dossiers : la mémoire et la recherche
  utilisent des dossiers temporaires.
