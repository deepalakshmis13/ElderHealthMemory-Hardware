"""Phase 5: convert an uploaded voice recording into the device clip format.

Device format (what the ESP32-S3 plays over I2S, and what the simulator verifies):
    WAV (RIFF), PCM, 16-bit signed little-endian, mono, 16 000 Hz
    = 32 000 bytes per second of audio + 44-byte header
    max 15 s  -> at most 480 044 bytes per clip

Input: a PCM WAV file (8-bit unsigned, 16-bit, 24-bit or 32-bit integer, or 32-bit float;
mono or stereo; 8-48 kHz). The web recorder produces 16-bit mono WAV in the browser, so no
ffmpeg is needed. Compressed formats (WebM/Opus, MP4/AAC, MP3) are refused with a clear
message.

Processing: downmix to mono -> low-pass + resample to 16 kHz -> trim leading/trailing
silence -> peak-normalise (gain capped, so background hiss is not blown up) -> 10 ms fades
-> 16-bit PCM WAV. Everything uses the standard library and NumPy.
"""

import io
import struct
import wave
from dataclasses import dataclass

import numpy as np

DEVICE_RATE = 16_000
DEVICE_BITS = 16
DEVICE_CHANNELS = 1
WAV_HEADER_BYTES = 44
MIN_SECONDS = 1.0
MAX_SECONDS = 15.0
MAX_DEVICE_BYTES = WAV_HEADER_BYTES + int(MAX_SECONDS * DEVICE_RATE) * 2  # 480 044
DEVICE_FORMAT = "wav_pcm_s16le_mono_16000"

SILENCE_DBFS = -40.0  # below this (relative to full scale) counts as silence
KEEP_PADDING_S = 0.15  # silence kept before/after speech
TARGET_PEAK = 10 ** (-1.0 / 20)  # -1 dBFS
MAX_GAIN = 8.0  # never amplify more than ~18 dB


class AudioError(ValueError):
    """A recording that cannot be used; the message is safe to show to the user."""


@dataclass
class DeviceClip:
    wav: bytes
    duration_s: float
    original_rate: int
    original_channels: int


def _read_wav(data: bytes) -> tuple[np.ndarray, int, int]:
    """Returns float32 samples (frames, channels) in [-1, 1], sample rate, channels."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise AudioError("Only WAV recordings are accepted. Use the recorder in the app, or upload a .wav file.")
    fmt_tag = None
    pos = 12
    while pos + 8 <= len(data):  # find the fmt chunk to support float WAV (stdlib `wave` refuses it)
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if cid == b"fmt ":
            fmt_tag = struct.unpack("<H", data[pos + 8:pos + 10])[0]
            break
        pos += 8 + size + (size & 1)
    if fmt_tag == 3:  # IEEE float
        return _read_float_wav(data)
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError, struct.error) as exc:
        raise AudioError("This WAV file could not be read. Record again or use a PCM WAV file.") from exc
    _check_params(channels, rate)
    if width == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = (np.where(v >= 1 << 23, v - (1 << 24), v)).astype(np.float32) / float(1 << 23)
    elif width == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / float(1 << 31)
    else:
        raise AudioError("Unsupported WAV sample size.")
    usable = (len(x) // channels) * channels
    return x[:usable].reshape(-1, channels), rate, channels


def _read_float_wav(data: bytes) -> tuple[np.ndarray, int, int]:
    pos, channels, rate, bits, samples = 12, None, None, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            _, channels, rate, _, _, bits = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            samples = body
        pos += 8 + size + (size & 1)
    if channels is None or samples is None or bits != 32:
        raise AudioError("This WAV file could not be read.")
    _check_params(channels, rate)
    x = np.frombuffer(samples[: len(samples) // 4 * 4], dtype="<f4").astype(np.float32)
    usable = (len(x) // channels) * channels
    return np.clip(np.nan_to_num(x[:usable]), -1, 1).reshape(-1, channels), rate, channels


def _check_params(channels: int, rate: int) -> None:
    if channels not in (1, 2):
        raise AudioError("Use a mono or stereo recording.")
    if not 8000 <= rate <= 48000:
        raise AudioError("Unsupported sample rate (use 8 000–48 000 Hz).")


def _resample(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == DEVICE_RATE:
        return x
    if rate > DEVICE_RATE:  # windowed-sinc low-pass at the new Nyquist frequency (anti-aliasing)
        cutoff = 0.45 * DEVICE_RATE / rate
        n = np.arange(-64, 65)
        h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(len(n))
        x = np.convolve(x, h / h.sum(), mode="same").astype(np.float32)
    n_out = int(round(len(x) * DEVICE_RATE / rate))
    t = np.arange(n_out) * (rate / DEVICE_RATE)
    return np.interp(t, np.arange(len(x)), x).astype(np.float32)


def _trim(x: np.ndarray) -> np.ndarray:
    win = int(0.02 * DEVICE_RATE)  # 20 ms frames
    if len(x) < win:
        return x[:0]
    frames = x[: len(x) // win * win].reshape(-1, win)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    loud = np.nonzero(20 * np.log10(rms) > SILENCE_DBFS)[0]
    if len(loud) == 0:
        return x[:0]
    pad = int(KEEP_PADDING_S * DEVICE_RATE)
    return x[max(0, loud[0] * win - pad): min(len(x), (loud[-1] + 1) * win + pad)]


def _to_wav(x: np.ndarray) -> bytes:
    pcm = np.clip(np.round(x * 32767), -32768, 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(DEVICE_CHANNELS)
        w.setsampwidth(DEVICE_BITS // 8)
        w.setframerate(DEVICE_RATE)
        w.writeframes(pcm)
    return buf.getvalue()


def to_device_clip(data: bytes, max_seconds: float = MAX_SECONDS) -> DeviceClip:
    """`max_seconds`: 15 for reminder clips (device budget); journals allow longer notes."""
    x, rate, channels = _read_wav(data)
    if len(x) / rate > max(60, 2 * max_seconds):
        raise AudioError(f"The recording is far too long. Keep it under {max_seconds:g} seconds.")
    mono = x.mean(axis=1).astype(np.float32)
    mono = mono - float(mono.mean())  # remove DC offset
    y = _trim(_resample(mono, rate))
    duration = len(y) / DEVICE_RATE
    if duration < MIN_SECONDS:
        raise AudioError("No clear speech was found. Record at least 1 second, closer to the microphone.")
    if duration > max_seconds + 1e-6:
        raise AudioError(f"The recording is {duration:.1f} seconds after removing silence. "
                         f"Keep it to {max_seconds:g} seconds or less.")
    peak = float(np.abs(y).max())
    if peak > 0:
        y = y * min(MAX_GAIN, TARGET_PEAK / peak)
    fade = int(0.01 * DEVICE_RATE)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)
    y[:fade] *= ramp
    y[-fade:] *= ramp[::-1]
    wav = _to_wav(y)
    assert max_seconds > MAX_SECONDS or len(wav) <= MAX_DEVICE_BYTES
    return DeviceClip(wav=wav, duration_s=round(duration, 2), original_rate=rate, original_channels=channels)


def check_device_wav(data: bytes) -> float:
    """Validate a stored device clip; returns its duration. Used by tests and the simulator."""
    with wave.open(io.BytesIO(data)) as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (DEVICE_CHANNELS, DEVICE_BITS // 8, DEVICE_RATE):
            raise AudioError("Not a device clip")
        return w.getnframes() / DEVICE_RATE
