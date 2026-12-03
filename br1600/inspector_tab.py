"""'Inspect files' tab: review what each BR-1600CD song file contains.

Left: the song's .BR2 files. Right: Decode shows the file's data as tables, then a
plain-language explanation and a verdict on whether it is worth using in Logic Pro.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .dnd import enable_drop
from .fileinspect import Inspection, inspect_file, list_song_files, to_markdown


class InspectorTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=12)
        self.folder_var = tk.StringVar()
        self.current: Inspection | None = None
        self.paths: dict[str, Path] = {}
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        ttk.Label(self, text="BR-1600 song folder:").grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(self, textvariable=self.folder_var)
        entry.grid(row=0, column=1, sticky="ew", padx=6)
        entry.bind("<Return>", lambda _e: self.load())
        ttk.Button(self, text="Browse…", command=self.browse).grid(row=0, column=2)
        enable_drop(entry, self.folder_var, self.load)
        ttk.Label(self, text="Select a file on the left and press Decode to see what it contains and whether it is worth "
                             "carrying into Logic Pro. Files are only read.", foreground="gray").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(2, 6))

        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.grid(row=2, column=0, columnspan=3, sticky="nsew")

        # ---- left: file list
        left = ttk.Frame(panes)
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.files = ttk.Treeview(left, columns=("contents", "size", "verdict"), show="tree headings", selectmode="browse")
        self.files.heading("#0", text="File")
        self.files.heading("contents", text="Contents")
        self.files.heading("size", text="Size")
        self.files.heading("verdict", text="Worth using in Logic")
        self.files.column("#0", width=120, stretch=False)
        self.files.column("contents", width=210)
        self.files.column("size", width=70, anchor="e", stretch=False)
        self.files.column("verdict", width=150)
        self.files.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.files.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.files.configure(yscrollcommand=sb.set)
        self.files.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.files.bind("<Double-1>", lambda _e: self.decode())
        ttk.Button(left, text="Decode all and save report…", command=self.save_all).grid(row=1, column=0, sticky="w", pady=(6, 0))
        panes.add(left, weight=1)

        # ---- right: decode output
        right = ttk.Frame(panes)
        right.columnconfigure(1, weight=1)
        right.rowconfigure(1, weight=1)
        bar = ttk.Frame(right)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.decode_btn = ttk.Button(bar, text="Decode", command=self.decode, state="disabled")
        self.decode_btn.pack(side="left")
        self.save_btn = ttk.Button(bar, text="Save findings…", command=self.save_one, state="disabled")
        self.save_btn.pack(side="left", padx=6)
        self.verdict_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.verdict_var, font=("TkDefaultFont", 12, "bold")).pack(side="left", padx=8)

        out = ttk.PanedWindow(right, orient="vertical")
        out.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(6, 0))

        data = ttk.LabelFrame(out, text="Data", padding=6)
        data.columnconfigure(1, weight=1)
        data.rowconfigure(1, weight=1)
        ttk.Label(data, text="Table:").grid(row=0, column=0, sticky="w")
        self.table_combo = ttk.Combobox(data, state="readonly")
        self.table_combo.grid(row=0, column=1, sticky="ew", padx=6)
        self.table_combo.bind("<<ComboboxSelected>>", lambda _e: self._show_table())
        self.table = ttk.Treeview(data, show="headings")
        self.table.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(4, 0))
        tsy = ttk.Scrollbar(data, orient="vertical", command=self.table.yview)
        tsy.grid(row=1, column=2, sticky="ns", pady=(4, 0))
        tsx = ttk.Scrollbar(data, orient="horizontal", command=self.table.xview)
        tsx.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.table.configure(yscrollcommand=tsy.set, xscrollcommand=tsx.set)
        out.add(data, weight=3)

        meaning = ttk.LabelFrame(out, text="What it means", padding=6)
        meaning.columnconfigure(0, weight=1)
        meaning.rowconfigure(0, weight=1)
        self.text = tk.Text(meaning, wrap="word", height=10, state="disabled", font=("TkDefaultFont", 12))
        self.text.grid(row=0, column=0, sticky="nsew")
        msy = ttk.Scrollbar(meaning, orient="vertical", command=self.text.yview)
        msy.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=msy.set)
        out.add(meaning, weight=2)
        panes.add(right, weight=2)

    # ---- folder handling

    def set_folder(self, folder: str) -> None:
        """Called by the project tab when a song is chosen; doesn't override a folder picked here."""
        if not self.folder_var.get():
            self.folder_var.set(folder)
            self.load()

    def browse(self):
        d = filedialog.askdirectory(parent=self, title="Select a BR-1600CD song folder",
                                    initialdir=self.folder_var.get() or str(Path.home()), mustexist=True)
        if d:
            self.folder_var.set(d)
            self.load()

    def load(self):
        self.files.delete(*self.files.get_children())
        self.paths.clear()
        self._clear_output()
        folder = Path(self.folder_var.get().strip()).expanduser()
        if not folder.is_dir():
            return
        rows = list_song_files(folder)
        if not rows:
            messagebox.showinfo("No BR-1600 files", f"No .BR2 files found in\n{folder}", parent=self)
            return
        for path, desc in rows:
            iid = self.files.insert("", "end", text=path.name, values=(desc, f"{path.stat().st_size:,}", ""))
            self.paths[iid] = path

    # ---- decoding

    def _on_select(self):
        self.decode_btn.state(["!disabled"] if self.files.selection() else ["disabled"])
        self._clear_output()

    def _clear_output(self):
        self.current = None
        self.save_btn.state(["disabled"])
        self.verdict_var.set("")
        self.table_combo.set("")
        self.table_combo["values"] = []
        self.table.delete(*self.table.get_children())
        self.table["columns"] = ()
        self._set_text("")

    def decode(self):
        sel = self.files.selection()
        if not sel:
            return
        path = self.paths[sel[0]]
        try:
            insp = inspect_file(path)
        except Exception as e:  # keep the app usable whatever the file holds
            messagebox.showerror("Decode failed", f"{path.name}: {e}", parent=self)
            return
        self.current = insp
        self.files.set(sel[0], "verdict", insp.verdict)
        self.verdict_var.set(f"{insp.file}: {insp.verdict}")
        titles = [f"{t.title} ({len(t.rows)})" for t in insp.tables]
        self.table_combo["values"] = titles
        if titles:
            # open on the most informative table rather than the file-layout overview
            self.table_combo.current(len(titles) - 1 if len(titles) > 1 and insp.tables[0].title == "File layout" else 0)
        self._show_table()
        lines = [f"Format: {insp.format}", f"Worth using in Logic: {insp.verdict}", ""]
        for ln in insp.summary:
            lines.append(ln)
            if ln and not ln.startswith("  •") and not ln.endswith(":"):
                lines.append("")
        self._set_text("\n".join(lines))
        self.save_btn.state(["!disabled"])

    def _show_table(self):
        self.table.delete(*self.table.get_children())
        if not self.current or self.table_combo.current() < 0:
            return
        t = self.current.tables[self.table_combo.current()]
        cols = [f"c{i}" for i in range(len(t.columns))]
        self.table["columns"] = cols
        for c, title in zip(cols, t.columns):
            longest = max([len(title)] + [len(r[cols.index(c)]) for r in t.rows[:300]])
            self.table.heading(c, text=title, anchor="w")
            self.table.column(c, width=max(50, min(420, longest * 8)), stretch=False, anchor="w")
        for r in t.rows:
            self.table.insert("", "end", values=r)

    def _set_text(self, s: str):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", s)
        self.text.configure(state="disabled")

    # ---- saving

    def save_one(self):
        if not self.current:
            return
        dst = filedialog.asksaveasfilename(parent=self, title="Save findings", defaultextension=".md",
                                           initialfile=f"{Path(self.current.file).stem} findings.md",
                                           filetypes=[("Markdown", "*.md"), ("Text", "*.txt")])
        if dst:
            Path(dst).write_text(to_markdown(self.current), encoding="utf-8")

    def save_all(self):
        if not self.paths:
            return
        folder = Path(self.folder_var.get())
        dst = filedialog.asksaveasfilename(parent=self, title="Save report for all files", defaultextension=".md",
                                           initialfile=f"{folder.name} - BR-1600 file review.md",
                                           filetypes=[("Markdown", "*.md")])
        if not dst:
            return
        parts = [f"# BR-1600CD file review: {folder.name}", "", "| File | Contents | Worth using in Logic |", "|---|---|---|"]
        docs = []
        for iid, path in self.paths.items():
            try:
                insp = inspect_file(path)
            except Exception as e:
                parts.append(f"| {path.name} | decode failed: {e} | |")
                continue
            self.files.set(iid, "verdict", insp.verdict)
            parts.append(f"| {path.name} | {self.files.set(iid, 'contents')} | {insp.verdict} |")
            docs.append(to_markdown(insp, level=2))
        Path(dst).write_text("\n".join(parts) + "\n\n" + "\n".join(docs), encoding="utf-8")
        messagebox.showinfo("Report saved", dst, parent=self)
