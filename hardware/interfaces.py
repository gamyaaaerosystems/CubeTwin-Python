"""Hardware interfaces — the boundary between physical devices and firmware.

Three ideas live here:

1. **Embedded interface catalogue** (GPIO, ADC, I²C, SPI, UART, CAN, PWM): what
   each bus does, which satellite components typically use it, and whether this
   project simulates it at register level or only explains it conceptually.

2. **Register map** — the "datasheet" contract. Each sensor value is exposed as
   a raw integer register, exactly as a microcontroller would read it, with a
   documented scale factor. Firmware drivers must convert raw counts to
   engineering units themselves.

3. **Hardware abstraction** — :class:`HardwareInterface` is the only door the
   firmware uses to reach hardware. :class:`SimulatedHardwareAdapter` implements
   it on top of the simulated satellite. :class:`SerialLineHardwareAdapter`
   shows how a physical device (e.g. an ESP32 printing ``BATT_V=7.41`` over a
   serial line) could replace the simulator without changing the firmware.

Honesty note: no electrical bus timing, clock stretching, arbitration or
electrical signalling is simulated. Register reads are instantaneous.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Callable, Iterable, Optional

from hardware.onboard_computer import GPIO_PAYLOAD_ENABLE, GPIO_PAYLOAD_POWER_GOOD

if TYPE_CHECKING:  # imported only for type hints, avoids a runtime dependency
    from hardware.satellite import SatelliteHardware


class BusType(Enum):
    """Common embedded interfaces."""

    GPIO = "GPIO"
    ADC = "ADC"
    I2C = "I2C"
    SPI = "SPI"
    UART = "UART"
    CAN = "CAN"
    PWM = "PWM"


@dataclass(frozen=True)
class EmbeddedInterfaceInfo:
    """Educational description of one embedded interface."""

    bus: BusType
    full_name: str
    what_it_does: str
    how_it_works: str
    satellite_uses: str
    in_this_project: str
    executable: bool


EMBEDDED_INTERFACES: dict[BusType, EmbeddedInterfaceInfo] = {
    info.bus: info
    for info in (
        EmbeddedInterfaceInfo(
            BusType.GPIO, "General-Purpose Input/Output",
            "Single digital pins that the MCU drives high/low or reads as high/low.",
            "Writing a bit in a port output register sets the pin voltage; reading the input register samples it.",
            "Load-switch enables, deployment burn-wire triggers, 'power good' status lines, LEDs.",
            "Executable: pin 5 enables the payload load switch, pin 6 reads payload power-good.",
            True),
        EmbeddedInterfaceInfo(
            BusType.ADC, "Analog-to-Digital Converter",
            "Converts an analog voltage into an integer count.",
            "count = V_in / V_ref × (2^bits − 1). A 12-bit ADC with 3.3 V reference resolves ≈0.8 mV.",
            "Battery voltage through a resistor divider, thermistors, sun-sensor photodiodes.",
            "Executable: channel 0 battery voltage (÷3 divider), channel 1 temperature, channel 2 sun sensor.",
            True),
        EmbeddedInterfaceInfo(
            BusType.I2C, "Inter-Integrated Circuit (two-wire bus)",
            "Shared two-wire bus (SDA data, SCL clock) where each chip has a 7-bit address.",
            "Master sends START, address, register pointer, then reads/writes bytes; device ACKs or NACKs.",
            "Power monitors, fuel gauges, digital temperature sensors, magnetometers, EEPROMs.",
            "Executable at register level: 0x36 fuel gauge, 0x40/0x41/0x44 power monitors, 0x48 temperature. "
            "A missing sensor behaves like a NACK. No bit timing is simulated.",
            True),
        EmbeddedInterfaceInfo(
            BusType.SPI, "Serial Peripheral Interface",
            "Fast full-duplex bus with clock, MOSI, MISO and one chip-select per device.",
            "Master pulls chip-select low and clocks bytes out while simultaneously clocking bytes in.",
            "Flash memory, payload cameras/controllers, high-rate ADCs, radio transceiver chips.",
            "Executable at register level: chip-select 0 payload controller STATUS and IMAGE_COUNT registers.",
            True),
        EmbeddedInterfaceInfo(
            BusType.UART, "Universal Asynchronous Receiver/Transmitter",
            "Asynchronous serial byte stream (TX/RX) at an agreed baud rate.",
            "Each byte is framed by start and stop bits; there is no shared clock.",
            "Radio transceiver data path, GNSS receivers, debug consoles, ESP32/Arduino links.",
            "Conceptual at electrical level. The radio byte stream is represented by the communication layer, "
            "and SerialLineHardwareAdapter shows a line-based serial protocol.",
            False),
        EmbeddedInterfaceInfo(
            BusType.CAN, "Controller Area Network",
            "Robust multi-master differential bus with message priorities and CRC.",
            "Nodes broadcast frames with identifiers; lower identifiers win arbitration.",
            "Larger spacecraft and some CubeSat platforms connect subsystems over CAN; also all electric vehicles.",
            "Conceptual only — the reference 3U design here does not use CAN.",
            False),
        EmbeddedInterfaceInfo(
            BusType.PWM, "Pulse-Width Modulation",
            "Digital pin switched on/off fast; the duty cycle sets the average power.",
            "Average output = duty cycle × supply voltage.",
            "Magnetorquer coil drive, heaters, reaction-wheel motor control.",
            "Conceptual only — attitude actuators are shown but not dynamically simulated.",
            False),
    )
}


# ---------------------------------------------------------------------------
# Register map ("datasheet" constants shared by hardware and drivers)
# ---------------------------------------------------------------------------
ADC_BITS = 12
ADC_MAX_COUNT = (1 << ADC_BITS) - 1
ADC_REF_V = 3.3
BATT_DIVIDER_RATIO = 3.0           # V_battery = V_adc × 3
TEMP_SENSOR_OFFSET_V = 0.5         # analog temperature sensor: 0.5 V at 0 °C
TEMP_SENSOR_V_PER_C = 0.010        # 10 mV / °C
FUEL_GAUGE_LSB_PERCENT = 1 / 256   # SOC register LSB
POWER_MONITOR_LSB_W = 0.002        # 2 mW per count
CURRENT_MONITOR_LSB_A = 0.001      # 1 mA per count, two's complement
DIGITAL_TEMP_LSB_C = 0.0078125     # 7.8125 m°C per count, two's complement

ADC_CH_BATT_V = 0
ADC_CH_TEMP_BATT = 1
ADC_CH_SUN = 2
I2C_FUEL_GAUGE = 0x36
I2C_SOLAR_MONITOR = 0x40
I2C_BATTERY_MONITOR = 0x41
I2C_LOAD_MONITOR = 0x44
I2C_OBC_TEMP = 0x48
SPI_CS_PAYLOAD = 0


@dataclass(frozen=True)
class RegisterDefinition:
    """One readable/writable hardware register."""

    bus: BusType
    device: int
    register: str
    channel: str
    description: str
    encoding: str


REGISTER_MAP: tuple[RegisterDefinition, ...] = (
    RegisterDefinition(BusType.ADC, ADC_CH_BATT_V, "DATA", "BATT_V", "Battery voltage via ÷3 divider",
                       "count = (V/3) / 3.3 V × 4095"),
    RegisterDefinition(BusType.ADC, ADC_CH_TEMP_BATT, "DATA", "TEMP_BATT", "Battery temperature sensor",
                       "count = (0.5 V + 0.01 V/°C × T) / 3.3 V × 4095"),
    RegisterDefinition(BusType.ADC, ADC_CH_SUN, "DATA", "SUN_SENSOR", "Coarse sun sensor photodiode",
                       "count = illumination × 4095"),
    RegisterDefinition(BusType.I2C, I2C_FUEL_GAUGE, "SOC", "BATT_SOC", "Fuel gauge state of charge",
                       "count = SOC % × 256 (16-bit unsigned)"),
    RegisterDefinition(BusType.I2C, I2C_SOLAR_MONITOR, "POWER", "SOLAR_P", "Solar array power",
                       "count = P / 2 mW (16-bit unsigned)"),
    RegisterDefinition(BusType.I2C, I2C_BATTERY_MONITOR, "CURRENT", "BATT_I", "Battery current, +charge",
                       "count = I / 1 mA (16-bit two's complement)"),
    RegisterDefinition(BusType.I2C, I2C_LOAD_MONITOR, "POWER", "LOAD_P", "Total load power",
                       "count = P / 2 mW (16-bit unsigned)"),
    RegisterDefinition(BusType.I2C, I2C_OBC_TEMP, "TEMP", "TEMP_OBC", "OBC board temperature",
                       "count = T / 7.8125 m°C (16-bit two's complement)"),
    RegisterDefinition(BusType.GPIO, GPIO_PAYLOAD_ENABLE, "OUT", "PAYLOAD_EN", "Payload load-switch enable",
                       "1 = on, 0 = off (read/write)"),
    RegisterDefinition(BusType.GPIO, GPIO_PAYLOAD_POWER_GOOD, "IN", "PAYLOAD_PG", "Payload power-good",
                       "1 = payload rail powered"),
    RegisterDefinition(BusType.SPI, SPI_CS_PAYLOAD, "STATUS", "PAYLOAD_STATUS", "Payload controller state",
                       "0 OFF, 1 WARMING_UP, 2 ACTIVE, 3 FAULT"),
    RegisterDefinition(BusType.SPI, SPI_CS_PAYLOAD, "IMAGE_COUNT", "PAYLOAD_IMAGES", "Images captured",
                       "16-bit unsigned counter"),
)


def _clamp_u16(value: float) -> int:
    return max(0, min(0xFFFF, int(round(value))))


def _clamp_s16(value: float) -> int:
    """Encode a signed value as 16-bit two's complement (saturating)."""
    integer = max(-0x8000, min(0x7FFF, int(round(value))))
    return integer & 0xFFFF


def _clamp_adc(value: float) -> int:
    return max(0, min(ADC_MAX_COUNT, int(round(value))))


def encode_engineering_value(channel: str, value: float) -> int:
    """Convert a physical sensor output into the raw register count (hardware side)."""
    if channel == "BATT_V":
        return _clamp_adc(value / BATT_DIVIDER_RATIO / ADC_REF_V * ADC_MAX_COUNT)
    if channel == "TEMP_BATT":
        return _clamp_adc((TEMP_SENSOR_OFFSET_V + TEMP_SENSOR_V_PER_C * value) / ADC_REF_V * ADC_MAX_COUNT)
    if channel == "SUN_SENSOR":
        return _clamp_adc(value * ADC_MAX_COUNT)
    if channel == "BATT_SOC":
        return _clamp_u16(value / FUEL_GAUGE_LSB_PERCENT)
    if channel in ("SOLAR_P", "LOAD_P"):
        return _clamp_u16(value / POWER_MONITOR_LSB_W)
    if channel == "BATT_I":
        return _clamp_s16(value / CURRENT_MONITOR_LSB_A)
    if channel == "TEMP_OBC":
        return _clamp_s16(value / DIGITAL_TEMP_LSB_C)
    raise KeyError(channel)


@dataclass(frozen=True)
class RegisterAccess:
    """Record of one register transaction (for the firmware window)."""

    time_s: float
    direction: str  # "READ" or "WRITE"
    bus: BusType
    device: int
    register: str
    raw: Optional[int]
    channel: str


# ---------------------------------------------------------------------------
# Hardware abstraction
# ---------------------------------------------------------------------------
class HardwareInterface(ABC):
    """The only way firmware touches hardware (hardware abstraction layer)."""

    name = "abstract"

    @abstractmethod
    def read_register(self, bus: BusType, device: int, register: str) -> Optional[int]:
        """Read a raw register. Returns ``None`` when the device does not respond."""

    @abstractmethod
    def write_register(self, bus: BusType, device: int, register: str, value: int) -> bool:
        """Write a raw register. Returns True when the device acknowledged."""

    def describe(self) -> str:
        """Short description shown in the UI."""
        return self.name


class SimulatedHardwareAdapter(HardwareInterface):
    """Hardware interface backed by the simulated :class:`SatelliteHardware`."""

    name = "Simulated hardware adapter"

    def __init__(self, hardware: "SatelliteHardware", log_length: int = 200) -> None:
        self.hardware = hardware
        self.access_log: deque[RegisterAccess] = deque(maxlen=log_length)
        self._lookup = {(r.bus, r.device, r.register): r for r in REGISTER_MAP}

    def _log(self, direction: str, bus: BusType, device: int, register: str, raw: Optional[int], channel: str) -> None:
        self.access_log.append(RegisterAccess(self.hardware.time_s, direction, bus, device, register, raw, channel))

    def read_register(self, bus: BusType, device: int, register: str) -> Optional[int]:
        definition = self._lookup.get((bus, device, register))
        if definition is None:
            self._log("READ", bus, device, register, None, "?")
            return None  # no such device: behaves like a NACK / floating input
        channel = definition.channel
        hw = self.hardware
        raw: Optional[int]
        if channel == "PAYLOAD_EN":
            raw = int(hw.obc.read_gpio_output(GPIO_PAYLOAD_ENABLE))
        elif channel == "PAYLOAD_PG":
            raw = int(hw.payload_powered)
        elif channel == "PAYLOAD_STATUS":
            raw = hw.payload.state.value
        elif channel == "PAYLOAD_IMAGES":
            raw = hw.payload.images_captured & 0xFFFF
        else:
            reading = hw.sensors[channel].measure(hw.true_value(channel), hw.sensor_rng)
            raw = None if reading.measured_value is None else encode_engineering_value(channel, reading.measured_value)
        self._log("READ", bus, device, register, raw, channel)
        return raw

    def write_register(self, bus: BusType, device: int, register: str, value: int) -> bool:
        if bus is BusType.GPIO and device == GPIO_PAYLOAD_ENABLE and register == "OUT":
            self.hardware.obc.write_gpio(GPIO_PAYLOAD_ENABLE, bool(value))
            self._log("WRITE", bus, device, register, int(bool(value)), "PAYLOAD_EN")
            return True
        self._log("WRITE", bus, device, register, value, "?")
        return False

    def kick_watchdog(self) -> None:
        """Watchdog kick (a dedicated hardware line on most MCUs)."""
        self.hardware.obc.kick_watchdog()


class SerialLineHardwareAdapter(HardwareInterface):
    """Template for a *physical* device that reports values as text lines.

    A microcontroller such as an ESP32 or Arduino can print lines like
    ``BATT_V=7.412`` over USB serial. Give this adapter any callable that
    returns the next line (for example ``serial_port.readline`` from pyserial,
    or a list iterator in tests). The adapter converts the latest engineering
    values back into raw register counts, so the **unchanged firmware drivers**
    can read them.

    Writes are refused by default: real hardware control must be enabled
    deliberately after electrical protection and verification (see
    documentation/HARDWARE_INTEGRATION.md).
    """

    name = "Serial-line hardware adapter (external device)"

    def __init__(self, line_source: Callable[[], str], allow_writes: bool = False) -> None:
        self._line_source = line_source
        self.allow_writes = allow_writes
        self.latest: dict[str, float] = {}
        self.lines_received = 0
        self._lookup = {(r.bus, r.device, r.register): r for r in REGISTER_MAP}

    def poll(self, max_lines: int = 50) -> int:
        """Read up to ``max_lines`` available lines; returns how many were parsed."""
        parsed = 0
        for _ in range(max_lines):
            line = self._line_source()
            if not line:
                break
            if isinstance(line, bytes):
                line = line.decode("ascii", errors="replace")
            key, sep, text = line.strip().partition("=")
            if not sep:
                continue
            try:
                self.latest[key.strip().upper()] = float(text)
                parsed += 1
            except ValueError:
                continue
        self.lines_received += parsed
        return parsed

    def read_register(self, bus: BusType, device: int, register: str) -> Optional[int]:
        definition = self._lookup.get((bus, device, register))
        if definition is None or definition.channel not in self.latest:
            return None
        value = self.latest[definition.channel]
        try:
            return encode_engineering_value(definition.channel, value)
        except KeyError:
            return int(value)

    def write_register(self, bus: BusType, device: int, register: str, value: int) -> bool:
        """Refuse all writes. Extend deliberately (with interlocks) for real hardware."""
        return False


def iter_line_source(lines: Iterable[str]) -> Callable[[], str]:
    """Turn a list of lines into a ``readline``-style callable (for tests/demos)."""
    iterator = iter(lines)
    return lambda: next(iterator, "")
