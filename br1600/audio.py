"""BR-1600CD raw audio -> WAV.

The device stores each take as headerless 16-bit little-endian mono PCM at 44.1 kHz,
normally named TK??????.VR8. Occasionally a file is left with a numeric extension
instead (e.g. TK024E00.001, typically a take that was cut short); it is the same format.
"""

from __future__ import annotations

import re
import wave
from pathlib import Path
from typing import Callable

CHANNELS = 1
SAMPLE_WIDTH = 2  # bytes
FRAME_RATE = 44100
CHUNK_SIZE = 4 * 1024 * 1024  # stream so long takes are never loaded whole

_TAKE_STEM = re.compile(r"^TK[0-9A-F]{6}$", re.IGNORECASE)


def is_raw_audio(path: Path) -> bool:
    """True for .VR8 files (any name/case) and TK??????.<digits> files such as TK024E00.001."""
    suffix = path.suffix.lower()
    if suffix == ".vr8":
        return True
    return bool(_TAKE_STEM.match(path.stem)) and suffix[1:].isdigit()


def find_raw_audio_files(folder: Path, recursive: bool = False) -> list[Path]:
    pattern = "**/*" if recursive else "*"
    found = [
        p for p in folder.glob(pattern)
        if p.is_file() and is_raw_audio(p) and not any(part.startswith(".") for part in p.relative_to(folder).parts)
    ]
    # Sort on the text so the order is the same on every OS (Windows paths compare case-insensitively).
    return sorted(found, key=lambda p: p.relative_to(folder).as_posix())


def wav_path_for(src: Path, out_dir: Path | None = None) -> Path:
    """TK022A9A.VR8 -> TK022A9A.wav, next to the source or inside `out_dir`."""
    return (out_dir or src.parent) / f"{src.stem}.wav"


def raw_seconds(path: Path) -> float:
    return path.stat().st_size / (SAMPLE_WIDTH * CHANNELS) / FRAME_RATE


def convert_raw(src: Path, dst: Path, progress: Callable[[int], None] | None = None) -> None:
    """Wrap the raw PCM in `src` with a WAV header and write it to `dst`.

    `progress`, if given, is called with the number of bytes copied so far.
    A half-written file is removed if anything fails.
    """
    done = 0
    pending = b""
    try:
        with open(src, "rb") as inp, wave.open(str(dst), "wb") as out:
            out.setnchannels(CHANNELS)
            out.setsampwidth(SAMPLE_WIDTH)
            out.setframerate(FRAME_RATE)
            while True:
                chunk = inp.read(CHUNK_SIZE)
                if not chunk:
                    break
                data = pending + chunk
                cut = len(data) - len(data) % SAMPLE_WIDTH  # never split a sample
                out.writeframesraw(data[:cut])
                pending = data[cut:]
                done += len(chunk)
                if progress:
                    progress(done)
    except BaseException:
        dst.unlink(missing_ok=True)
        raise
