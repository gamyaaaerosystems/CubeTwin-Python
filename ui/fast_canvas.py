"""FastCanvas — a Tk canvas that skips updates which would change nothing.

Tk repaints the area of a canvas item every time the item is configured or
given coordinates, even when the new values equal the old ones. Animated views
re-apply the same colour, text or state to many items on every frame, and on
macOS each of those repaints costs real time (measured in Live View: about 500
redundant calls per second, most of the frame budget).

``FastCanvas`` remembers the last options and coordinates applied to each item
and drops calls that would not change anything. Calls made with a tag are
checked against every item the tag names and keep the cache of those items in
step, and ``move``/``scale``/``delete`` invalidate what they touch, so the cache
never disagrees with Tk as long as items are changed through these methods.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any, Iterable

_MISSING = object()


def _flatten(values: Iterable[Any]) -> tuple[float, ...]:
    flat: list[float] = []
    for value in values:
        if isinstance(value, (list, tuple)):
            flat.extend(_flatten(value))
        else:
            flat.append(float(value))
    return tuple(flat)


class FastCanvas(tk.Canvas):
    """Drop-in replacement for ``tk.Canvas`` that ignores no-op item updates."""

    # Caches are created on first use, so subclasses may call ``tk.Canvas.__init__`` directly.
    @property
    def _item_options(self) -> dict[int, dict[str, Any]]:
        cache = self.__dict__.get("_fast_options")
        if cache is None:
            cache = self.__dict__["_fast_options"] = {}
        return cache

    @property
    def _item_coords(self) -> dict[int, tuple[float, ...]]:
        cache = self.__dict__.get("_fast_coords")
        if cache is None:
            cache = self.__dict__["_fast_coords"] = {}
        return cache

    # ------------------------------------------------------------- helpers
    def _ids(self, tag_or_id: Any) -> tuple[int, ...]:
        if isinstance(tag_or_id, int):
            return (tag_or_id,)
        if isinstance(tag_or_id, str) and tag_or_id.isdigit():
            return (int(tag_or_id),)
        return tuple(self.find_withtag(tag_or_id))

    # ------------------------------------------------------------- options
    def itemconfigure(self, tagOrId: Any, cnf: Any = None, **kw: Any) -> Any:  # noqa: N803 (Tk naming)
        if isinstance(cnf, str) or (not cnf and not kw):
            return super().itemconfigure(tagOrId, cnf, **kw)  # query form
        options = dict(cnf or {})
        options.update(kw)
        ids = self._ids(tagOrId)
        if not ids:
            return None
        changed = {key: value for key, value in options.items()
                   if any(self._item_options.get(item, {}).get(key, _MISSING) != value for item in ids)}
        if not changed:
            return None
        for item in ids:
            self._item_options.setdefault(item, {}).update(changed)
        return super().itemconfigure(tagOrId, **changed)

    itemconfig = itemconfigure

    # ------------------------------------------------------------- geometry
    def coords(self, tagOrId: Any, *args: Any) -> Any:  # noqa: N803
        if not args:
            return super().coords(tagOrId)
        values = _flatten(args)
        if isinstance(tagOrId, int) or (isinstance(tagOrId, str) and tagOrId.isdigit()):
            item = int(tagOrId)
            if self._item_coords.get(item) == values:
                return []
            self._item_coords[item] = values
            return super().coords(item, *values)
        for item in self._ids(tagOrId):  # Tk applies a tag's coords to one item; just forget them
            self._item_coords.pop(item, None)
        return super().coords(tagOrId, *values)

    def move(self, *args: Any) -> Any:
        if args:
            for item in self._ids(args[0]):
                self._item_coords.pop(item, None)
        return super().move(*args)

    def scale(self, *args: Any) -> Any:
        if args:
            for item in self._ids(args[0]):
                self._item_coords.pop(item, None)
        return super().scale(*args)

    def delete(self, *args: Any) -> Any:
        if "all" in args:
            self._item_options.clear()
            self._item_coords.clear()
        else:
            for tag_or_id in args:
                for item in self._ids(tag_or_id):
                    self._item_options.pop(item, None)
                    self._item_coords.pop(item, None)
        return super().delete(*args)
