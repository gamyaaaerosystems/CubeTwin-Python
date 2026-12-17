"""License, Terms & Conditions, Privacy Policy and third-party licenses.

The texts are read from the Markdown/plain-text files at the project root so
the window and the repository can never disagree. Runtime versions of Python,
Tcl/Tk and SQLite are detected on this computer.
"""

from __future__ import annotations

import platform
import sqlite3
import tkinter as tk
from tkinter import ttk

from config import PROJECT_ROOT
from ui.components import Card, KeyValueGrid, MarkdownView
from ui.workspace import WorkspaceWindow

DOCUMENTS = (
    ("License", "LICENSE"),
    ("Terms & Conditions", "TERMS_AND_CONDITIONS.md"),
    ("Privacy Policy", "PRIVACY_POLICY.md"),
    ("Third-party licenses", "THIRD_PARTY_LICENSES.md"),
)


def read_document(filename: str) -> str:
    path = PROJECT_ROOT / filename
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return f"# {filename}\n\nThis file could not be read: {exc}"
    if not filename.endswith(".md"):
        # Plain-text license: keep line breaks by rendering as a code block.
        return "```\n" + text + "\n```"
    return text


def runtime_versions(root: tk.Misc) -> list[tuple[str, str]]:
    return [("Python", f"{platform.python_version()} ({platform.python_implementation()}) — PSF License"),
            ("Tcl/Tk", f"{root.tk.call('info', 'patchlevel')} — Tcl/Tk License (BSD-style)"),
            ("SQLite", f"{sqlite3.sqlite_version} — public domain"),
            ("Operating system", f"{platform.system()} {platform.release()} ({platform.machine()})"),
            ("Third-party Python packages", "none")]


class LegalWindow(WorkspaceWindow):
    key = "legal"
    number = "§"
    title_text = "License & Legal"
    subtitle = ("Educational & Research purpose only. Not for commercial use. All rights reserved with Gamyaa Aero Systems "
                "Private Limited, Bangalore, India.")
    accent = "warning"
    groups = ()
    default_size = (1100, 820)

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        self.views: dict[str, MarkdownView] = {}
        for title, filename in DOCUMENTS:
            tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(tab, text=title)
            if filename == "THIRD_PARTY_LICENSES.md":
                runtime = Card(tab, theme, title="Detected on this computer", overline="Runtime components")
                runtime.pack(fill="x", pady=(0, theme.pad(1.25)))
                grid = KeyValueGrid(runtime.body, theme, key_width=24)
                grid.pack(fill="x")
                grid.set(runtime_versions(self))
            view = MarkdownView(tab, theme)
            view.pack(fill="both", expand=True)
            view.set_markdown(read_document(filename))
            self.views[filename] = view
        ttk.Label(parent, text="These texts were prepared for an educational project and have not been reviewed by a lawyer.",
                  style="App.Caption.TLabel").pack(anchor="w", pady=(theme.pad(1), 0))

    def navigate(self, document: str = "", **_kw) -> None:
        for i, (_title, filename) in enumerate(DOCUMENTS):
            if filename == document:
                self.notebook.select(i)

    def refresh(self) -> None:
        """Static content."""
