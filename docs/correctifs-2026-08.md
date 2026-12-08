# NOVA — correctifs appliqués le 17 août 2026

Appliqués directement dans `C:\Dev\agent`. 79 tests passent (47 existants + 32 ajoutés).

---

## 1. Le blocage principal : Nova effaçait la trace de ses actions

**Avant** (`brain.py`) : après chaque outil d'action, la séquence `assistant(tool_calls)` +
`tool(résultat)` était supprimée de l'historique, puis `chat()` sortait de la boucle.
Conséquences : aucun enchaînement dépendant, aucune mémoire des actions.

**Après** — trois changements liés :

**a) L'historique n'est plus jamais purgé.** La trace complète (outil, arguments,
résultat) reste disponible. « Rouvre le fichier de tout à l'heure » fonctionne.

**b) Adaptateur de sérialisation par backend** — `_flatten_for_ollama()`.
La purge existait parce qu'Ollama renvoie HTTP 400 dès qu'il voit un champ
`tool_calls` dans le contexte. On garde donc un historique canonique complet et on
le sérialise différemment selon la cible :

| Cible | Format envoyé |
|---|---|
| Groq | OpenAI standard, `tool_calls` + messages `tool` tels quels |
| Ollama | aplati : `assistant: "[action] open_file({...}) -> J'ai ouvert TD3.pdf"` |

Ollama ne voit plus aucun `tool_calls`, mais garde toute la trace.

**c) Chaînage séquentiel** — nouveau réglage `llm.chain_actions` (défaut `true`).
Après un batch d'outils, Nova refait un tour LLM : elle voit le résultat, peut
enchaîner l'étape suivante ou conclure. « Ouvre le bloc-notes **et** écris bonjour »
fonctionne, y compris quand le modèle émet les étapes une par une.

Coût : ~1 s de plus avant la confirmation **vocale**. L'action, elle, n'est pas
retardée. `chain_actions: false` retrouve la latence d'avant (sans le chaînage) —
la mémoire des actions reste acquise dans les deux cas.

**Garde-fous ajoutés :**

- un même outil avec les mêmes arguments n'est exécuté qu'une fois par échange
  (certains modèles « confirment » en rejouant l'appel) ;
- boucle épuisée → la dernière phrase utile est renvoyée, pas un générique ;
- résultats d'outils tronqués à 1200 caractères **dans la trace** (le résultat
  complet part bien au modèle au tour où il est produit) — un `read_file` de
  8000 caractères ne sature plus le contexte ;
- `read_file` et `list_files` rejoignent les outils « résultat brut » : Nova
  n'énonce plus le contenu entier d'un fichier à voix haute ;
- l'ouverture automatique après `search_files` est désormais injectée **après**
  la boucle du batch. En ligne, elle intercalait un message assistant entre un
  `assistant(tool_calls)` et les résultats des autres outils du même batch →
  HTTP 400 Groq au tour suivant. Un test vérifie ce contrat de format.

**d) Le trou du routeur d'intentions** — `brain.note_exchange()`.
`intent_router` répondait sans rien écrire dans l'historique du cerveau :
« quelle heure ? » puis « et dans trois heures ? » repartait de zéro.

---

## 2. Les 11 frictions

| # | Correctif |
|---|---|
| 1 | **Raccourci d'annulation** — `escape` en dur → `cancel_hotkey` (défaut `ctrl+alt+space`). `_cancel` ne fait plus rien si Nova ne parle ni ne réfléchit, et ne lève plus un mute manuel ni ne force l'état « À L'ÉCOUTE ». *Correction de mon analyse : `add_hotkey` n'utilise pas `suppress=True`, Échap n'était donc pas avalé par les autres applications — le vrai défaut était le déclenchement global du callback.* |
| 2 | **`open_file`** — `subprocess.Popen(["start","",path], shell=True)` → `os.startfile(path)`, plus aucun shell (un `&` dans un chemin cassait la commande). Repli `xdg-open`/`open` hors Windows pour les tests. |
| 3 | **Modèle vision mort** — `DEFAULT_GROQ_VISION_MODEL` défini une seule fois dans `core/config.py`, importé par `brain.py` et `screen.py`. Plus aucune référence à `llama-4-scout` (404), et un log si la clé de config manque. |
| 4 | **`wake.enabled`** — enfin utilisé : `false` coupe l'écoute passive (aucun micro ni GPU en veille). Nouveau `wake_hotkey` (défaut `ctrl+alt+n`) pour réveiller/endormir — sans lui, `enabled: false` rendait Nova inréveillable. |
| 5 | **`fast_intents`** — ajouté et documenté dans `config.yaml` (il était actif dans le code, invisible dans la config). |
| 6 | **README** — réécrit. Les trois raccourcis réels, les 80+ outils par catégorie, la clé Groq en variable d'environnement, l'arborescence, comment ajouter un plugin, les tests. |
| 7 | **Barge-in + pipeline TTS** — ne s'excluent plus. `_respond_streaming_pipeline` lance le moniteur de parole en parallèle ; le lecteur de flux testait déjà le drapeau d'interruption entre chaque phrase. Plus à choisir entre latence basse et interruption vocale. |
| 8 | **`core/text_utils.py`** — les ~150 lignes de regex dupliquées entre `agent.py` et `speaker.py` sont factorisées ; les deux anciens points d'entrée restent des façades. Trois bugs corrigés au passage (voir plus bas). |
| 9 | **Réentrance `voice_confirm`** — `_read_lock` dans le `Listener` : un seul lecteur de la Queue à la fois. `_await_llm` prolonge l'attente (bornée à 3×60 s) tant qu'une confirmation est en cours. |
| 10 | **Cache disque des vecteurs d'outils** — `.nova_cache/tool_vectors.npz`, invalidé par un hash des descriptions. Plus de ré-encodage des 81 outils à chaque démarrage. |
| 11 | **Fichiers redondants** — `silero_vad.onnx` (racine, doublon de `core/`) et `Jarvis/` (vide) déplacés dans `_to_delete/`. Les suppressions ne sont pas permises depuis cette session : **supprime ce dossier toi-même.** |

### Bugs trouvés pendant la factorisation (§8)

1. **Chemins Windows mangés à l'affichage** — le nettoyage LaTeX retire tout ce qui
   ressemble à `\commande`, donc `C:\Docs\TD3.pdf` devenait `C:3.pdf` (`\Docs` et
   `\TD` avalés). Les chemins sont maintenant traités **avant** le LaTeX.
2. **Chemins Windows jamais raccourcis à l'oral** — `split('\\\\')` cherchait deux
   antislashs là où un chemin n'en a qu'un : Nova lisait le chemin complet.
3. **URL cassée par le remplacement de `=`** — `?v=abc` devenait `?v égal abc`,
   le motif d'URL ne correspondait plus et Nova épelait l'adresse. URL traitées en
   premier désormais.

### Bug adjacent (hors liste)

`Nova.spec` n'embarquait pas `core/silero_vad.onnx` : l'exécutable PyInstaller aurait
planté au chargement du VAD. Ajouté. Retiré aussi `silero_vad_lite` des imports
collectés — cette bibliothèque n'est plus utilisée.

### Interblocage introduit puis corrigé

Le verrou micro de la friction 9 créait un blocage : le moniteur barge-in gardait le
verrou jusqu'à la fin d'une réponse, laquelle attendait justement une confirmation
vocale qui voulait ce même verrou. D'où `_yield_request` : une écoute active est
prioritaire, la surveillance rend la main immédiatement. Un test simule la
régression et vérifie qu'elle est détectée.

---

## 3. Tests ajoutés (32)

| Fichier | Couvre |
|---|---|
| `tests/test_brain_chaining.py` | mémoire des actions, chaînage séquentiel, mode raccourci, non-répétition d'un outil, boucle bornée, sérialisation Ollama/Groq, `note_exchange`, troncature, **contrat de format de l'historique** |
| `tests/test_text_utils.py` | différences voulues écran/voix, les trois bugs ci-dessus, robustesse, façades inchangées |
| `tests/test_listener_lock.py` | absence d'interblocage, libération du verrou, sérialisation des lectures |

Deux tests ont été validés « à l'envers » : en réintroduisant le bug, ils échouent —
ils testent donc bien quelque chose.

```powershell
python -m unittest discover -s tests -v
```

---

## 4. À faire de ton côté

1. **Lancer les tests dans ton venv Windows.** Ici, 5 tests de `test_registry` se
   sautent faute de `pyautogui` — chez toi ils doivent tourner, notamment
   `test_non_regression_schemas` (aucun schéma d'outil n'a été touché).
2. **Supprimer `C:\Dev\agent\_to_delete\`.**
3. **Essayer « ouvre le bloc-notes et écris bonjour »** puis, dans la foulée,
   « ferme-le » — c'est le scénario que le correctif débloque.
4. **Si la seconde d'attente avant la confirmation vocale te gêne**, passe
   `llm.chain_actions: false` : tu perds l'enchaînement, tu gardes la mémoire.
