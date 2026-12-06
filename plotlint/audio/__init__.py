"""Audiobook pronunciation and optional TTS proofing utilities for PlotLint."""

from .phoneticize import apply_pronunciations, load_pronunciations
from .proof import check_audio_environment, detect_device, proof_scene

__all__ = [
    "apply_pronunciations",
    "check_audio_environment",
    "detect_device",
    "load_pronunciations",
    "proof_scene",
]
