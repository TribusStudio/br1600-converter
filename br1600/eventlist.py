"""Parser for the BR-1600CD EVENTLST.BR2 file.

File layout (big-endian), verified against a real BR-1600CD song:

  The file is a sequence of 257 lists. Each list is a 2-byte record count
  followed by that many 64-byte records.

  list 0       take pool: every recorded take (including replaced/deleted ones)
  list 1..256  playlist of track T / V-track V, at index 1 + T*16 + V. These are
               the clips exactly as the device plays them, already cut up by
               punch-ins, copies, moves and erases.

  64-byte record:
    0-3    timeline start   (ticks; 1 tick = 16 samples @ 44.1 kHz)
    4-7    timeline end     (ticks)
    8-11   in-point inside the audio file (ticks, absolute from file start)
    12-13  in-point  & 0x3FF (position inside a 32 KB cluster)
    14-15  out-point & 0x3FF
    16-19  prev / next record links
    20-23  first cluster of the audio file -> file name "TK%06X.VR8"
    24-27  last cluster of the audio file
    32-35  cluster where playback starts, 36-39 cluster where it ends
    42     track (upper nibble, 0-15) / V-track (lower nibble, 0-15)
    43     flags
    44-55  take name, e.g. "no name-0003"
    56-57  take number
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

DEVICE_SAMPLE_RATE = 44100
TICK_SAMPLES = 16  # one position unit in EVENTLST.BR2 = 16 samples

RECORD_SIZE = 64
N_TRACKS = 16
N_VTRACKS = 16
N_PLAYLISTS = N_TRACKS * N_VTRACKS

# Files the BR-1600CD writes into a song folder. Only EVENTLST.BR2 is needed
# to rebuild the arrangement; the others are listed so the GUI can explain them.
KNOWN_BR_FILES = {
    "EVENTLST.BR2": "Take pool + per-V-track playlists (clip placement)",
    "FILEINFO.BR2": "Directory of the song's files",
    "SONGPRM.BR2": "V-track names, pan, EQ, sends, compressor, tempo",
    "SONGINFO.BR2": "Song name/info",
    "SONGSYS.BR2": "Song system settings",
    "MARKER.BR2": "Markers",
    "SCENE.BR2": "Mixer scenes",
    "EFFECT.BR2": "Effects settings",
    "ARRANGE.BR2": "Rhythm arrangement",
    "ARNGTMP.BR2": "Rhythm arrangement (temp)",
    "PATTERN.BR2": "Rhythm patterns",
    "LOOPLIST.BR2": "Loop phrases",
    "VLINK.BR2": "V-LINK video data",
    "SYNCTRK.BR2": "Sync/tempo track",
    "MTOOLKIT.BR2": "Mastering toolkit",
    "VTOOLBOX.BR2": "Vocal toolbox",
    "SPMODEL.BR2": "Speaker modeling",
    "PITCHMAP.BR2": "Pitch correction map",
    "HARMMAP.BR2": "Harmony map",
}


@dataclass(frozen=True)
class Event:
    start: int  # timeline ticks
    end: int  # timeline ticks
    in_point: int  # ticks from start of the audio file
    file_cluster: int
    track: int  # 0-15
    vtrack: int  # 0-15
    take_no: int
    name: str

    @property
    def file_stem(self) -> str:
        return f"TK{self.file_cluster:06X}"

    @property
    def duration(self) -> int:
        return self.end - self.start


@dataclass
class EventList:
    pool: list[Event] = field(default_factory=list)
    playlists: dict[tuple[int, int], list[Event]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _record(r: bytes) -> Event:
    return Event(
        start=int.from_bytes(r[0:4], "big"),
        end=int.from_bytes(r[4:8], "big"),
        in_point=int.from_bytes(r[8:12], "big"),
        file_cluster=int.from_bytes(r[20:24], "big"),
        track=r[42] >> 4,
        vtrack=r[42] & 0x0F,
        take_no=int.from_bytes(r[56:58], "big"),
        name=r[44:56].split(b"\0")[0].decode("latin-1").strip(),
    )


def _valid(e: Event) -> bool:
    return e.file_cluster != 0 and e.end > e.start


def parse_eventlist_bytes(data: bytes) -> EventList:
    out = EventList()
    pos = 0
    lists: list[list[Event]] = []
    while pos + 2 <= len(data) and len(lists) < 1 + N_PLAYLISTS:
        n = int.from_bytes(data[pos : pos + 2], "big")
        pos += 2
        if pos + n * RECORD_SIZE > len(data):
            out.warnings.append(f"EVENTLST.BR2 list {len(lists)} claims {n} records but the file is too short")
            break
        lists.append([_record(data[pos + k * RECORD_SIZE : pos + (k + 1) * RECORD_SIZE]) for k in range(n)])
        pos += n * RECORD_SIZE
    if len(lists) < 1 + N_PLAYLISTS:
        out.warnings.append(f"EVENTLST.BR2 has {len(lists)} lists, expected {1 + N_PLAYLISTS}")
    if pos != len(data):
        out.warnings.append(f"EVENTLST.BR2: {len(data) - pos} unexpected trailing bytes")

    if lists:
        out.pool = [e for e in lists[0] if _valid(e)]
    for idx, events in enumerate(lists[1:]):
        key = divmod(idx, N_VTRACKS)  # (track, vtrack)
        good = [e for e in events if _valid(e)]
        if good:
            out.playlists[key] = sorted(good, key=lambda e: e.start)
    return out


def parse_eventlist(path: str | Path) -> EventList:
    return parse_eventlist_bytes(Path(path).read_bytes())
