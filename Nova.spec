# -*- mode: python ; coding: utf-8 -*-
# ====================================================================
#  Configuration PyInstaller pour Nova (mode dossier, sans terminal)
#  Build :  pyinstaller Nova.spec
#  Resultat : dist/Nova/Nova.exe
# ====================================================================

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules
import os

datas = []
binaries = []
hiddenimports = []

# Les outils sont charges dynamiquement (importlib) depuis core/tools/plugins/ :
# PyInstaller ne les detecte pas tout seul, on les declare explicitement.
hiddenimports += collect_submodules("core.tools.plugins")
hiddenimports += collect_submodules("core.tools")

# Embarque entierement les libs problematiques (donnees + binaires + imports)
for pkg in ["kokoro_onnx", "faster_whisper",
            "ctranslate2", "onnxruntime", "sounddevice", "pywebview", "webview",
            "alkove"]:              # extension native _alkove.pyd (barge-in)
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception as e:
        print(f"[spec] collect_all({pkg}) ignore : {e}")

# Fichiers du projet a inclure
datas += [
    ("ui", "ui"),                       # interface HTML + assets
    ("config.yaml", "."),               # configuration
    ("kokoro-v1.0.onnx", "."),          # modele voix Kokoro
    ("voices-v1.0.bin", "."),           # voix Kokoro
    ("core/silero_vad.onnx", "core"),   # modele VAD (charge par core/vad.py)
    ("models/alkove", "models/alkove"), # Focus + Cue + Timbre (barge-in), hors ligne
]

# DLL NVIDIA (cuBLAS, cuDNN) pour faster-whisper sur GPU
import nvidia, glob
nvidia_base = os.path.dirname(nvidia.__file__)
for dll in glob.glob(os.path.join(nvidia_base, "**", "*.dll"), recursive=True):
    rel = os.path.relpath(os.path.dirname(dll), os.path.dirname(nvidia_base))
    binaries.append((dll, rel))

a = Analysis(
    ["agent.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["numpy", "requests", "yaml", "PIL",
                                    "pystray", "keyboard", "pyautogui",
                                    "psutil", "pygetwindow"],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Nova",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,            # PAS de fenetre terminal
    icon="nova.ico",          # icone de l'application
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False, upx=False, upx_exclude=[],
    name="Nova",
)
