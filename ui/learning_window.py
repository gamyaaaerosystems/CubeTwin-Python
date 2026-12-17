"""Build Your Own Satellite Digital Twin — the guided tutorial.

Fifteen chapters, each with a concept explanation, an architecture diagram,
a minimal runnable Python file, instructions, expected behaviour, an
experiment, common mistakes, verification steps and links into this project.

The example code is shown and can be copied or opened in the operating
system; it is not executed by this window. Run it yourself with the command
shown, exactly as you would your own code.
"""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import ttk

from curriculum.tutorial import CHAPTERS, Chapter
from ui.fast_canvas import FastCanvas
from ui.code_view import CodeView
from ui.components import Card, ScrollFrame
from ui.premium import _Animator
from ui.theme import blend
from ui.workspace import WorkspaceWindow


class ChapterRail(_Animator, FastCanvas):
    """Vertical progress rail: one dot per chapter, animated position marker."""

    def __init__(self, parent: tk.Misc, window: "TutorialWindow") -> None:
        theme = window.theme
        tk.Canvas.__init__(self, parent, width=theme.px(270), bg=theme.c("panel"), highlightthickness=0, bd=0, takefocus=1)
        self.window, self.theme = window, theme
        self.current = 0
        self.visited: set[int] = {0}
        self._y = None
        self._target = 0.0
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Up>", lambda e: window.show(max(0, self.current - 1)))
        self.bind("<Down>", lambda e: window.show(min(len(CHAPTERS) - 1, self.current + 1)))

    def _row_y(self, i: int) -> float:
        h = max(self.winfo_height(), 400)
        return 24 + i * (h - 48) / (len(CHAPTERS) - 1)

    def draw(self) -> None:
        c, theme, p = self, self.theme, self.theme.p
        c.delete("all")
        x = 26
        c.create_line(x, self._row_y(0), x, self._row_y(len(CHAPTERS) - 1), fill=p.border_strong, width=2)
        for i, chapter in enumerate(CHAPTERS):
            y = self._row_y(i)
            done = i in self.visited
            tag = f"ch_{i}"
            c.create_oval(x - 7, y - 7, x + 7, y + 7, fill=p.twin if done else p.panel,
                          outline=p.twin if done else p.border_strong, width=2, tags=(tag,))
            c.create_text(x + 20, y, text=f"{chapter.number:02d}  {chapter.title}", anchor="w",
                          fill=p.text if i == self.current else p.text2,
                          font=theme.font("small_bold" if i == self.current else "small"), width=230, tags=(tag,))
            c.tag_bind(tag, "<Button-1>", lambda e, k=i: (self.focus_set(), self.window.show(k)))
            c.tag_bind(tag, "<Enter>", lambda e: c.configure(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda e: c.configure(cursor=""))
        self._y = None
        self.move_to(self.current, animate=False)

    def move_to(self, index: int, animate: bool = True) -> None:
        previous = self.current
        self.current = index
        self.visited.add(index)
        self._target = self._row_y(index)
        if previous != index:
            self.after_idle(self.draw)
            return
        if self._y is None or not animate:
            self._y = self._target
            self._paint()
        else:
            self._start_animation()

    def _tick(self) -> bool:
        self._y += (self._target - self._y) * 0.3
        done = abs(self._target - self._y) < 0.5
        if done:
            self._y = self._target
        self._paint()
        return not done

    def _paint(self) -> None:
        self.delete("marker")
        x, y = 26, self._y
        twin = self.theme.c("twin")
        self.create_oval(x - 12, y - 12, x + 12, y + 12, outline=twin, width=2, tags=("marker",))
        self.create_rectangle(0, y - 14, 3, y + 14, fill=twin, outline="", tags=("marker",))


class TutorialWindow(WorkspaceWindow):
    key = "tutorial"
    number = "BYO"
    title_text = "Build Your Own Satellite Digital Twin"
    subtitle = ("Fifteen chapters that take you from a list of physical parts to a validated, fault-aware Digital Twin — "
                "one small runnable Python file per chapter, standard library only.")
    accent = "twin"
    groups = ()
    default_size = (1340, 880)

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(parent, orient="horizontal")
        paned.pack(fill="both", expand=True)
        rail_card = Card(paned, theme, title="Chapters", overline="Your path · ↑ ↓", padding=1.25)
        paned.add(rail_card, weight=1)
        self.rail = ChapterRail(rail_card.body, self)
        self.rail.pack(fill="both", expand=True)
        right = ttk.Frame(paned, style="App.TFrame")
        paned.add(right, weight=4)
        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill="both", expand=True, padx=(theme.pad(1.5), 0))
        concept_tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
        code_tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
        practice_tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
        self.notebook.add(concept_tab, text="Concept & architecture")
        self.notebook.add(code_tab, text="Build it")
        self.notebook.add(practice_tab, text="Experiment & verify")
        # concept
        scroll = ScrollFrame(concept_tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        self.concept_card = Card(body, theme, title="—", overline="Concept")
        self.concept_card.pack(fill="x")
        self.concept = ttk.Label(self.concept_card.body, text="", style="Card.Body.TLabel", wraplength=900, justify="left")
        self.concept.pack(anchor="w")
        diagram = Card(body, theme, title="Architecture", overline="Diagram", accent="twin")
        diagram.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.diagram = tk.Label(diagram.body, text="", justify="left", anchor="w", font=theme.font("mono"),
                                bg=theme.p.code_bg, fg=theme.p.code_text, padx=theme.pad(1.5), pady=theme.pad(1.25))
        self.diagram.pack(fill="x")
        nav = ttk.Frame(body, style="App.TFrame")
        nav.pack(fill="x", pady=(theme.pad(1.5), 0))
        self.prev_button = ttk.Button(nav, text="‹ Previous chapter", style="AppGhost.TButton",
                                      command=lambda: self.show(self.index - 1))
        self.prev_button.pack(side="left")
        self.next_button = ttk.Button(nav, text="Next chapter ›", style="Accent.TButton", command=lambda: self.show(self.index + 1))
        self.next_button.pack(side="right")
        # build it
        top = Card(code_tab, theme, title="—", overline="File to create", padding=1.5)
        top.pack(fill="x")
        self.file_title = top.title_label
        self.instructions = ttk.Label(top.body, text="", style="Card.Body.TLabel", justify="left", wraplength=900)
        self.instructions.pack(anchor="w")
        run_row = ttk.Frame(top.body, style="CardFlat.TFrame")
        run_row.pack(fill="x", pady=(theme.pad(1), 0))
        ttk.Label(run_row, text="Run:", style="Card.Small.TLabel").pack(side="left")
        self.run_command = ttk.Label(run_row, text="", style="Card.Mono.TLabel")
        self.run_command.pack(side="left", padx=theme.pad(1))
        ttk.Button(run_row, text="Copy command", style="Ghost.TButton", command=self._copy_command).pack(side="left")
        self.expected = ttk.Label(top.body, text="", style="Card.Success.TLabel", wraplength=900, justify="left")
        self.expected.pack(anchor="w", pady=(theme.pad(1), 0))
        self.code = CodeView(code_tab, theme)
        self.code.pack(fill="both", expand=True, pady=(theme.pad(1), 0))
        # practice
        pscroll = ScrollFrame(practice_tab, theme)
        pscroll.pack(fill="both", expand=True)
        pbody = pscroll.interior
        pbody.columnconfigure(0, weight=1, uniform="p")
        pbody.columnconfigure(1, weight=1, uniform="p")
        exp = Card(pbody, theme, title="Experiment", overline="Try this", accent="amber")
        exp.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.experiment = ttk.Label(exp.body, text="", style="Card.Body.TLabel", wraplength=480, justify="left")
        self.experiment.pack(anchor="w")
        ver = Card(pbody, theme, title="Verification steps", overline="Prove it works", accent="success")
        ver.grid(row=0, column=1, sticky="nsew")
        self.verification = ttk.Label(ver.body, text="", style="Card.Body.TLabel", wraplength=480, justify="left")
        self.verification.pack(anchor="w")
        mistakes = Card(pbody, theme, title="Common mistakes", overline="Avoid these", accent="error")
        mistakes.grid(row=1, column=0, sticky="nsew", padx=(0, theme.pad(1)), pady=(theme.pad(1.25), 0))
        self.mistakes = ttk.Label(mistakes.body, text="", style="Card.Body.TLabel", wraplength=480, justify="left")
        self.mistakes.pack(anchor="w")
        related = Card(pbody, theme, title="The full version in CubeTwin", overline="Relevant project files")
        related.grid(row=1, column=1, sticky="nsew", pady=(theme.pad(1.25), 0))
        self.related = ttk.Frame(related.body, style="CardFlat.TFrame")
        self.related.pack(fill="x")
        self.index = 0
        self.show(0)

    def show(self, index: int) -> None:
        if not 0 <= index < len(CHAPTERS):
            return
        self.index = index
        chapter: Chapter = CHAPTERS[index]
        self.rail.move_to(index)
        if self.concept_card.title_label is not None:
            self.concept_card.title_label.configure(text=f"Chapter {chapter.number:02d} — {chapter.title}")
        self.concept.configure(text=re.sub(r"\*([^*\n]+)\*", r"\1", chapter.concept))  # plain label: no *emphasis* marks
        self.diagram.configure(text=chapter.diagram)
        if self.file_title is not None:
            self.file_title.configure(text=chapter.file)
        self.instructions.configure(text="\n".join(f"{i}. {step}" for i, step in enumerate(chapter.instructions, 1)))
        self.run_command.configure(text=chapter.run_command)
        self.expected.configure(text=f"Expected: {chapter.expected}")
        try:
            self.code.load(chapter.code(), chapter.path)
        except OSError as exc:
            self.code.load(f"# Could not read {chapter.file}: {exc}\n", None)
        self.experiment.configure(text=chapter.experiment)
        self.verification.configure(text="\n".join(f"✓  {v}" for v in chapter.verification))
        self.mistakes.configure(text="\n".join(f"✕  {m}" for m in chapter.mistakes))
        for child in self.related.winfo_children():
            child.destroy()
        for path in chapter.project_files:
            command = (lambda m=path: self.app.open_source(m)) if path.endswith(".py") else (
                lambda: self.app.open_workspace("source"))
            ttk.Button(self.related, text=f"{path} ›", style="Link.TButton", command=command).pack(anchor="w")
        self.prev_button.configure(state="normal" if index > 0 else "disabled")
        self.next_button.configure(state="normal" if index < len(CHAPTERS) - 1 else "disabled")

    def _copy_command(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(CHAPTERS[self.index].run_command)

    def navigate(self, chapter: int = 1, **_kw) -> None:
        self.show(int(chapter) - 1)

    def refresh(self) -> None:
        """Static teaching content."""
