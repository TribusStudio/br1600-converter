"""'Convert audio' tab: batch BR-1600 raw audio (.VR8 / TK??????.001 ...) -> WAV.

Ported from the standalone br1600_wav_converter app so one app covers everything.
WAV files go into a separate output folder (default: '<source folder> - WAV' beside
the source), keeping any sub-folder structure. The source files are only read.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .dnd import enable_drop
from .audio import convert_raw, find_raw_audio_files, is_raw_audio, wav_path_for

TITLE = "BR-1600 audio → WAV"


class ConverterTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=16)
        self.events: queue.Queue = queue.Queue()
        self.last_dir = str(Path.home())
        self.busy = False
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text="BR-1600 audio file or folder to convert (.VR8, and raw takes such as TK024E00.001). "
                             "Browse, or drag it here from Finder:").grid(
            row=0, column=0, columnspan=3, sticky="w")
        self.path_var = tk.StringVar()
        self.path_var.trace_add("write", lambda *_: self._update_buttons())
        self.entry = ttk.Entry(self, textvariable=self.path_var)
        self.entry.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.file_btn = ttk.Button(self, text="File…", command=self.browse_file)
        self.file_btn.grid(row=1, column=1, padx=(8, 0), pady=(4, 0))
        self.folder_btn = ttk.Button(self, text="Folder…", command=self.browse_folder)
        self.folder_btn.grid(row=1, column=2, padx=(4, 0), pady=(4, 0))

        self.recursive_var = tk.BooleanVar(value=False)
        self.recursive_chk = ttk.Checkbutton(self, text="Include subfolders (when converting a folder)",
                                             variable=self.recursive_var)
        self.recursive_chk.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))

        ttk.Label(self, text="Save WAVs to (a new folder):").grid(row=3, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.out_var = tk.StringVar()
        self.out_var.trace_add("write", lambda *_: self._update_buttons())
        self.out_entry = ttk.Entry(self, textvariable=self.out_var)
        self.out_entry.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        self.out_btn = ttk.Button(self, text="Browse…", command=self.browse_out)
        self.out_btn.grid(row=4, column=1, padx=(8, 0), pady=(4, 0))
        ttk.Label(self, text="WAVs (16-bit mono PCM, 44.1 kHz) are written to this folder, keeping sub-folders. "
                             "The source files are only read, never changed.",
                  foreground="gray", wraplength=640, justify="left").grid(row=5, column=0, columnspan=3, sticky="w")

        self.progress = ttk.Progressbar(self, mode="determinate", maximum=1.0)
        self.progress.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self.status_var = tk.StringVar(value="Choose a file or a folder.")
        ttk.Label(self, textvariable=self.status_var, foreground="gray").grid(
            row=7, column=0, columnspan=3, sticky="w", pady=(4, 0))

        self.convert_btn = ttk.Button(self, text="Convert", command=self.convert, default="active")
        self.convert_btn.grid(row=8, column=2, sticky="e", pady=(16, 0))

        enable_drop(self.entry, self.path_var, lambda: self._set_path(self.path_var.get(), str(self._source_root())),
                    folders_only=False)
        enable_drop(self.out_entry, self.out_var)

        self._update_buttons()
        self.after(100, self._poll_events)

    # --- UI actions

    def browse_file(self):
        path = filedialog.askopenfilename(
            parent=self, title="Select a BR-1600 audio file", initialdir=self.last_dir,
            filetypes=[("BR-1600 audio", "*.VR8 *.vr8 *.0* *.1* *.2* *.3* *.4* *.5* *.6* *.7* *.8* *.9*"),
                       ("All files", "*")])
        if path:
            self._set_path(path, str(Path(path).parent))

    def browse_folder(self):
        path = filedialog.askdirectory(parent=self, title="Select a folder containing BR-1600 audio",
                                       initialdir=self.last_dir, mustexist=True)
        if path:
            self._set_path(path, path)

    def browse_out(self):
        start = self.out_var.get() or self.last_dir
        while start and not Path(start).exists():
            start = str(Path(start).parent)
        path = filedialog.askdirectory(parent=self, title="Choose or create a folder for the WAV files",
                                       initialdir=start, mustexist=False)
        if path:
            self.out_var.set(path)

    def _source_root(self) -> Path:
        target = Path(self.path_var.get().strip())
        return target if target.is_dir() else target.parent

    def _set_path(self, path, last_dir):
        self.path_var.set(path)
        root = self._source_root()
        self.out_var.set(str(root.parent / f"{root.name} - WAV"))
        self.last_dir = last_dir
        self.status_var.set("Ready to convert.")
        self.progress["value"] = 0

    def convert(self):
        if self.busy:
            return
        target = Path(self.path_var.get().strip())
        if not str(target):
            return
        if target.is_dir():
            sources = find_raw_audio_files(target, self.recursive_var.get())
            if not sources:
                where = "this folder or its subfolders" if self.recursive_var.get() else "this folder"
                messagebox.showinfo(TITLE, f"No BR-1600 audio files found in {where}:\n{target}", parent=self)
                return
        elif target.is_file():
            if not is_raw_audio(target) and not messagebox.askyesno(
                    TITLE, "This doesn't look like BR-1600 audio (.VR8 or TK??????.001).\nConvert it anyway?",
                    parent=self):
                return
            sources = [target]
        else:
            messagebox.showerror(TITLE, f"File or folder not found:\n{target}", parent=self)
            return

        out_text = self.out_var.get().strip()
        if not out_text:
            return
        out_root = Path(out_text).expanduser()
        src_root = self._source_root()
        if out_root.resolve().is_relative_to(src_root.resolve()):
            messagebox.showerror(TITLE, f"Choose an output folder outside\n{src_root}\n\n"
                                        "The source files are only read, never written.", parent=self)
            return
        jobs = [(src, wav_path_for(src, out_root / src.parent.relative_to(src_root))) for src in sources]
        existing = [dst for _, dst in jobs if dst.exists()]
        skipped = 0
        if existing:
            if len(jobs) == 1:
                if not messagebox.askyesno(TITLE, f"{existing[0].name} already exists.\nOverwrite it?", parent=self):
                    return
            else:
                answer = messagebox.askyesnocancel(
                    TITLE, f"{len(existing)} of {len(jobs)} WAV files already exist.\n\n"
                           "Yes: overwrite them\nNo: skip them and convert the rest\nCancel: stop", parent=self)
                if answer is None:
                    return
                if answer is False:
                    jobs = [(s, d) for s, d in jobs if not d.exists()]
                    skipped = len(existing)
                    if not jobs:
                        messagebox.showinfo(TITLE, "Nothing to convert - all WAV files already exist.", parent=self)
                        return

        self._set_busy(True)
        self.progress["value"] = 0
        threading.Thread(target=self._worker, args=(jobs, skipped), daemon=True).start()

    # --- background work

    def _worker(self, jobs, skipped):
        sizes = [src.stat().st_size for src, _ in jobs]
        total = sum(sizes) or 1
        before = 0
        saved, failed = [], []
        for i, ((src, dst), size) in enumerate(zip(jobs, sizes), start=1):
            self.events.put(("status", f"Converting {i} of {len(jobs)}: {src.name}"))
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                convert_raw(src, dst, progress=lambda n, b=before: self.events.put(("progress", (b + n) / total)))
            except Exception as exc:  # keep going; report failures at the end
                failed.append((src, str(exc)))
            else:
                saved.append(dst)
            before += size
            self.events.put(("progress", before / total))
        self.events.put(("done", (saved, failed, skipped)))

    def _poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress":
                    self.progress["value"] = value
                elif kind == "status":
                    self.status_var.set(value)
                elif kind == "done":
                    self._finish(*value)
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _finish(self, saved, failed, skipped):
        self._set_busy(False)
        if not failed:
            msg = (f"Conversion successful!\n\nSaved:\n{saved[0]}" if len(saved) == 1
                   else f"Conversion successful!\n\nConverted {len(saved)} files.")
            if skipped:
                msg += f"\nSkipped {skipped} existing WAV file{'s' if skipped != 1 else ''}."
            messagebox.showinfo(TITLE, msg, parent=self)
        else:
            lines = "\n".join(f"• {src.name}: {err}" for src, err in failed[:10])
            if len(failed) > 10:
                lines += f"\n…and {len(failed) - 10} more"
            messagebox.showerror(TITLE, f"Converted {len(saved)} file{'s' if len(saved) != 1 else ''}, "
                                        f"{len(failed)} failed:\n\n{lines}", parent=self)
        self.path_var.set("")
        self.out_var.set("")
        self.progress["value"] = 0
        self.status_var.set("Choose another file or folder.")

    def _set_busy(self, busy):
        self.busy = busy
        for w in (self.file_btn, self.folder_btn, self.entry, self.recursive_chk, self.out_entry, self.out_btn):
            w.state(["disabled"] if busy else ["!disabled"])
        self._update_buttons()

    def _update_buttons(self):
        ready = bool(self.path_var.get().strip()) and bool(self.out_var.get().strip()) and not self.busy
        self.convert_btn.state(["!disabled"] if ready else ["disabled"])
