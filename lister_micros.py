"""Liste les peripheriques d'entree audio avec leur API hote.
Lance : python lister_micros.py
Choisis un index dont l'API est 'Windows WASAPI' (le plus stable pour Nova).
"""
import sounddevice as sd

apis = sd.query_hostapis()
print("\n=== PERIPHERIQUES D'ENTREE DISPONIBLES ===\n")
for i, dev in enumerate(sd.query_devices()):
    if dev["max_input_channels"] > 0:
        api = apis[dev["hostapi"]]["name"]
        marque = "  <-- WASAPI (recommande)" if "WASAPI" in api else ""
        print(f"  [{i:3}] {dev['name'][:45]:45} | {dev['max_input_channels']}ch "
              f"| {int(dev['default_samplerate'])}Hz | {api}{marque}")

default_in = sd.query_devices(kind="input")
print(f"\n  Micro par defaut du systeme : {default_in['name']}")
print("\nMets l'index WASAPI choisi dans config.yaml -> mic: device: <index>")
print("Ou mets 'device: null' pour utiliser le micro par defaut du systeme.\n")
