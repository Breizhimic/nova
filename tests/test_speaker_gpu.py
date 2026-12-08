"""
Kokoro sur le GPU (core/speaker.py : _kokoro_gpu).

Banc d'essai (RTX 4080 Laptop, 8 phrases réelles de Nova) : médiane 1,42 s par
phrase sur CPU, 0,37 s sur GPU. La voix de Nova démarrait donc ~1 s plus tard
qu'elle ne pourrait, à chaque réponse, alors que le GPU était là.

Le risque d'un passage au GPU n'est pas la vitesse, c'est de ne plus parler du
tout : DLL CUDA absente, onnxruntime CPU installé, pilote en panne. Ces tests
verrouillent que chaque échec retombe sur le CPU, et que le journal dit vrai —
onnxruntime bascule SILENCIEUSEMENT sur le CPU quand une DLL CUDA manque.
"""

import types
import unittest
from unittest import mock

import _bootstrap  # noqa: F401

import core.speaker as speaker_mod


class _Session:
    def __init__(self, actifs):
        self._actifs = actifs

    def get_providers(self):
        return self._actifs


class _Kokoro:
    """Kokoro factice : retient comment il a été construit."""
    construits = []

    def __init__(self, modele, voix):
        _Kokoro.construits.append(("cpu", modele))

    @classmethod
    def from_session(cls, sess, voix):
        inst = cls.__new__(cls)
        _Kokoro.construits.append(("gpu", sess))
        return inst


def _ort(disponibles, actifs=None, echec=None):
    mod = types.ModuleType("onnxruntime")
    mod.get_available_providers = lambda: disponibles
    mod.appels = []

    def _session(chemin, providers=None):
        mod.appels.append(providers)
        if echec:
            raise echec
        return _Session(actifs or ["CUDAExecutionProvider", "CPUExecutionProvider"])

    mod.InferenceSession = _session
    return mod


class TestKokoroGpu(unittest.TestCase):
    def setUp(self):
        _Kokoro.construits = []

    def _essai(self, ort):
        with mock.patch.dict("sys.modules", {"onnxruntime": ort}), \
                mock.patch.object(speaker_mod, "_precharge_dll_cuda"), \
                self.assertLogs("core.speaker", level="INFO") as journal:
            k = speaker_mod._kokoro_gpu(_Kokoro, "m.onnx", "v.bin")
        return k, " ".join(journal.output)

    def test_gpu_si_disponible(self):
        ort = _ort(["CUDAExecutionProvider", "CPUExecutionProvider"])
        k, journal = self._essai(ort)
        self.assertIsNotNone(k)
        self.assertEqual(_Kokoro.construits[0][0], "gpu")
        self.assertIn("Kokoro sur GPU", journal)
        cuda, options = ort.appels[0][0]
        self.assertEqual(options["cudnn_conv_algo_search"], "HEURISTIC")

    def test_onnxruntime_cpu_installe(self):
        """Le cas d'aujourd'hui : rien ne change, sans bruit."""
        ort = _ort(["CPUExecutionProvider"])
        with mock.patch.dict("sys.modules", {"onnxruntime": ort}):
            self.assertIsNone(speaker_mod._kokoro_gpu(_Kokoro, "m.onnx", "v.bin"))
        self.assertEqual(ort.appels, [], "aucune session GPU tentée")

    def test_dll_cuda_absente_bascule_silencieuse_detectee(self):
        """onnxruntime crée la session sur CPU sans lever d'erreur : il faut le voir."""
        k, journal = self._essai(_ort(["CUDAExecutionProvider", "CPUExecutionProvider"],
                                      actifs=["CPUExecutionProvider"]))
        self.assertIsNone(k)
        self.assertIn("GPU indisponible", journal)
        self.assertNotIn("Kokoro sur GPU (CUDA)", journal)

    def test_echec_de_la_session_retombe_sur_le_cpu(self):
        k, journal = self._essai(_ort(["CUDAExecutionProvider", "CPUExecutionProvider"],
                                      echec=RuntimeError("CUDA failure 100")))
        self.assertIsNone(k)
        self.assertIn("CPU", journal)


class TestChoixDuMaterielALaConstruction(unittest.TestCase):
    """KokoroSpeaker : tts.device décide, et un échec GPU laisse une voix CPU."""

    def _speaker(self, cfg, gpu):
        fake_kokoro = types.ModuleType("kokoro_onnx")
        fake_kokoro.Kokoro = _Kokoro
        _Kokoro.construits = []
        with mock.patch.dict("sys.modules", {"kokoro_onnx": fake_kokoro,
                                             "sounddevice": types.ModuleType("sounddevice")}), \
                mock.patch.object(speaker_mod.os.path, "exists", return_value=True), \
                mock.patch.object(speaker_mod, "_kokoro_gpu", return_value=gpu) as essai_gpu:
            s = speaker_mod.KokoroSpeaker(cfg)
        return s, essai_gpu

    def test_cpu_force(self):
        s, essai_gpu = self._speaker({"device": "cpu"}, gpu=object())
        essai_gpu.assert_not_called()
        self.assertEqual(_Kokoro.construits[0][0], "cpu")

    def test_gpu_par_defaut(self):
        class _Gpu:
            def create(self, texte, **k):
                return None, 24000

        gpu = _Gpu()
        s, essai_gpu = self._speaker({}, gpu=gpu)
        essai_gpu.assert_called_once()
        self.assertIs(s._kokoro, gpu)

    def test_gpu_en_echec_voix_cpu(self):
        s, _ = self._speaker({}, gpu=None)
        self.assertEqual(_Kokoro.construits[0][0], "cpu", "Nova doit toujours parler")

    def test_echauffement_au_chargement(self):
        """1re synthese GPU : 1,3 s (initialisation CUDA), 0,24 s ensuite."""
        class _GpuQuiParle:
            dites = []

            def create(self, texte, **k):
                _GpuQuiParle.dites.append(texte)
                return None, 24000

        s, _ = self._speaker({}, gpu=_GpuQuiParle())
        self.assertEqual(_GpuQuiParle.dites, ["Ready."])
        self.assertIsInstance(s._kokoro, _GpuQuiParle)

    def test_echauffement_en_echec_voix_cpu(self):
        class _GpuCasse:
            def create(self, texte, **k):
                raise RuntimeError("CUDNN_STATUS_INTERNAL_ERROR")

        s, _ = self._speaker({}, gpu=_GpuCasse())
        self.assertEqual(_Kokoro.construits[-1][0], "cpu", "Nova doit toujours parler")


if __name__ == "__main__":
    unittest.main()
