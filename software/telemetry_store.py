"""Telemetry store — local recording of telemetry and engineering events (COLLECT).

Ground software must keep what it receives: for trend analysis, anomaly
investigation and reporting. This store keeps a bounded in-memory history and
can optionally persist to SQLite (a single local file, no server). It exports
to CSV and JSON for spreadsheets or further analysis.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

CSV_CHANNELS = ("BATT_V", "BATT_I", "BATT_SOC", "SOLAR_P", "LOAD_P", "TEMP_BATT", "TEMP_OBC", "SUN_SENSOR")


@dataclass
class TelemetryRecord:
    """One row of recorded telemetry as seen by the application."""

    sampled_at: float
    received_at: float
    sequence: int
    source: str  # "DIRECT" (traditional) or "DIGITAL_TWIN"
    values: dict[str, Optional[float]]
    qualities: dict[str, str]
    status: dict[str, Any]


class TelemetryStore:
    """Bounded in-memory history with optional SQLite persistence."""

    def __init__(self, capacity: int = 5000, sqlite_path: Optional[str] = None) -> None:
        self.records: deque[TelemetryRecord] = deque(maxlen=capacity)
        self.events: deque[dict[str, Any]] = deque(maxlen=capacity)
        self.recording = True
        self._db: Optional[sqlite3.Connection] = None
        if sqlite_path:
            self.open_database(sqlite_path)

    # ------------------------------------------------------------- recording
    def add(self, record: TelemetryRecord) -> None:
        """Store one telemetry record (ignored while recording is paused)."""
        if not self.recording:
            return
        self.records.append(record)
        if self._db is not None:
            self._db.execute(
                "INSERT INTO telemetry (sampled_at, received_at, sequence, source, payload) VALUES (?,?,?,?,?)",
                (record.sampled_at, record.received_at, record.sequence, record.source, json.dumps(asdict(record))),
            )
            self._db.commit()

    def add_event(self, time_s: float, kind: str, text: str) -> None:
        """Store an engineering event (command, alert ...)."""
        if self.recording:
            self.events.append({"time_s": round(time_s, 3), "kind": kind, "text": text})

    def series(self, channel: str) -> tuple[list[float], list[Optional[float]]]:
        """Time series (sample time, value) of one channel."""
        times = [r.sampled_at for r in self.records]
        values = [r.values.get(channel) for r in self.records]
        return times, values

    def latest(self) -> Optional[TelemetryRecord]:
        return self.records[-1] if self.records else None

    def clear(self) -> None:
        self.records.clear()
        self.events.clear()

    # --------------------------------------------------------------- SQLite
    def open_database(self, path: str) -> None:
        """Enable SQLite persistence (``":memory:"`` is allowed for tests)."""
        self._db = sqlite3.connect(path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS telemetry (id INTEGER PRIMARY KEY, sampled_at REAL, received_at REAL, "
            "sequence INTEGER, source TEXT, payload TEXT)"
        )
        self._db.commit()

    def database_row_count(self) -> int:
        if self._db is None:
            return 0
        return int(self._db.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0])

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    # ---------------------------------------------------------------- export
    def export_csv(self, path: str | Path, records: Optional[Iterable[TelemetryRecord]] = None) -> int:
        """Write telemetry to CSV; returns the number of rows."""
        rows = list(records if records is not None else self.records)
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["sampled_at_s", "received_at_s", "sequence", "source", *CSV_CHANNELS,
                             "mode", "payload_state", "sampling_period_s"])
            for r in rows:
                writer.writerow([f"{r.sampled_at:.3f}", f"{r.received_at:.3f}", r.sequence, r.source,
                                 *["" if r.values.get(c) is None else r.values[c] for c in CSV_CHANNELS],
                                 r.status.get("mode", ""), r.status.get("payload_state", ""),
                                 r.status.get("sampling_period_s", "")])
        return len(rows)

    def export_json(self, path: str | Path) -> int:
        """Write telemetry and events to a JSON document; returns telemetry rows."""
        document = {
            "generator": "CubeTwin Learning Lab — educational simulation data",
            "telemetry": [asdict(r) for r in self.records],
            "events": list(self.events),
        }
        Path(path).write_text(json.dumps(document, indent=2), encoding="utf-8")
        return len(self.records)
