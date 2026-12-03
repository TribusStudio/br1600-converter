"""Human-readable meaning of the BR-1600CD song/system parameters.

Each entry maps a parameter name from SONGPRM.BR2 / SONGSYS.BR2 / SONGINFO.BR2 to the
name used on the BR-1600CD screen, what it does, where the manual describes it, and how
to turn the stored number into the value the device displays.

Manual references:
  OM = BR-1600CD Owner's Manual (English, 2007 printing, 312 pp.)
  BO = BR-1600CD Basic Operation (English)

Status of each decoding:
  confirmed     stored value -> display value matches the manual's range AND its factory
                default (checked against a real song saved with default settings)
  inferred      fits the documented range / option list, but not independently confirmed
  raw           the meaning is documented, the number's encoding is not; shown as stored
  undocumented  internal value not described in the manuals; shown as stored
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

CONFIRMED, INFERRED, RAW, UNDOCUMENTED = "confirmed", "inferred", "raw", "undocumented"
STATUS_HELP = {
    CONFIRMED: "matches the manual's range and factory default",
    INFERRED: "fits the manual's range/option list; not independently confirmed",
    RAW: "meaning documented, number encoding unknown - shown as stored",
    UNDOCUMENTED: "not described in the manuals - shown as stored",
}

NOT_SET = 0xFFFFFFFF


# ------------------------------------------------------------------ decoders


def _choice(*options: str) -> Callable[[int], str]:
    return lambda v: options[v] if 0 <= v < len(options) else f"? ({v})"


ONOFF = _choice("OFF", "ON")


def _scale(factor: float, offset: float = 0, unit: str = "", fmt: str = "{:g}") -> Callable[[int], str]:
    def f(v: int) -> str:
        x = v * factor + offset
        s = fmt.format(x)
        if offset < 0 and x > 0 and "+" not in fmt:  # signed quantities (dB, tone) get an explicit +
            s = "+" + s
        return f"{s} {unit}".strip()
    return f


def _plain(unit: str = "") -> Callable[[int], str]:
    return lambda v: f"{v} {unit}".strip()


def pan100(v: int) -> str:
    """Stored 0..100 (50 = centre) shown on the device as L100..0..R100."""
    d = (v - 50) * 2
    return "0 (centre)" if d == 0 else (f"L{-d}" if d < 0 else f"R{d}")


def _midi_ch(v: int) -> str:
    return f"ch {v + 1}" if 0 <= v < 16 else "OFF"


def _time_or_unset(v: int) -> str:
    return "not set" if v == NOT_SET else f"{v} (internal time units)"


def _trk_vtrk(v: int) -> str:
    return f"Track {(v >> 4) + 1} V-Track {(v & 0x0F) + 1}"


def _low_cut(v: int) -> str:
    return "FLAT" if v == 0 else f"step {v} (40–800 Hz range)"


def _loop_phrase(v: int) -> str:
    return "none" if v == NOT_SET else str(v)


@dataclass(frozen=True)
class ParamDoc:
    label: str  # name as shown on the BR-1600CD
    group: str
    meaning: str
    ref: str = ""  # manual page
    decode: Callable[[int], str] | None = None
    status: str = RAW
    per: str = ""  # "track" (16 values), "input" (8 values), "pair" ... ; "" = single value


G_SONG = "Song"
G_TRACK = "Tracks and V-Tracks"
G_EQ = "Track equalizer (3-band, per track)"
G_EQ2 = "Second equalizer bank"
G_COMP = "Track compressor"
G_REV = "Loop effect: reverb"
G_CHO = "Loop effect: chorus / delay / doubling"
G_INPUT = "Inputs and recording"
G_IFX = "Insert effects and processing tools"
G_MTK = "Mastering Tool Kit"
G_RHY = "Rhythm (drums, bass, loop phrases)"
G_PUNCH = "Auto punch-in and repeat"
G_SYS = "System"
G_MIDI = "MIDI and synchronization"
G_VLINK = "V-LINK (video control)"

GROUP_ORDER = [G_SONG, G_TRACK, G_EQ, G_EQ2, G_COMP, G_REV, G_CHO, G_INPUT, G_IFX, G_MTK, G_RHY, G_PUNCH,
               G_SYS, G_MIDI, G_VLINK]

_EQ_FREQ_NOTE = " The stored number is a step in the device's frequency list, which the manual does not print."

DOCS: dict[str, ParamDoc] = {
    # ---- song
    "SONGCMN_NAME": ParamDoc("Song Name", G_SONG, "Name of the song.", "OM p.72", None, CONFIRMED),
    "SONGCMN_PROTECT_SW": ParamDoc("Song Protect", G_SONG, "Protects the song from being overwritten or erased.", "OM p.72", ONOFF, INFERRED),
    "SONGCMN_MASTER_VTRACK": ParamDoc("Final Mastering Track", G_SONG, "The V-Track on Tracks 9/10 last used for mastering (marked on the V-Track screen).", "BO p.19", _trk_vtrk, INFERRED),
    "SONGCMN_FX_MODE": ParamDoc("Effect mode", G_SONG, "Internal effect configuration mode of the song.", "", None, UNDOCUMENTED),
    # ---- tracks
    "TRACK_VAR_NUM": ParamDoc("V-Track", G_TRACK, "Which of the 16 V-Tracks each track plays (each track has 16 virtual tracks, one of which is used at a time).", "BO p.18–19", lambda v: f"V{v + 1}", CONFIRMED, "track"),
    "MIXER_PAN": ParamDoc("Pan", G_TRACK, "Left-right position of each track. Tracks 9/10–15/16 are stereo pairs, stored hard left / hard right.", "BO p.46", pan100, INFERRED, "track"),
    "MIXER_MUTE": ParamDoc("Mute", G_TRACK, "Track muted in the mixer.", "BO p.46", ONOFF, INFERRED, "track"),
    "TRACK_PLAY_MUTE": ParamDoc("Track play mute", G_TRACK, "Track playback muted (track button off).", "", ONOFF, INFERRED, "track"),
    "MIXER_LINK": ParamDoc("Stereo Link", G_TRACK, "EQ/compressor stereo link. Possible on 1/2, 3/4, 5/6, 7/8; always ON for 9/10–15/16 (stored ON there).", "OM p.110–111", ONOFF, CONFIRMED, "track"),
    "MIXER_REV_SEND": ParamDoc("Reverb Send", G_TRACK, "How much of each track is sent to the reverb loop effect (0 = none, 100 = maximum).", "BO p.50, OM p.113", _plain(), CONFIRMED, "track"),
    "MIXER_CHO_DLY_SEND": ParamDoc("Chorus/Delay Send", G_TRACK, "How much of each track is sent to the chorus/delay/doubling loop effect (0–100).", "BO p.51, OM p.114", _plain(), CONFIRMED, "track"),
    "TRACK_TYPE": ParamDoc("Track type", G_TRACK, "Internal track type.", "", None, UNDOCUMENTED, "track"),
    "TRACK_AMPLIFICATION": ParamDoc("Track amplification", G_TRACK, "Internal per-track gain setting.", "", None, UNDOCUMENTED, "track"),
    "TRACK_STATUS_NORMAL": ParamDoc("Track status (input mode)", G_TRACK, "Internal track state used in INPUT recording mode.", "", None, UNDOCUMENTED, "track"),
    "TRACK_STATUS_BOUNCE": ParamDoc("Track status (bounce mode)", G_TRACK, "Internal track state used in BOUNCE recording mode.", "", None, UNDOCUMENTED, "track"),
    "TRACK_STATUS_MTK": ParamDoc("Track status (mastering mode)", G_TRACK, "Internal track state used in MASTERING recording mode.", "", None, UNDOCUMENTED, "track"),
    "SONGCMN_BOUNCE_TARGET_TRACK": ParamDoc("Bounce destination tracks", G_TRACK, "Tracks that a bounce (ping-pong) records onto.", "OM p.117–119", lambda v: f"Track {v + 1}", INFERRED, "list"),
    "SONGCMN_BOUNCE_TARGET_VTRACK": ParamDoc("Bounce destination V-Tracks", G_TRACK, "V-Tracks that a bounce records onto.", "OM p.117–119", lambda v: f"V{v + 1}", INFERRED, "list"),
    # ---- track EQ
    "MIXER_EQ_SW": ParamDoc("EQ On/Off", G_EQ, "Equalizer switched on for the track ([F1] ON/OFF on the Equalizer screen).", "OM p.110", ONOFF, CONFIRMED, "track"),
    "MIXER_EQ_LOW_TYPE": ParamDoc("LOW TYPE", G_EQ, "Low band shape: shelving (SHLV) or peaking (PEAK).", "OM p.111", _choice("SHLV", "PEAK"), INFERRED, "track"),
    "MIXER_EQ_LOW_GAIN": ParamDoc("LOW GAIN", G_EQ, "Boost/cut of the low band, −20 to +20 dB.", "OM p.111", _scale(1, -20, "dB"), CONFIRMED, "track"),
    "MIXER_EQ_LOW_FREQ": ParamDoc("LOW FREQUENCY", G_EQ, "Low band frequency, 40 Hz–800 Hz." + _EQ_FREQ_NOTE, "OM p.111", None, RAW, "track"),
    "MIXER_EQ_LOW_Q": ParamDoc("LOW Q", G_EQ, "Width of the low band (0.3–16.0; larger = narrower). Only used when LOW TYPE is PEAK.", "OM p.111", None, RAW, "track"),
    "MIXER_EQ_MID_GAIN": ParamDoc("MID GAIN", G_EQ, "Boost/cut of the mid band, −20 to +20 dB.", "OM p.111", _scale(1, -20, "dB"), CONFIRMED, "track"),
    "MIXER_EQ_MID_FREQ": ParamDoc("MID FREQUENCY", G_EQ, "Mid band centre frequency, 200 Hz–4000 Hz." + _EQ_FREQ_NOTE, "OM p.111", None, RAW, "track"),
    "MIXER_EQ_MID_Q": ParamDoc("MID Q", G_EQ, "Width of the mid band (0.3–16.0; larger = narrower).", "OM p.111", None, RAW, "track"),
    "MIXER_EQ_HIGH_TYPE": ParamDoc("HIGH TYPE", G_EQ, "High band shape: shelving (SHLV) or peaking (PEAK).", "OM p.110", _choice("SHLV", "PEAK"), INFERRED, "track"),
    "MIXER_EQ_HIGH_GAIN": ParamDoc("HIGH GAIN", G_EQ, "Boost/cut of the high band, −20 to +20 dB.", "OM p.111", _scale(1, -20, "dB"), CONFIRMED, "track"),
    "MIXER_EQ_HIGH_FREQ": ParamDoc("HIGH FREQUENCY", G_EQ, "High band frequency, 800 Hz–16000 Hz." + _EQ_FREQ_NOTE, "OM p.111", None, RAW, "track"),
    "MIXER_EQ_HIGH_Q": ParamDoc("HIGH Q", G_EQ, "Width of the high band (0.5–16.0). Only used when HIGH TYPE is PEAK.", "OM p.111", None, RAW, "track"),
    "MIXER_EQ_LEVEL": ParamDoc("EQ level", G_EQ, "Output level of the equalizer (stored 20 on every track, which appears to mean 0 dB).", "", _scale(1, -20, "dB"), INFERRED, "track"),
    # ---- EQ2
    **{f"MIXER_EQ2_{k}": ParamDoc(f"EQ2 {k.replace('_', ' ')}", G_EQ2, "A second set of EQ values stored per track, not described in the manuals (all tracks hold the same neutral-looking values).", "", None, UNDOCUMENTED, "track")
       for k in ("SW", "LOW_GAIN", "LOW_FREQ", "MID_GAIN", "MID_FREQ", "MID_Q", "HIGH_GAIN", "HIGH_FREQ", "LEVEL")},
    # ---- compressor
    "DYNAMIC_SW": ParamDoc("Compressor On/Off", G_COMP, "Compressor switched on ([F1] ON/OFF on the Compressor screen).", "OM p.109", ONOFF, CONFIRMED, "track"),
    "DYNAMIC_ASSIGN": ParamDoc("Compressor assignment", G_COMP, "Up to 8 compressors, used on Tracks 1–8 (factory setting) or on Tracks 9/10–15/16.", "OM p.110", lambda v: f"Track {v + 1}", INFERRED, "track"),
    "DYNAMIC_LINK": ParamDoc("Compressor Stereo Link", G_COMP, "Left/right compressors of a stereo pair use the same settings.", "OM p.110", ONOFF, INFERRED, "track"),
    "DYNAMIC_THRESHOLD": ParamDoc("THRESHOLD", G_COMP, "Level above which compression starts, −48 dB to 0 dB.", "OM p.109", _scale(1, -48, "dB"), INFERRED, "track"),
    "DYNAMIC_RATIO": ParamDoc("RATIO", G_COMP, "Compression ratio, 2.0:1 – 40.0:1 or INF:1. The stored number is a step in the device's ratio list, which the manual does not print.", "OM p.109", None, RAW, "track"),
    "DYNAMIC_ATTACK": ParamDoc("ATTACK", G_COMP, "How quickly compression is applied (0–100; smaller = faster).", "OM p.109", _plain(), CONFIRMED, "track"),
    "DYNAMIC_RELEASE": ParamDoc("RELEASE", G_COMP, "How quickly compression is released (0–100; smaller = faster).", "OM p.109", _plain(), CONFIRMED, "track"),
    "DYNAMIC_KNEE": ParamDoc("KNEE", G_COMP, "How gently compression starts around the threshold: SOFT, MEDIUM or HARD.", "OM p.109", _choice("SOFT", "MEDIUM", "HARD"), INFERRED, "track"),
    "DYNAMIC_LEVEL": ParamDoc("LEVEL", G_COMP, "Output level of the compressor (range not given in the manual).", "OM p.109", None, RAW, "track"),
    # ---- reverb
    "LFX_REV_TYPE": ParamDoc("TYPE", G_REV, "ROOM (small room), HALL (concert hall) or PLATE (plate reverb).", "OM p.113", _choice("ROOM", "HALL", "PLATE"), CONFIRMED),
    "LFX_REV_TIME": ParamDoc("TIME", G_REV, "Reverb length, 0.1–10.0 s (factory 2.0 s).", "OM p.113", _scale(0.1, 0, "s", "{:.1f}"), CONFIRMED),
    "LFX_REV_PRE_DELAY": ParamDoc("PRE-DELAY", G_REV, "Gap between the dry sound and the reverb, 1–100 ms (factory 15 ms).", "OM p.113", _plain("ms"), CONFIRMED),
    "LFX_REV_DENSITY": ParamDoc("DENSITY", G_REV, "Density of the reverb, 0–10 (factory 5).", "OM p.113", _plain(), CONFIRMED),
    "LFX_REV_HF_DAMP": ParamDoc("HF DAMP", G_REV, "Brightness of the reverb tail: DARK, NORMAL or BRIGHT (factory NORMAL).", "OM p.113", _choice("DARK", "NORMAL", "BRIGHT"), CONFIRMED),
    "LFX_REV_TONE": ParamDoc("TONE", G_REV, "Overall tone, −12 (darker) to +12 (brighter) (factory 0).", "OM p.113", _scale(1, -12), CONFIRMED),
    "LFX_REV_LOW_CUT": ParamDoc("LOW CUT", G_REV, "Low cut of the reverb: FLAT or 40–800 Hz (factory FLAT).", "OM p.113", _low_cut, CONFIRMED),
    "LFX_REV_LEVEL": ParamDoc("LEVEL", G_REV, "Reverb volume, 0–100 (factory 50).", "OM p.113", _plain(), CONFIRMED),
    # ---- chorus / delay / doubling
    "LFX_CHO_DLY_TYPE": ParamDoc("TYPE", G_CHO, "Which of the three is active: CHORUS, DELAY or DOUBLING (only one at a time).", "OM p.114", _choice("CHORUS", "DELAY", "DOUBLING"), INFERRED),
    "LFX_CHO_PREDLY": ParamDoc("Chorus PRE-DELAY", G_CHO, "Chorus delay before the effect, 0.5–50.0 ms (factory 20.0 ms).", "OM p.114", _scale(0.5, 0, "ms", "{:.1f}"), CONFIRMED),
    "LFX_CHO_RATE": ParamDoc("Chorus RATE", G_CHO, "Chorus speed, 0–100 (factory 50).", "OM p.114", _plain(), CONFIRMED),
    "LFX_CHO_DEPTH": ParamDoc("Chorus DEPTH", G_CHO, "Chorus depth, 0–100 (factory 50).", "OM p.114", _plain(), CONFIRMED),
    "LFX_CHO_LOW_CUT": ParamDoc("Chorus LOW CUT", G_CHO, "Low cut of the chorus: FLAT or 40–800 Hz (factory FLAT).", "OM p.114", _low_cut, CONFIRMED),
    "LFX_CHO_LEVEL": ParamDoc("Chorus LEVEL", G_CHO, "Chorus volume, 0–100 (factory 50).", "OM p.114", _plain(), CONFIRMED),
    "LFX_DLY_TIME": ParamDoc("Delay TIME", G_CHO, "Delay time, 10–1000 ms (factory 500 ms). The stored number is a step whose scale the manual does not give.", "OM p.114", None, RAW),
    "LFX_DLY_FEEDBACK": ParamDoc("Delay FEEDBACK", G_CHO, "Number of repeats, 0–100 (factory 0).", "OM p.114", _plain(), CONFIRMED),
    "LFX_DLY_HF_DAMP": ParamDoc("Delay HF DAMP", G_CHO, "How fast the repeats darken, 0–100 (factory 0).", "OM p.114", _plain(), CONFIRMED),
    "LFX_DLY_REV_SEND": ParamDoc("Delay REVERB SEND", G_CHO, "Reverb applied to the delay repeats, 0–100 (factory 0).", "OM p.115", _plain(), CONFIRMED),
    "LFX_DLY_LEVEL": ParamDoc("Delay LEVEL", G_CHO, "Delay volume, 0–100 (factory 50).", "OM p.114", _plain(), CONFIRMED),
    "LFX_DBL_DLY_TIME": ParamDoc("Doubling DELAY TIME", G_CHO, "Offset of the doubled copy, 0.5–50.0 ms (factory 17.0 ms).", "OM p.115", _scale(0.5, 0, "ms", "{:.1f}"), CONFIRMED),
    "LFX_DBL_LEVEL": ParamDoc("Doubling LEVEL", G_CHO, "Volume of the doubled copy, 0–100 (factory 50).", "OM p.115", _plain(), CONFIRMED),
    # ---- inputs
    "INPUT_REC_MODE": ParamDoc("REC MODE", G_INPUT, "Recording mode: INPUT (record inputs), BOUNCE (combine tracks) or MASTERING (Mastering Tool Kit).", "OM p.285", _choice("INPUT", "BOUNCE", "MASTERING"), INFERRED),
    "INPUT_SELECT": ParamDoc("INPUT SELECT", G_INPUT, "Which INPUT SELECT button is active (GUITAR/BASS, VOCAL, SIMUL, ... ). The button order in the stored number is not documented.", "OM p.24, 280–284", None, RAW),
    "INPUT_MUTE": ParamDoc("Input mute", G_INPUT, "Input source muted (INPUT SELECT button turned off).", "OM p.24, 260", ONOFF, INFERRED),
    "INPUT_PAN": ParamDoc("Input pan", G_INPUT, "Pan of each input channel.", "BO p.46", pan100, INFERRED, "input"),
    "INPUT_CHO_DLY_SEND": ParamDoc("Input chorus/delay send", G_INPUT, "Chorus/delay send of each input channel, 0–100. Copied to the track when recorded.", "OM p.112", _plain(), INFERRED, "input"),
    "INPUT_REV_SEND": ParamDoc("Input reverb send", G_INPUT, "Reverb send of each input channel, 0–100. Copied to the track when recorded.", "OM p.112", _plain(), INFERRED, "input"),
    "INPUT_REC_BUS": ParamDoc("Input recording bus", G_INPUT, "Internal routing of each input to the recording bus.", "", None, UNDOCUMENTED, "input"),
    "INPUT_CHO_DLY_SEND_ST": ParamDoc("Stereo input chorus/delay send", G_INPUT, "Chorus/delay send for stereo inputs, 0–100.", "OM p.112", _plain(), INFERRED),
    "INPUT_REV_SEND_ST": ParamDoc("Stereo input reverb send", G_INPUT, "Reverb send for stereo inputs, 0–100.", "OM p.112", _plain(), INFERRED),
    "INPUT_PAN_ST": ParamDoc("Stereo input pan", G_INPUT, "Balance of stereo inputs.", "", pan100, INFERRED),
    "INPUT_PAN_SIMUL": ParamDoc("SIMUL input pan", G_INPUT, "Pan used when SIMUL (two inputs at once) is selected.", "OM p.283", pan100, INFERRED),
    **{f"SYS_{src}_{k}": ParamDoc(f"{name} input {lbl}", G_INPUT, f"Stored {lbl.lower()} for each input channel when the {name} input selection is used.", "", dec, st, "input")
       for src, name in (("GTR", "Guitar/bass"), ("VOCAL", "Vocal"), ("MULTI", "Multi-track"), ("SIMUL", "SIMUL"))
       for k, lbl, dec, st in (("PAN", "Pan", pan100, INFERRED), ("CHO_SEND", "Chorus/delay send", _plain(), INFERRED), ("REV_SEND", "Reverb send", _plain(), INFERRED))},
    "SYS_ST_PAN": ParamDoc("Stereo input pan", G_INPUT, "Pan of each channel for stereo inputs (hard left/right).", "", pan100, INFERRED, "input"),
    "SYS_ST_CHO_SEND": ParamDoc("Stereo input chorus/delay send", G_INPUT, "Chorus/delay send for stereo inputs.", "", _plain(), INFERRED),
    "SYS_ST_REV_SEND": ParamDoc("Stereo input reverb send", G_INPUT, "Reverb send for stereo inputs.", "", _plain(), INFERRED),
    # ---- insert effects and tools
    "SONGCMN_IFX_SW": ParamDoc("Insert effects On/Off", G_IFX, "Insert effects (guitar amp models, vocal processors, ...) switched on.", "OM p.74", ONOFF, INFERRED),
    "SONGCMN_IFX_LOCATION": ParamDoc("Insert effect location", G_IFX, "Where the insert effects are connected (an input or a track).", "OM p.82", None, RAW),
    "SONGCMN_VTB_LOCATION": ParamDoc("Vocal Tool Box location", G_IFX, "Track the Vocal Tool Box is inserted on.", "OM p.85–", None, RAW),
    "SONGCMN_MTK_LOCATION": ParamDoc("Mastering Tool Kit location", G_IFX, "Where the Mastering Tool Kit is inserted.", "", None, RAW),
    "SONGCMN_SPMDL_LOCATION": ParamDoc("Speaker Modeling location", G_IFX, "Where Speaker Modeling is inserted.", "", None, RAW),
    "VTB_SW": ParamDoc("Vocal Tool Box On/Off", G_IFX, "Vocal Tool Box (pitch correction / harmony) switched on.", "", ONOFF, INFERRED),
    "SPMODEL_SW": ParamDoc("Speaker Modeling On/Off", G_IFX, "Speaker Modeling switched on.", "", ONOFF, INFERRED),
    **{f"{p}_IFX_{k}": ParamDoc(f"{name} patch {k.replace('_', ' ').lower()}", G_IFX,
                                f"Selected {name} effect patch (group / bank / sub-bank / number). Look the patch up in the separate BR-1600CD Data List (Insert Effect Patch List).",
                                "Data List", None, RAW)
       for p, name in (("GTRIN", "guitar/bass input"), ("VOCALIN", "vocal input"), ("MULTIIN", "multi-track input"),
                       ("STEREOMIXIN", "stereo-mix input"), ("SIMIN", "SIMUL input"), ("VTB", "Vocal Tool Box"),
                       ("SPMODEL", "Speaker Modeling"), ("MTKCMN", "Mastering Tool Kit"))
       for k in ("GROUP", "BANK", "SUB_BANK", "NUM")},
    # ---- mastering tool kit
    "MTKCMN_SW": ParamDoc("Mastering Tool Kit On/Off", G_MTK, "Mastering Tool Kit switched on.", "", ONOFF, INFERRED),
    "MTKCMN_TARGET_TRACK": ParamDoc("Mastering destination", G_MTK, "Track/V-Track pair the mastering result is recorded to.", "OM p.287", _trk_vtrk, INFERRED, "list"),
    "MTKCMN_AF_IN_SW": ParamDoc("Auto fade-in On/Off", G_MTK, "Automatic fade-in during mastering.", "", ONOFF, INFERRED),
    "MTKCMN_AF_OUT_SW": ParamDoc("Auto fade-out On/Off", G_MTK, "Automatic fade-out during mastering.", "", ONOFF, INFERRED),
    "MTKCMN_AF_IN_CURVE": ParamDoc("Fade-in curve", G_MTK, "Shape of the automatic fade-in.", "", None, RAW),
    "MTKCMN_AF_OUT_CURVE": ParamDoc("Fade-out curve", G_MTK, "Shape of the automatic fade-out.", "", None, RAW),
    "MTKCMN_AF_IN_START": ParamDoc("Fade-in start", G_MTK, "Fade-in start time.", "", _time_or_unset, INFERRED),
    "MTKCMN_AF_IN_END": ParamDoc("Fade-in end", G_MTK, "Fade-in end time.", "", _time_or_unset, INFERRED),
    "MTKCMN_AF_OUT_START": ParamDoc("Fade-out start", G_MTK, "Fade-out start time.", "", _time_or_unset, INFERRED),
    "MTKCMN_AF_OUT_END": ParamDoc("Fade-out end", G_MTK, "Fade-out end time.", "", _time_or_unset, INFERRED),
    # ---- rhythm
    "RHYTHM_TEMPO": ParamDoc("Tempo", G_RHY, "Rhythm/metronome tempo, 25.0–250.0 BPM.", "BO p.32", _scale(0.1, 0, "BPM", "{:.1f}"), CONFIRMED),
    "RHYTHM_REC_TEMPO": ParamDoc("Recording tempo", G_RHY, "Tempo stored for recording.", "BO p.32", _scale(0.1, 0, "BPM", "{:.1f}"), INFERRED),
    "RHYTHM_BEAT": ParamDoc("Beat (time signature)", G_RHY, "Time signature of the rhythm pattern. Per-measure beats live in the arrangement's Beat Map; the encoding is not documented, but 19 is the value stored in every empty factory-default loop-phrase slot, so it is most likely the default 4/4.", "OM p.199", lambda v: "4/4 (likely)" if v == 19 else str(v), INFERRED),
    "RHYTHM_ARRANGE_MODE": ParamDoc("Arrangement / Pattern mode", G_RHY, "Whether the rhythm plays an arrangement or a single pattern (PROGRAMMABLE RHYTHM [ARRANGEMENT/PATTERN]).", "OM p.199", None, RAW),
    "RHYTHM_SW": ParamDoc("Rhythm parts On/Off", G_RHY, "Rhythm parts switched on (drums / bass / loop phrase).", "", ONOFF, INFERRED, "list"),
    "RHYTHM_PTN_GRP_NUM": ParamDoc("Pattern group", G_RHY, "Selected drum pattern group.", "BO p.32", None, RAW),
    "RHYTHM_PTN_NUM": ParamDoc("Pattern number", G_RHY, "Selected drum pattern.", "BO p.32", None, RAW),
    "RHYTHM_BPTN_GRP_NUM": ParamDoc("Bass pattern group", G_RHY, "Selected bass pattern group.", "", None, RAW),
    "RHYTHM_BPTN_NUM": ParamDoc("Bass pattern number", G_RHY, "Selected bass pattern.", "", None, RAW),
    "RHYTHM_LPH_GRP_NUM": ParamDoc("Loop phrase group", G_RHY, "Selected loop phrase group.", "", None, RAW),
    "RHYTHM_LPH_NUM": ParamDoc("Loop phrase number", G_RHY, "Selected loop phrase.", "", None, RAW),
    "RHYTHM_ARRANGE_EDIT_MARK": ParamDoc("Arrangement edited", G_RHY, "Arrangement has unsaved edits.", "", ONOFF, INFERRED),
    "RHYTHM_ARRANGE_GROUP": ParamDoc("Arrangement group", G_RHY, "Selected rhythm arrangement group.", "", None, RAW),
    "RHYTHM_ARRANGE_NUMBER": ParamDoc("Arrangement number", G_RHY, "Selected rhythm arrangement.", "", None, RAW),
    "RHYTHM_SYNC_SOURCE": ParamDoc("Sync Source", G_RHY, "Tempo source for the rhythm: the tempo map or a recorded Sync Track.", "OM p.198, 229", None, RAW),
    "RHYTHM_CHORD_ROOT": ParamDoc("Chord root", G_RHY, "Root note for the bass pattern.", "", None, RAW),
    "RHYTHM_CHORD_BASS": ParamDoc("Chord bass note", G_RHY, "Bass note of the chord.", "", None, RAW),
    "RHYTHM_CHORD_TYPE": ParamDoc("Chord type", G_RHY, "Chord type for the bass pattern.", "", None, RAW),
    "RHYTHM_DRUM_KIT": ParamDoc("Drum kit", G_RHY, "Selected drum kit.", "", None, RAW),
    "RHYTHM_BASS_KIT": ParamDoc("Bass tone", G_RHY, "Selected bass sound.", "", None, RAW),
    "RHYTHM_METRONOME_KIT": ParamDoc("Metronome sound", G_RHY, "Selected metronome click sound.", "", None, RAW),
    "RHYTHM_METRONOME_SW": ParamDoc("Metronome On/Off", G_RHY, "Metronome click on.", "OM p.201", ONOFF, INFERRED),
    "RHYTHM_VLINK_SW": ParamDoc("Rhythm V-LINK", G_RHY, "V-LINK control from the rhythm.", "", ONOFF, INFERRED),
    "RHYTHM_DRUMS_LEVEL": ParamDoc("Drums level", G_RHY, "Drum volume, 0–100.", "", _plain(), INFERRED),
    "RHYTHM_LOOP_LEVEL": ParamDoc("Loop phrase level", G_RHY, "Loop phrase volume, 0–100.", "", _plain(), INFERRED),
    "LPHASGN_TRACK": ParamDoc("Loop phrase track assignment", G_RHY, "Loop phrases assigned to tracks.", "", _loop_phrase, INFERRED, "list"),
    "LPHASGN_TRACK_BANK": ParamDoc("Loop phrase bank", G_RHY, "Bank of each assigned loop phrase.", "", None, RAW, "list"),
    "SONGCMN_LINE_CLICK": ParamDoc("Click to LINE OUT", G_RHY, "Metronome click is sent to the LINE OUT jacks.", "OM p.201–202", ONOFF, INFERRED),
    "SONGCMN_PHONES2_CLICK": ParamDoc("Click to PHONES 2", G_RHY, "Metronome click is sent to the PHONES 2 jack.", "OM p.201–202", ONOFF, INFERRED),
    # ---- punch / repeat
    "SONGCMN_APUNCH_SW": ParamDoc("Auto Punch In/Out", G_PUNCH, "Automatic punch-in/out recording enabled.", "OM p.43–44", ONOFF, INFERRED),
    "SONGCMN_APUNCH_IN_TIME": ParamDoc("Auto punch-in point", G_PUNCH, "Where auto punch-in starts.", "OM p.43", _time_or_unset, INFERRED),
    "SONGCMN_APUNCH_OUT_TIME": ParamDoc("Auto punch-out point", G_PUNCH, "Where auto punch-in ends.", "OM p.43", _time_or_unset, INFERRED),
    "SONGCMN_REPEAT_SW": ParamDoc("Repeat", G_PUNCH, "A–B repeat playback enabled.", "OM p.45", ONOFF, INFERRED),
    "SONGCMN_REPEAT_A_TIME": ParamDoc("Repeat start (A)", G_PUNCH, "Repeat start point.", "OM p.45", _time_or_unset, INFERRED),
    "SONGCMN_REPEAT_B_TIME": ParamDoc("Repeat end (B)", G_PUNCH, "Repeat end point.", "OM p.45", _time_or_unset, INFERRED),
    # ---- system
    "SYS_DIG_COPY_PROTECT": ParamDoc("Digital Copy Protect", G_SYS, "OFF: digital copies of a digital mixdown may be made. ON: they may not.", "OM p.262", ONOFF, INFERRED),
    "SYS_FOOT_SW_ASGN": ParamDoc("Foot Switch assignment", G_SYS, "What a connected foot switch does (e.g. play/stop or punch in/out).", "OM p.33, 42–43", None, RAW),
    "SYS_DISP_FORMAT": ParamDoc("Display format", G_SYS, "Display/screen format setting.", "", None, RAW),
    "SYS_TIME_DISP_FORMAT": ParamDoc("Time Display Format", G_SYS, "ABS (absolute time, offset added) or REL (song start shown as 00:00:00-00.00).", "OM p.228", _choice("ABS", "REL"), INFERRED),
    "SYS_TIME_OFS": ParamDoc("Time Offset", G_SYS, "Offset added to the displayed time / MTC.", "OM p.228", _plain(), INFERRED),
    "SYS_SYNC_OFS": ParamDoc("Sync offset", G_SYS, "Offset used for synchronization.", "", _plain(), INFERRED),
    "SYS_MARKER_STOP": ParamDoc("Marker Stop", G_SYS, "Playback stops automatically at markers.", "OM p.50", ONOFF, INFERRED),
    "SYS_TUNER_REF_PITCH": ParamDoc("Tuner reference pitch", G_SYS, "Built-in tuner calibration, 435–445 Hz (factory 440 Hz).", "OM p.256", _scale(1, 435, "Hz"), CONFIRMED),
    "SYS_PREVIEW_SW": ParamDoc("Preview Switch", G_SYS, "Preview function enabled for Scrub/Preview.", "OM p.55", ONOFF, INFERRED),
    "SYS_SCRUB_DIRECTION": ParamDoc("Scrub direction", G_SYS, "Scrub TO or FROM the current position.", "OM p.54–55", _choice("TO", "FROM"), INFERRED),
    "SYS_SCENE_MODE": ParamDoc("Scene Track Level", G_SYS, "Whether recalling a scene applies the stored track levels or keeps the current fader positions (FADER).", "OM p.51", None, RAW),
    "SYS_CD_MOTOR_TIME": ParamDoc("CD drive motor time", G_SYS, "Time before the CD drive motor stops.", "OM p.215", None, RAW),
    "SYS_REMAIN_DISP": ParamDoc("Remaining time display", G_SYS, "How remaining recording time is displayed.", "", None, RAW),
    "SYS_AUTO_SCENE_SW": ParamDoc("Auto Scene", G_SYS, "Scenes assigned to markers are recalled automatically during playback.", "OM p.52–53", ONOFF, INFERRED),
    "SYS_AUTO_EQ_SW": ParamDoc("Auto Scene: Track Equalizer", G_SYS, "Auto Scene may change track EQ settings.", "OM p.53", ONOFF, INFERRED),
    "SYS_AUTO_EFFECT_SW": ParamDoc("Auto Scene: Effects", G_SYS, "Auto Scene may change effect patches.", "OM p.53", ONOFF, INFERRED),
    # ---- MIDI / sync
    "SYS_DEVICE_ID": ParamDoc("Device ID", G_MIDI, "MIDI System Exclusive device ID (stored 10H–1FH, shown as 17–32).", "OM p.289", lambda v: str(v + 1), INFERRED),
    "SYS_SYNC_GEN": ParamDoc("Sync Generator", G_MIDI, "Sync signal sent from MIDI OUT: OFF, MTC or MIDI CLOCK.", "OM p.226", _choice("OFF", "MTC", "MIDI CLOCK"), INFERRED),
    "SYS_SYNC_SRC": ParamDoc("Sync source", G_MIDI, "Source the BR-1600CD synchronizes to.", "OM p.229", None, RAW),
    "SYS_MTC_TYPE": ParamDoc("MTC Type", G_MIDI, "MIDI Time Code frame rate: 30, 29N, 29D, 25 or 24 fps.", "OM p.227", _choice("30", "29N", "29D", "25", "24"), INFERRED),
    "SYS_MMC_MODE": ParamDoc("MMC Mode", G_MIDI, "MIDI Machine Control: OFF or MASTER.", "OM p.231", _choice("OFF", "MASTER"), INFERRED),
    "SYS_RHYHM_OUT_CH": ParamDoc("Rhythm MIDI channel", G_MIDI, "MIDI channel for the drum part.", "OM p.234", _midi_ch, INFERRED),
    "SYS_BASS_OUT_CH": ParamDoc("Bass MIDI channel", G_MIDI, "MIDI channel for the bass part.", "OM p.234", _midi_ch, INFERRED),
    "SYS_TRK_CH": ParamDoc("MIDI Fader channels", G_MIDI, "MIDI channel that controls each track's volume (MIDI Fader). Stereo pairs share a channel.", "OM p.232–233", _midi_ch, INFERRED, "track"),
    "SYS_MASTER_CH": ParamDoc("Master fader MIDI channel", G_MIDI, "MIDI channel for the master fader.", "OM p.233", _midi_ch, INFERRED),
    "SYS_RHY_FADER_CH": ParamDoc("Rhythm fader MIDI channel", G_MIDI, "MIDI channel for the rhythm volume.", "OM p.233", _midi_ch, INFERRED),
    "SYS_EXP_PEDAL_CH": ParamDoc("Expression pedal MIDI channel", G_MIDI, "MIDI channel for expression pedal messages.", "OM p.233", _midi_ch, INFERRED),
    "SYS_MIDI_FADER_SW": ParamDoc("MIDI Fader", G_MIDI, "Track volumes can be controlled via MIDI.", "OM p.232", ONOFF, INFERRED),
    "SYS_IFX_PC_SW": ParamDoc("Effect Program Change", G_MIDI, "Effect patches can be switched via MIDI Program Change.", "OM p.235–237", ONOFF, INFERRED),
    "SYS_IFX_PC_CH": ParamDoc("Effect Program Change channel", G_MIDI, "MIDI channel for effect Program Change.", "OM p.235–237", _midi_ch, INFERRED),
    # ---- V-LINK
    **{n: ParamDoc(n.replace("SYS_VLINK_", "V-LINK ").replace("_", " ").title(), G_VLINK, "V-LINK video control setting.", "", None, RAW, "list")
       for n in ("SYS_VLINK_ASSIGN_TRK", "SYS_VLINK_ASSIGN_KNOB", "SYS_VLINK_CLIP_CH", "SYS_VLINK_COLOR_CH", "SYS_VLINK_VFX_CTRL_ASSIGN")},
}


def describe(name: str) -> ParamDoc | None:
    return DOCS.get(name)


def display(doc: ParamDoc | None, values: list, tracks: set[int] | None = None) -> str:
    """Render stored values the way the BR-1600CD shows them.

    For per-track parameters, `tracks` (1-based numbers) limits the output to those tracks.
    """
    if not values:
        return ""
    if isinstance(values[0], str):
        return values[0]
    dec = doc.decode if doc and doc.decode else (lambda v: str(v))
    if len(values) == 1:
        return dec(values[0])
    if doc and doc.per == "track" and len(values) == 16:
        shown = [(i + 1, v) for i, v in enumerate(values) if tracks is None or i + 1 in tracks]
        if shown and all(dec(v) == dec(shown[0][1]) for _, v in shown):
            return f"all: {dec(shown[0][1])}"
        return ", ".join(f"{n}: {dec(v)}" for n, v in shown)
    if doc and doc.per == "input":
        return ", ".join(f"{i + 1}: {dec(v)}" for i, v in enumerate(values))
    return ", ".join(dec(v) for v in values)
