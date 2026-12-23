# Plugins d'outils de Nova

Ajouter un outil à Nova = **déposer un fichier ici**. Aucune modification de
`registry.py` n'est nécessaire : les plugins sont découverts et branchés
automatiquement au démarrage (schéma pour le LLM + exécution + confirmation).

## Créer un outil en 3 minutes

1. Crée un fichier `mon_outil.py` dans ce dossier.
2. Expose une liste `TOOLS` d'objets `Tool`.
3. Relance Nova. C'est tout.

```python
from core.tools.plugin_api import Tool, make_schema

def _run(args, ctx):
    # args = arguments donnés par le LLM (dict)
    # ctx  = {"vision_cfg": {...}}  (utile seulement pour l'analyse d'écran)
    nom = args.get("nom", "monde")
    return f"Hello {nom}!"

TOOLS = [
    Tool(
        name="dire_bonjour",
        schema=make_schema(
            "dire_bonjour",
            "Dit bonjour à quelqu'un.",
            {
                "type": "object",
                "properties": {
                    "nom": {"type": "string", "description": "Le prénom"},
                },
                "required": ["nom"],
            },
        ),
        run=_run,
    ),
]
```

## Champs d'un `Tool`

- `name` : le nom que le LLM appellera (unique).
- `schema` : le schéma function-calling ; `make_schema(name, description, parameters)` le construit pour toi.
- `run(args, ctx)` : la logique. Renvoie une **phrase en anglais** (str) que Nova dira : sa voix est anglaise. Un échec commence par `FAILED:`, sinon le modèle le croit réussi.
- `destructive` : `True` (ou une fonction `args -> bool`) pour exiger une confirmation vocale avant d'agir.

## Bonnes pratiques

- Un fichier peut fournir **plusieurs** outils (plusieurs entrées dans `TOOLS`).
- Importe les dépendances lourdes **dans** `run`, pas en haut du fichier, pour qu'un plugin cassé ne bloque pas les autres.
- Les fichiers commençant par `_` sont ignorés (utilitaires internes).
- Si un plugin plante à l'import, il est signalé dans les logs et simplement ignoré : Nova démarre quand même.

Exemple complet fourni : `fun.py` (pile ou face, dé).
