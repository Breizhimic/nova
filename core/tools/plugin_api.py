"""
API des plugins d'outils de Nova.

Un plugin = un fichier .py depose dans core/tools/plugins/ qui expose une liste
`TOOLS`. Chaque element est un objet Tool :

    Tool(name, schema, run, destructive=False)

  - name        : nom de l'outil (ce que le LLM appelle).
  - schema      : dict au format function-calling. Utilise make_schema() pour l'ecrire.
  - run(args, ctx) -> str : execute l'outil et renvoie une phrase.
                            args = dict des arguments donnes par le LLM.
                            ctx  = {"vision_cfg": {...}}  (pour l'analyse d'ecran).
  - destructive : bool, ou callable(args)->bool. Si vrai, une confirmation vocale
                  est demandee avant l'execution.

Voir plugins/README.md et plugins/fun.py pour un exemple complet.
"""


class Tool:
    __slots__ = ("name", "schema", "run", "destructive")

    def __init__(self, name, schema, run, destructive=False):
        self.name = name
        self.schema = schema
        self.run = run
        self.destructive = destructive


def make_schema(name: str, description: str, parameters: dict = None) -> dict:
    """Construit le dict de schema attendu par le LLM (function-calling)."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters or {"type": "object", "properties": {}},
        },
    }
