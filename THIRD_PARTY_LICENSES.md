# Third-party components and licenses

CubeTwin uses **no third-party Python packages** — there is nothing to
`pip install`. It relies only on components that ship with a standard Python
installation. Their notices are preserved here; the full license texts are
installed with Python itself.

| Component | Used for | License | Notes |
|---|---|---|---|
| Python 3 and its standard library | Everything | Python Software Foundation License Version 2 | https://docs.python.org/3/license.html |
| Tcl/Tk (via `tkinter`) | Desktop user interface | Tcl/Tk License (BSD-style) | https://www.tcl.tk/software/tcltk/license.html — bundled with most Python installers |
| SQLite (via `sqlite3`) | Optional telemetry recording | Public domain | https://www.sqlite.org/copyright.html |
| `binascii`, `json`, `ast`, `socket`, `threading` … | Checksums, data, source analysis, localhost transport | Part of the Python standard library (PSF License) | — |
| System fonts (SF Pro, Segoe UI, Menlo, Consolas, DejaVu …) | Typography | Licensed with your operating system | Not distributed with CubeTwin; the app only asks the OS to use them if present |

## Project assets
| Asset | Owner | Terms |
|---|---|---|
| `assets/gamyaa_logo_*.png` | Gamyaa Aero Systems Private Limited | Proprietary trademark — not covered by the educational license; do not reuse without permission |

## Notices
- "Python" is a registered trademark of the Python Software Foundation.
- Tcl/Tk is copyright the Regents of the University of California, Sun
  Microsystems, Inc., Scriptics Corporation, ActiveState Corporation and other
  parties.
- SQLite is in the public domain.

The application's *License & Legal* window also shows the exact Python, Tcl/Tk
and SQLite versions found on your computer at runtime.
