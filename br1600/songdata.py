"""Readers for the BR-1600CD song files other than EVENTLST.BR2.

Two container formats exist:
  TFORMAT  text, one parameter per line:  0xAAAA<TAB>0xIIII<TAB>NAME<TAB>=<TAB>values
           (SONGINFO, SONGPRM, SONGSYS). IIII is an index, e.g. the track for VTRACK_NAME_n.
  BFORMAT  "BOSS BS0 BFORMAT" header line + binary body (effects, rhythm, scenes, ...).
FILEINFO.BR2 is a plain binary directory of the song's files (name + size).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

N_TRACKS = 16

# ------------------------------------------------------------------ TFORMAT

Params = dict[str, dict[int, list]]  # NAME -> {index: [values]}

_LINE = re.compile(rb"^0x([0-9A-Fa-f]+)\t0x([0-9A-Fa-f]+)\t(\S+)\s*\t=\t(.*)$")


def parse_tformat(path: Path) -> Params:
    params: Params = {}
    for raw in path.read_bytes().splitlines():
        m = _LINE.match(raw.rstrip(b"\r"))
        if not m:
            continue
        idx = int(m.group(2), 16)
        name = m.group(3).decode("latin-1")
        rest = m.group(4).strip()
        if rest.startswith(b'"'):
            values: list = [rest.strip(b'"').decode("latin-1").rstrip()]
        else:
            values = [int(tok, 16) for tok in rest.split() if tok.lower().startswith(b"0x")]
        params.setdefault(name, {})[idx] = values
    return params


def is_tformat(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(18).startswith(b"#BOSS BS0 TFORMAT")


def bformat_kind(path: Path) -> str | None:
    """Return the block name of a BFORMAT file (e.g. 'SCENE'), or None."""
    with open(path, "rb") as f:
        head = f.read(80)
    if not head.startswith(b"BOSS BS0 BFORMAT"):
        return None
    m = re.search(rb"HDR-FORMAT\s+(\S+)", head)
    return m.group(1).decode("latin-1") if m else "?"


def _bformat_body(path: Path) -> bytes:
    data = path.read_bytes()
    nl = data.find(b"\n", 64)  # first line: format header; second line: sizes
    nl = data.find(b"\n", nl + 1)
    return data[nl + 1 :]


def bformat_is_empty(path: Path) -> bool:
    """True when the body holds only filler (0x00 / 0xFF / spaces) - e.g. no scenes saved."""
    body = _bformat_body(path)
    return sum(1 for b in body if b not in (0x00, 0xFF, 0x20)) < max(1, len(body) // 500)


def marker_count(path: Path) -> int | None:
    """Number of markers in MARKER.BR2, or None if the layout is not recognised.

    The body is a 100-slot table with a used-list head (0xFFFF = empty) right
    after the header. Only the empty case has been verified on real data.
    """
    body = _bformat_body(path)
    if len(body) < 5:
        return None
    head = int.from_bytes(body[1:3], "little")
    if head == 0xFFFF:
        return 0
    return None


# ------------------------------------------------------------------ FILEINFO

_FILENAME = re.compile(rb"[A-Z0-9_]{1,8}\.[A-Z0-9]{3}")


def parse_fileinfo(path: Path) -> dict[str, int]:
    """Map file name -> size in bytes as recorded by the device."""
    data = path.read_bytes()
    out: dict[str, int] = {}
    for m in _FILENAME.finditer(data):
        start = m.start()
        if start + 28 <= len(data):
            out[m.group().decode()] = int.from_bytes(data[start + 24 : start + 28], "little")
    return out


# ------------------------------------------------------------------ interpreted song settings


def _first(params: Params, name: str, default=None):
    vals = params.get(name, {}).get(0)
    return vals[0] if vals else default


def _row(params: Params, name: str) -> list[int]:
    vals = params.get(name, {}).get(0, [])
    return vals + [0] * (N_TRACKS - len(vals))


def pan_text(raw: int) -> str:
    """BR-1600 pan, stored 0..100 (50 = centre), as the device shows it: L100..0..R100."""
    off = (raw - 50) * 2
    return "0" if off == 0 else (f"L{-off}" if off < 0 else f"R{off}")


def pan_to_logic(raw: int) -> int:
    """Map BR-1600 pan (0..100) onto Logic's pan knob (-64..+63)."""
    return max(-64, min(63, round((raw - 50) * 64 / 50)))


@dataclass
class TrackSettings:
    track: int  # 0-15
    active_vtrack: int  # 0-15, the V-track the device plays
    vtrack_names: list[str]  # 16 names
    pan: int  # raw 0..100
    muted: bool
    stereo_link: bool
    eq_on: bool
    eq_low_gain: int  # raw, 20 = 0 dB
    eq_mid_gain: int
    eq_high_gain: int
    eq_low_freq: int  # raw index
    eq_mid_freq: int
    eq_mid_q: int
    eq_high_freq: int
    rev_send: int  # 0..100
    cho_dly_send: int  # 0..100
    dyn_on: bool
    dyn_threshold: int
    dyn_ratio: int
    dyn_attack: int
    dyn_release: int
    dyn_level: int
    dyn_knee: int = 0

    @property
    def number(self) -> int:
        return self.track + 1

    @property
    def active_name(self) -> str:
        return self.vtrack_names[self.active_vtrack]


@dataclass
class SongSettings:
    name: str = ""
    tempo_bpm: float | None = None
    beat_raw: int | None = None
    master_track: tuple[int, int] | None = None  # (track, vtrack) of the mastering target
    tracks: list[TrackSettings] = field(default_factory=list)
    params: dict[str, Params] = field(default_factory=dict)  # file name -> raw params

    def vtrack_name(self, track: int, vtrack: int) -> str:
        if track < len(self.tracks):
            return self.tracks[track].vtrack_names[vtrack]
        return ""

    def active_vtrack(self, track: int) -> int | None:
        return self.tracks[track].active_vtrack if track < len(self.tracks) else None


def _vtrack_names(params: Params) -> list[list[str]]:
    """VTRACK_NAME_1..8 hold character n of every V-track's name; the line index is the track."""
    names = [[""] * 16 for _ in range(N_TRACKS)]
    for t in range(N_TRACKS):
        chars = [params.get(f"VTRACK_NAME_{n}", {}).get(t, [0x20] * 16) for n in range(1, 9)]
        for v in range(16):
            names[t][v] = "".join(chr(c[v]) if v < len(c) and 32 <= c[v] < 127 else " " for c in chars).strip()
    return names


def read_song_settings(song_dir: Path) -> SongSettings:
    s = SongSettings()
    files = {p.name.upper(): p for p in song_dir.iterdir() if p.is_file()}
    for fname in ("SONGINFO.BR2", "SONGPRM.BR2", "SONGSYS.BR2"):
        p = files.get(fname)
        if p is not None and is_tformat(p):
            s.params[fname] = parse_tformat(p)

    info = s.params.get("SONGINFO.BR2", {})
    s.name = _first(info, "SONGCMN_NAME", "") or ""

    prm = s.params.get("SONGPRM.BR2")
    if not prm:
        return s
    tempo = _first(prm, "RHYTHM_TEMPO")
    s.tempo_bpm = tempo / 10 if tempo else None
    s.beat_raw = _first(prm, "RHYTHM_BEAT")
    mv = _first(prm, "SONGCMN_MASTER_VTRACK")
    if mv is not None:
        s.master_track = (mv >> 4, mv & 0x0F)

    names = _vtrack_names(prm)
    rows = {k: _row(prm, k) for k in (
        "TRACK_VAR_NUM", "MIXER_PAN", "MIXER_MUTE", "TRACK_PLAY_MUTE", "MIXER_LINK", "MIXER_EQ_SW",
        "MIXER_EQ_LOW_GAIN", "MIXER_EQ_MID_GAIN", "MIXER_EQ_HIGH_GAIN", "MIXER_EQ_LOW_FREQ",
        "MIXER_EQ_MID_FREQ", "MIXER_EQ_MID_Q", "MIXER_EQ_HIGH_FREQ", "MIXER_REV_SEND",
        "MIXER_CHO_DLY_SEND", "DYNAMIC_SW", "DYNAMIC_THRESHOLD", "DYNAMIC_RATIO", "DYNAMIC_ATTACK",
        "DYNAMIC_RELEASE", "DYNAMIC_LEVEL", "DYNAMIC_KNEE")}
    for t in range(N_TRACKS):
        r = {k: v[t] for k, v in rows.items()}
        s.tracks.append(TrackSettings(
            track=t, active_vtrack=r["TRACK_VAR_NUM"] & 0x0F, vtrack_names=names[t], pan=r["MIXER_PAN"],
            muted=bool(r["MIXER_MUTE"] or r["TRACK_PLAY_MUTE"]), stereo_link=bool(r["MIXER_LINK"]),
            eq_on=bool(r["MIXER_EQ_SW"]), eq_low_gain=r["MIXER_EQ_LOW_GAIN"], eq_mid_gain=r["MIXER_EQ_MID_GAIN"],
            eq_high_gain=r["MIXER_EQ_HIGH_GAIN"], eq_low_freq=r["MIXER_EQ_LOW_FREQ"],
            eq_mid_freq=r["MIXER_EQ_MID_FREQ"], eq_mid_q=r["MIXER_EQ_MID_Q"], eq_high_freq=r["MIXER_EQ_HIGH_FREQ"],
            rev_send=r["MIXER_REV_SEND"], cho_dly_send=r["MIXER_CHO_DLY_SEND"], dyn_on=bool(r["DYNAMIC_SW"]),
            dyn_threshold=r["DYNAMIC_THRESHOLD"], dyn_ratio=r["DYNAMIC_RATIO"], dyn_attack=r["DYNAMIC_ATTACK"],
            dyn_release=r["DYNAMIC_RELEASE"], dyn_level=r["DYNAMIC_LEVEL"], dyn_knee=r["DYNAMIC_KNEE"],
        ))
    return s
