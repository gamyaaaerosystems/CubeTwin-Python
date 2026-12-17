"""Command form built from the Interface Control Document (ICD).

The parameter inputs are generated from :data:`communication.icd.COMMAND_DICTIONARY`,
so the form always matches what firmware and ground software validate.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Optional

from communication.icd import COMMAND_DICTIONARY, CommandCode
from ui.theme import Theme


class CommandForm(ttk.Frame):
    """Command code selector plus ICD-driven parameter fields."""

    def __init__(self, parent: tk.Misc, theme: Theme, on_change: Optional[Callable[[], None]] = None,
                 initial: CommandCode = CommandCode.PAYLOAD_ON) -> None:
        super().__init__(parent, style="CardFlat.TFrame")
        self.theme, self.on_change = theme, on_change
        ttk.Label(self, text="Command", style="Card.Small.TLabel").grid(row=0, column=0, sticky="w")
        self.code_box = ttk.Combobox(self, values=[c.value for c in COMMAND_DICTIONARY], state="readonly", width=22)
        self.code_box.set(initial.value)
        self.code_box.grid(row=1, column=0, sticky="w")
        self.code_box.bind("<<ComboboxSelected>>", lambda e: self._rebuild())
        self.params_frame = ttk.Frame(self, style="CardFlat.TFrame")
        self.params_frame.grid(row=0, column=1, rowspan=2, sticky="w", padx=(theme.pad(1.5), 0))
        self.description = ttk.Label(self, text="", style="Card.Caption.TLabel", wraplength=520, justify="left")
        self.description.grid(row=2, column=0, columnspan=2, sticky="w", pady=(theme.pad(0.75), 0))
        self.inputs: dict[str, tuple[Any, tk.Variable]] = {}
        self._rebuild()

    @property
    def code(self) -> CommandCode:
        return CommandCode(self.code_box.get())

    def _rebuild(self) -> None:
        for child in self.params_frame.winfo_children():
            child.destroy()
        self.inputs.clear()
        definition = COMMAND_DICTIONARY[self.code]
        for column, param in enumerate(definition.parameters):
            label = f"{param.name}" + (f" ({param.unit})" if param.unit else "")
            if param.minimum is not None and param.maximum is not None:
                label += f"  [{param.minimum:g}–{param.maximum:g}]"
            ttk.Label(self.params_frame, text=label, style="Card.Small.TLabel").grid(row=0, column=column, sticky="w",
                                                                                   padx=(0, 10))
            if param.kind == "choice":
                var: tk.Variable = tk.StringVar(value=param.choices[0] if param.choices else "")
                widget = ttk.Combobox(self.params_frame, values=list(param.choices), textvariable=var, state="readonly",
                                      width=12)
            else:
                default = param.minimum if param.minimum is not None else 0
                var = tk.StringVar(value=f"{default:g}")
                widget = ttk.Spinbox(self.params_frame, from_=-1e6, to=1e6, textvariable=var, width=8,
                                     increment=1 if param.kind == "int" else 0.1)
            widget.grid(row=1, column=column, sticky="w", padx=(0, 10))
            self.inputs[param.name] = (param, var)
        self.description.configure(text=f"{definition.title}. {definition.description}"
                                        + (f"  Effect: {definition.effect}" if definition.effect else ""))
        if self.on_change:
            self.on_change()

    def params(self) -> dict[str, Any]:
        """Parameter values as typed. Values are NOT range-checked here: validation is the job of the
        ground software (ICD check) and, finally, of the firmware — so students can try invalid values."""
        out: dict[str, Any] = {}
        for name, (param, var) in self.inputs.items():
            raw = str(var.get()).strip()
            if param.kind == "int":
                try:
                    out[name] = int(float(raw))
                except ValueError:
                    out[name] = raw
            elif param.kind == "float":
                try:
                    out[name] = float(raw)
                except ValueError:
                    out[name] = raw
            else:
                out[name] = raw
        return out

    def set_code(self, code: CommandCode) -> None:
        self.code_box.set(code.value)
        self._rebuild()
