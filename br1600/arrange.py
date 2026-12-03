"""Turn the raw take list into DAW tracks/clips and match takes to WAV files."""

from __future__ import annotations

import wave
from dataclasses import dataclass, field
from pathlib import Path

from .eventlist import DEVICE_SAMPLE_RATE, TICK_SAMPLES, Event, EventList


@dataclass
class Clip:
    event: Event
    start: int  # timeline position, ticks
    end: int  # ticks
    source_offset: int  # ticks from the start of the audio file

    @property
    def duration(self) -> int:
        return self.end - self.start


@dataclass
class TrackLane:
    name: str
    clips: list[Clip] = field(default_factory=list)
    unused: bool = False  # holds takes that are not in the device's playlist


def track_label(track: int, vtrack: int, settings=None) -> str:
    """'Track 02 V01 GUITR003', with ' (alt)' when the device plays a different V-track.

    BR-1600CD panel numbering is 1-based for both tracks and V-tracks.
    `settings` is an optional songdata.SongSettings supplying names and the active V-track.
    """
    label = f"Track {track + 1:02d} V{vtrack + 1:02d}"
    if settings is not None:
        name = settings.vtrack_name(track, vtrack)
        if name:
            label += f" {name}"
        active = settings.active_vtrack(track)
        if active is not None and active != vtrack:
            label += " (alt)"
    return label


def _subtract(start: int, end: int, covered: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Return the parts of [start, end) not inside any interval of `covered` (sorted, merged)."""
    out = []
    cur = start
    for cs, ce in covered:
        if ce <= cur:
            continue
        if cs >= end:
            break
        if cs > cur:
            out.append((cur, cs))
        cur = max(cur, ce)
        if cur >= end:
            break
    if cur < end:
        out.append((cur, end))
    return out


def _merge(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for s, e in sorted(intervals):
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def resolve_overlaps(events: list[Event]) -> list[Clip]:
    """Fallback when a file has no playlists: newest take wins, older takes are trimmed."""
    clips: list[Clip] = []
    covered: list[tuple[int, int]] = []
    for ev in sorted(events, key=lambda e: e.take_no, reverse=True):
        for s, e in _subtract(ev.start, ev.end, covered):
            clips.append(Clip(ev, s, e, ev.in_point + (s - ev.start)))
        covered = _merge(covered + [(ev.start, ev.end)])
    return sorted(clips, key=lambda c: c.start)


def _pack(label: str, events: list[Event]) -> list[TrackLane]:
    """Place events on as few non-overlapping lanes as possible."""
    lanes: list[TrackLane] = []
    for ev in sorted(events, key=lambda e: e.start):
        for lane in lanes:
            if lane.clips[-1].end <= ev.start:
                break
        else:
            lane = TrackLane(f"{label} unused {len(lanes) + 1}", unused=True)
            lanes.append(lane)
        lane.clips.append(Clip(ev, ev.start, ev.end, ev.in_point))
    return lanes


def build_tracks(evl: EventList, include_unused: bool = False, settings=None, active_only: bool = False) -> list[TrackLane]:
    """One lane per track/V-track playlist, exactly as the BR-1600CD plays it.

    With `include_unused`, takes from the take pool whose audio file is not
    used by any playlist are added on extra "unused" lanes. With `active_only`
    (needs `settings`), only the V-track each track actually plays is kept.
    """
    def keep(key: tuple[int, int]) -> bool:
        if not active_only or settings is None:
            return True
        active = settings.active_vtrack(key[0])
        return active is None or active == key[1]

    result: list[TrackLane] = []
    if evl.playlists:
        for key in sorted(k for k in evl.playlists if keep(k)):
            lane = TrackLane(track_label(*key, settings))
            lane.clips = [Clip(e, e.start, e.end, e.in_point) for e in evl.playlists[key]]
            result.append(lane)
        used = {e.file_cluster for evs in evl.playlists.values() for e in evs}
    else:
        groups: dict[tuple[int, int], list[Event]] = {}
        for e in evl.pool:
            groups.setdefault((e.track, e.vtrack), []).append(e)
        for key in sorted(k for k in groups if keep(k)):
            result.append(TrackLane(track_label(*key, settings), resolve_overlaps(groups[key])))
        used = {c.event.file_cluster for t in result for c in t.clips}

    if include_unused:
        leftovers: dict[tuple[int, int], dict[int, Event]] = {}
        for e in evl.pool:
            if e.file_cluster not in used:
                # the same file can appear more than once in the pool; keep the newest entry
                prev = leftovers.setdefault((e.track, e.vtrack), {}).get(e.file_cluster)
                if prev is None or e.take_no > prev.take_no:
                    leftovers[(e.track, e.vtrack)][e.file_cluster] = e
        for key in sorted(k for k in leftovers if keep(k)):
            result.extend(_pack(track_label(*key, settings), list(leftovers[key].values())))
    return result


# ---------------------------------------------------------------- WAV matching


@dataclass
class WavInfo:
    path: Path
    frames: int
    rate: int
    channels: int

    @property
    def seconds(self) -> float:
        return self.frames / self.rate


def read_wav_info(path: Path) -> WavInfo | None:
    try:
        with wave.open(str(path), "rb") as w:
            return WavInfo(path, w.getnframes(), w.getframerate(), w.getnchannels())
    except (wave.Error, EOFError, OSError):
        return None


def index_wavs(folder: Path, recursive: bool = True, prefer_dir_name: str | None = None) -> tuple[dict[str, Path], list[str]]:
    """Map upper-case file stem -> WAV path. Returns (index, warnings).

    When the same name exists in several sub-folders (e.g. several songs
    converted into one tree), the one whose parent folder matches
    `prefer_dir_name` wins.
    """
    pattern = "**/*" if recursive else "*"
    found: dict[str, list[Path]] = {}
    for p in folder.glob(pattern):
        if p.is_file() and p.suffix.lower() == ".wav" and not p.name.startswith("._"):
            found.setdefault(p.stem.upper(), []).append(p)

    index: dict[str, Path] = {}
    warnings: list[str] = []
    for stem, paths in found.items():
        if len(paths) > 1:
            preferred = [p for p in paths if prefer_dir_name and p.parent.name.upper() == prefer_dir_name.upper()]
            chosen = (preferred or sorted(paths))[0]
            warnings.append(f"{stem}.wav found {len(paths)} times; using {chosen}")
        else:
            chosen = paths[0]
        index[stem] = chosen
    return index, warnings


def ticks_to_samples(ticks: int) -> int:
    return ticks * TICK_SAMPLES


def ticks_to_seconds(ticks: int) -> float:
    return ticks * TICK_SAMPLES / DEVICE_SAMPLE_RATE
