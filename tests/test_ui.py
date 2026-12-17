"""GUI smoke test: every workspace opens, switches tabs, closes, reopens; themes and resizing work.

Skipped automatically when Tkinter or a display is not available.
"""

import unittest

try:
    import tkinter as tk
    _root = tk.Tk()
    _root.withdraw()
    _root.destroy()
    GUI = True
    REASON = ""
except Exception as exc:  # ImportError or TclError (no display)
    GUI = False
    REASON = f"GUI not available: {exc}"


@unittest.skipUnless(GUI, REASON)
class WorkspaceSmokeTests(unittest.TestCase):
    def setUp(self):
        from ui.app import CubeTwinApp
        self.app = CubeTwinApp(start_loop=False)
        self.app.engine.start()

    def tearDown(self):
        self.app.quit()

    def test_all_workspaces(self):
        from ui.app import WORKSPACES
        app = self.app
        for key in WORKSPACES:
            with self.subTest(workspace=key):
                app.open_workspace(key)
                app.pump(0.1, steps=2)
                window = app.windows[key]
                notebook = getattr(window, "notebook", None)
                if notebook is not None:
                    for index in range(len(notebook.tabs())):
                        notebook.select(index)
                        app.pump(0.02)
                window.geometry("900x620")
                app.pump(0.05)
                window.geometry("1400x900")
                app.pump(0.05)
        for key in list(WORKSPACES):
            app.windows[key].destroy()
        app.pump(0.1)
        app.open_workspace("hardware")
        app.pump(0.1, steps=3)
        self.assertEqual(app.errors, [])

    def test_navigation_theme_and_sync(self):
        app = self.app
        for key in ("hardware", "firmware", "twin", "software"):
            app.open_workspace(key)
        app.pump(0.1)
        app.open_source("hardware/battery.py", "update_soc")
        app.pump(0.1)
        self.assertEqual(app.windows["source"].module_path, "hardware/battery.py")
        before = app.engine.time_s
        app.pump(0.1, steps=30)
        self.assertGreater(app.engine.time_s, before)
        app.set_theme("light")
        app.pump(0.1)
        app.set_theme("dark")
        app.pump(0.1)
        self.assertEqual(app.errors, [])

    def test_iconified_window_reopens(self):
        app = self.app
        window = app.open_workspace("firmware")
        app.pump(0.05)
        window.iconify()
        app.pump(0.05)
        app.open_workspace("firmware")
        app.pump(0.05)
        self.assertEqual(window.state(), "normal")
        self.assertIs(app.windows["firmware"], window)

    def test_staggered_frames_still_update_background_views(self):
        app = self.app
        for key in ("hardware", "firmware", "twin", "software"):
            app.open_workspace(key)
        app.pump(0.1)
        calls = {key: 0 for key in app.windows}
        for key, window in app.windows.items():
            original = window.refresh

            def counted(original=original, key=key):
                calls[key] += 1
                return original()
            window.refresh = counted
        for _ in range(12):  # live loop path: staggered, refresh requested on every frame
            app._update_views(0.033, True)
        self.assertTrue(all(count > 0 for count in calls.values()), calls)
        self.assertEqual(app.errors, [])


@unittest.skipUnless(GUI, REASON)
class FastCanvasTests(unittest.TestCase):
    def setUp(self):
        from ui.fast_canvas import FastCanvas
        self.root = tk.Tk()
        self.root.withdraw()
        self.canvas = FastCanvas(self.root, width=100, height=100)
        self.calls = []

        class Recorder:  # records every Tk command the canvas sends
            def __init__(inner, tk_app):
                inner._tk = tk_app

            def call(inner, *args):
                flat = args[0] if len(args) == 1 and isinstance(args[0], tuple) else args
                self.calls.append(tuple(str(a) for a in flat))
                return inner._tk.call(*args)

            def __getattr__(inner, name):
                return getattr(inner._tk, name)
        self.canvas.tk = Recorder(self.canvas.tk)

    def tearDown(self):
        self.root.destroy()

    def sent(self, command):
        return sum(1 for args in self.calls if len(args) > 1 and args[1] == command)

    def test_skips_repeated_options_and_coords(self):
        c = self.canvas
        item = c.create_rectangle(0, 0, 10, 10, fill="red")
        c.itemconfigure(item, fill="blue")
        c.itemconfigure(item, fill="blue")
        self.assertEqual(self.sent("itemconfigure"), 1)
        self.assertEqual(c.itemcget(item, "fill"), "blue")
        c.coords(item, 1, 1, 5, 5)
        c.coords(item, [1, 1, 5, 5])
        self.assertEqual(sum(1 for args in self.calls if args[1] == "coords" and len(args) > 3), 1)

    def test_tag_changes_keep_item_cache_in_step(self):
        c = self.canvas
        a = c.create_oval(0, 0, 5, 5, fill="red", tags=("dot",))
        c.itemconfigure(a, state="hidden")
        c.itemconfigure("dot", state="normal")
        c.itemconfigure(a, state="hidden")  # must not be skipped: the tag call changed it
        self.assertEqual(c.itemcget(a, "state"), "hidden")

    def test_move_and_delete_invalidate(self):
        c = self.canvas
        item = c.create_rectangle(0, 0, 10, 10)
        c.coords(item, 0, 0, 10, 10)
        c.move(item, 5, 0)
        c.coords(item, 0, 0, 10, 10)  # must not be skipped after move
        self.assertEqual(c.coords(item), [0.0, 0.0, 10.0, 10.0])
        c.delete("all")
        self.assertEqual(c._item_options, {})
        self.assertEqual(c._item_coords, {})


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(GUI, REASON)  # the renderer lives in ui.components, which imports tkinter
class MarkdownParagraphTests(unittest.TestCase):
    """Hard-wrapped Markdown lines continue the paragraph or list item above them."""

    def test_wrapped_bullet_is_joined(self):
        from ui.components import MarkdownView
        lines = MarkdownView._join_paragraphs("- first part of an item\n  second part\n- next item")
        self.assertEqual(lines, ["- first part of an item second part", "- next item"])

    def test_headings_tables_and_code_are_not_joined(self):
        from ui.components import MarkdownView
        text = "# Title\ntext under it\n| a | b |\n| c | d |\n```\ncode\nmore code\n```"
        lines = MarkdownView._join_paragraphs(text)
        self.assertEqual(lines, ["# Title", "text under it", "| a | b |", "| c | d |", "```", "code", "more code", "```"])


@unittest.skipUnless(GUI, REASON)
class ScalingTests(unittest.TestCase):
    """Fonts render at their design size on every Tk version; display scaling grows text and spacing together."""

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_body_font_is_not_inflated(self):
        # Tk 9 on macOS draws fonts 4/3 larger than requested; the theme compensates. A 13 px UI font has a
        # line height of roughly 15-17 px; an inflated one is about 20 px.
        from ui.theme import Theme
        theme = Theme(self.root)
        self.assertLessEqual(theme.font("body").metrics("linespace"), round(13 * theme.ui_scale * 1.4))

    def test_ui_scale_override_scales_spacing_and_fonts(self):
        import os
        from ui.theme import Theme
        base = Theme(self.root)
        other = tk.Tk()  # a theme owns named fonts, so the scaled one needs its own interpreter
        other.withdraw()
        os.environ["CUBETWIN_UI_SCALE"] = "1.5"
        try:
            scaled = Theme(other)
            self.assertEqual(scaled.ui_scale, 1.5)
            self.assertEqual(scaled.pad(2), round(base.pad(2) * 1.5 / base.ui_scale))
            self.assertEqual(scaled.px(100), 150)
            self.assertGreater(scaled.font("body").metrics("linespace"), base.font("body").metrics("linespace"))
        finally:
            del os.environ["CUBETWIN_UI_SCALE"]
            other.destroy()

    def test_fit_text_adds_ellipsis_and_fits(self):
        from ui.overview import fit_text
        from ui.theme import Theme
        font = Theme(self.root).font("small")
        text = "firmware/telemetry_encoder.py › TelemetryEncoder.encode — TELEMETRY seq 19 encoded"
        short = fit_text(font, text, 160)
        self.assertTrue(short.endswith("…"))
        self.assertLessEqual(font.measure(short), 160)
        self.assertEqual(fit_text(font, "short", 160), "short")
