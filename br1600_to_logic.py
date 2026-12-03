#!/usr/bin/env python3
"""BR-1600CD -> Logic Pro converter.

Reads a BR-1600CD song folder and writes everything into a NEW output folder:
  <name>.fcpxml                 import in Logic Pro via File > Import > Final Cut Pro XML
  <name> Media/                 every WAV the project uses (converted from .VR8/.001, or
                                copied from WAVs you already made)
  <name> - BR-1600 manifest.md  song/mixer settings to apply in Logic (+ .json)
  <name> - import report.txt    clip-by-clip placement
The BR-1600 folder is only read, never written. A second tab is a batch VR8 -> WAV converter.

Run with no arguments for the GUI, or:
  python3 br1600_to_logic.py --cli SONG_DIR [OUT_DIR] [--wavs DIR] [--name NAME]
        [--include-unused] [--active-only] [--manifest-only]
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

import br1600
from br1600.arrange import ticks_to_seconds

OUTPUT_NOTE = ("Tip: folders can be dragged from Finder onto any folder field. Everything is written to a new output folder: the .fcpxml, a “<name> Media” folder with all WAVs, "
               "the manifest and a report. The BR-1600 folder is only read, never changed.")


def run_manifest(song_dir: Path, wav_dir: Path | None, out_dir: Path, name: str, recursive: bool = True, log=print):
    br1600.check_output_dir(out_dir, song_dir)
    p = br1600.plan(song_dir, wav_dir, False, recursive)
    md, js = br1600.write_manifest(p, out_dir, name)
    log(f"Manifest: {md}")
    log(f"Manifest (JSON): {js}")
    return md


def run_export(song_dir: Path, wav_dir: Path | None, out_dir: Path, name: str, include_unused: bool = False,
               recursive: bool = True, log=print, active_only: bool = False, progress=None):
    br1600.check_output_dir(out_dir, song_dir, wav_dir)
    p = br1600.plan(song_dir, wav_dir, include_unused, recursive, active_only)
    log(f"Parsed {len(p.events.pool)} takes, {len(p.events.playlists)} playlists -> {sum(1 for t in p.tracks if t.clips)} tracks")

    def prog(msg, frac):
        if msg:
            log(msg)
        if progress:
            progress(frac)

    res = br1600.export_fcpxml(p.tracks, p.wav_index, out_dir, name, p.raw_sources, prog)
    report = out_dir / f"{name} - import report.txt"
    br1600.write_report(p, res, report)
    log(f"Wrote {res.fcpxml_path} ({res.tracks_written} tracks, {res.clips_written} clips)")
    log(f"Media: {res.media_dir} ({len(res.converted)} converted from the BR-1600, {len(res.copied)} copied from existing WAVs)")
    if res.missing:
        log(f"WARNING: no audio found for {len(res.missing)} file(s): " + ", ".join(res.missing))
    for w in p.wav_warnings + res.warnings:
        log(f"WARNING: {w}")
    log(f"Report: {report}")
    # the manifest always describes the whole song, independent of the export options
    run_manifest(song_dir, wav_dir, out_dir, name, recursive, log)
    return res


# ------------------------------------------------------------------------ GUI


def run_gui() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    from br1600.converter_tab import ConverterTab
    from br1600.inspector_tab import InspectorTab
    from br1600.dnd import dnd_available, enable_drop, make_root

    root = make_root()
    root.title(f"BR-1600CD → Logic Pro {br1600.__version__}")
    root.geometry("940x780")
    root.minsize(760, 600)

    song_var = tk.StringVar()
    wav_var = tk.StringVar()
    out_var = tk.StringVar()
    name_var = tk.StringVar()
    recursive_var = tk.BooleanVar(value=True)
    unused_var = tk.BooleanVar(value=False)
    active_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="Choose the BR-1600CD song folder (the one containing EVENTLST.BR2).")
    state: dict = {"plan": None, "auto_out": ""}

    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True)
    frm = ttk.Frame(tabs, padding=12)
    tabs.add(frm, text="Logic project")
    tabs.add(ConverterTab(tabs), text="Convert audio")
    inspector = InspectorTab(tabs)
    tabs.add(inspector, text="Inspect files")
    frm.columnconfigure(1, weight=1)

    def log(msg: str) -> None:
        log_box.configure(state="normal")
        log_box.insert("end", msg + "\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    def browse(var: tk.StringVar, title: str, after=None, mustexist=True):
        def _do():
            start = var.get() or song_var.get() or str(Path.home())
            while start and not Path(start).exists():
                start = str(Path(start).parent)
            d = filedialog.askdirectory(title=title, initialdir=start, mustexist=mustexist)
            if d:
                var.set(d)
                if after:
                    after()
        return _do

    def set_default_output():
        """Suggest '<song> - Logic Export' next to the song folder unless the user picked their own."""
        sel, name = song_combo.get(), name_var.get().strip()
        if not sel or not name:
            return
        if not out_var.get() or out_var.get() == state["auto_out"]:
            state["auto_out"] = str(br1600.default_output_dir(Path(sel), name))
            out_var.set(state["auto_out"])

    def on_song_chosen():
        folder = Path(song_var.get())
        songs = br1600.find_song_folders(folder)
        song_combo["values"] = [str(s) for s in songs]
        if not songs:
            song_combo.set("")
            br_list.delete(0, "end")
            status_var.set(f"No EVENTLST.BR2 found in {folder} or its sub-folders.")
            return
        song_combo.set(str(songs[0]))
        if len(songs) > 1:
            status_var.set(f"Found {len(songs)} songs - pick one from the list.")
        on_song_selected()

    def on_song_selected(*_):
        sel = song_combo.get()
        if not sel:
            return
        sdir = Path(sel)
        br_list.delete(0, "end")
        for fname, desc in br1600.list_br_files(sdir):
            br_list.insert("end", f"{fname:<24} {desc}")
        name_var.set(br1600.read_song_settings(sdir).name or sdir.name)
        inspector.set_folder(str(sdir))
        set_default_output()
        scan()

    # --- rows
    ttk.Label(frm, text="BR-1600 folder:").grid(row=0, column=0, sticky="w")
    song_entry = ttk.Entry(frm, textvariable=song_var)
    song_entry.grid(row=0, column=1, sticky="ew", padx=6)
    ttk.Button(frm, text="Browse BR2…", command=browse(song_var, "Select BR-1600CD song (or backup) folder", on_song_chosen)).grid(row=0, column=2)

    ttk.Label(frm, text="Song:").grid(row=1, column=0, sticky="w")
    song_combo = ttk.Combobox(frm, state="readonly")
    song_combo.grid(row=1, column=1, columnspan=2, sticky="ew", padx=6, pady=2)
    song_combo.bind("<<ComboboxSelected>>", on_song_selected)

    ttk.Label(frm, text="BR-1600 files:").grid(row=2, column=0, sticky="nw")
    br_list = tk.Listbox(frm, height=5, font=("Menlo", 11))
    br_list.grid(row=2, column=1, columnspan=2, sticky="ew", padx=6, pady=2)

    ttk.Label(frm, text="Existing WAVs:").grid(row=3, column=0, sticky="w")
    wav_entry = ttk.Entry(frm, textvariable=wav_var)
    wav_entry.grid(row=3, column=1, sticky="ew", padx=6)
    ttk.Button(frm, text="Browse WAVs…", command=browse(wav_var, "Optional: folder with WAVs you already converted", lambda: scan())).grid(row=3, column=2)
    wav_opts = ttk.Frame(frm)
    wav_opts.grid(row=4, column=1, columnspan=2, sticky="w", padx=6)
    ttk.Checkbutton(wav_opts, text="Search sub-folders", variable=recursive_var, command=lambda: scan()).pack(side="left")
    ttk.Label(wav_opts, text="  Optional. Without it, WAVs are converted straight from the .VR8 / .001 files.",
              foreground="gray").pack(side="left")

    ttk.Label(frm, text="Project name:").grid(row=5, column=0, sticky="w")
    name_entry = ttk.Entry(frm, textvariable=name_var)
    name_entry.grid(row=5, column=1, sticky="ew", padx=6, pady=2)
    name_entry.bind("<FocusOut>", lambda _e: set_default_output())

    ttk.Label(frm, text="Output folder:").grid(row=6, column=0, sticky="w")
    out_entry = ttk.Entry(frm, textvariable=out_var)
    out_entry.grid(row=6, column=1, sticky="ew", padx=6)
    ttk.Button(frm, text="Browse…", command=browse(out_var, "Choose or create a NEW output folder", mustexist=False)).grid(row=6, column=2)
    ttk.Label(frm, text=OUTPUT_NOTE, foreground="gray", wraplength=720, justify="left").grid(
        row=7, column=1, columnspan=2, sticky="w", padx=6, pady=(0, 4))

    enable_drop(song_entry, song_var, on_song_chosen)
    enable_drop(wav_entry, wav_var, lambda: scan())
    enable_drop(out_entry, out_var)
    for entry, var, after in ((song_entry, song_var, on_song_chosen), (wav_entry, wav_var, lambda: scan())):
        entry.bind("<Return>", lambda _e, a=after: a())  # typed or pasted paths
    if dnd_available(root):
        status_var.set("Drag the BR-1600 song folder from Finder onto the first field, or use Browse BR2….")

    opts = ttk.Frame(frm)
    opts.grid(row=8, column=1, columnspan=2, sticky="w", padx=6, pady=4)
    ttk.Checkbutton(opts, text="Only the V-track each track plays on the BR-1600 (skip alt V-tracks)", variable=active_var, command=lambda: scan()).pack(anchor="w")
    ttk.Checkbutton(opts, text="Also add unused takes (recorded over / removed) on extra tracks", variable=unused_var, command=lambda: scan()).pack(anchor="w")

    # --- preview
    cols = ("clips", "audio", "missing")
    tree = ttk.Treeview(frm, columns=cols, show="tree headings", height=11)
    tree.heading("#0", text="Track")
    tree.heading("clips", text="Clips")
    tree.heading("audio", text="Audio source")
    tree.heading("missing", text="Missing")
    tree.column("#0", width=330)
    tree.column("clips", width=60, anchor="center")
    tree.column("audio", width=200, anchor="center")
    tree.column("missing", width=70, anchor="center")
    tree.grid(row=9, column=0, columnspan=3, sticky="nsew", pady=(6, 0))
    frm.rowconfigure(9, weight=1)

    btns = ttk.Frame(frm)
    btns.grid(row=10, column=0, columnspan=3, sticky="ew", pady=6)
    ttk.Label(btns, textvariable=status_var).pack(side="left")
    gen_btn = ttk.Button(btns, text="Generate Logic project", command=lambda: generate())
    gen_btn.pack(side="right")
    ttk.Button(btns, text="Write manifest only", command=lambda: manifest()).pack(side="right", padx=6)
    ttk.Button(btns, text="Rescan", command=lambda: scan()).pack(side="right")

    progress_bar = ttk.Progressbar(frm, mode="determinate", maximum=1.0)
    progress_bar.grid(row=11, column=0, columnspan=3, sticky="ew")

    log_box = tk.Text(frm, height=7, state="disabled", font=("Menlo", 11))
    log_box.grid(row=12, column=0, columnspan=3, sticky="nsew", pady=(6, 0))

    def wav_dir() -> Path | None:
        return Path(wav_var.get()) if wav_var.get().strip() else None

    def scan():
        tree.delete(*tree.get_children())
        state["plan"] = None
        sel = song_combo.get()
        if not sel:
            return
        try:
            p = br1600.plan(Path(sel), wav_dir(), unused_var.get(), recursive_var.get(), active_var.get())
        except Exception as e:  # show any parse error in the UI
            status_var.set(f"Error: {e}")
            return
        state["plan"] = p
        missing_all = set(p.missing_stems())
        for t in p.tracks:
            if not t.clips:
                continue
            stems = {c.event.file_stem.upper() for c in t.clips}
            missing = stems & missing_all
            node = tree.insert("", "end", text=t.name, values=(len(t.clips), "", len(missing) or ""))
            for c in t.clips:
                stem = c.event.file_stem.upper()
                if stem in p.wav_index:
                    src, miss = f"copy {p.wav_index[stem].name}", ""
                elif stem in p.raw_sources:
                    src, miss = f"convert {p.raw_sources[stem].name}", ""
                else:
                    src, miss = "", "✗"
                tree.insert(node, "end",
                            text=f"{c.event.file_stem}  @ {ticks_to_seconds(c.start):.2f}s – {ticks_to_seconds(c.end):.2f}s",
                            values=("", src, miss))
        n_tracks = sum(1 for t in p.tracks if t.clips)
        msg = f"{len(p.events.pool)} takes, {len(p.events.playlists)} playlists → {n_tracks} tracks."
        if missing_all:
            msg += f" {len(missing_all)} audio file(s) missing."
        status_var.set(msg)

    def validated_output() -> tuple[Path, str] | None:
        p = state["plan"]
        out, name = out_var.get().strip(), name_var.get().strip()
        if p is None or not out or not name:
            messagebox.showwarning("Missing info", "Select a song, a project name and an output folder first.")
            return None
        try:
            br1600.check_output_dir(Path(out), p.song_dir, wav_dir())
        except ValueError as e:
            messagebox.showerror("Choose another output folder", str(e))
            return None
        return Path(out), name

    def manifest():
        v = validated_output()
        if v is None:
            return
        try:
            md = run_manifest(state["plan"].song_dir, wav_dir(), v[0], v[1], recursive_var.get(), log=log)
            status_var.set(f"Manifest written: {md.name}")
        except Exception as e:
            log(f"ERROR: {e}")
            messagebox.showerror("Manifest failed", str(e))

    def generate():
        v = validated_output()
        if v is None:
            return
        out, name = v
        p = state["plan"]
        missing = p.missing_stems()
        if missing and not messagebox.askyesno(
            "Missing audio",
            f"No audio was found for {len(missing)} file(s): {', '.join(missing[:5])}{'…' if len(missing) > 5 else ''}\n"
            "Clips for those files will be left out. Continue?",
        ):
            return
        if out.exists() and any(out.iterdir()) and not messagebox.askyesno(
            "Output folder not empty",
            f"{out}\nalready contains files. Files with the same names will be replaced. Continue?",
        ):
            return
        gen_btn.state(["disabled"])

        def work():
            try:
                res = run_export(p.song_dir, wav_dir(), out, name, unused_var.get(), recursive_var.get(),
                                 log=lambda m: root.after(0, log, m), active_only=active_var.get(),
                                 progress=lambda f: root.after(0, progress_bar.configure, {"value": f}))
                root.after(0, lambda: status_var.set(f"Done → {out}. In Logic: File ▸ Import ▸ Final Cut Pro XML…"))
            except Exception as e:
                root.after(0, lambda e=e: (log(f"ERROR: {e}"), messagebox.showerror("Export failed", str(e))))
            finally:
                root.after(0, lambda: gen_btn.state(["!disabled"]))

        threading.Thread(target=work, daemon=True).start()

    root.mainloop()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"%(prog)s {br1600.__version__}")
    ap.add_argument("--cli", nargs="+", metavar="DIR", help="SONG_DIR [OUT_DIR]; OUT_DIR defaults to '<name> - Logic Export' beside the song folder")
    ap.add_argument("--wavs", help="optional folder with WAVs you already converted")
    ap.add_argument("--name", help="project name (default: song name stored on the BR-1600)")
    ap.add_argument("--include-unused", action="store_true", help="also add takes that are not in the device playlists")
    ap.add_argument("--active-only", action="store_true", help="only the V-track each track plays on the device")
    ap.add_argument("--manifest-only", action="store_true", help="only write the song manifest (.md + .json)")
    args = ap.parse_args(argv)
    if not args.cli:
        run_gui()
        return 0
    if len(args.cli) > 2:
        ap.error("--cli takes SONG_DIR [OUT_DIR]")
    song = Path(args.cli[0]).expanduser()
    name = args.name or br1600.read_song_settings(song).name or song.resolve().name
    out = Path(args.cli[1]).expanduser() if len(args.cli) == 2 else br1600.default_output_dir(song, name)
    wavs = Path(args.wavs).expanduser() if args.wavs else None
    if args.manifest_only:
        run_manifest(song, wavs, out, name)
    else:
        run_export(song, wavs, out, name, args.include_unused, active_only=args.active_only)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
