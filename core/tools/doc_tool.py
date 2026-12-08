"""
Outil : summarize_document — extrait le texte d'un document local (PDF/Word/txt)
et le renvoie au LLM, qui en fait un resume oral.

Respecte le perimetre de fichiers autorises (via files_tool). Le resume lui-meme
est produit par le cerveau : cet outil ne fait que fournir le texte.
"""

import os
import re


def summarize_document(path: str) -> str:
    from core.tools import files_tool
    if not path:
        return "Which document should I summarise?"
    if not files_tool._check_read(path):
        return f"Acces refuse : {path} est hors du perimetre autorise."
    if not os.path.isfile(path):
        return f"Fichier introuvable : {path}"

    ext = os.path.splitext(path)[1].lower()
    text = ""
    try:
        if ext == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                try:
                    from PyPDF2 import PdfReader
                except ImportError:
                    return "Lecture PDF indisponible (pip install pypdf)."
            reader = PdfReader(path)
            text = "\n".join((page.extract_text() or "") for page in reader.pages[:40])
        elif ext == ".docx":
            try:
                import docx
            except ImportError:
                return "Lecture Word indisponible (pip install python-docx)."
            text = "\n".join(p.text for p in docx.Document(path).paragraphs)
        elif ext in (".txt", ".md", ".csv"):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        else:
            return f"I can't summarise a {ext} file yet."
    except Exception as e:
        return f"Document read error: {e}"

    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ("The document looks empty or isn't text. "
                "If it's a scan, try OCR.")
    return (f"Contenu de {os.path.basename(path)} "
            f"(a resumer a l'oral, en francais, en quelques phrases) :\n{text[:6000]}")
