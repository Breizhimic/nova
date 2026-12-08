"""
Plugin des outils "built-in" de Nova.

Genere lors de la migration : enveloppe l'implementation de core/tools/_builtin_impl.py
et des modules d'outils en objets Tool. Comportement STRICTEMENT identique a
l'ancien registry.py (memes noms, memes schemas, memes appels, memes confirmations).
"""

from core.tools.plugin_api import Tool
from core.tools import _builtin_impl as impl
from core.tools import (apps, keyboard_tool, mouse_tool, screen, windows_tool,
                        files_tool, media_tool, clipboard_tool, system_tool,
                        memory_tool, web_tool, power_tool, todo_tool, doc_tool)


# --- Regles de confirmation (identiques a l'ancien is_destructive) ---
def _dk_press_key(a):
    key = (a.get("key") or "").strip().lower().replace(" ", "")
    return key in impl.DESTRUCTIVE_KEYS


def _dk_power(a):
    return (a.get("action") or "").strip().lower() not in ("lock", "verrouiller")


def _run_get_weather(a, ctx):
    return impl._get_weather(a.get("city", ""))


def _run_get_datetime(a, ctx):
    return impl._get_datetime()


def _run_open_app(a, ctx):
    return apps.open_app(a.get("name", ""))


def _run_close_app(a, ctx):
    return windows_tool.close_app(a.get("name", ""))


def _run_open_url(a, ctx):
    return impl._open_url(a.get("url", ""), a.get("browser", ""))


def _run_web_search(a, ctx):
    return impl._web_search(a.get("query", ""), a.get("site", ""))


def _run_create_note(a, ctx):
    return impl._create_note(a.get("name", ""), a.get("content", ""))


def _run_add_to_note(a, ctx):
    return impl._add_to_note(a.get("name", ""), a.get("content", ""))


def _run_list_notes(a, ctx):
    return impl._list_notes()


def _run_read_note(a, ctx):
    return impl._read_note(a.get("name", ""))


def _run_set_timer(a, ctx):
    return impl._set_timer(a.get("seconds"), a.get("label", ""))


def _run_list_timers(a, ctx):
    return impl._list_timers()


def _run_cancel_timer(a, ctx):
    return impl._cancel_timer(a.get("label", ""))


def _run_play_youtube(a, ctx):
    return impl._play_youtube(a.get("query", ""))


def _run_type_text(a, ctx):
    return keyboard_tool.type_text(a.get("text", ""))


def _run_press_key(a, ctx):
    return keyboard_tool.press_key(a.get("key", ""))


def _run_click(a, ctx):
    return mouse_tool.click(a.get("x"), a.get("y"), a.get("button", "left"))


def _run_analyze_screen(a, ctx):
    return screen.analyze_screen(a.get("question", "Que vois-tu ?"), ctx.get("vision_cfg") or {})


def _run_read_file(a, ctx):
    return files_tool.read_file(a.get("path", ""), a.get("start_line"), a.get("end_line"))


def _run_list_files(a, ctx):
    return files_tool.list_files(a.get("path"))


def _run_open_file(a, ctx):
    return files_tool.open_file(a.get("path", ""))


def _run_search_files(a, ctx):
    return files_tool.search_files(a.get("query", ""), folder=a.get("folder"))


def _run_create_file(a, ctx):
    return files_tool.create_file(a.get("path", ""), a.get("content", ""))


def _run_edit_file(a, ctx):
    return files_tool.edit_file(a.get("path", ""), a.get("content", ""))


def _run_move_mouse(a, ctx):
    return mouse_tool.move_to(a.get("x"), a.get("y"))


def _run_double_click(a, ctx):
    return mouse_tool.double_click(a.get("x"), a.get("y"))


def _run_scroll(a, ctx):
    return mouse_tool.scroll(a.get("amount", 0))


def _run_list_windows(a, ctx):
    return windows_tool.list_open_apps()


def _run_manage_window(a, ctx):
    return windows_tool.manage_window(a.get("action", ""), a.get("name", ""))


def _run_media_control(a, ctx):
    return media_tool.media_control(a.get("action", ""))


def _run_set_volume(a, ctx):
    return media_tool.set_volume(a.get("action", ""), a.get("steps", 5))


def _run_read_clipboard(a, ctx):
    return clipboard_tool.read_clipboard()


def _run_write_clipboard(a, ctx):
    return clipboard_tool.write_clipboard(a.get("text", ""))


def _run_system_status(a, ctx):
    return system_tool.system_status()


def _run_remember(a, ctx):
    return memory_tool.remember(a.get("content", ""))


def _run_recall(a, ctx):
    return memory_tool.recall(a.get("query", ""))


def _run_forget(a, ctx):
    return memory_tool.forget(a.get("query", ""))


def _run_answer_from_web(a, ctx):
    return web_tool.answer_from_web(a.get("query", ""))


def _run_summarize_document(a, ctx):
    return doc_tool.summarize_document(a.get("path", ""))


def _run_read_screen_text(a, ctx):
    return screen.read_screen_text(bool(a.get("copy", False)))


def _run_power_action(a, ctx):
    return power_tool.power_action(a.get("action", ""))


def _run_screen_brightness(a, ctx):
    return power_tool.screen_brightness(a.get("level"), a.get("action", ""))


def _run_add_todo(a, ctx):
    return todo_tool.add_todo(a.get("task", ""))


def _run_list_todos(a, ctx):
    return todo_tool.list_todos()


def _run_done_todo(a, ctx):
    return todo_tool.done_todo(a.get("task", ""))


def _run_set_alarm(a, ctx):
    return impl._set_alarm(a.get("time", ""), a.get("label", ""))


TOOLS = [
    Tool("get_weather", impl.SCHEMAS["get_weather"], _run_get_weather),
    Tool("get_datetime", impl.SCHEMAS["get_datetime"], _run_get_datetime),
    Tool("open_app", impl.SCHEMAS["open_app"], _run_open_app),
    Tool("close_app", impl.SCHEMAS["close_app"], _run_close_app, destructive=True),
    Tool("open_url", impl.SCHEMAS["open_url"], _run_open_url),
    Tool("web_search", impl.SCHEMAS["web_search"], _run_web_search),
    Tool("create_note", impl.SCHEMAS["create_note"], _run_create_note),
    Tool("add_to_note", impl.SCHEMAS["add_to_note"], _run_add_to_note),
    Tool("list_notes", impl.SCHEMAS["list_notes"], _run_list_notes),
    Tool("read_note", impl.SCHEMAS["read_note"], _run_read_note),
    Tool("set_timer", impl.SCHEMAS["set_timer"], _run_set_timer),
    Tool("list_timers", impl.SCHEMAS["list_timers"], _run_list_timers),
    Tool("cancel_timer", impl.SCHEMAS["cancel_timer"], _run_cancel_timer),
    Tool("play_youtube", impl.SCHEMAS["play_youtube"], _run_play_youtube),
    Tool("type_text", impl.SCHEMAS["type_text"], _run_type_text),
    Tool("press_key", impl.SCHEMAS["press_key"], _run_press_key, destructive=_dk_press_key),
    Tool("click", impl.SCHEMAS["click"], _run_click),
    Tool("analyze_screen", impl.SCHEMAS["analyze_screen"], _run_analyze_screen),
    Tool("read_file", impl.SCHEMAS["read_file"], _run_read_file),
    Tool("list_files", impl.SCHEMAS["list_files"], _run_list_files),
    Tool("open_file", impl.SCHEMAS["open_file"], _run_open_file),
    Tool("search_files", impl.SCHEMAS["search_files"], _run_search_files),
    Tool("create_file", impl.SCHEMAS["create_file"], _run_create_file, destructive=True),
    Tool("edit_file", impl.SCHEMAS["edit_file"], _run_edit_file, destructive=True),
    Tool("move_mouse", impl.SCHEMAS["move_mouse"], _run_move_mouse),
    Tool("double_click", impl.SCHEMAS["double_click"], _run_double_click),
    Tool("scroll", impl.SCHEMAS["scroll"], _run_scroll),
    Tool("list_windows", impl.SCHEMAS["list_windows"], _run_list_windows),
    Tool("manage_window", impl.SCHEMAS["manage_window"], _run_manage_window),
    Tool("media_control", impl.SCHEMAS["media_control"], _run_media_control),
    Tool("set_volume", impl.SCHEMAS["set_volume"], _run_set_volume),
    Tool("read_clipboard", impl.SCHEMAS["read_clipboard"], _run_read_clipboard),
    Tool("write_clipboard", impl.SCHEMAS["write_clipboard"], _run_write_clipboard),
    Tool("system_status", impl.SCHEMAS["system_status"], _run_system_status),
    Tool("remember", impl.SCHEMAS["remember"], _run_remember),
    Tool("recall", impl.SCHEMAS["recall"], _run_recall),
    Tool("forget", impl.SCHEMAS["forget"], _run_forget),
    Tool("answer_from_web", impl.SCHEMAS["answer_from_web"], _run_answer_from_web),
    Tool("summarize_document", impl.SCHEMAS["summarize_document"], _run_summarize_document),
    Tool("read_screen_text", impl.SCHEMAS["read_screen_text"], _run_read_screen_text),
    Tool("power_action", impl.SCHEMAS["power_action"], _run_power_action, destructive=_dk_power),
    Tool("screen_brightness", impl.SCHEMAS["screen_brightness"], _run_screen_brightness),
    Tool("add_todo", impl.SCHEMAS["add_todo"], _run_add_todo),
    Tool("list_todos", impl.SCHEMAS["list_todos"], _run_list_todos),
    Tool("done_todo", impl.SCHEMAS["done_todo"], _run_done_todo),
    Tool("set_alarm", impl.SCHEMAS["set_alarm"], _run_set_alarm),
]
