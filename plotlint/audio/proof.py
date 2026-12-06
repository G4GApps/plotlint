"""Optional TTS audio proofing environment detection and scene synthesizer."""

from __future__ import annotations

import importlib.util
import platform
import re
import shutil
from pathlib import Path
from typing import Any

from .. import context as ctx
from .phoneticize import apply_pronunciations, load_pronunciations

SUPPORTED_BACKENDS = ("kokoro", "audiblez", "chatterbox")
_FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?\r?\n)?---[ \t]*(?:\r?\n|$)", re.DOTALL)


def detect_device() -> str:
    """Detect best available compute device ('cuda', 'mps', or 'cpu') without hard torch dep."""
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return "cpu"

    try:
        cuda = getattr(torch, "cuda", None)
        if cuda is not None and cuda.is_available():
            return "cuda"
        backends = getattr(torch, "backends", None)
        mps = getattr(backends, "mps", None) if backends is not None else None
        if mps is not None and mps.is_available():
            return "mps"
    except Exception:
        return "cpu"
    return "cpu"


def check_audio_environment() -> dict[str, Any]:
    """Inspect optional TTS backends and espeak-ng availability cross-platform."""
    backends = {
        name: importlib.util.find_spec(name) is not None
        for name in SUPPORTED_BACKENDS
    }
    available_backends = [name for name, present in backends.items() if present]
    espeak_path = shutil.which("espeak-ng")
    device = detect_device()

    return {
        "ok": len(available_backends) > 0,
        "device": device,
        "platform": platform.system().lower(),
        "backends": backends,
        "available_backends": available_backends,
        "espeak_ng": espeak_path is not None,
        "espeak_ng_path": espeak_path,
        "install_hint": None if available_backends else "pip install plotlint[audio]",
    }


def _prepare_scene_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    body = _FRONTMATTER_RE.sub("", raw, count=1).strip()
    pron_root = ctx.find_book_root(path) or ctx.series_dir_for(path) or path.parent
    pron = load_pronunciations(pron_root)
    return apply_pronunciations(body, pron)


def proof_scene(
    scene_path: str | Path,
    *,
    out_wav: str | Path | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Prepare scene prose for audio proofing or synthesize via optional TTS backend."""
    path = Path(scene_path)
    if not path.is_file():
        return {
            "ok": False,
            "status": "missing_scene",
            "scene_path": str(path),
            "out_wav": str(out_wav) if out_wav else None,
            "message": f"Scene file not found: {path}",
        }

    if backend != "auto" and backend not in SUPPORTED_BACKENDS:
        return {
            "ok": False,
            "status": "invalid_backend",
            "backend": backend,
            "scene_path": str(path),
            "out_wav": str(out_wav) if out_wav else None,
            "message": f"Unknown audio backend '{backend}'. Expected 'auto' or one of {SUPPORTED_BACKENDS}.",
        }

    prepared_text = _prepare_scene_text(path)
    env = check_audio_environment()

    chosen: str | None
    if backend == "auto":
        chosen = env["available_backends"][0] if env["available_backends"] else None
    else:
        chosen = backend if env["backends"].get(backend) else None

    target_wav = Path(out_wav) if out_wav is not None else path.with_suffix(".wav")
    word_count = len(prepared_text.split())

    if chosen is None:
        requested = "any audio backend" if backend == "auto" else f"backend '{backend}'"
        return {
            "ok": False,
            "status": "missing_dependencies",
            "backend": None if backend == "auto" else backend,
            "device": env["device"],
            "available_backends": env["available_backends"],
            "espeak_ng": env["espeak_ng"],
            "scene_path": str(path),
            "out_wav": str(target_wav),
            "word_count": word_count,
            "message": (
                f"Optional TTS libraries for {requested} are not installed. "
                "Install with: pip install plotlint[audio]"
            ),
        }

    return {
        "ok": True,
        "status": "ready",
        "backend": chosen,
        "device": env["device"],
        "available_backends": env["available_backends"],
        "espeak_ng": env["espeak_ng"],
        "scene_path": str(path),
        "out_wav": str(target_wav),
        "word_count": word_count,
        "prepared_text": prepared_text,
        "message": f"Scene prepared for '{chosen}' on device '{env['device']}'.",
    }
