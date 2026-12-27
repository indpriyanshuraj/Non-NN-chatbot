"""Lazy cached loader for eval-gated Milestone 5 non-neural language-layer artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from assistant.lm.kneser_ney import ModifiedKneserNeyLM
from assistant.lm.ppm import PpmDModel
from assistant.lm.vectors import PpmiSvdVectors

DEFAULT_MODELS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "models"


@dataclass
class LanguageLayerBundle:
    ppm_model: PpmDModel | None = None
    kn_model: ModifiedKneserNeyLM | None = None
    vectors: PpmiSvdVectors | None = None
    disk_bytes: int = 0

    @property
    def status(self) -> dict[str, object]:
        return {
            "ppm_model": self.ppm_model is not None,
            "kneser_ney": self.kn_model is not None,
            "word_vectors": self.vectors is not None,
            "disk_bytes": self.disk_bytes,
        }


_CACHED_BUNDLE: LanguageLayerBundle | None = None


def load_language_layer(models_dir: Path | None = None) -> LanguageLayerBundle:
    """Load trained PPM-D, Modified Kneser-Ney, and PPMI+SVD artifacts if present on disk."""
    global _CACHED_BUNDLE
    if models_dir is None and _CACHED_BUNDLE is not None:
        return _CACHED_BUNDLE

    root = Path(models_dir) if models_dir is not None else DEFAULT_MODELS_DIR
    ppm = None
    kn = None
    vec = None
    total = 0

    p_ppm = root / "ppm_model.json.gz"
    if p_ppm.is_file():
        try:
            ppm = PpmDModel.load(p_ppm)
            total += p_ppm.stat().st_size
        except Exception:
            ppm = None

    p_kn = root / "kneser_ney.json.gz"
    if p_kn.is_file():
        try:
            kn = ModifiedKneserNeyLM.load(p_kn)
            total += p_kn.stat().st_size
        except Exception:
            kn = None

    p_vec = root / "ppmi_svd.npz"
    if p_vec.is_file():
        try:
            vec = PpmiSvdVectors.load(p_vec)
            total += p_vec.stat().st_size
        except Exception:
            vec = None

    bundle = LanguageLayerBundle(ppm_model=ppm, kn_model=kn, vectors=vec, disk_bytes=total)
    if models_dir is None:
        _CACHED_BUNDLE = bundle
    return bundle
