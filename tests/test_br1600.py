import os
import sys
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import br1600  # noqa: E402
from br1600.arrange import build_tracks  # noqa: E402
from br1600.eventlist import parse_eventlist_bytes  # noqa: E402

def _find_real_song() -> Path:
    """$BR1600_TEST_SONG, else the first folder next to this project that holds an EVENTLST.BR2."""
    if os.environ.get("BR1600_TEST_SONG"):
        return Path(os.environ["BR1600_TEST_SONG"])
    root = Path(__file__).resolve().parents[2]
    for ev in sorted(root.glob("*/EVENTLST.BR2")) + sorted(root.glob("*/*/EVENTLST.BR2")):
        if "br1600conv" not in ev.parts:
            return ev.parent
    return root / "no-real-song"


REAL_SONG = _find_real_song()


def record(start, end, cluster, track, vtrack, take_no, in_point=2):
    r = bytearray(64)
    r[0:4] = start.to_bytes(4, "big")
    r[4:8] = end.to_bytes(4, "big")
    r[8:12] = in_point.to_bytes(4, "big")
    r[20:24] = cluster.to_bytes(4, "big")
    r[42] = (track << 4) | vtrack
    r[44:56] = f"no name-{take_no:04X}".encode()
    r[56:58] = take_no.to_bytes(2, "big")
    r[58:60] = b"\x03\x20"
    return bytes(r)


def eventlist(pool, playlists=None):
    """Build an EVENTLST.BR2: pool list + 256 track/V-track playlists."""
    playlists = playlists or {}
    out = len(pool).to_bytes(2, "big") + b"".join(pool)
    for idx in range(256):
        recs = playlists.get(divmod(idx, 16), [])
        out += len(recs).to_bytes(2, "big") + b"".join(recs)
    return out


def write_wav(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0" * int(44100 * seconds))


SEC = 2756  # ~1 second in ticks (16 samples)


class ParseTests(unittest.TestCase):
    def test_lists_and_names(self):
        a = record(0, 100, 0x0203F0, 0, 0, 1)
        b = record(50, 200, 0x021CB8, 8, 1, 2)
        deleted = record(0, 100, 0, 1, 0, 3)  # pool placeholder without a file
        evl = parse_eventlist_bytes(eventlist([a, b, deleted], {(0, 0): [a], (8, 1): [b]}))
        self.assertEqual(evl.warnings, [])
        self.assertEqual([e.file_stem for e in evl.pool], ["TK0203F0", "TK021CB8"])
        self.assertEqual(set(evl.playlists), {(0, 0), (8, 1)})
        self.assertEqual(evl.playlists[(8, 1)][0].file_stem, "TK021CB8")

    def test_playlist_in_points_are_used_verbatim(self):
        take = record(0, 1000, 0x100, 1, 0, 1)
        punch = record(300, 500, 0x200, 1, 0, 2)
        playlist = [record(0, 300, 0x100, 1, 0, 1), punch, record(500, 1000, 0x100, 1, 0, 1, in_point=502)]
        lanes = build_tracks(parse_eventlist_bytes(eventlist([take, punch], {(1, 0): playlist})))
        self.assertEqual(len(lanes), 1)
        self.assertEqual(lanes[0].name, "Track 02 V01")
        spans = [(c.event.file_stem, c.start, c.end, c.source_offset) for c in lanes[0].clips]
        self.assertEqual(spans, [("TK000100", 0, 300, 2), ("TK000200", 300, 500, 2), ("TK000100", 500, 1000, 502)])

    def test_unused_takes_optional(self):
        used = record(0, 100, 0x100, 0, 0, 2)
        unused = record(0, 100, 0x300, 0, 0, 1)
        data = eventlist([used, unused], {(0, 0): [used]})
        self.assertEqual(len(build_tracks(parse_eventlist_bytes(data))), 1)
        lanes = build_tracks(parse_eventlist_bytes(data), include_unused=True)
        self.assertEqual(len(lanes), 2)
        self.assertTrue(lanes[1].unused)
        self.assertEqual(lanes[1].clips[0].event.file_stem, "TK000300")

    def test_fallback_without_playlists(self):
        evl = parse_eventlist_bytes(eventlist([record(0, 1000, 0x1, 0, 0, 1), record(300, 500, 0x2, 0, 0, 2)]))
        clips = build_tracks(evl)[0].clips
        self.assertEqual([(c.event.file_stem, c.start, c.source_offset) for c in clips],
                         [("TK000001", 0, 2), ("TK000002", 300, 2), ("TK000001", 500, 502)])


class AudioTests(unittest.TestCase):
    def test_raw_audio_detection_and_conversion(self):
        from br1600.audio import convert_raw, find_raw_audio_files, is_raw_audio
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for n in ("TK0203F0.VR8", "take.vr8", "TK024E00.001", "TK024E00.wav", "SONGPRM.BR2", "notes.001"):
                (tmp / n).write_bytes(b"\x01\x00" * 10 + b"\x07")  # odd length: last byte dropped
            self.assertEqual([p.name for p in find_raw_audio_files(tmp)], ["TK0203F0.VR8", "TK024E00.001", "take.vr8"])
            self.assertFalse(is_raw_audio(tmp / "notes.001"))
            convert_raw(tmp / "TK024E00.001", tmp / "out.wav")
            with wave.open(str(tmp / "out.wav")) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()), (1, 2, 44100, 10))


class ExportTests(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            song = tmp / "SONG001"
            wavs = tmp / "wav out" / "SONG001"
            out = tmp / "logic"
            song.mkdir()
            wavs.mkdir(parents=True)
            take1 = record(0, SEC * 4, 0x0203F0, 0, 0, 1)
            take2 = record(SEC * 2, SEC * 3, 0x0203F1, 0, 0, 2)
            take3 = record(SEC, SEC * 5, 0x0203F2, 8, 0, 3)
            take4 = record(0, SEC, 0x0203F3, 9, 0, 4)
            (song / "EVENTLST.BR2").write_bytes(eventlist(
                [take1, take2, take3, take4],
                {(0, 0): [record(0, SEC * 2, 0x0203F0, 0, 0, 1), take2,
                          record(SEC * 3, SEC * 4, 0x0203F0, 0, 0, 1, in_point=SEC * 3 + 2)],
                 (8, 0): [take3], (9, 0): [take4]},
            ))
            (song / "SONGPRM.BR2").write_bytes(b"x")
            write_wav(wavs / "TK0203F0.wav", 4.1)  # pre-converted WAV -> copied
            write_wav(wavs / "tk0203f1.WAV", 1.1)
            (song / "TK0203F1.VR8").write_bytes(b"\0\0" * 100)  # WAV wins over raw
            (song / "TK0203F3.001").write_bytes(b"\0\0" * 88200)  # raw only -> converted
            # TK0203F2 intentionally missing
            before = sorted((p.name, p.stat().st_size) for p in song.iterdir())

            self.assertEqual(br1600.find_song_folders(tmp), [song])
            self.assertIn("EVENTLST.BR2", [n for n, _ in br1600.list_br_files(song)])
            with self.assertRaises(ValueError):
                br1600.check_output_dir(song / "export", song)
            br1600.check_output_dir(out, song, tmp / "wav out")

            p = br1600.plan(song, tmp / "wav out")
            self.assertEqual(p.missing_stems(), ["TK0203F2"])
            res = br1600.export_fcpxml(p.tracks, p.wav_index, out, "My Song", p.raw_sources)
            self.assertEqual(res.missing, ["TK0203F2"])
            self.assertEqual(sorted(res.copied), ["TK0203F0.wav", "tk0203f1.WAV"])
            self.assertEqual(res.converted, ["TK0203F3.001"])
            self.assertEqual(res.clips_written, 4)
            self.assertEqual(res.warnings, [])
            media = out / "My Song Media"
            self.assertEqual(sorted(x.name for x in media.iterdir()), ["TK0203F0.wav", "TK0203F1.wav", "TK0203F3.wav"])
            self.assertEqual(before, sorted((p.name, p.stat().st_size) for p in song.iterdir()), "source folder changed")

            root = ET.parse(res.fcpxml_path).getroot()
            self.assertEqual(root.get("version"), "1.9")
            clips = root.findall(".//gap/asset-clip")
            self.assertEqual([c.get("name") for c in clips], ["TK0203F0", "TK0203F1", "TK0203F0", "TK0203F3"])
            self.assertEqual([c.get("lane") for c in clips], ["-1", "-1", "-1", "-2"])
            # tail of the split take: in-point is 2 ticks (32 samples) past its timeline position
            expected = Fraction((SEC * 3 + 2) * 16, 44100)
            self.assertEqual(clips[2].get("start"), f"{expected.numerator}/{expected.denominator}s")
            srcs = {a.find("media-rep").get("src") for a in root.iter("asset")}
            self.assertTrue(all("My%20Song%20Media" in s for s in srcs))
            br1600.write_report(p, res, out / "report.txt")
            md, js = br1600.write_manifest(p, out, "My Song")
            self.assertIn("TK0203F2", md.read_text())


class ParamDocTests(unittest.TestCase):
    """Decodings checked against the BR-1600CD Owner's Manual ranges and factory defaults."""

    def test_documented_conversions(self):
        from br1600.paramdocs import DOCS, display
        cases = {
            "LFX_REV_TYPE": (1, "HALL"),            # OM p.113, default HALL
            "LFX_REV_TIME": (20, "2.0 s"),          # default 2.0 s
            "LFX_REV_PRE_DELAY": (15, "15 ms"),     # default 15 ms
            "LFX_REV_TONE": (12, "0"),              # -12..+12, default 0
            "LFX_REV_HF_DAMP": (1, "NORMAL"),       # default NORMAL
            "LFX_REV_LOW_CUT": (0, "FLAT"),         # default FLAT
            "LFX_CHO_PREDLY": (40, "20.0 ms"),      # OM p.114, default 20.0 ms
            "LFX_DBL_DLY_TIME": (34, "17.0 ms"),    # OM p.115, default 17.0 ms
            "SYS_TUNER_REF_PITCH": (5, "440 Hz"),   # OM p.256, 435-445, default 440
            "RHYTHM_TEMPO": (1200, "120.0 BPM"),
            "MIXER_EQ_LOW_GAIN": (24, "+4 dB"),     # OM p.111, -20..+20 dB
            "DYNAMIC_THRESHOLD": (20, "-28 dB"),    # OM p.109, -48..0 dB
            "MIXER_PAN": (37, "L26"),               # BO p.46, L100..R100
        }
        for name, (stored, shown) in cases.items():
            self.assertEqual(display(DOCS[name], [stored]), shown, name)

    def test_per_track_display_limits_and_collapses(self):
        from br1600.paramdocs import DOCS, display
        vals = [20] * 16
        vals[2] = 12
        self.assertEqual(display(DOCS["MIXER_EQ_LOW_GAIN"], vals, {1, 3}), "1: 0 dB, 3: -8 dB")
        self.assertEqual(display(DOCS["MIXER_EQ_LOW_GAIN"], vals, {1, 2}), "all: 0 dB")


def bformat(kind: str, sizes: list[int], body: bytes) -> bytes:
    head = f"BOSS BS0 BFORMAT0.10HDR-FORMAT      {kind:<9}Ver0.01BG117           \n".encode()
    return head + (" ".join(f"{n:08X}" for n in sizes) + "\n").encode() + body


class InspectTests(unittest.TestCase):
    def test_patch_bank_and_empty_patterns(self):
        from br1600.fileinspect import EMPTY, USEFUL, inspect_file
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rec = lambda name: name.encode().ljust(12) + bytes([1, 2, 3]) + b"\0" * 17
            (tmp / "EFFECT.BR2").write_bytes(bformat("IFX", [1, 2, 32, 0], b"\0" + rec("CLEAN JC-120") + rec("VOCAL COMP 1")))
            insp = inspect_file(tmp / "EFFECT.BR2")
            self.assertEqual(insp.verdict, USEFUL)
            self.assertEqual([r[1] for r in insp.tables[-1].rows], ["CLEAN JC-120", "VOCAL COMP 1"])
            names = b"".join(f"EMPTY {i:03d}   ".encode() for i in range(1, 4))
            (tmp / "PATTERN.BR2").write_bytes(bformat("SEQPTN", [len(names), 0, 0, 0], b"\0" + names))
            self.assertEqual(inspect_file(tmp / "PATTERN.BR2").verdict, EMPTY)
            (tmp / "VLINK.BR2").write_bytes(bformat("SEQVLINK", [100, 0, 0, 0], b"\0" * 101))
            self.assertEqual(inspect_file(tmp / "VLINK.BR2").verdict, EMPTY)

    def test_arrangement_steps(self):
        from br1600.fileinspect import POTENTIAL, inspect_file, to_markdown
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rec = bytearray(1000)
            rec[0:12] = b"ARG.ROCK 01 "
            for k, (codes, pos) in enumerate([(b"\x04\xff\xff\xff", 1536), (b"\x04\x10\xff\xff", 3072)]):
                o = 420 + 12 * k
                rec[o:o + 4] = codes
                rec[o + 8:o + 12] = pos.to_bytes(4, "little")
            rec[444:456] = b"\xff" * 12
            (tmp / "ARNGTMP.BR2").write_bytes(bformat("ARRANGE", [len(rec), 0, 0, 0], b"\0" + bytes(rec)))
            insp = inspect_file(tmp / "ARNGTMP.BR2")
            self.assertEqual(insp.verdict, POTENTIAL)
            events = insp.tables[-1]
            self.assertEqual([r[2] for r in events.rows], ["5.1", "9.1"])
            self.assertIn("ARG.ROCK 01", to_markdown(insp))


@unittest.skipUnless((REAL_SONG / "EVENTLST.BR2").exists(), "real BR-1600 song not available")
class RealSongTests(unittest.TestCase):
    def test_real_eventlist_parses_cleanly_and_matches_files(self):
        evl = br1600.parse_eventlist(REAL_SONG / "EVENTLST.BR2")
        self.assertEqual(evl.warnings, [])
        vr8 = {p.stem.upper() for p in REAL_SONG.glob("*.VR8")}
        stems = {e.file_stem for evs in evl.playlists.values() for e in evs}
        self.assertGreater(len(stems & vr8), 40)

    def test_real_song_settings(self):
        s = br1600.read_song_settings(REAL_SONG)
        self.assertEqual(s.name, "Fire")
        self.assertEqual(s.tempo_bpm, 120.0)
        self.assertEqual(s.tracks[1].active_name, "GUITR003")
        self.assertEqual(s.tracks[14].active_vtrack, 2)
        self.assertEqual(br1600.parse_fileinfo(REAL_SONG / "FILEINFO.BR2")["TK024E00.001"], 22411264)

    def test_every_real_file_inspects(self):
        from br1600.fileinspect import EMPTY, USED, inspect_file, list_song_files
        verdicts = {p.name.upper(): inspect_file(p).verdict for p, _ in list_song_files(REAL_SONG)}
        self.assertEqual(verdicts["EVENTLST.BR2"], USED)
        self.assertEqual(verdicts["PATTERN.BR2"], EMPTY)
        self.assertEqual(verdicts["SYNCTRK.BR2"], EMPTY)
        self.assertEqual(verdicts["LOOPLIST.BR2"], EMPTY)

    def test_every_real_parameter_is_documented(self):
        from br1600.paramdocs import DOCS
        s = br1600.read_song_settings(REAL_SONG)
        names = {n for params in s.params.values() for n in params if not n.startswith("VTRACK_NAME")}
        self.assertEqual(sorted(names - set(DOCS)), [])


if __name__ == "__main__":
    unittest.main()
