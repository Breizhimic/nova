"""
Outil : liste de taches (to-do) persistee sur disque.

Distincte des notes (texte libre nomme) et de la memoire long terme (faits) :
ici ce sont des taches a faire, qu'on ajoute, liste et coche.

Fichier : <Documents>/Notes Nova/nova_taches.json
"""

import os
import json

_FILENAME = "nova_taches.json"


def _path():
    candidates = [os.path.expanduser("~/OneDrive/Documents"),
                  os.path.expanduser("~/Documents")]
    base = next((d for d in candidates if os.path.isdir(d)), os.path.expanduser("~"))
    folder = os.path.join(base, "Notes Nova")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, _FILENAME)


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def _save(tasks):
    with open(_path(), "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)


def add_todo(task: str) -> str:
    task = (task or "").strip()
    if not task:
        return "Which task should I add?"
    tasks = _load()
    tasks.append(task)
    try:
        _save(tasks)
    except Exception as e:
        return f"I couldn't save the task: {e}"
    return f"Task added. You have {len(tasks)} in total."


def list_todos() -> str:
    tasks = _load()
    if not tasks:
        return "Your task list is empty."
    lignes = " ; ".join(f"{i + 1}. {t}" for i, t in enumerate(tasks))
    return f"You have {len(tasks)} task(s): {lignes}."


def done_todo(task: str) -> str:
    """Coche/retire une tache par numero (1,2..) ou par mot-cle."""
    q = (task or "").strip().lower()
    if not q:
        return "Which task is done?"
    tasks = _load()
    if not tasks:
        return "Your task list is already empty."
    removed = None
    # Par numero
    if q.isdigit():
        idx = int(q) - 1
        if 0 <= idx < len(tasks):
            removed = tasks.pop(idx)
    # Par mot-cle
    if removed is None:
        for i, t in enumerate(tasks):
            if q in t.lower():
                removed = tasks.pop(i)
                break
    if removed is None:
        return "I couldn't find that task."
    try:
        _save(tasks)
    except Exception as e:
        return f"Task removed but not saved: {e}"
    return f"Bravo, « {removed} » est faite. Il en reste {len(tasks)}."
