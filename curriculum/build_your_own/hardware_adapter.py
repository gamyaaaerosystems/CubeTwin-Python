"""Chapter 14 — Integrate physical hardware (extension activity).

A *sketch* of an adapter that would read an ESP32/Arduino over a serial port.
It is disabled unless explicitly enabled, and this example runs against a fake
serial port — no real hardware is accessed.  Run:  python3 hardware_adapter.py
"""

from typing import Optional

from drivers import FuelGaugeDriver, HardwareInterface, VoltageDriver


class FakeSerialPort:
    """Stands in for serial.Serial: answers 'ADC0?' with a fixed count."""

    def __init__(self) -> None:
        self.responses = {"ADC0?": "3061", "FUEL_GAUGE?": "7250"}
        self._last = ""

    def write(self, data: bytes) -> None:
        self._last = data.decode().strip()

    def readline(self) -> bytes:
        return (self.responses.get(self._last, "") + "\n").encode()


class SerialHardwareAdapter(HardwareInterface):
    """Same interface as SimulatedAdapter → drivers and firmware need no change."""

    def __init__(self, port, enabled: bool = False) -> None:
        if not enabled:
            raise PermissionError("Physical hardware access is disabled by default. Review wiring, "
                                  "electrical protection and safety first, then pass enabled=True.")
        self.port = port

    def read_register(self, device: str) -> Optional[int]:
        self.port.write(f"{device}?\n".encode())
        reply = self.port.readline().decode().strip()
        return int(reply) if reply.isdigit() else None  # validate everything that comes from outside


if __name__ == "__main__":
    try:
        SerialHardwareAdapter(FakeSerialPort())
    except PermissionError as exc:
        print("Refused:", exc)
    hw = SerialHardwareAdapter(FakeSerialPort(), enabled=True)  # fake port: safe for the example
    print(f"voltage {VoltageDriver().read(hw):.3f} V, SOC {FuelGaugeDriver().read(hw):.2f} % (from the fake port)")
