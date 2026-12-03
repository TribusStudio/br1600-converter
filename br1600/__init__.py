"""BR-1600CD project -> Logic Pro (FCPXML) converter."""

from __future__ import annotations

__version__ = "0.0.1"

from dataclasses import dataclass, field
from pathlib import Path

from .arrange import TrackLane, build_tracks, index_wavs, ticks_to_seconds
from .eventlist import KNOWN_BR_FILES, EventList, parse_eventlist
from .fcpxml import ExportResult, export_fcpxml
from .audio import find_raw_audio_files, is_raw_audio
from .manifest import write_manifest
from .songdata import SongSettings, parse_fileinfo, read_song_settings

EVENTLIST_NAME = "EVENTLST.BR2"
DECODED_FILES = {"SONGINFO.BR2", "SONGPRM.BR2", "SONGSYS.BR2", "FILEINFO.BR2"}


def find_song_folders(folder: Path, max_depth: int = 3) -> list[Path]:
    """Folders at or below `folder` that contain an EVENTLST.BR2 (case-insensitive)."""
    found: list[Path] = []

    def walk(d: Path, depth: int) -> None:
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        if any(e.is_file() and e.name.upper() == EVENTLIST_NAME for e in entries):
            found.append(d)
        if depth < max_depth:
            for e in entries:
                if e.is_dir() and not e.name.startswith("."):
                    walk(e, depth + 1)

    walk(folder, 0)
    return found


def eventlist_path(song_dir: Path) -> Path | None:
    for e in song_dir.iterdir():
        if e.is_file() and e.name.upper() == EVENTLIST_NAME:
            return e
    return None


def list_br_files(song_dir: Path) -> list[tuple[str, str]]:
    """(file name, description) for BR-1600CD files in a song folder, filtered to known types."""
    rows: list[tuple[str, str]] = []
    vr8 = 0
    for e in sorted(song_dir.iterdir()):
        if not e.is_file():
            continue
        up = e.name.upper()
        if up == EVENTLIST_NAME:
            rows.append((e.name, KNOWN_BR_FILES[up] + " - USED for the arrangement"))
        elif up in DECODED_FILES:
            rows.append((e.name, KNOWN_BR_FILES[up] + " - decoded into the manifest"))
        elif up in KNOWN_BR_FILES:
            rows.append((e.name, KNOWN_BR_FILES[up] + " - listed in the manifest"))
        elif up.endswith(".BR2"):
            rows.append((e.name, "BR-1600 data - listed in the manifest"))
        elif up.endswith(".VR8"):
            vr8 += 1
        elif is_raw_audio(e):
            rows.append((e.name, "raw audio with a non-standard extension - converted if no WAV exists"))
    if vr8:
        rows.append((f"{vr8} x TK??????.VR8", "raw audio - converted to WAV when no WAV exists"))
    return rows


@dataclass
class Plan:
    song_dir: Path
    events: EventList
    tracks: list[TrackLane]
    wav_index: dict[str, Path]
    wav_warnings: list[str]
    settings: SongSettings = field(default_factory=SongSettings)
    raw_sources: dict[str, Path] = field(default_factory=dict)  # stem -> raw device audio file
    fileinfo: dict[str, int] = field(default_factory=dict)  # device directory: name -> size

    def needed_stems(self) -> set[str]:
        return {c.event.file_stem.upper() for t in self.tracks for c in t.clips}

    def missing_stems(self) -> list[str]:
        """Stems with neither an existing WAV nor a raw device file to convert from."""
        return sorted(s for s in self.needed_stems() if s not in self.wav_index and s not in self.raw_sources)

    def to_convert(self) -> list[str]:
        """Stems with no WAV that will be converted from a raw device file."""
        return sorted(s for s in self.needed_stems() if s not in self.wav_index and s in self.raw_sources)


def find_raw_audio(song_dir: Path) -> dict[str, Path]:
    """Raw device audio in the song folder (TK??????.VR8, or numeric extensions such as .001)."""
    found: dict[str, Path] = {}
    for p in find_raw_audio_files(song_dir):
        stem = p.stem.upper()
        if stem not in found or p.suffix.upper() == ".VR8":
            found[stem] = p
    return found


def default_output_dir(song_dir: Path, name: str) -> Path:
    """A new folder next to the BR-1600 song folder, e.g. '.../Fire - Logic Export'."""
    return song_dir.resolve().parent / f"{name} - Logic Export"


def check_output_dir(out_dir: Path, *sources: Path | None) -> None:
    """Refuse to write into (or below) a source folder, so the BR-1600 files are never touched."""
    out = out_dir.expanduser().resolve()
    for src in sources:
        if src is not None and out.is_relative_to(src.expanduser().resolve()):
            raise ValueError(f"The output folder must be a new folder outside {src}. "
                             "The BR-1600 files are only read, never written.")


def plan(song_dir: Path, wav_dir: Path | None, include_unused: bool = False, recursive: bool = True,
         active_only: bool = False) -> Plan:
    ev = eventlist_path(song_dir)
    if ev is None:
        raise FileNotFoundError(f"No {EVENTLIST_NAME} in {song_dir}")
    events = parse_eventlist(ev)
    settings = read_song_settings(song_dir)
    tracks = build_tracks(events, include_unused, settings, active_only)
    wav_index, warnings = index_wavs(wav_dir, recursive, prefer_dir_name=song_dir.name) if wav_dir else ({}, [])
    fi = next((p for p in song_dir.iterdir() if p.name.upper() == "FILEINFO.BR2"), None)
    fileinfo = parse_fileinfo(fi) if fi else {}
    return Plan(song_dir, events, tracks, wav_index, events.warnings + warnings, settings,
                find_raw_audio(song_dir), fileinfo)


def write_report(p: Plan, result: ExportResult, path: Path) -> None:
    lines = [
        f"BR-1600CD song folder: {p.song_dir}",
        f"FCPXML: {result.fcpxml_path}",
        f"{EVENTLIST_NAME}: {len(p.events.pool)} takes in pool, {len(p.events.playlists)} track/V-track playlists",
        f"Tracks written: {result.tracks_written}, clips written: {result.clips_written}",
    ]
    lines.append(f"Media folder: {result.media_dir} ({len(result.converted)} converted from the device, "
                 f"{len(result.copied)} copied from existing WAVs)")
    lines.append("")
    for t in p.tracks:
        if not t.clips:
            continue
        lines.append(t.name)
        for c in t.clips:
            stem = c.event.file_stem.upper()
            wav = p.wav_index.get(stem) or p.raw_sources.get(stem)
            lines.append(
                f"  {ticks_to_seconds(c.start):9.3f}s - {ticks_to_seconds(c.end):9.3f}s"
                f"  {c.event.file_stem}  in-point {ticks_to_seconds(c.source_offset):.3f}s"
                f"  {'' if wav else 'MISSING AUDIO'}"
            )
    if result.missing:
        lines += ["", "Missing audio (clips skipped):"] + [f"  {s}" for s in result.missing]
    if p.wav_warnings or result.warnings:
        lines += ["", "Warnings:"] + [f"  {w}" for w in p.wav_warnings + result.warnings]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


__all__ = [
    "Plan",
    "plan",
    "export_fcpxml",
    "write_report",
    "find_song_folders",
    "list_br_files",
    "eventlist_path",
    "write_manifest",
    "default_output_dir",
    "check_output_dir",
]
