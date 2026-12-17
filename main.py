"""CubeTwin — Satellite Digital Twin Learning Lab (First Principles Edition).

Start the application:

    python3 main.py              # dark theme
    python3 main.py --light      # light theme
    python3 main.py --self-test  # headless engineering self-test (no window)
    python3 main.py --self-test --full   # also runs all 42 experiments

Only the Python standard library is used. Tkinter is required for the
graphical application; the self-test runs without it.
"""

from __future__ import annotations

import argparse
import sys
import time

MINIMUM = (3, 10)
RECOMMENDED = (3, 11)

TK_HELP = """
CubeTwin needs Tkinter (Python's standard GUI toolkit), but this Python does not include it.

  macOS    Install Python from https://www.python.org/downloads/ (includes Tk), or
           with Homebrew:  brew install python-tk
  Windows  Re-run the python.org installer and tick "tcl/tk and IDLE".
  Linux    Debian/Ubuntu: sudo apt install python3-tk     Fedora: sudo dnf install python3-tkinter

You can still run the headless self-test:  python3 main.py --self-test
"""


def check_python() -> None:
    if sys.version_info < MINIMUM:
        sys.exit(f"CubeTwin needs Python {'.'.join(map(str, MINIMUM))} or newer "
                 f"(this is {sys.version.split()[0]}). Download it from https://www.python.org/downloads/")
    if sys.version_info < RECOMMENDED:
        print(f"Note: Python {'.'.join(map(str, RECOMMENDED))}+ is recommended (this is {sys.version.split()[0]}).",
              file=sys.stderr)


def self_test(full: bool = False) -> int:
    """Headless checks of the engineering core. Returns a process exit code."""
    from experiments.catalog import ALL_EXPERIMENTS
    from experiments.framework import close, isolated_engine, run
    from simulation.engine import ArchitectureMode

    failures = 0

    def report(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        failures += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))

    print("CubeTwin self-test")
    for mode in (ArchitectureMode.TRADITIONAL, ArchitectureMode.DIGITAL_TWIN):
        engine = isolated_engine(architecture=mode)
        engine.run_for(600)
        report(f"{mode.name.replace('_', ' ').title()} architecture runs 600 s", engine.downlink.stats.delivered > 0,
               f"SOC {engine.truth_history[-1].battery_soc_percent:.2f} %, {engine.downlink.stats.delivered} frames")
        close(engine)
    a, b = isolated_engine(), isolated_engine()
    a.run_for(300)
    b.run_for(300)
    report("Deterministic replay", a.truth_history[-1] == b.truth_history[-1])
    close(a)
    close(b)
    chosen = ALL_EXPERIMENTS if full else [e for e in ALL_EXPERIMENTS if e.level == "Beginner"]
    started = time.perf_counter()
    for experiment in chosen:
        result = run(experiment)
        report(f"Experiment: {experiment.title}", result.passed,
               "; ".join(c.name for c in result.checks if not c.passed))
    print(f"{len(chosen)} experiments in {time.perf_counter() - started:.1f} s")
    print("Self-test", "passed." if failures == 0 else f"FAILED ({failures} checks).")
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    check_python()
    parser = argparse.ArgumentParser(description="CubeTwin — Satellite Digital Twin Learning Lab")
    parser.add_argument("--light", action="store_true", help="start with the light theme")
    parser.add_argument("--self-test", action="store_true", help="run the headless engineering self-test")
    parser.add_argument("--full", action="store_true", help="with --self-test: run all experiments")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    args = parser.parse_args(argv)
    if args.version:
        from config import APP_TITLE, EDITION, VERSION
        print(f"{APP_TITLE} · {EDITION} · {VERSION}")
        return 0
    if args.self_test:
        return self_test(args.full)
    try:
        import tkinter  # noqa: F401  (availability check only)
    except ImportError:
        print(TK_HELP, file=sys.stderr)
        return 2
    from ui.app import run
    run("light" if args.light else "dark")
    return 0


if __name__ == "__main__":
    sys.exit(main())
