"""Write an FCPXML 1.9 project that Logic Pro can import
(File > Import > Final Cut Pro XML...).

Each rebuilt track becomes its own connected-clip lane under one long gap,
with its own audio role, so Logic creates one audio track per BR-1600 track.
All times are exact rationals of the 44.1 kHz sample clock, so clip edges are
sample accurate.
"""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Callable

from .arrange import TrackLane, WavInfo, read_wav_info, ticks_to_samples
from .audio import convert_raw
from .eventlist import DEVICE_SAMPLE_RATE

FRAME_RATE = 30  # timeline video rate; irrelevant for audio but FCPXML requires one
FCPXML_VERSION = "1.9"


def _t(value: Fraction) -> str:
    """Format a time in seconds as an FCPXML rational time string."""
    value = Fraction(value)
    if value.denominator == 1:
        return f"{value.numerator}s"
    return f"{value.numerator}/{value.denominator}s"


def _ticks(ticks: int) -> Fraction:
    return Fraction(ticks_to_samples(ticks), DEVICE_SAMPLE_RATE)


@dataclass
class ExportResult:
    fcpxml_path: Path
    media_dir: Path
    clips_written: int = 0
    tracks_written: int = 0
    converted: list[str] = field(default_factory=list)  # raw device files converted into media_dir
    copied: list[str] = field(default_factory=list)  # existing WAVs copied into media_dir
    missing: list[str] = field(default_factory=list)  # file stems with no audio at all
    warnings: list[str] = field(default_factory=list)


def media_dir_for(out_dir: Path, song_name: str) -> Path:
    return out_dir / f"{song_name} Media"


def export_fcpxml(
    tracks: list[TrackLane],
    wav_index: dict[str, Path],
    out_dir: Path,
    song_name: str,
    raw_sources: dict[str, Path] | None = None,
    progress: Callable[[str, float], None] | None = None,
) -> ExportResult:
    """Write `<song_name>.fcpxml` and a self-contained `<song_name> Media` folder into `out_dir`.

    Audio for each clip comes from an existing WAV in `wav_index` (copied) or, failing
    that, from the raw device file in `raw_sources` (converted). Sources are only read.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    media_dir = media_dir_for(out_dir, song_name)
    media_dir.mkdir(exist_ok=True)
    fcpxml_path = out_dir / f"{song_name}.fcpxml"
    result = ExportResult(fcpxml_path, media_dir)
    raw_sources = raw_sources or {}

    # ---- gather every needed WAV into the media folder
    needed = sorted({c.event.file_stem for t in tracks for c in t.clips})
    jobs = []
    for stem in needed:
        src = wav_index.get(stem.upper()) or raw_sources.get(stem.upper())
        if src is None:
            result.missing.append(stem)
        else:
            jobs.append((stem, src))
    total = sum(src.stat().st_size for _, src in jobs) or 1
    done = 0
    wavs: dict[str, WavInfo] = {}
    for n, (stem, src) in enumerate(jobs, 1):
        dst = media_dir / f"{stem}.wav"
        if progress:
            progress(f"Preparing audio {n} of {len(jobs)}: {src.name}", done / total)
        if src.suffix.lower() == ".wav":
            if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                shutil.copy2(src, dst)
            result.copied.append(src.name)
        else:
            if not dst.exists() or dst.stat().st_size != src.stat().st_size + 44:
                convert_raw(src, dst, (lambda b, d=done: progress("", (d + b) / total)) if progress else None)
            result.converted.append(src.name)
        done += src.stat().st_size
        info = read_wav_info(dst)
        if info is None:
            result.warnings.append(f"{src.name}: not a readable PCM WAV file, skipped")
            result.missing.append(stem)
            continue
        if info.rate != DEVICE_SAMPLE_RATE:
            result.warnings.append(
                f"{src.name}: sample rate {info.rate} Hz (device records 44100 Hz); positions still use seconds"
            )
        wavs[stem] = info
    if progress:
        progress("", 1.0)

    # ---- build XML
    root = ET.Element("fcpxml", version=FCPXML_VERSION)
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources,
        "format",
        id="r1",
        name=f"FFVideoFormat1080p{FRAME_RATE}",
        frameDuration=f"100/{FRAME_RATE * 100}s",
        width="1920",
        height="1080",
    )

    asset_ids: dict[str, str] = {}
    for n, (stem, info) in enumerate(sorted(wavs.items()), start=2):
        aid = f"r{n}"
        asset_ids[stem] = aid
        asset = ET.SubElement(
            resources,
            "asset",
            id=aid,
            name=stem,
            start="0s",
            duration=_t(Fraction(info.frames, info.rate)),
            hasAudio="1",
            audioSources="1",
            audioChannels=str(info.channels),
            audioRate=str(info.rate),
        )
        ET.SubElement(asset, "media-rep", kind="original-media", src=info.path.resolve().as_uri())

    # ---- clips
    lanes: list[tuple[TrackLane, list[ET.Element]]] = []
    timeline_end = Fraction(0)
    lane_no = 0
    for track in tracks:
        elements: list[ET.Element] = []
        for clip in track.clips:
            stem = clip.event.file_stem
            info = wavs.get(stem)
            if info is None:
                continue
            start = _ticks(clip.start)
            src_in = _ticks(clip.source_offset)
            dur = _ticks(clip.duration)
            wav_len = Fraction(info.frames, info.rate)
            if src_in >= wav_len:
                result.warnings.append(f"{track.name}: {stem} clip at {float(start):.2f}s starts past end of WAV, skipped")
                continue
            if src_in + dur > wav_len:
                result.warnings.append(
                    f"{track.name}: {stem} is {float(wav_len):.2f}s but event needs {float(src_in + dur):.2f}s; clip shortened"
                )
                dur = wav_len - src_in
            el = ET.Element(
                "asset-clip",
                ref=asset_ids[stem],
                offset=_t(start),
                name=stem,
                start=_t(src_in),
                duration=_t(dur),
                audioRole=f"music.{track.name}",
            )
            elements.append(el)
            timeline_end = max(timeline_end, start + dur)
        if elements:
            lane_no += 1
            for el in elements:
                el.set("lane", str(-lane_no))
            lanes.append((track, elements))

    # Gap (the spine) must sit on frame boundaries: round the length up to a whole frame.
    frame = Fraction(1, FRAME_RATE)
    frames = -(-timeline_end // frame) + FRAME_RATE  # +1 s of tail
    total = frames * frame

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="BR-1600CD Import")
    project = ET.SubElement(event, "project", name=song_name)
    sequence = ET.SubElement(
        project,
        "sequence",
        format="r1",
        duration=_t(total),
        tcStart="0s",
        tcFormat="NDF",
        audioLayout="stereo",
        audioRate="44.1k",
    )
    spine = ET.SubElement(sequence, "spine")
    gap = ET.SubElement(spine, "gap", name="BR-1600CD", offset="0s", start="0s", duration=_t(total))
    for track, elements in lanes:
        gap.extend(elements)
        result.tracks_written += 1
        result.clips_written += len(elements)

    ET.indent(root, space="  ")
    xml = ET.tostring(root, encoding="unicode")
    fcpxml_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + xml + "\n", encoding="utf-8"
    )
    return result
