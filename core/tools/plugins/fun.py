"""
Plugin d'exemple : petits outils ludiques (pile ou face, dé).

Sert de MODELE pour créer tes propres outils : un fichier, une liste TOOLS,
et c'est branché automatiquement — aucune modification de registry.py.
"""

import random

from core.tools.plugin_api import Tool, make_schema


def _flip_coin(args, ctx):
    return "Pile !" if random.random() < 0.5 else "Face !"


def _roll_dice(args, ctx):
    try:
        faces = int(args.get("faces") or 6)
    except (TypeError, ValueError):
        faces = 6
    faces = max(2, min(faces, 1000))
    return f"Rolled a {faces}-sided die: {random.randint(1, faces)}."


TOOLS = [
    Tool(
        name="flip_coin",
        schema=make_schema(
            "flip_coin",
            "Tire à pile ou face. Pour 'pile ou face', 'lance une pièce'.",
        ),
        run=_flip_coin,
    ),
    Tool(
        name="roll_dice",
        schema=make_schema(
            "roll_dice",
            "Lance un dé à N faces (6 par défaut). Pour 'lance un dé', 'tire un nombre au hasard'.",
            {
                "type": "object",
                "properties": {
                    "faces": {"type": "integer", "description": "Nombre de faces (défaut 6)"},
                },
            },
        ),
        run=_roll_dice,
    ),
]
