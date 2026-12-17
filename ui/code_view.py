"""Source-code viewer with line numbers, Python syntax highlighting and search.

Shows the *actual* file contents read from disk — never a fabricated snippet.
Highlighting uses the standard-library :mod:`tokenize` module, the same
tokenizer Python itself uses.
"""

from __future__ import annotations

import builtins
import io
import keyword
import os
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
import tokenize
from pathlib import Path
from tkinter import ttk
from typing import Optional

from config import PROJECT_ROOT
from ui.components import Tooltip, make_read_only, wheel_units
from ui.theme import Theme, blend

BUILTIN_NAMES = set(dir(builtins))


def open_in_os(path: Path) -> bool:
    """Open a project file with the operating system's default application."""
    path = Path(path).resolve()
    if PROJECT_ROOT not in path.parents and path != PROJECT_ROOT:
        return False  # never open files outside the project
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except OSError:
        return False


class CodeView(ttk.Frame):
    """Read-only code viewer."""

    def __init__(self, parent: tk.Misc, theme: Theme, toolbar: bool = True, height: int = 24) -> None:
        super().__init__(parent, style="CardFlat.TFrame")
        self.theme = theme
        p = theme.p
        self.font = tkfont.Font(family=theme.mono_family, size=theme.fonts["mono"].cget("size"))
        self.path: Optional[Path] = None
        self.source = ""
        self.first_line = 1
        self.function_range: Optional[tuple[str, int, int]] = None
        self._matches: list[str] = []
        self._match_index = -1
        self.status = tk.StringVar(value="")
        if toolbar:
            bar = ttk.Frame(self, style="CardFlat.TFrame", padding=(0, 0, 0, theme.pad(1)))
            bar.pack(fill="x")
            self.search_var = tk.StringVar()
            entry = ttk.Entry(bar, textvariable=self.search_var, width=22)
            entry.pack(side="left")
            entry.bind("<Return>", lambda e: self.find(1))
            Tooltip(entry, theme, "Search in this file (Enter = next match)")
            ttk.Button(bar, text="Find ↓", style="Ghost.TButton", command=lambda: self.find(1)).pack(side="left", padx=(4, 0))
            ttk.Button(bar, text="↑", style="Ghost.TButton", command=lambda: self.find(-1)).pack(side="left")
            ttk.Label(bar, textvariable=self.status, style="Card.Caption.TLabel").pack(side="left", padx=8)
            ttk.Button(bar, text="Open in OS", style="Ghost.TButton", command=self.open_external).pack(side="right")
            ttk.Button(bar, text="Copy function", style="Ghost.TButton", command=self.copy_function).pack(side="right")
            ttk.Button(bar, text="Copy all", style="Ghost.TButton", command=self.copy_all).pack(side="right")
            ttk.Button(bar, text="A+", style="Ghost.TButton", width=3, command=lambda: self.zoom(1)).pack(side="right")
            ttk.Button(bar, text="A−", style="Ghost.TButton", width=3, command=lambda: self.zoom(-1)).pack(side="right")
        body = ttk.Frame(self, style="CardFlat.TFrame")
        body.pack(fill="both", expand=True)
        self.gutter = tk.Text(body, width=5, bg=p.code_bg, fg=p.text3, relief="flat", bd=0, highlightthickness=0,
                              font=self.font, padx=6, pady=theme.pad(1), takefocus=0, cursor="arrow", height=height)
        self.text = tk.Text(body, wrap="none", bg=p.code_bg, fg=p.code_text, relief="flat", bd=0, highlightthickness=0,
                            font=self.font, padx=theme.pad(1.5), pady=theme.pad(1), insertbackground=p.text,
                            selectbackground=p.selection, height=height, undo=False, tabs=("4c",))
        vbar = ttk.Scrollbar(body, orient="vertical", command=self._yview)
        hbar = ttk.Scrollbar(body, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=lambda a, b: (vbar.set(a, b), self.gutter.yview_moveto(a)),
                            xscrollcommand=hbar.set)
        self.gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        vbar.grid(row=0, column=2, sticky="ns")
        hbar.grid(row=1, column=1, sticky="ew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        make_read_only(self.text)
        make_read_only(self.gutter)
        t = self.text
        t.tag_configure("keyword", foreground=p.syn_keyword)
        t.tag_configure("string", foreground=p.syn_string)
        t.tag_configure("comment", foreground=p.syn_comment)
        t.tag_configure("number", foreground=p.syn_number)
        t.tag_configure("builtin", foreground=p.syn_builtin)
        t.tag_configure("defname", foreground=p.syn_def)
        t.tag_configure("decorator", foreground=p.syn_decorator)
        t.tag_configure("self", foreground=p.text2)
        t.tag_configure("focus", background=blend(p.blue, p.code_bg, 0.12))
        t.tag_configure("match", background=blend(p.amber, p.code_bg, 0.35))
        t.tag_raise("sel")
        for widget in (self.text, self.gutter):
            widget.bind("<MouseWheel>", self._wheel)
            widget.bind("<Button-4>", self._wheel)
            widget.bind("<Button-5>", self._wheel)

    def _yview(self, *args) -> None:
        self.text.yview(*args)
        self.gutter.yview(*args)

    def _wheel(self, event: tk.Event) -> str:
        delta = wheel_units(event)  # macOS / Windows / X11, Tk 8.6 and Tk 9 (which reports multiples of 120)
        if not delta:
            return "break"
        self.text.yview_scroll(delta, "units")
        self.gutter.yview_moveto(self.text.yview()[0])
        return "break"

    # ---------------------------------------------------------------- content
    def load(self, source: str, path: Optional[Path] = None, first_line: int = 1) -> None:
        """Show ``source`` (with optional file path for 'Open in OS')."""
        self.source, self.path, self.first_line = source, path, first_line
        self.function_range = None
        for widget in (self.text, self.gutter):
            widget.delete("1.0", "end")
        self.text.insert("1.0", source)
        lines = source.count("\n") + 1
        self.gutter.insert("1.0", "\n".join(str(first_line + i) for i in range(lines)))
        self.gutter.tag_configure("right", justify="right")
        self.gutter.tag_add("right", "1.0", "end")
        self._highlight(source)
        self.text.yview_moveto(0)
        self.gutter.yview_moveto(0)
        self.status.set(f"{lines} lines" + (f" · {path.name}" if path else ""))

    def load_file(self, path: Path) -> None:
        try:
            source = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            source = f"# Could not read {path}: {exc}"
        self.load(source, Path(path))

    def _highlight(self, source: str) -> None:
        t = self.text
        previous = ""
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                kind, string, (sr, sc), (er, ec), _ = token
                start, end = f"{sr}.{sc}", f"{er}.{ec}"
                if kind == tokenize.STRING:
                    t.tag_add("string", start, end)
                elif kind == tokenize.COMMENT:
                    t.tag_add("comment", start, end)
                elif kind == tokenize.NUMBER:
                    t.tag_add("number", start, end)
                elif kind == tokenize.NAME:
                    if previous in ("def", "class"):
                        t.tag_add("defname", start, end)
                    elif previous == "@":
                        t.tag_add("decorator", start, end)
                    elif keyword.iskeyword(string) or string in ("match", "case"):
                        t.tag_add("keyword", start, end)
                    elif string in ("self", "cls"):
                        t.tag_add("self", start, end)
                    elif string in BUILTIN_NAMES:
                        t.tag_add("builtin", start, end)
                elif kind == tokenize.OP and string == "@":
                    t.tag_add("decorator", start, end)
                if kind not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
                    previous = string
        except (tokenize.TokenError, IndentationError, SyntaxError):
            pass  # partial highlighting is fine for non-Python or broken files

    def show_lines(self, start: int, end: int, name: str = "") -> None:
        """Highlight and scroll to a line range (1-based file line numbers)."""
        self.text.tag_remove("focus", "1.0", "end")
        a = start - self.first_line + 1
        b = end - self.first_line + 1
        self.text.tag_add("focus", f"{a}.0", f"{b}.end+1c")
        self.text.see(f"{min(b, a + 30)}.0")
        self.text.see(f"{a}.0")
        self.gutter.yview_moveto(self.text.yview()[0])
        self.function_range = (name, start, end)

    def zoom(self, step: int) -> None:
        size = abs(int(self.font.cget("size"))) + step  # theme fonts use negative (pixel) sizes
        self.font.configure(size=-max(8, min(36, size)))

    # ---------------------------------------------------------------- search
    def find(self, direction: int) -> None:
        term = self.search_var.get().strip() if hasattr(self, "search_var") else ""
        t = self.text
        t.tag_remove("match", "1.0", "end")
        self._matches = []
        if not term:
            self.status.set("")
            return
        index = "1.0"
        while True:
            index = t.search(term, index, stopindex="end", nocase=True)
            if not index:
                break
            end = f"{index}+{len(term)}c"
            t.tag_add("match", index, end)
            self._matches.append(index)
            index = end
        if not self._matches:
            self.status.set("no matches")
            return
        self._match_index = (self._match_index + direction) % len(self._matches)
        t.see(self._matches[self._match_index])
        self.gutter.yview_moveto(t.yview()[0])
        self.status.set(f"match {self._match_index + 1} of {len(self._matches)}")

    # ------------------------------------------------------------------ copy
    def _clipboard(self, text: str, what: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.set(f"{what} copied to clipboard")

    def copy_all(self) -> None:
        self._clipboard(self.source, "file")

    def copy_function(self) -> None:
        try:
            selected = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            selected = ""
        if selected:
            self._clipboard(selected, "selection")
            return
        if self.function_range:
            name, start, end = self.function_range
            lines = self.source.splitlines()[start - self.first_line:end - self.first_line + 1]
            self._clipboard("\n".join(lines), name or "function")
        else:
            self.status.set("select a function first")

    def open_external(self) -> None:
        if self.path is None or not open_in_os(self.path):
            self.status.set("cannot open this file with the OS")
