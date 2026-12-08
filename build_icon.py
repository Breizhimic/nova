"""
Genere le fichier nova.ico (icone de l'application) a la racine du projet.
A lancer une fois avant le build PyInstaller :  python build_icon.py
"""
from PIL import Image, ImageDraw

def make_icon():
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cyan = (40, 230, 255, 255)
    blue = (70, 140, 255, 255)
    c = size / 2
    # Anneaux concentriques (epaisseur proportionnelle)
    rings = [
        (c - 16, cyan, 8),
        (c - 56, blue, 8),
        (c - 88, cyan, 8),
        (c - 112, blue, 12),
    ]
    for radius, color, width in rings:
        if radius > 0:
            d.ellipse((c - radius, c - radius, c + radius, c + radius),
                      outline=color, width=width)
    d.ellipse((c - 12, c - 12, c + 12, c + 12), fill=cyan)
    return img

img = make_icon()
img.save("nova.ico", format="ICO",
         sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("nova.ico genere a la racine du projet.")
