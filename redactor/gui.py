"""Tkinter desktop GUI for the redactor.

Tkinter ships with CPython, so the GUI adds no third-party dependency and
packages cleanly into a standalone executable.  Redaction runs on a worker
thread; progress is marshalled back to the Tk main loop through a queue.

Optional drag-and-drop is enabled automatically when ``tkinterdnd2`` is present.
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path

from .config import CustomPattern, RedactionConfig
from .detectors import REGISTRY, all_categories, default_categories
from .report import RedactionReport

APP_TITLE = "Redactor — offline PI redaction"


def _try_dnd_root():
    """Return a DnD-capable Tk root if tkinterdnd2 is available, else None."""
    try:
        from tkinterdnd2 import TkinterDnD

        return TkinterDnD.Tk()
    except Exception:
        return None


class RedactorApp:
    def __init__(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk

        root = _try_dnd_root()
        self._dnd = root is not None
        self.root = root or tk.Tk()
        self.root.title(APP_TITLE)
        self.root.geometry("980x780")
        self.root.minsize(900, 660)

        self.inputs: list[Path] = []
        self.msg_queue: "queue.Queue" = queue.Queue()
        self.worker: threading.Thread | None = None

        self._build_widgets()
        self._poll_queue()

    # -- UI construction ---------------------------------------------------
    def _build_widgets(self) -> None:
        tk, ttk = self.tk, self.ttk
        pad = {"padx": 8, "pady": 4}

        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=0)
        main.rowconfigure(1, weight=1)

        # Header
        header = ttk.Label(
            main,
            text="Add documents, choose what to hide, and redact — everything runs "
                 "locally on your computer.",
            wraplength=780,
        )
        header.grid(row=0, column=0, columnspan=2, sticky="w", **pad)

        # File list
        list_frame = ttk.LabelFrame(main, text="Files, folders & .zip archives")
        list_frame.grid(row=1, column=0, sticky="nsew", **pad)
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)

        self.listbox = tk.Listbox(list_frame, selectmode="extended")
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.listbox.config(yscrollcommand=scroll.set)

        if self._dnd:
            try:
                from tkinterdnd2 import DND_FILES

                self.listbox.drop_target_register(DND_FILES)
                self.listbox.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                self._dnd = False

        btns = ttk.Frame(list_frame)
        btns.grid(row=1, column=0, columnspan=2, sticky="w", padx=4, pady=4)
        ttk.Button(btns, text="Add files…", command=self._add_files).pack(side="left", padx=2)
        ttk.Button(btns, text="Add folder…", command=self._add_folder).pack(side="left", padx=2)
        ttk.Button(btns, text="Remove", command=self._remove_selected).pack(side="left", padx=2)
        ttk.Button(btns, text="Clear", command=self._clear).pack(side="left", padx=2)

        # Options panel
        opts = ttk.Frame(main)
        opts.grid(row=1, column=1, sticky="nsew", **pad)

        cat_frame = ttk.LabelFrame(opts, text="Redact these")
        cat_frame.pack(fill="x", pady=4)
        self.cat_vars: dict[str, "tk.BooleanVar"] = {}
        defaults = set(default_categories())
        for i, name in enumerate(all_categories()):
            var = tk.BooleanVar(value=name in defaults)
            self.cat_vars[name] = var
            ttk.Checkbutton(cat_frame, text=REGISTRY[name].label, variable=var).grid(
                row=i // 2, column=i % 2, sticky="w", padx=(0, 6)
            )

        style_frame = ttk.LabelFrame(opts, text="Style & options")
        style_frame.pack(fill="x", pady=4)
        self.mode_var = tk.StringVar(value="box")
        ttk.Radiobutton(style_frame, text="Black box", variable=self.mode_var, value="box").pack(anchor="w")
        ttk.Radiobutton(style_frame, text="Blur / pixelate (images)", variable=self.mode_var, value="blur").pack(anchor="w")

        self.keep_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(style_frame, text="Keep last 4 digits", variable=self.keep_var).pack(anchor="w")
        self.aggr_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(style_frame, text="Aggressive account detection", variable=self.aggr_var).pack(anchor="w")
        self.meta_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(style_frame, text="Strip document metadata", variable=self.meta_var).pack(anchor="w")

        ocr_row = ttk.Frame(style_frame)
        ocr_row.pack(fill="x", pady=2)
        ttk.Label(ocr_row, text="OCR:").pack(side="left")
        self.ocr_var = tk.StringVar(value="auto")
        ttk.Combobox(ocr_row, textvariable=self.ocr_var, values=["auto", "always", "never"],
                     width=8, state="readonly").pack(side="left", padx=4)

        # Custom pattern (full-width row so it never gets clipped)
        custom_frame = ttk.LabelFrame(main, text="Custom pattern (optional)")
        custom_frame.grid(row=3, column=0, columnspan=2, sticky="ew", **pad)
        custom_frame.columnconfigure(1, weight=0)
        custom_frame.columnconfigure(3, weight=1)
        self.custom_name = tk.StringVar()
        self.custom_regex = tk.StringVar()
        ttk.Label(custom_frame, text="Label:").grid(row=0, column=0, padx=4, pady=4)
        ttk.Entry(custom_frame, textvariable=self.custom_name, width=16).grid(row=0, column=1, padx=4)
        ttk.Label(custom_frame, text="Regex:").grid(row=0, column=2, padx=4)
        ttk.Entry(custom_frame, textvariable=self.custom_regex).grid(row=0, column=3, sticky="ew", padx=4)

        # Names the app can't know about, such as a client's business
        hide_frame = ttk.LabelFrame(
            main, text="Always hide these names or words (optional, separate with commas)")
        hide_frame.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)
        hide_frame.columnconfigure(0, weight=1)
        self.hide_var = tk.StringVar()
        ttk.Entry(hide_frame, textvariable=self.hide_var).grid(row=0, column=0, sticky="ew", padx=4, pady=4)

        # Output
        out_frame = ttk.LabelFrame(main, text="Output folder (blank = beside each input)")
        out_frame.grid(row=4, column=0, columnspan=2, sticky="ew", **pad)
        out_frame.columnconfigure(0, weight=1)
        self.out_var = tk.StringVar()
        ttk.Entry(out_frame, textvariable=self.out_var).grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        ttk.Button(out_frame, text="Choose…", command=self._choose_output).grid(row=0, column=1, padx=4)

        # Action row
        action = ttk.Frame(main)
        action.grid(row=5, column=0, columnspan=2, sticky="ew", **pad)
        action.columnconfigure(1, weight=1)
        self.run_btn = ttk.Button(action, text="Redact", command=self._start)
        self.run_btn.grid(row=0, column=0, padx=4)
        self.progress = ttk.Progressbar(action, mode="determinate")
        self.progress.grid(row=0, column=1, sticky="ew", padx=4)
        self.open_btn = ttk.Button(action, text="Open output", command=self._open_output, state="disabled")
        self.open_btn.grid(row=0, column=2, padx=4)

        # Log
        log_frame = ttk.LabelFrame(main, text="Log")
        log_frame.grid(row=6, column=0, columnspan=2, sticky="nsew", **pad)
        main.rowconfigure(6, weight=1)
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=8, wrap="word", state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log.config(yscrollcommand=log_scroll.set)

        self._last_output_dir: Path | None = None

    # -- file list handlers -----------------------------------------------
    def _add_paths(self, paths) -> None:
        for p in paths:
            path = Path(p)
            if path.exists() and path not in self.inputs:
                self.inputs.append(path)
                self.listbox.insert("end", str(path))

    def _add_files(self) -> None:
        from tkinter import filedialog

        files = filedialog.askopenfilenames(title="Select documents")
        self._add_paths(files)

    def _add_folder(self) -> None:
        from tkinter import filedialog

        folder = filedialog.askdirectory(title="Select a folder")
        if folder:
            self._add_paths([folder])

    def _on_drop(self, event) -> None:
        # tkinterdnd2 returns a brace/space separated list.
        paths = self.root.tk.splitlist(event.data)
        self._add_paths(paths)

    def _remove_selected(self) -> None:
        for idx in reversed(self.listbox.curselection()):
            self.listbox.delete(idx)
            del self.inputs[idx]

    def _clear(self) -> None:
        self.listbox.delete(0, "end")
        self.inputs.clear()

    def _choose_output(self) -> None:
        from tkinter import filedialog

        folder = filedialog.askdirectory(title="Choose output folder")
        if folder:
            self.out_var.set(folder)

    # -- run ---------------------------------------------------------------
    def _build_config(self) -> RedactionConfig:
        cats = [n for n, v in self.cat_vars.items() if v.get()]
        custom = []
        if self.custom_name.get().strip() and self.custom_regex.get().strip():
            custom.append(CustomPattern(self.custom_name.get().strip(), self.custom_regex.get().strip()))
        return RedactionConfig(
            categories=cats,
            keep_last4=self.keep_var.get(),
            aggressive_accounts=self.aggr_var.get(),
            mode=self.mode_var.get(),
            ocr_mode=self.ocr_var.get(),
            strip_metadata=self.meta_var.get(),
            custom_patterns=custom,
            words=[w.strip() for w in self.hide_var.get().split(",") if w.strip()],
        )

    def _start(self) -> None:
        from tkinter import messagebox

        if self.worker and self.worker.is_alive():
            return
        if not self.inputs:
            messagebox.showinfo(APP_TITLE, "Add some files or folders first.")
            return
        config = self._build_config()
        if not (config.categories or config.custom_patterns or config.words):
            messagebox.showinfo(APP_TITLE, "Select at least one thing to redact.")
            return
        bad = config.invalid_custom_patterns()
        if bad:
            messagebox.showerror(APP_TITLE, "Invalid custom regex.")
            return

        out_dir = Path(self.out_var.get()) if self.out_var.get().strip() else None
        self._last_output_dir = out_dir
        self.run_btn.config(state="disabled")
        self.open_btn.config(state="disabled")
        self.progress.config(value=0, maximum=100)
        self._log_clear()
        self._log("Starting…")

        inputs = list(self.inputs)
        self.worker = threading.Thread(
            target=self._run_worker, args=(inputs, out_dir, config), daemon=True
        )
        self.worker.start()

    def _run_worker(self, inputs, out_dir, config) -> None:
        from .pipeline import redact_inputs

        def progress(done: int, total: int, name: str) -> None:
            self.msg_queue.put(("progress", (done, total, name)))

        try:
            report = redact_inputs(inputs, out_dir, config, progress=progress)
            self.msg_queue.put(("done", report))
        except Exception as exc:  # noqa: BLE001
            self.msg_queue.put(("error", str(exc)))

    # -- queue pump --------------------------------------------------------
    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "progress":
                    done, total, name = payload
                    self.progress.config(maximum=max(total, 1), value=done)
                    self._log(f"[{done}/{total}] {name}")
                elif kind == "done":
                    self._on_done(payload)
                elif kind == "error":
                    self._log(f"ERROR: {payload}")
                    self.run_btn.config(state="normal")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _on_done(self, report: RedactionReport) -> None:
        self._log("")
        self._log(report.text_summary())
        self.run_btn.config(state="normal")
        if self._resolved_output_exists(report):
            self.open_btn.config(state="normal")

    def _resolved_output_exists(self, report: RedactionReport) -> bool:
        return any(f.output for f in report.files if f.ok)

    def _open_output(self) -> None:
        import subprocess
        import sys

        target = self._last_output_dir
        if target is None and self.inputs:
            # Outputs were written beside each input; open the first input's folder.
            first = self.inputs[0]
            target = first if first.is_dir() else first.parent
        target = str(target or Path.cwd())
        try:
            if sys.platform.startswith("darwin"):
                subprocess.run(["open", target], check=False)
            elif sys.platform.startswith("win"):
                import os

                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.run(["xdg-open", target], check=False)
        except Exception:
            pass

    # -- logging -----------------------------------------------------------
    def _log(self, text: str) -> None:
        self.log.config(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _log_clear(self) -> None:
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    try:
        app = RedactorApp()
    except Exception as exc:  # pragma: no cover - e.g. no display available
        print(f"Could not start the GUI: {exc}")
        print("Tip: use the command line instead, e.g.  redactor mydoc.pdf")
        return 1
    app.run()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
