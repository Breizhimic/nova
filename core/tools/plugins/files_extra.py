"""
Plugins FICHIERS & DOCUMENTS (catégorie B) :
  search_in_files, convert_file, organize_files, zip_files, dictate_to_file, ocr_file.
Respecte le périmètre de fichiers autorisés (via files_tool).
"""

import os

from core.tools.plugin_api import Tool, make_schema

_TEXT_EXT = {".txt", ".md", ".py", ".csv", ".json", ".log", ".html", ".css", ".js",
             ".c", ".cpp", ".java", ".ts", ".yaml", ".yml", ".ini"}
_IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"}


def _search_in_files(args, ctx):
    from core.tools import files_tool
    query = (args.get("query") or "").strip()
    if not query:
        return "What should I search for in the files?"
    folder = (args.get("folder") or "").lower()
    ql = query.lower()
    hits = []
    for base in files_tool._READ_DIRS:
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d.lower() not in files_tool._SKIP_DIRS]
            if folder and folder not in dirpath.lower():
                continue
            for fn in files:
                if os.path.splitext(fn)[1].lower() not in _TEXT_EXT:
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    if os.path.getsize(p) > 2_000_000:
                        continue
                    with open(p, encoding="utf-8", errors="ignore") as f:
                        for i, line in enumerate(f, 1):
                            if ql in line.lower():
                                hits.append(f"{fn} (ligne {i}) : {line.strip()[:120]}")
                                break
                except Exception:
                    continue
                if len(hits) >= 15:
                    break
            if len(hits) >= 15:
                break
    if not hits:
        return f"No file contains '{query}'."
    return f"Fichiers contenant « {query} » :\n" + "\n".join(hits)


def _convert_file(args, ctx):
    from core.tools import files_tool
    path = (args.get("path") or "").strip()
    to = (args.get("to") or "").strip().lower().lstrip(".")
    if not path or not to:
        return "Tell me the file and the target format."
    if not files_tool._check_read(path) or not os.path.isfile(path):
        return "File not found, or outside the allowed folders."
    ext = os.path.splitext(path)[1].lower()
    out = os.path.splitext(path)[0] + "." + to
    if not files_tool._check_write(out):
        return "Writing outside the allowed folders isn't permitted."
    if ext in _IMG_EXT and ("." + to) in _IMG_EXT:
        try:
            from PIL import Image
            img = Image.open(path)
            if to in ("jpg", "jpeg") and img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            img.save(out)
            files_tool.invalidate_index()
            return f"Image convertie en {to} : {os.path.basename(out)}."
        except Exception as e:
            return f"Conversion error: {e}"
    return f"I can't convert {ext} to {to} yet. Images only for now."


def _organize_files(args, ctx):
    from core.tools import files_tool
    import shutil
    folder = (args.get("folder") or "").strip()
    if not folder or not files_tool._check_write(folder) or not os.path.isdir(folder):
        return "Folder not found, or outside the writable folders."
    cats = {"Images": _IMG_EXT, "Documents": {".pdf", ".docx", ".doc", ".txt", ".md", ".odt"},
            "Tableurs": {".xlsx", ".xls", ".csv"}, "Audio": {".mp3", ".wav", ".flac", ".ogg"},
            "Videos": {".mp4", ".mkv", ".avi", ".mov"}, "Archives": {".zip", ".rar", ".7z"}}
    moved = 0
    for fn in os.listdir(folder):
        src = os.path.join(folder, fn)
        if not os.path.isfile(src):
            continue
        ext = os.path.splitext(fn)[1].lower()
        target = next((c for c, exts in cats.items() if ext in exts), None)
        if not target:
            continue
        dest_dir = os.path.join(folder, target)
        os.makedirs(dest_dir, exist_ok=True)
        try:
            shutil.move(src, os.path.join(dest_dir, fn))
            moved += 1
        except Exception:
            pass
    files_tool.invalidate_index()
    return f"Sorted {moved} file(s) by type." if moved else "Nothing to sort."


def _zip_files(args, ctx):
    from core.tools import files_tool
    import zipfile
    action = (args.get("action") or "compress").strip().lower()
    path = (args.get("path") or "").strip()
    if not path:
        return "Tell me which folder or archive."
    if action in ("extract", "decompress", "extraire"):
        if not files_tool._check_read(path) or not os.path.isfile(path):
            return "Archive not found, or outside the allowed folders."
        dest = os.path.splitext(path)[0]
        if not files_tool._check_write(dest):
            return "Extracting outside the allowed folders isn't permitted."
        try:
            with zipfile.ZipFile(path) as z:
                z.extractall(dest)
            files_tool.invalidate_index()
            return f"Archive extracted into {os.path.basename(dest)}."
        except Exception as e:
            return f"Extraction error: {e}"
    # compress
    if not files_tool._check_read(path) or not os.path.isdir(path):
        return "The folder to zip wasn't found, or is outside the allowed folders."
    out = path.rstrip("\\/") + ".zip"
    if not files_tool._check_write(out):
        return "Zipping outside the allowed folders isn't permitted."
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for dp, _, files in os.walk(path):
                for fn in files:
                    fp = os.path.join(dp, fn)
                    z.write(fp, os.path.relpath(fp, os.path.dirname(path)))
        files_tool.invalidate_index()
        return f"Folder zipped: {os.path.basename(out)}."
    except Exception as e:
        return f"Zip error: {e}"


def _dictate_to_file(args, ctx):
    from core.tools import files_tool
    path = (args.get("path") or "").strip()
    text = args.get("text") or ""
    if not path or not text:
        return "Tell me the file and the text to write."
    if not files_tool._check_write(path):
        return "Writing outside the allowed folders isn't permitted."
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text.rstrip() + "\n")
        files_tool.invalidate_index()
        return f"Text appended to {os.path.basename(path)}."
    except Exception as e:
        return f"Write error: {e}"


def _ocr_file(args, ctx):
    from core.tools import files_tool
    path = (args.get("path") or "").strip()
    if not files_tool._check_read(path) or not os.path.isfile(path):
        return "File not found, or outside the allowed folders."
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return "OCR isn't installed (pip install pytesseract, plus the Tesseract engine)."
    if os.name == "nt":
        for c in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if os.path.isfile(c):
                pytesseract.pytesseract.tesseract_cmd = c
                break
    try:
        txt = pytesseract.image_to_string(Image.open(path), lang="fra").strip()
    except Exception as e:
        return f"OCR error: {e}"
    if not txt:
        return "No text detected in that file."
    return f"File text (to read back or summarise aloud):\n{txt[:4000]}"


TOOLS = [
    Tool("search_in_files", make_schema(
        "search_in_files", "Cherche un texte DANS le contenu des fichiers (pas seulement le nom).",
        {"type": "object", "properties": {
            "query": {"type": "string"}, "folder": {"type": "string"}}, "required": ["query"]}),
        _search_in_files),
    Tool("convert_file", make_schema(
        "convert_file", "Convertit un fichier (images : png/jpg/webp...).",
        {"type": "object", "properties": {
            "path": {"type": "string"}, "to": {"type": "string", "description": "Format cible, ex: png"}},
         "required": ["path", "to"]}),
        _convert_file),
    Tool("organize_files", make_schema(
        "organize_files", "Range les fichiers d'un dossier dans des sous-dossiers par type.",
        {"type": "object", "properties": {"folder": {"type": "string"}}, "required": ["folder"]}),
        _organize_files, destructive=True),
    Tool("zip_files", make_schema(
        "zip_files", "Compresse un dossier en .zip ou extrait une archive. action=compress/extract.",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["compress", "extract"]}, "path": {"type": "string"}},
         "required": ["path"]}),
        _zip_files),
    Tool("dictate_to_file", make_schema(
        "dictate_to_file", "Ajoute (dicte) du texte à la fin d'un fichier.",
        {"type": "object", "properties": {
            "path": {"type": "string"}, "text": {"type": "string"}}, "required": ["path", "text"]}),
        _dictate_to_file),
    Tool("ocr_file", make_schema(
        "ocr_file", "Lit le texte d'une image ou d'un scan (OCR).",
        {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}),
        _ocr_file),
]
