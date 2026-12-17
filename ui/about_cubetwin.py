"""About CubeTwin — what the platform is, what a Digital Twin is (and is not), and who is behind it.

Links open in the user's browser only when clicked; the application never
depends on them being reachable.
"""

from __future__ import annotations

import math
import tkinter as tk
import webbrowser
from tkinter import ttk

from config import APP_TITLE, DISCLAIMERS, EDITION, LINKS, ORGANIZATION, RESEARCHER_NAME, TAGLINE, VERSION
from curriculum.concepts import DISTINCTIONS, ROLES, WHAT_IS
from ui.fast_canvas import FastCanvas
from ui.components import Card, ScrollFrame, grid_columns
from ui.premium import make_hoverable
from ui.theme import blend
from ui.workspace import WorkspaceWindow

RESEARCHER_TAGS = ("EV.ENGINEER™", "Satellite & Space Systems", "Digital Twins", "Cybersecurity")


class OrbitBadge(FastCanvas):
    """Small animated emblem: a CubeSat orbiting a planet with its twin trailing it."""

    def __init__(self, parent: tk.Misc, theme, size: int = 150) -> None:
        size = theme.px(size)
        super().__init__(parent, width=size, height=size, bg=theme.c("panel"), highlightthickness=0, bd=0)
        self.theme, self.size, self.angle = theme, size, 0.0
        self._job = None
        p = theme.p
        c = size / 2
        r = size * 0.22
        self.create_oval(c - r * 2, c - r * 2, c + r * 2, c + r * 2, outline=blend(p.border_strong, p.panel, 0.6), dash=(2, 4))
        self.create_oval(c - r, c - r, c + r, c + r, fill=blend(p.blue, p.panel, 0.35), outline=p.blue, width=2)
        self.create_arc(c - r, c - r, c + r, c + r, start=200, extent=140, style="arc", outline=p.twin, width=2)
        self.bind("<Destroy>", lambda e: self._cancel(), add="+")
        self._tick()

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _tick(self) -> None:
        self.delete("sat")
        p, c = self.theme.p, self.size / 2
        orbit = self.size * 0.44
        for k, (lag, color, alpha) in enumerate(((0.0, p.text, 1.0), (0.45, p.twin, 0.7))):
            a = self.angle - lag
            x, y = c + orbit * math.cos(a), c + orbit * 0.55 * math.sin(a)
            s = 6 if k == 0 else 5
            fill = color if k == 0 else blend(color, p.panel, alpha)
            self.create_rectangle(x - s, y - s, x + s, y + s, fill=fill, outline="", tags=("sat",))
            self.create_line(x - s - 7, y, x + s + 7, y, fill=blend(p.amber, p.panel, alpha), width=3, tags=("sat",))
        self.angle += 0.035
        try:
            self._job = self.after(40, self._tick)
        except tk.TclError:
            self._job = None


class AboutWindow(WorkspaceWindow):
    key = "about"
    number = "i"
    title_text = "About CubeTwin"
    subtitle = f"{APP_TITLE} · {EDITION} · Version {VERSION}"
    accent = "twin"
    groups = ()
    default_size = (1180, 860)

    def build(self, parent: ttk.Frame) -> None:
        theme, p = self.theme, self.theme.p
        scroll = ScrollFrame(parent, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        # ------------------------------------------------------------ hero
        hero = Card(body, theme, padding=2.5, accent="twin")
        hero.pack(fill="x")
        row = ttk.Frame(hero.body, style="CardFlat.TFrame")
        row.pack(fill="x")
        OrbitBadge(row, theme).pack(side="left", padx=(0, theme.pad(2)))
        text = ttk.Frame(row, style="CardFlat.TFrame")
        text.pack(side="left", fill="both", expand=True)
        ttk.Label(text, text="CubeTwin — Satellite Digital Engineering", style="Card.Display.TLabel", wraplength=760,
                  justify="left").pack(anchor="w")
        ttk.Label(text, text=TAGLINE, style="Card.Twin.TLabel", wraplength=760, justify="left").pack(
            anchor="w", pady=(4, theme.pad(1)))
        ttk.Label(text, text=WHAT_IS, style="Card.Body.TLabel", wraplength=760, justify="left").pack(anchor="w")
        if getattr(self.app, "logo_large", None) is not None:
            tk.Label(row, image=self.app.logo_large, bg=p.panel).pack(side="right", anchor="n")
        # ------------------------------------------------------- roles
        roles = Card(body, theme, title="Roles and responsibilities", overline="What CubeTwin does")
        roles.pack(fill="x", pady=(theme.pad(1.5), 0))
        grid = ttk.Frame(roles.body, style="CardFlat.TFrame")
        grid.pack(fill="x")
        grid_columns(grid, 2)
        for i, (name, text_) in enumerate(ROLES):
            cell = ttk.Frame(grid, style="CardFlat.TFrame", padding=(0, 4, theme.pad(2), 4))
            cell.grid(row=i // 2, column=i % 2, sticky="nsew")
            ttk.Label(cell, text=f"◆  {name}", style="Card.Strong.TLabel").pack(anchor="w")
            ttk.Label(cell, text=text_, style="Card.Small.TLabel", wraplength=470, justify="left").pack(anchor="w", padx=(18, 0))
        # ---------------------------------------------------- distinctions
        dist = Card(body, theme, title="Digital Twin — and what it is not", overline="Six terms people mix up",
                    subtitle="The difference is the data connection between the physical object and the virtual one.")
        dist.pack(fill="x", pady=(theme.pad(1.5), 0))
        dgrid = ttk.Frame(dist.body, style="CardFlat.TFrame")
        dgrid.pack(fill="x")
        grid_columns(dgrid, 3)
        tokens = ("text2", "blue", "violet", "twin", "amber", "success")
        for i, (term, meaning, link) in enumerate(DISTINCTIONS):
            card = Card(dgrid, theme, title=term, overline=link, accent=tokens[i], padding=1.5)
            card.grid(row=i // 3, column=i % 3, sticky="nsew", padx=4, pady=4)
            ttk.Label(card.body, text=meaning, style="Card.Small.TLabel", wraplength=300, justify="left").pack(anchor="w")
        # ---------------------------------------------------- people
        people = ttk.Frame(body, style="App.TFrame")
        people.pack(fill="x", pady=(theme.pad(1.5), 0))
        grid_columns(people, 3)
        entries = [
            ("CubeTwin", "The project", "Satellite digital engineering learning platform.",
             [("cubetwin.gamyaa.in", LINKS["CubeTwin project"]), ("cubetwin.ev.engineer", LINKS["CubeTwin (EV.Engineer)"])], "twin"),
            ("Gamyaa Aero Systems", "Organization", f"{ORGANIZATION}. Developer and rights holder of CubeTwin.",
             [("gamyaa.in", LINKS["Gamyaa Aero Systems"])], "blue"),
            ("EV Society", "Community", "EV Society — learn more about the society and its activities on its website.",
             [("evsociety.org", LINKS["EV Society"])], "success"),
        ]
        for i, (title, overline, text_, links, accent) in enumerate(entries):
            card = Card(people, theme, title=title, overline=overline, accent=accent)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            ttk.Label(card.body, text=text_, style="Card.Small.TLabel", wraplength=320, justify="left").pack(anchor="w")
            for label, url in links:
                self._link(card.body, label, url)
            make_hoverable(card, theme, accent)
        researcher = Card(body, theme, title=RESEARCHER_NAME, overline="Researcher", accent="violet")
        researcher.pack(fill="x", pady=(theme.pad(1.5), 0))
        tags = ttk.Frame(researcher.body, style="CardFlat.TFrame")
        tags.pack(anchor="w")
        for tag in RESEARCHER_TAGS:
            tk.Label(tags, text=tag, bg=blend(p.violet, p.panel, 0.18), fg=p.text, font=theme.font("small_bold"),
                     padx=10, pady=3).pack(side="left", padx=(0, 6))
        ttk.Label(researcher.body, text="Researcher behind CubeTwin, working on satellite and space systems, Digital Twins, "
                                        "EV engineering and cybersecurity.", style="Card.Small.TLabel", wraplength=900,
                  justify="left").pack(anchor="w", pady=(theme.pad(1), 0))
        self._link(researcher.body, "Researcher profile ›", LINKS["Researcher profile"])
        # ---------------------------------------------------- disclaimers
        disc = Card(body, theme, title="Important", overline="Disclaimers", accent="warning")
        disc.pack(fill="x", pady=(theme.pad(1.5), 0))
        for line in DISCLAIMERS + ("Not connected to a real spacecraft; not certified for mission operations.",
                                   "Educational & Research purpose only — not for commercial use. All rights reserved, "
                                   "Gamyaa Aero Systems Private Limited, Bangalore, India."):
            ttk.Label(disc.body, text=f"•  {line}", style="Card.Body.TLabel", wraplength=1000, justify="left").pack(anchor="w")
        footer = ttk.Frame(body, style="App.TFrame")
        footer.pack(fill="x", pady=(theme.pad(1.5), theme.pad(1)))
        ttk.Button(footer, text="License, Terms & Privacy ›", style="AppGhost.TButton",
                   command=lambda: self.app.open_workspace("legal")).pack(side="left")
        ttk.Label(footer, text="Links open in your web browser; CubeTwin works fully offline.", style="App.Caption.TLabel").pack(
            side="right")

    def _link(self, parent: tk.Misc, label: str, url: str) -> None:
        button = ttk.Button(parent, text=label, style="Link.TButton", command=lambda: webbrowser.open(url))
        button.pack(anchor="w", pady=(4, 0))

    def refresh(self) -> None:
        """Static content."""
