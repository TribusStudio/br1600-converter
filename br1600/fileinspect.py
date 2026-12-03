"""Decode any BR-1600CD song file for review: tables of its contents plus a plain-language
summary and a verdict on whether it is worth carrying into Logic Pro.

Used by the "Inspect files" tab; `to_markdown` saves the same findings as a document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .arrange import ticks_to_seconds
from .eventlist import KNOWN_BR_FILES, parse_eventlist
from .paramdocs import DOCS, STATUS_HELP, display
from .songdata import bformat_kind, is_tformat, parse_fileinfo, parse_tformat

# Verdicts, from most to least useful for Logic
USED = "Used by the converter"
USEFUL = "Useful as instructions"
POTENTIAL = "Potentially useful (needs more decoding)"
NOT_USEFUL = "No Logic equivalent"
EMPTY = "Empty in this song"

_FILLER = (0x00, 0xFF)
_NAME = re.compile(rb"[ -~]{4,}")


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list[str]] = field(default_factory=list)


@dataclass
class Inspection:
    file: str
    format: str
    verdict: str
    tables: list[Table] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)  # paragraphs / bullet lines


def _content_bytes(data: bytes) -> int:
    return sum(1 for b in data if b not in _FILLER)


def _first_name(rec: bytes) -> str:
    m = _NAME.search(rec[:64])
    return m.group().decode("latin-1").strip() if m else ""


def _bformat_split(data: bytes) -> tuple[str, list[int], bytes]:
    """Header kind, the numbers on the size line, and the body."""
    nl1 = data.index(b"\n")
    nl2 = data.index(b"\n", nl1 + 1)
    m = re.search(rb"HDR-FORMAT\s+(\S+)\s+Ver(\S+)", data[:nl1])
    kind = f"{m.group(1).decode()} v{m.group(2).decode()[:4]}" if m else "?"
    nums = [int(x, 16) for x in data[nl1 + 1:nl2].split()]
    return kind, nums, data[nl2 + 1:]


# ------------------------------------------------------------------ per-file decoders


def _inspect_eventlist(path: Path) -> Inspection:
    evl = parse_eventlist(path)
    insp = Inspection(path.name, "binary take list", USED)
    t = Table("Playlists (what each track/V-track plays)", ["Track", "V-Track", "Clips", "From", "To", "Audio files"])
    for (tr, vt), evs in sorted(evl.playlists.items()):
        t.rows.append([str(tr + 1), str(vt + 1), str(len(evs)), f"{ticks_to_seconds(evs[0].start):.2f} s",
                       f"{ticks_to_seconds(evs[-1].end):.2f} s", ", ".join(sorted({e.file_stem for e in evs}))])
    insp.tables.append(t)
    t = Table("Take pool (every take recorded)", ["Take", "Name", "File", "Track", "V-Track", "Start", "End", "In-point"])
    for e in sorted(evl.pool, key=lambda e: e.take_no):
        t.rows.append([str(e.take_no), e.name, e.file_stem, str(e.track + 1), str(e.vtrack + 1),
                       f"{ticks_to_seconds(e.start):.2f} s", f"{ticks_to_seconds(e.end):.2f} s",
                       f"{ticks_to_seconds(e.in_point):.3f} s"])
    insp.tables.append(t)
    used = {e.file_cluster for evs in evl.playlists.values() for e in evs}
    unused = {e.file_cluster for e in evl.pool} - used
    insp.summary = [
        "This is the song's arrangement: where every recording sits in time on every track and V-Track.",
        f"It lists {len(evl.pool)} takes and {len(evl.playlists)} track/V-Track playlists. "
        f"{len(unused)} recorded take(s) are not used in any playlist (recorded over or removed).",
        "Logic: this is what the converter turns into the .fcpxml project, so it is already fully used.",
    ] + [f"Warning: {w}" for w in evl.warnings]
    return insp


def _inspect_fileinfo(path: Path) -> Inspection:
    files = parse_fileinfo(path)
    here = {p.name.upper() for p in path.parent.iterdir()}
    insp = Inspection(path.name, "binary directory", USED)
    t = Table("Files the BR-1600CD lists for this song", ["File", "Size (bytes)", "In this folder"])
    for name, size in sorted(files.items()):
        t.rows.append([name, f"{size:,}", "yes" if name.upper() in here else "MISSING"])
    insp.tables.append(t)
    missing = [n for n in files if n.upper() not in here]
    odd = [n for n in files if not n.upper().endswith((".BR2", ".VR8"))]
    insp.summary = [
        "The device's own directory of the song: every file it created, with its size.",
        f"{len(files)} files listed; {len(missing)} missing from this folder" + (f": {', '.join(missing)}." if missing else "."),
    ]
    if odd:
        insp.summary.append(f"Files with an unusual extension (usually a take cut short on the device): {', '.join(odd)}.")
    insp.summary.append("Logic: used by the converter to spot missing or truncated audio. Nothing to import directly.")
    return insp


def _inspect_tformat(path: Path) -> Inspection:
    params = parse_tformat(path)
    insp = Inspection(path.name, "text parameters", USEFUL)
    t = Table("Parameters", ["Parameter", "Index", "Stored", "Shown on the BR-1600CD", "Status"])
    by_group: dict[str, list[str]] = {}
    for name, idxs in params.items():
        doc = DOCS.get(name)
        for idx, values in idxs.items():
            stored = " ".join(str(v) for v in values)
            shown = display(doc, values) if doc else ""
            t.rows.append([name, str(idx), stored, shown, doc.status if doc else ("decoded below" if name.startswith("VTRACK_NAME") else "undocumented")])
        if doc:
            values = idxs.get(0, next(iter(idxs.values())))
            by_group.setdefault(doc.group, []).append(f"{doc.label}: {display(doc, values)} — {doc.meaning} ({doc.ref or 'not in manual'}; {doc.status})")
    insp.tables.append(t)
    if any(n.startswith("VTRACK_NAME") for n in params):
        names = Table("V-Track names", ["Track", "V-Track", "Name"])
        for tr in range(16):
            chars = [params.get(f"VTRACK_NAME_{n}", {}).get(tr, []) for n in range(1, 9)]
            for vt in range(16):
                nm = "".join(chr(c[vt]) if vt < len(c) and 32 <= c[vt] < 127 else " " for c in chars).strip()
                if nm:
                    names.rows.append([str(tr + 1), str(vt + 1), nm])
        insp.tables.insert(0, names)
    insp.summary = [{
        "SONGINFO.BR2": "Song name and protection.",
        "SONGPRM.BR2": "The song's mixer and settings: V-Track names, which V-Track each track plays, pan, mute, EQ, sends, compressor, loop effects, rhythm and input setup.",
        "SONGSYS.BR2": "Unit-wide system settings saved with the song: MIDI, sync, tuner, Auto Scene, display.",
    }.get(path.name.upper(), "Text parameter file."),
        "Logic: worth using as instructions. Track names, pan, mute, EQ gains, sends, tempo and the reverb/delay settings can be set up in Logic by hand; the manifest lists them per track.",
        "", "Status meanings: " + "; ".join(f"{k} = {v}" for k, v in STATUS_HELP.items()), ""]
    for g, lines in by_group.items():
        insp.summary.append(f"{g}:")
        insp.summary += [f"  • {ln}" for ln in lines]
    return insp


def _records(body: bytes, count: int, size: int) -> list[bytes]:
    start = 1 if len(body) == count * size + 1 else 0  # a leading pad byte precedes the records
    return [body[start + i * size:start + (i + 1) * size] for i in range(count)]


def _record_table(title: str, recs: list[bytes]) -> Table:
    t = Table(title, ["#", "Name", "Content bytes", "State"])
    for i, r in enumerate(recs, 1):
        nm = _first_name(r).strip()
        n = _content_bytes(r)
        # blank-named slots that only carry a few default bytes (e.g. tempo 120.0) are unused
        substance = sum(1 for b in r if b not in (0x00, 0xFF, 0x20))
        state = "empty" if n == 0 or nm.upper().startswith("EMPTY") or (not nm and substance <= 4) else "in use"
        t.rows.append([str(i), nm or "—", str(n), state])
    return t


def _arrangement_events(rec: bytes) -> Table:
    """Step events of one rhythm arrangement: 12-byte records from offset 420, position in ticks."""
    t = Table("Arrangement events (codes not yet decoded)", ["#", "Position (ticks)", "Bar.beat if 4/4", "Codes"])
    off = 420
    while off + 12 <= len(rec):
        r = rec[off:off + 12]
        pos = int.from_bytes(r[8:12], "little")
        if pos == 0xFFFFFFFF or r == b"\0" * 12:
            break
        bar, rem = divmod(pos, 384)  # 96 ticks per quarter note
        t.rows.append([str(len(t.rows) + 1), str(pos), f"{bar + 1}.{rem // 96 + 1}", r[:4].hex(" ")])
        off += 12
    return t


def _inspect_bformat(path: Path) -> Inspection:
    data = path.read_bytes()
    kind, nums, body = _bformat_split(data)
    block = kind.split()[0]
    content = _content_bytes(body)
    up = path.name.upper()
    insp = Inspection(path.name, f"binary ({kind})", NOT_USEFUL)
    layout = Table("File layout", ["Item", "Value"], [
        ["Block type", kind], ["Size line", " ".join(f"{n:08X}" for n in nums)],
        ["Body size", f"{len(body):,} bytes"], ["Bytes with content", f"{content:,}"]])
    insp.tables.append(layout)
    desc = KNOWN_BR_FILES.get(up, "BR-1600CD data")

    if block == "SEQSYNC" and all(b in (0x00, 0xFF, 0x7F) for b in body):
        content = 0  # every tempo slot holds the 'unset' marker 7FFFFFFF
    if content == 0:
        insp.verdict = EMPTY
        insp.summary = [f"{desc}.", "The file holds no data in this song (only filler bytes).", "Logic: nothing to carry over."]
        return insp

    # patch banks: size line = [1, count, record size, 0]
    if block.startswith("IFX") and len(nums) >= 3 and nums[1] and nums[2]:
        recs = _records(body, nums[1], nums[2])
        t = _record_table(f"{nums[1]} effect patches", recs)
        insp.tables.append(t)
        names = [r[1] for r in t.rows if r[1] != "—"]
        insp.verdict = USEFUL
        insp.summary = [
            f"{desc}: a bank of {nums[1]} named effect patches ({nums[2]} bytes each).",
            "Examples: " + ", ".join(names[:12]) + ("…" if len(names) > 12 else ""),
            "The patch parameters themselves are BOSS DSP settings with no direct Logic equivalent.",
            "Logic: use the patch names as hints when choosing plug-ins (e.g. a JC-120 or amp patch → Amp Designer; "
            "a compressor/EQ patch → Compressor and Channel EQ; Mastering Tool Kit 'Mix Down' → a mastering chain). "
            "SONGPRM's *_IFX_* settings say which patch was selected for each input.",
        ]
        return insp

    if block == "LOOPLIST" and len(nums) >= 3:
        recs = _records(body, nums[1], nums[2])
        t = _record_table(f"{nums[1]} loop-phrase slots", recs)
        insp.tables.append(t)
        used = [r for r in t.rows if r[3] == "in use"]
        insp.verdict = POTENTIAL if used else EMPTY
        insp.summary = [f"{desc}: {nums[1]} user loop-phrase slots, {len(used)} in use.",
                        "Logic: user loop phrases would be audio that could be imported as Apple Loops/regions; "
                        "none are stored in this song." if not used else
                        "Logic: the phrases in use could be imported as audio regions once their audio location is decoded."]
        return insp

    if block == "SEQPTN":
        names = [m.group().decode("latin-1").strip() for m in re.finditer(rb"[ -~]{12}", body[:nums[0] if nums else len(body)])]
        names = [n for n in names if re.match(r"^[A-Z0-9 .\-+#&/']{3,}$", n)]
        programmed = [n for n in dict.fromkeys(names) if not n.upper().startswith("EMPTY")]
        empty = sum(1 for n in dict.fromkeys(names) if n.upper().startswith("EMPTY"))
        t = Table("User pattern slots", ["Name", "State"], [[n, "programmed"] for n in programmed] + [[f"{empty} slots", "EMPTY"]])
        insp.tables.append(t)
        insp.verdict = POTENTIAL if programmed else EMPTY
        insp.summary = [f"{desc}: user drum/bass pattern slots. {len(programmed)} programmed, {empty} empty.",
                        "Logic: user patterns are note data and could become MIDI regions; none are programmed in this song."
                        if not programmed else
                        "Logic: these user patterns are note data that could be exported as MIDI once the note format is decoded."]
        return insp

    if block == "ARRANGE":
        size = nums[0] if up == "ARNGTMP.BR2" else 36388
        count = max(1, (len(body) - 1) // size)
        recs = _records(body, count, size)
        t = _record_table(f"{count} rhythm arrangement(s)", recs)
        insp.tables.append(t)
        with_steps = 0
        for i, r in enumerate(recs, 1):
            ev = _arrangement_events(r)
            if ev.rows:
                with_steps += 1
                ev.title = f"Arrangement {i} '{_first_name(r)}' events (codes not yet decoded)"
                insp.tables.append(ev)
            else:
                t.rows[i - 1][3] = "default (no steps)"
        current = _first_name(recs[0]) if up == "ARNGTMP.BR2" else ""
        if not with_steps:
            insp.verdict = EMPTY
            insp.summary = [f"{desc}: {count} arrangement slot(s), all unedited factory templates with no steps.",
                            "Logic: nothing to carry over."]
            return insp
        insp.verdict = POTENTIAL
        insp.summary = [
            f"{desc}." + (f" The arrangement currently loaded is '{current}'." if current else ""),
            "An arrangement is the rhythm part's song structure: which drum/bass patterns play in which bars, with chord changes.",
            "The event tables list positions (96 ticks per beat) and four code bytes per step. What the codes mean "
            "(pattern, section, chord root/type) is not documented and has not been decoded yet.",
            "Preset patterns (names like 'ARG.ROCK 01' or 'ROCK1') are stored in the BR-1600CD's ROM, not in these files, "
            "so their actual drum notes cannot be recovered from the song.",
            "Logic: once the codes are decoded, the arrangement can become Arrangement markers and a chord track, "
            "and a Logic Drummer region can stand in for the BR-1600 rhythm. Decoding needs an arrangement whose "
            "contents are known (e.g. noted from the BR-1600 screen).",
        ]
        return insp

    if block == "MARKER":
        head = int.from_bytes(body[1:3], "little") if len(body) > 3 else 0xFFFF
        insp.verdict = EMPTY if head == 0xFFFF else POTENTIAL
        insp.summary = [f"{desc}: a table of up to {nums[2] if len(nums) > 2 else 100} markers.",
                        "No markers are set in this song." if head == 0xFFFF else
                        "Markers are present; their time format still needs confirming before they can become Logic markers.",
                        "Logic: markers would map directly onto Logic markers."]
        return insp

    if block == "SCENE":
        insp.verdict = EMPTY if content < len(body) // 500 else POTENTIAL
        insp.summary = [f"{desc}: stored mixer snapshots, the only place fader levels are saved.",
                        "No scenes are saved in this song (a few stray bytes only)." if insp.verdict == EMPTY else
                        "Scenes are present; decoding them would recover fader levels.",
                        "Logic: scene fader levels would become track volumes."]
        return insp

    # generic fallback: show the populated regions
    regions = Table("Regions with content", ["Offset", "Length", "First bytes", "Text"])
    i = 0
    while i < len(body) and len(regions.rows) < 200:
        if body[i] in _FILLER:
            i += 1
            continue
        j = i
        gap = 0
        while j < len(body) and gap < 16:
            gap = gap + 1 if body[j] in _FILLER else 0
            j += 1
        seg = body[i:j - gap]
        regions.rows.append([str(i), str(len(seg)), seg[:16].hex(" "), _first_name(seg)])
        i = j
    insp.tables.append(regions)
    notes = {
        "SEQSYNC": "Sync Track: tempo information recorded from an external MIDI clock. Only used when Sync Source is set to Sync Track.",
        "HARMMAP": "Harmony map for the Vocal Tool Box harmony effect.",
        "PITCHMAP": "Pitch-correction map for the Vocal Tool Box.",
        "SEQVLINK": "V-LINK video-control events.",
    }
    insp.verdict = POTENTIAL if block == "SEQSYNC" else NOT_USEFUL
    insp.summary = [f"{desc}. {notes.get(block, '')}".strip(),
                    f"{content:,} bytes of content in {len(regions.rows)} region(s); the format is not decoded.",
                    "Logic: a sync track could become a Logic tempo map if one was recorded." if block == "SEQSYNC" else
                    "Logic: no direct equivalent."]
    return insp


def inspect_file(path: Path) -> Inspection:
    up = path.name.upper()
    if up == "EVENTLST.BR2":
        return _inspect_eventlist(path)
    if up == "FILEINFO.BR2":
        return _inspect_fileinfo(path)
    if is_tformat(path):
        return _inspect_tformat(path)
    if bformat_kind(path):
        return _inspect_bformat(path)
    return Inspection(path.name, "unknown", NOT_USEFUL, summary=["Unrecognised file format."])


def list_song_files(song_dir: Path) -> list[tuple[Path, str]]:
    """BR-1600 data files in a song folder with a short description (audio files excluded)."""
    out = []
    for p in sorted(song_dir.iterdir()):
        if p.is_file() and p.suffix.upper() == ".BR2":
            out.append((p, KNOWN_BR_FILES.get(p.name.upper(), "BR-1600CD data")))
    return out


def to_markdown(insp: Inspection, level: int = 1) -> str:
    """Findings as Markdown; `level` sets the top heading depth (2 when combining files into one report)."""
    h = "#" * level
    L = [f"{h} {insp.file}", "", f"- **Format:** {insp.format}", f"- **Worth using in Logic:** {insp.verdict}", "", f"{h}# Data", ""]
    for t in insp.tables:
        L += [f"{h}## {t.title}", "", "| " + " | ".join(t.columns) + " |", "|" + "---|" * len(t.columns)]
        L += ["| " + " | ".join(c.replace("|", "/") for c in row) + " |" for row in t.rows]
        L.append("")
    L += [f"{h}# What it means", ""]
    for ln in insp.summary:
        if ln.startswith("  •"):
            L.append("- " + ln[3:].strip())
        elif ln:
            L += [ln, ""]
    return "\n".join(L) + "\n"
