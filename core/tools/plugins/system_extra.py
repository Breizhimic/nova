"""
Plugins SYSTÈME & FENÊTRES (catégorie A) :
  take_screenshot_save, app_volume, audio_output, snap_window,
  virtual_desktop, clipboard_history, battery_alert.
Dépendances lourdes (pyautogui, pycaw, pyvda...) importées dans run : repli gracieux.
"""

import os
import time
import subprocess

from core.tools.plugin_api import Tool, make_schema
from core.tools.plugins import _store


def _take_screenshot_save(args, ctx):
    try:
        import pyautogui
    except ImportError:
        return "pyautogui isn't available."
    folder = None
    for d in (os.path.expanduser("~/Pictures"), os.path.expanduser("~/OneDrive/Pictures")):
        if os.path.isdir(d):
            folder = d
            break
    folder = folder or os.path.expanduser("~")
    path = os.path.join(folder, f"capture_nova_{int(time.time())}.png")
    try:
        pyautogui.screenshot().save(path)
        return f"Screenshot saved: {os.path.basename(path)}."
    except Exception as e:
        return f"Screenshot error: {e}"


def _app_volume(args, ctx):
    app = (args.get("app") or "").strip().lower()
    if not app:
        return "Which application?"
    try:
        from pycaw.pycaw import AudioUtilities
    except ImportError:
        return "Per-app volume isn't installed (pip install pycaw)."
    try:
        level = args.get("level")
        sessions = AudioUtilities.GetAllSessions()
        for s in sessions:
            if s.Process and app in (s.Process.name() or "").lower():
                vol = s.SimpleAudioVolume
                if (args.get("action") or "").lower() == "mute":
                    vol.SetMute(1, None)
                    return f"{app} mis en sourdine."
                if level is not None:
                    vol.SetMasterVolume(max(0.0, min(1.0, float(level) / 100)), None)
                    return f"{app} volume set to {int(level)} percent."
                vol.SetMute(0, None)
                return f"{app} unmuted."
        return f"I can't find active audio for {app}."
    except Exception as e:
        return f"App volume error: {e}"


def _audio_output(args, ctx):
    # Le basculement automatique de sortie nécessite un utilitaire tiers ;
    # on ouvre les réglages son de Windows (fonctionne toujours).
    try:
        subprocess.Popen('start "" "ms-settings:sound"', shell=True)
        return "Opened the sound settings. Pick the output you want."
    except Exception as e:
        return f"Error: {e}"


def _snap_window(args, ctx):
    side = (args.get("side") or "left").strip().lower()
    name = (args.get("name") or "").strip()
    try:
        import pygetwindow as gw
        import pyautogui
    except ImportError:
        return "pygetwindow/pyautogui non disponibles."
    try:
        if name:
            wins = [w for w in gw.getAllWindows() if name.lower() in (w.title or "").lower() and w.title.strip()]
            win = wins[0] if wins else None
        else:
            win = gw.getActiveWindow()
        if win is None:
            return "I can't find the window."
        W, H = pyautogui.size()
        try:
            win.restore()
        except Exception:
            pass
        if side in ("left", "gauche"):
            win.moveTo(0, 0); win.resizeTo(W // 2, H)
        elif side in ("right", "droite"):
            win.moveTo(W // 2, 0); win.resizeTo(W // 2, H)
        elif side in ("max", "maximize", "plein"):
            win.maximize()
        else:
            return "Unknown side. Try left, right or full."
        return f"Snapped '{win.title}' to {side}."
    except Exception as e:
        return f"Snap error: {e}"


def _virtual_desktop(args, ctx):
    action = (args.get("action") or "next").strip().lower()
    try:
        import pyvda
    except ImportError:
        return "Virtual desktop support isn't installed (pip install pyvda)."
    try:
        if action in ("new", "nouveau"):
            pyvda.VirtualDesktop.create().go()
            return "Created a new virtual desktop."
        current = pyvda.VirtualDesktop.current()
        desktops = pyvda.get_virtual_desktops()
        idx = desktops.index(current)
        if action in ("next", "suivant"):
            desktops[(idx + 1) % len(desktops)].go()
        elif action in ("prev", "previous", "precedent", "previous"):
            desktops[(idx - 1) % len(desktops)].go()
        else:
            return "Action inconnue (new/next/prev)."
        return "Switched virtual desktop."
    except Exception as e:
        return f"Virtual desktop error: {e}"


def _clip_read():
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
                       capture_output=True, text=True, timeout=6)
    return (r.stdout or "").strip()


def _clipboard_history(args, ctx):
    action = (args.get("action") or "list").strip().lower()
    hist = _store.load("nova_clipboard.json", [])
    if action in ("save", "ajouter", "add"):
        try:
            cur = _clip_read()
        except Exception:
            cur = ""
        if cur and (not hist or hist[-1] != cur):
            hist.append(cur)
            hist = hist[-20:]
            _store.save("nova_clipboard.json", hist)
            return "Clipboard contents added to the history."
        return "Nothing new to add."
    if action in ("recall", "rappeler", "coller"):
        try:
            i = int(args.get("index", len(hist))) - 1
        except Exception:
            i = len(hist) - 1
        if 0 <= i < len(hist):
            try:
                subprocess.run(["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
                               input=hist[i], text=True, timeout=6)
                return f"Item {i + 1} put back on the clipboard."
            except Exception as e:
                return f"Error: {e}"
        return "Invalid item number."
    # list
    if not hist:
        return "L'historique du presse-papier est vide."
    return "Historique : " + " ; ".join(f"{i + 1}. {t[:40]}" for i, t in enumerate(hist)) + "."


_BATTERY = {"thread": None, "threshold": 20, "alerted": False}


def _battery_alert(args, ctx):
    try:
        _BATTERY["threshold"] = int(args.get("threshold", 20))
    except Exception:
        _BATTERY["threshold"] = 20
    if _BATTERY["thread"] and _BATTERY["thread"].is_alive():
        return f"Battery alert already on (below {_BATTERY['threshold']} percent)."
    import threading

    def _watch():
        from core.tools import _builtin_impl as impl
        try:
            import psutil
        except ImportError:
            return
        while True:
            try:
                bat = psutil.sensors_battery()
                if bat is not None and not bat.power_plugged:
                    if bat.percent <= _BATTERY["threshold"] and not _BATTERY["alerted"]:
                        impl._notify_windows("Batterie faible",
                                             f"Battery at {int(bat.percent)} percent. Time to plug in.")
                        _BATTERY["alerted"] = True
                    elif bat.percent > _BATTERY["threshold"] + 5:
                        _BATTERY["alerted"] = False
                else:
                    _BATTERY["alerted"] = False
            except Exception:
                pass
            time.sleep(60)

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    _BATTERY["thread"] = t
    return f"I'll tell you when the battery drops below {_BATTERY['threshold']} percent."


TOOLS = [
    Tool("take_screenshot_save", make_schema(
        "take_screenshot_save", "Prend une capture d'écran et l'enregistre dans les Images."),
        _take_screenshot_save),
    Tool("app_volume", make_schema(
        "app_volume", "Règle le volume d'UNE application (ex: Spotify, Chrome). level 0-100 ou action=mute.",
        {"type": "object", "properties": {
            "app": {"type": "string"}, "level": {"type": "integer"},
            "action": {"type": "string", "enum": ["mute"]}}, "required": ["app"]}),
        _app_volume),
    Tool("audio_output", make_schema(
        "audio_output", "Ouvre les réglages pour changer la sortie audio (casque/haut-parleurs)."),
        _audio_output),
    Tool("snap_window", make_schema(
        "snap_window", "Ancre une fenêtre à gauche, à droite ou en plein écran. side=left/right/max.",
        {"type": "object", "properties": {
            "side": {"type": "string", "enum": ["left", "right", "max"]}, "name": {"type": "string"}},
         "required": ["side"]}),
        _snap_window),
    Tool("virtual_desktop", make_schema(
        "virtual_desktop", "Gère les bureaux virtuels Windows. action=new/next/prev.",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["new", "next", "prev"]}}, "required": ["action"]}),
        _virtual_desktop),
    Tool("clipboard_history", make_schema(
        "clipboard_history", "Historique du presse-papier. action=save/list/recall (index pour recall).",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["save", "list", "recall"]},
            "index": {"type": "integer"}}, "required": ["action"]}),
        _clipboard_history),
    Tool("battery_alert", make_schema(
        "battery_alert", "Prévient quand la batterie passe sous un seuil (défaut 20%).",
        {"type": "object", "properties": {"threshold": {"type": "integer"}}}),
        _battery_alert),
]
