"""Simulated peripherals of the reminder device.

These classes model BEHAVIOUR only. They deliberately say nothing about GPIO pins,
bus addresses, display resolution, LED colours, audio codec/amplifier parts or
electrical characteristics: those come from the confirmed hardware design and are
the firmware developer's decision.

- Rtc      : the device clock (battery-backed RTC and/or network time). Knows whether
             the time is valid and where it was last set from ("ntp" or "rtc").
- Display  : the OLED, simulated as a small text screen (DISPLAY_COLS x DISPLAY_ROWS).
- Led      : one logical status indicator with named patterns.
- Audio    : I2S audio output, simulated as a log of playback events.
- Buttons  : two buttons, OK and LATER, with short press and long press (hold).
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

DISPLAY_COLS = 20  # simulation only; the real panel's text capacity depends on its size and font
DISPLAY_ROWS = 4


def host_now() -> datetime:
    return datetime.now(UTC)


class Rtc:
    """Device timekeeping.

    - At boot the time comes from the battery-backed RTC (time_source "rtc") if it kept time.
    - When the network is available the time is set from network time (time_source "ntp")
      and written back to the RTC.
    - If the RTC lost power and there is no network, the time is INVALID: the device must
      not fire reminders or create events with a made-up timestamp.
    """

    def __init__(self, base: Callable[[], datetime] = host_now, valid: bool = True) -> None:
        self._base = base
        self.offset = timedelta(0)  # simulated drift / error of the device clock
        self.valid = valid
        self.source: str | None = "rtc" if valid else None
        self.last_network_sync: datetime | None = None

    def now(self) -> datetime:
        return self._base() + self.offset

    def set_from_network(self, server_time: datetime) -> None:
        self.offset = server_time - self._base()
        self.valid, self.source = True, "ntp"
        self.last_network_sync = server_time

    def power_loss(self) -> None:
        """Simulate an RTC that lost its backup power: time unknown until network sync."""
        self.valid, self.source = False, None

    def reboot(self) -> None:
        """After a reboot the clock comes from the RTC again (if it is still valid)."""
        if self.valid:
            self.source = "rtc"

    def drift(self, seconds: float) -> None:
        self.offset += timedelta(seconds=seconds)


class Display:
    def __init__(self, echo: Callable[[str], None] | None = None) -> None:
        self.lines: list[str] = [""] * DISPLAY_ROWS
        self.echo = echo

    def show(self, *lines: str, echo: bool = False) -> None:
        rows = [str(x)[:DISPLAY_COLS] for x in lines][:DISPLAY_ROWS]
        rows += [""] * (DISPLAY_ROWS - len(rows))
        self.lines = rows
        if echo and self.echo:
            self.echo(self.render())

    def render(self) -> str:
        border = "+" + "-" * DISPLAY_COLS + "+"
        return "\n".join([border, *("|" + r.ljust(DISPLAY_COLS) + "|" for r in self.lines), border])


class Led:
    """Logical LED patterns (map to the real LED(s) once the hardware is confirmed)."""

    PATTERNS = {
        "off": "off",
        "pairing": "slow blink - waiting to be paired",
        "reminder": "fast blink - medicine reminder active",
        "snoozed": "short pulse - a snoozed reminder is pending",
        "offline": "double blink - no network; events are stored on the device",
        "clock_error": "steady - clock not set, reminders paused",
        "identify": "rapid blink - caretaker pressed Identify",
        "ok": "steady on - idle, connected",
    }

    def __init__(self, echo: Callable[[str], None] | None = None) -> None:
        self.state = "off"
        self.history: list[str] = []
        self.echo = echo

    def set(self, state: str) -> None:
        if state not in self.PATTERNS:
            raise ValueError(state)
        if state != self.state:
            self.state = state
            self.history.append(state)


class Audio:
    """I2S audio output, simulated as playback events.

    Clips: "chime" (reminder), "confirm" (button accepted), "snooze" (snooze accepted),
    "voice:<recording_id>" (Phase 5 family voice clip from local flash), "builtin:reminder"
    (fallback message flashed with the firmware).

    SIMULATION ONLY: nothing is sent to a speaker. play_wav() checks that the clip is the
    format the I2S path expects (16 kHz, 16-bit, mono PCM WAV) and logs its duration.
    Real I2S playback must be tested on the hardware.
    """

    def __init__(self, echo: Callable[[str], None] | None = None) -> None:
        self.log: list[tuple[str, str]] = []  # (action, clip)
        self.playing: str | None = None
        self.echo = echo

    def play(self, clip: str) -> None:
        self.playing = clip
        self.log.append(("play", clip))
        if self.echo:
            self.echo(f"  [I2S audio] play {clip}")

    def play_wav(self, clip: str, data: bytes) -> float:
        import io
        import wave

        with wave.open(io.BytesIO(data)) as w:
            params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if params != (1, 2, 16000):
                raise ValueError(f"clip {clip} is not 16 kHz 16-bit mono: {params}")
            seconds = w.getnframes() / 16000
        self.playing = clip
        self.log.append(("play", clip))
        if self.echo:
            self.echo(f"  [I2S audio] play {clip} ({seconds:.1f} s, 16 kHz 16-bit mono)")
        return seconds

    def stop(self) -> None:
        if self.playing:
            self.log.append(("stop", self.playing))
            self.playing = None


class Buttons:
    """Two buttons. A press shorter than the hold time is a short press; holding it at
    least `hold_seconds` is a long press. The hold time is a firmware setting."""

    OK, LATER = "OK", "LATER"

    def __init__(self, hold_seconds: float = 2.0) -> None:
        self.hold_seconds = hold_seconds

    def classify(self, held_seconds: float) -> str:
        return "long" if held_seconds >= self.hold_seconds else "short"
