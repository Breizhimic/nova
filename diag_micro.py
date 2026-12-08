"""
Diagnostic micro pour Nova.
Lance : python diag_micro.py   (depuis la racine du projet, venv active)

Il ouvre le micro EXACTEMENT comme Nova, puis pendant 8 secondes affiche :
  - le niveau sonore capte (RMS)
  - la probabilite de parole selon Silero
Parle normalement pendant le test. A la fin il te donne un verdict.
"""
import sys, os, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.config import load_config
from core.listener import Listener, FRAME
from core.vad import SileroVAD

def main():
    cfg = load_config()
    print("\n=== Construction du listener (meme chemin que Nova) ===")
    L = Listener(cfg["vad"], cfg.get("mic"))
    print(f"\n  device={L._device}  channels={L._channels}  resample_ratio={L._resample_ratio:.4f}")
    print(f"  (ratio 1.0 = pas de resample ; sinon on rechantillonne vers 16 kHz)\n")

    vad = SileroVAD()
    residual = np.empty(0, dtype=np.float32)

    print(">>> PARLE MAINTENANT, normalement, pendant 8 secondes...\n")
    t0 = time.time()
    max_rms = 0.0
    max_prob = 0.0
    n_chunks = 0
    n_windows = 0
    last_print = 0

    # On vide d'abord ce qui traine
    while not L._q.empty():
        L._q.get_nowait()

    while time.time() - t0 < 8.0:
        try:
            chunk = L._q.get(timeout=0.5)
        except Exception:
            continue
        n_chunks += 1
        rms = float(np.sqrt(np.mean(chunk**2))) if chunk.size else 0.0
        max_rms = max(max_rms, rms)

        # Silero sur des fenetres de 512
        buf = np.concatenate([residual, chunk]) if residual.size else chunk
        nw = len(buf) // FRAME
        residual = buf[nw*FRAME:].copy()
        for i in range(nw):
            w = buf[i*FRAME:(i+1)*FRAME]
            p = vad.probability(w)
            max_prob = max(max_prob, p)
            n_windows += 1

        # Affichage ~5x/sec
        if time.time() - last_print > 0.2:
            last_print = time.time()
            db = 20*np.log10(rms + 1e-9)
            bar_level = "#" * min(40, int((db+60)/60*40)) if db > -60 else ""
            print(f"  niveau {db:6.1f} dB |{bar_level:<40}| VAD max {max_prob:.2f}", end="\r")

    print("\n\n=== VERDICT ===")
    print(f"  chunks recus       : {n_chunks}")
    print(f"  fenetres analysees : {n_windows}")
    print(f"  RMS max            : {max_rms:.5f}  ({20*np.log10(max_rms+1e-9):.1f} dB)")
    print(f"  proba VAD max      : {max_prob:.3f}  (seuil de declenchement : {cfg['vad'].get('threshold',0.5)})")
    print()
    if n_chunks == 0:
        print("  [PROBLEME] Aucun chunk recu : le callback micro ne se declenche pas.")
        print("             -> le stream est ouvert mais ne delivre pas d'audio (WASAPI/canaux).")
    elif max_rms < 0.001:
        print("  [PROBLEME] Audio quasi silencieux (RMS quasi nul) malgre des chunks recus.")
        print("             -> mauvais canal du micro-array, ou volume d'entree Windows a 0,")
        print("                ou le peripherique WASAPI ne capte pas reellement.")
    elif max_prob < cfg['vad'].get('threshold', 0.5):
        print("  [PROBLEME] Du son arrive, mais Silero ne le classe pas comme parole.")
        print("             -> le resampling degrade probablement le signal (aliasing 44.1k->16k).")
    else:
        print("  [OK] Son capte ET parole detectee par Silero. Le micro fonctionne !")
        print("       Si Nova ne repond quand meme pas, le souci est ailleurs (wake word).")

    L.close()

if __name__ == "__main__":
    main()
