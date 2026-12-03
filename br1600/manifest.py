"""Human-readable manifest of everything recoverable from a BR-1600CD song folder."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .arrange import read_wav_info, ticks_to_seconds
from .eventlist import KNOWN_BR_FILES
from .paramdocs import DOCS, GROUP_ORDER, STATUS_HELP, display
from .songdata import (
    bformat_is_empty,
    bformat_kind,
    is_tformat,
    marker_count,
    pan_text,
    pan_to_logic,
)

STEREO_PAIRS = {8: "9/10", 9: "9/10", 10: "11/12", 11: "11/12", 12: "13/14", 13: "13/14", 14: "15/16", 15: "15/16"}


def _db(raw: int, centre: int = 20) -> str:
    v = raw - centre
    return "0" if v == 0 else f"{v:+d}"


def _secs(s: float) -> str:
    m, sec = divmod(s, 60)
    return f"{int(m)}:{sec:06.3f}"


def _audio_checks(plan) -> list[dict]:
    """Per needed audio file: where it comes from, how long it is, and whether it is long enough."""
    need: dict[str, float] = {}
    users: dict[str, set[str]] = {}
    for t in plan.tracks:
        for c in t.clips:
            stem = c.event.file_stem.upper()
            need[stem] = max(need.get(stem, 0.0), ticks_to_seconds(c.source_offset + c.duration))
            users.setdefault(stem, set()).add(t.name)
    rows = []
    for stem in sorted(need):
        row = {"file": stem, "needed_s": round(need[stem], 3), "used_by": sorted(users[stem])}
        wav = plan.wav_index.get(stem)
        raw = plan.raw_sources.get(stem)
        if wav is not None:
            info = read_wav_info(wav)
            row.update(source=str(wav), kind="wav", length_s=round(info.seconds, 3) if info else None)
        elif raw is not None:
            row.update(source=str(raw), kind=f"raw {raw.suffix} (converted on export)",
                       length_s=round(raw.stat().st_size / 2 / 44100, 3))
        else:
            row.update(source=None, kind="missing", length_s=None)
        if row["length_s"] is not None and row["length_s"] + 0.01 < row["needed_s"]:
            row["short_by_s"] = round(row["needed_s"] - row["length_s"], 3)
        rows.append(row)
    return rows


def _file_rows(plan) -> list[dict]:
    rows = []
    on_disk = {p.name.upper(): p for p in plan.song_dir.iterdir() if p.is_file()}
    for name in sorted(on_disk):
        p = on_disk[name]
        if not name.endswith(".BR2"):
            continue
        kind = "text (TFORMAT)" if is_tformat(p) else (f"binary ({bformat_kind(p)})" if bformat_kind(p) else "binary")
        status = "decoded" if name in ("EVENTLST.BR2", "FILEINFO.BR2", "SONGINFO.BR2", "SONGPRM.BR2", "SONGSYS.BR2") else "not decoded"
        if name == "SCENE.BR2" and bformat_is_empty(p):
            status = "empty - no scenes saved"
        if name == "MARKER.BR2":
            n = marker_count(p)
            status = "empty - no markers" if n == 0 else "markers present - layout not decoded yet"
        rows.append({"file": p.name, "size": p.stat().st_size, "device_size": plan.fileinfo.get(name),
                     "format": kind, "contents": KNOWN_BR_FILES.get(name, "unknown"), "status": status})
    return rows


def build_manifest(plan, project_name: str) -> dict:
    s = plan.settings
    with_audio = {k: len(v) for k, v in plan.events.playlists.items()}
    tracks = []
    for ts in s.tracks:
        vts = []
        for v, nm in enumerate(ts.vtrack_names):
            clips = with_audio.get((ts.track, v), 0)
            if nm or clips:
                vts.append({"vtrack": v + 1, "name": nm, "clips": clips, "plays": v == ts.active_vtrack})
        d = asdict(ts)
        d.pop("vtrack_names")
        d.update(number=ts.number, active_vtrack=ts.active_vtrack + 1, vtracks=vts,
                 stereo_pair=STEREO_PAIRS.get(ts.track), pan_text=pan_text(ts.pan), pan_logic=pan_to_logic(ts.pan),
                 has_audio=any(x["clips"] for x in vts))
        tracks.append(d)

    on_disk = {p.name.upper() for p in plan.song_dir.iterdir() if p.is_file()}
    listed_missing = sorted(n for n in plan.fileinfo if n.upper() not in on_disk)
    size_mismatch = sorted(
        n for n, size in plan.fileinfo.items()
        if n.upper() in on_disk and (plan.song_dir / n).exists() and (plan.song_dir / n).stat().st_size != size
        and not n.upper().endswith(".BR2")
    )
    raw_params = {
        f: {f"{k}[{i}]" if i else k: v for k, idxs in p.items() for i, v in idxs.items()}
        for f, p in s.params.items()
    }
    in_use = {t["number"] for t in tracks if t["has_audio"]}
    explained = []
    for fname, params in s.params.items():
        for name, idxs in params.items():
            if name.startswith("VTRACK_NAME"):
                continue  # decoded into the V-track list
            doc = DOCS.get(name)
            values = idxs.get(0, next(iter(idxs.values())))
            explained.append({
                "file": fname, "parameter": name,
                "label": doc.label if doc else name, "group": doc.group if doc else "Other",
                "value": display(doc, values, in_use or None), "stored": values,
                "meaning": doc.meaning if doc else "", "manual": doc.ref if doc else "",
                "status": doc.status if doc else "undocumented",
            })
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "song_folder": str(plan.song_dir),
        "project_name": project_name,
        "song_name": s.name,
        "tempo_bpm": s.tempo_bpm,
        "beat_raw": s.beat_raw,
        "master_track": None if s.master_track is None else {"track": s.master_track[0] + 1, "vtrack": s.master_track[1] + 1},
        "takes_in_pool": len(plan.events.pool),
        "playlists": len(plan.events.playlists),
        "tracks": tracks,
        "loop_effects": {k: v for k, v in raw_params.get("SONGPRM.BR2", {}).items() if k.startswith("LFX_")},
        "audio": _audio_checks(plan),
        "files": _file_rows(plan),
        "device_files_missing_from_folder": listed_missing,
        "device_size_mismatch": size_mismatch,
        "settings_explained": explained,
        "raw_params": raw_params,
    }


def render_markdown(m: dict) -> str:
    L: list[str] = []
    add = L.append
    title = m["song_name"] or m["project_name"]
    add(f"# BR-1600CD song manifest: {title}")
    add("")
    add(f"Generated {m['generated']} from `{m['song_folder']}`.")
    add("")
    add("## Summary")
    add("")
    add(f"- **Song name:** {m['song_name'] or '(none)'}")
    add(f"- **Tempo:** {m['tempo_bpm']:g} BPM" if m["tempo_bpm"] else "- **Tempo:** not stored")
    add(f"- **Time signature:** stored as {m['beat_raw']}; the BR-1600CD manuals do not document this encoding, and per-measure beats live in the rhythm arrangement's Beat Map (Owner's Manual p.199)")
    if m["master_track"]:
        add(f"- **Mastering / bounce target:** Track {m['master_track']['track']:02d} V{m['master_track']['vtrack']:02d}")
    add(f"- **Takes:** {m['takes_in_pool']} in the take pool, {m['playlists']} track/V-track playlists with audio")
    files = {f["file"].upper(): f for f in m["files"]}
    add(f"- **Markers:** {files.get('MARKER.BR2', {}).get('status', 'no MARKER.BR2')}")
    add(f"- **Scenes:** {files.get('SCENE.BR2', {}).get('status', 'no SCENE.BR2')}")
    add("- **Fader levels:** not stored. The BR-1600CD's faders are physical, so their positions are only saved inside scenes.")
    add("")

    add("## Applying this in Logic Pro")
    add("")
    if m["tempo_bpm"]:
        add(f"1. Set the project tempo to **{m['tempo_bpm']:g} BPM** (and the time signature you used) before importing, so the bar grid lines up with anything recorded to the BR-1600 metronome or rhythm track.")
    else:
        add("1. Set the project tempo you recorded at before importing.")
    add("2. Import the `.fcpxml` with **File ▸ Import ▸ Final Cut Pro XML…**. Track names include the V-track name from the BR-1600.")
    add("3. Tracks ending in **(alt)** are V-tracks the BR-1600 was *not* playing. Mute or hide them, or use them as alternate takes.")
    add("4. Apply the **Pan** column using the Logic value (the BR-1600 shows pan as L100…0…R100; Logic's pan knob runs −64…+63). Apply **Mute**.")
    add("5. EQ: insert a **Channel EQ** and set the low, mid and high band gains from the EQ columns (the BR-1600 EQ runs −20…+20 dB). The BR-1600 frequency settings are stored as steps the manual does not list, so set the frequencies by ear within the ranges given under *Settings explained*.")
    add("6. Sends: create one reverb bus and one chorus/delay bus. The BR-1600 send levels run 0–100; use them as relative amounts. The *Loop effects* section describes the reverb and delay to recreate on those buses.")
    add("7. Tracks 9/10, 11/12, 13/14 and 15/16 are the BR-1600's stereo pairs, hard-panned L/R. Keep them panned, or stack them in a Track Stack.")
    add("")

    add("## Track mixer")
    add("")
    add("| Track | Plays | Name | Pan (BR-1600 → Logic) | Mute | EQ low / mid / high dB | Rev send | Cho/Dly send | Comp |")
    add("|---|---|---|---|---|---|---|---|---|")
    empty = []
    for t in m["tracks"]:
        if not t["has_audio"] and not any(v["name"] for v in t["vtracks"]):
            empty.append(str(t["number"]))
            continue
        name = next((v["name"] for v in t["vtracks"] if v["plays"]), "") or "—"
        eq = f"{_db(t['eq_low_gain'])} / {_db(t['eq_mid_gain'])} / {_db(t['eq_high_gain'])}" if t["eq_on"] else "off"
        pair = f" ({t['stereo_pair']})" if t["stereo_pair"] else ""
        add(f"| {t['number']:02d}{pair} | V{t['active_vtrack']:02d} | {name} | {t['pan_text']} → {t['pan_logic']:+d} | "
            f"{'yes' if t['muted'] else ''} | {eq} | {t['rev_send']} | {t['cho_dly_send']} | {'on' if t['dyn_on'] else 'off'} |")
    if empty:
        add("")
        add(f"Tracks with no audio and no names: {', '.join(empty)}.")
    add("")
    add("EQ gains are the BR-1600's −20…+20 dB values (Owner's Manual p.111). Send levels are 0–100 (Basic Operation p.50–51).")
    add("")

    add("## V-tracks")
    add("")
    for t in m["tracks"]:
        if not t["vtracks"]:
            continue
        parts = []
        for v in t["vtracks"]:
            bits = [f"V{v['vtrack']:02d}"]
            if v["name"]:
                bits.append(f"“{v['name']}”")
            bits.append(f"{v['clips']} clip{'s' if v['clips'] != 1 else ''}")
            if v["plays"]:
                bits.append("**plays**")
            parts.append(" ".join(bits))
        add(f"- **Track {t['number']:02d}:** " + "; ".join(parts))
    add("")

    add("## Compressor")
    add("")
    add("The BR-1600CD has up to 8 track compressors (Owner's Manual p.109–110). Threshold runs −48…0 dB, attack and release 0–100 (smaller = faster). Ratio and output level are stored as steps the manual does not list.")
    add("")
    add("| Track | On | Threshold | Ratio (step) | Attack | Release | Knee | Level (step) | In practice |")
    add("|---|---|---|---|---|---|---|---|---|")
    knees = ("SOFT", "MEDIUM", "HARD")
    for t in m["tracks"]:
        if t["has_audio"]:
            thr = t["dyn_threshold"] - 48
            practice = ("off" if not t["dyn_on"] else
                        "no effect (threshold 0 dB, nothing reaches it)" if thr == 0 else "compressing")
            knee = knees[t["dyn_knee"]] if 0 <= t["dyn_knee"] < 3 else "?"
            add(f"| {t['number']:02d} | {'on' if t['dyn_on'] else 'off'} | {thr} dB | {t['dyn_ratio']} | "
                f"{t['dyn_attack']} | {t['dyn_release']} | {knee} | {t['dyn_level']} | {practice} |")
    add("")

    add("## Loop effects")
    add("")
    add("One reverb and one chorus/delay/doubling processor are shared by all tracks; the sends in the mixer table feed them (Owner's Manual p.112–115).")
    add("")
    by_param = {e["parameter"]: e for e in m["settings_explained"]}
    def val(n):
        return by_param[n]["value"] if n in by_param else "?"
    if "LFX_REV_TYPE" in by_param:
        add(f"- **Reverb:** {val('LFX_REV_TYPE')}, time {val('LFX_REV_TIME')}, pre-delay {val('LFX_REV_PRE_DELAY')}, "
            f"density {val('LFX_REV_DENSITY')}, HF damp {val('LFX_REV_HF_DAMP')}, tone {val('LFX_REV_TONE')}, "
            f"low cut {val('LFX_REV_LOW_CUT')}, level {val('LFX_REV_LEVEL')}. "
            f"In Logic: a {val('LFX_REV_TYPE').lower()} preset in ChromaVerb or Space Designer with the same decay time and pre-delay.")
    if "LFX_CHO_DLY_TYPE" in by_param:
        t = val("LFX_CHO_DLY_TYPE")
        add(f"- **Chorus/delay type:** {t} (inferred from the stored number; see *Settings explained*).")
        add(f"  - Chorus settings: pre-delay {val('LFX_CHO_PREDLY')}, rate {val('LFX_CHO_RATE')}, depth {val('LFX_CHO_DEPTH')}, "
            f"low cut {val('LFX_CHO_LOW_CUT')}, level {val('LFX_CHO_LEVEL')}.")
        add(f"  - Delay settings: time stored as step {val('LFX_DLY_TIME')} (factory default is 500 ms), feedback {val('LFX_DLY_FEEDBACK')}, "
            f"HF damp {val('LFX_DLY_HF_DAMP')}, reverb send {val('LFX_DLY_REV_SEND')}, level {val('LFX_DLY_LEVEL')}.")
        add(f"  - Doubling settings: delay time {val('LFX_DBL_DLY_TIME')}, level {val('LFX_DBL_LEVEL')}.")
    add("")

    add("## Audio files")
    add("")
    problems = [a for a in m["audio"] if a["kind"] != "wav" or a.get("short_by_s")]
    if not problems:
        add("Every clip's audio file was found as a WAV and is long enough.")
    for a in problems:
        line = f"- **{a['file']}** ({', '.join(a['used_by'])}): "
        if a["kind"] == "missing":
            line += "no WAV and no raw device file found; its clips are left out."
        else:
            line += f"source is {a['kind']} `{Path(a['source']).name}`."
        if a.get("short_by_s"):
            line += (f" The file holds {_secs(a['length_s'])} but the arrangement needs {_secs(a['needed_s'])}, so the last "
                     f"{a['short_by_s']:.1f} s is missing on the device too and the clip is shortened.")
        add(line)
    if m["device_files_missing_from_folder"]:
        add(f"- Listed in FILEINFO.BR2 but not in the folder: {', '.join(m['device_files_missing_from_folder'])}")
    if m["device_size_mismatch"]:
        add(f"- Size differs from FILEINFO.BR2: {', '.join(m['device_size_mismatch'])}")
    add("")

    add("## Song folder files")
    add("")
    add("| File | Format | Size | Contents | Status |")
    add("|---|---|---|---|---|")
    for f in m["files"]:
        add(f"| {f['file']} | {f['format']} | {f['size']:,} | {f['contents']} | {f['status']} |")
    add("")

    add("## Settings explained")
    add("")
    add("Every stored setting, translated into the name and value the BR-1600CD shows, with what it does and where the manuals describe it. "
        "*OM* = BR-1600CD Owner's Manual, *BO* = BR-1600CD Basic Operation. Per-track values are listed only for tracks that contain audio.")
    add("")
    add("How far each translation can be trusted:")
    add("")
    for st, help_ in STATUS_HELP.items():
        add(f"- **{st}:** {help_}")
    groups: dict[str, list] = {}
    for e in m["settings_explained"]:
        groups.setdefault(e["group"], []).append(e)
    for g in GROUP_ORDER + sorted(set(groups) - set(GROUP_ORDER)):
        if g not in groups:
            continue
        add("")
        add(f"### {g}")
        add("")
        add("| Setting on the BR-1600CD | Value | What it does | Manual | Status |")
        add("|---|---|---|---|---|")
        for e in groups[g]:
            value = e["value"].replace("|", "/")
            add(f"| {e['label']} | {value} | {e['meaning']} | {e['manual']} | {e['status']} |")
    add("")

    add("## Raw parameters")
    add("")
    add("Every parameter in the text-format files exactly as stored (hex values shown in decimal), for reference. V-track names are decoded above, so `VTRACK_NAME_*` is omitted.")
    for fname, params in m["raw_params"].items():
        add("")
        add(f"### {fname}")
        add("")
        add("```")
        for k, v in params.items():
            if k.startswith("VTRACK_NAME"):
                continue
            add(f"{k} = {' '.join(str(x) for x in v)}")
        add("```")
    add("")
    return "\n".join(L)


def write_manifest(plan, out_dir: Path, project_name: str) -> tuple[Path, Path]:
    m = build_manifest(plan, project_name)
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"{project_name} - BR-1600 manifest.md"
    js = out_dir / f"{project_name} - BR-1600 manifest.json"
    md.write_text(render_markdown(m), encoding="utf-8")
    js.write_text(json.dumps(m, indent=2), encoding="utf-8")
    return md, js
