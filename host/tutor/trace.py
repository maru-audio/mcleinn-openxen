"""What happened in the last seconds, input next to output: each note with its stroke and
its pressure over time (aftertouch, as xentool sent it to the synth), and the piano's output
level, loudness and brightness as the synth produced it (the meter of host/synth/sc_start.scd,
measured inside SuperCollider, not by a microphone).

Nothing here runs unless asked: xentool keeps its pressure log and the piano's sclang its
meter values anyway (about the last minute each); a call reads them once.
"""

from __future__ import annotations

import math
import socket
import struct
import time

from .session import dynamic_mark
from .xt import XentoolError

PATH_POINTS = 8         # pressure points per note
NOTES_MAX = 40          # newest notes in one answer
SOUND_POINTS = 40       # output points in one answer
SILENT_DB = -70.0


def _osc(address: str, *floats: float) -> bytes:
    def pad(b: bytes) -> bytes:
        return b + b"\0" * (4 - len(b) % 4)
    return pad(address.encode()) + pad(("," + "f" * len(floats)).encode()) + b"".join(struct.pack(">f", f) for f in floats)


def _parse(data: bytes) -> tuple[str, list[float]]:
    end = data.index(b"\0")
    address = data[:end].decode()
    i = (end // 4 + 1) * 4
    tend = data.index(b"\0", i)
    tags = data[i + 1:tend].decode()
    i = (tend // 4 + 1) * 4
    out: list[float] = []
    for t in tags:
        if t in "fi":
            out.append(struct.unpack(">f" if t == "f" else ">i", data[i:i + 4])[0])
            i += 4
        elif t == "d":
            out.append(struct.unpack(">d", data[i:i + 8])[0])
            i += 8
        else:
            break
    return address, out


class OutputMeter:
    """The output meter of a SuperCollider program started through host/synth/sc_start.scd."""

    def __init__(self, host: str = "127.0.0.1", port: int = 57120, timeout: float = 1.0):
        self.host, self.port, self.timeout = host, port, timeout

    def levels(self, seconds: float) -> list[tuple[float, float, float, float]] | None:
        """[(seconds ago, level, rms, brightness Hz)] oldest first; None if nobody answers."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(self.timeout)
            try:
                s.sendto(_osc("/openxen/levels", float(seconds)), (self.host, self.port))
                rows: list[tuple[float, float, float, float]] = []
                chunks, got = None, 0
                while chunks is None or got < chunks:
                    address, a = _parse(s.recv(65536))
                    if address != "/openxen/levels.reply":
                        continue
                    chunks, got = int(a[2]), got + 1
                    data = a[3:]
                    rows += [tuple(data[k:k + 4]) for k in range(0, len(data) - 3, 4)]
                return rows
            except OSError:         # timeout, or nothing listening on that port
                return None


    def mute(self, seconds: float) -> bool:
        """Keep the output from the speakers for at most `seconds` (0: sound again) while the meter
        goes on measuring. True if the piano did it (a meter is running there)."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(self.timeout)
            try:
                s.sendto(_osc("/openxen/mute", float(seconds)), (self.host, self.port))
                while True:
                    address, a = _parse(s.recv(65536))
                    if address == "/openxen/mute.reply":
                        return bool(a and a[0])
            except OSError:
                return False


def _db(x: float) -> float:
    return round(20 * math.log10(x), 1) if x > 1e-5 else -100.0


def _path(points: list[tuple[float, int]]) -> list[list]:
    """At most PATH_POINTS of (seconds after the stroke, pressure), always with the first,
    the highest and the last."""
    if len(points) <= PATH_POINTS:
        return [[round(t, 2), v] for t, v in points]
    keep = {0, len(points) - 1, max(range(len(points)), key=lambda i: points[i][1])}
    step = (len(points) - 1) / (PATH_POINTS - 1)
    keep |= {round(i * step) for i in range(PATH_POINTS)}
    return [[round(points[i][0], 2), points[i][1]] for i in sorted(keep)]


class Trace:
    def __init__(self, tutor, meter: OutputMeter | None = None):
        self.tutor = tutor
        self.meter = meter or OutputMeter()

    def trace(self, seconds: float = 10.0) -> dict:
        seconds = max(1.0, min(float(seconds), 60.0))
        now = time.monotonic()
        notes = self.tutor.recent_notes(seconds)
        kb = self.tutor.keyboard
        out: dict = {"window": f"the last {seconds:.0f} seconds", "times": "seconds ago, or seconds after the stroke inside a note"}

        # pressure per key, on the tutor's clock
        by_key: dict[str, list[tuple[float, int]]] = {}
        pressure_note = None
        try:
            got = self.tutor.client.pressure(seconds)
            for t_us, board, key, value in got.get("samples") or []:
                k = kb.at_address(board, key)
                if k is not None:
                    by_key.setdefault(k.id, []).append((now - (got["now_us"] - t_us) / 1e6, int(value)))
        except (XentoolError, AttributeError):
            pressure_note = "the keyboard program reports no pressure"
        if not by_key and pressure_note is None:
            pressure_note = "no pressure in this time: aftertouch off, keys not pressed on, or a keyboard that does not report it"

        rows = []
        for n in notes[-NOTES_MAX:]:
            end = n["end"] if n["end"] is not None else now
            row: dict = {"s_ago": round(now - n["start"], 2), "note": kb.tuning.name(n["pitch"]),
                         "held_s": round(end - n["start"], 2)}
            if n["end"] is None:
                row["still_held"] = True
            if n.get("velocity"):
                row["stroke"] = [n["velocity"], dynamic_mark(n["velocity"])]
            mine = [(t - n["start"], v) for t, v in by_key.get(n["key"], []) if n["start"] - 0.15 <= t <= end + 0.05]
            if mine:
                row["pressure"] = {"max": max(v for _, v in mine), "path": _path(mine)}
            rows.append(row)
        out["notes"] = rows
        if len(notes) > NOTES_MAX:
            out["earlier_notes_left_out"] = len(notes) - NOTES_MAX
        if pressure_note:
            out["pressure"] = pressure_note
        out["pressure_scale"] = "0 (none) to 127 (full)"

        levels = self.meter.levels(seconds)
        if levels is None:
            out["sound"] = ("the piano's output meter does not answer: the piano must be started by play.bat "
                            "(through host/synth/sc_start.scd)")
            return out
        step = max(0.1, round(seconds / SOUND_POINTS / 0.05) * 0.05)
        bins: dict[int, list[tuple[float, float, float]]] = {}
        for age, level, rms, centroid in levels:
            if age <= seconds:
                bins.setdefault(int(age / step), []).append((level, rms, centroid))
        points = []
        for b in sorted(bins, reverse=True):         # oldest first
            vals = bins[b]
            level = max(v[0] for v in vals)
            power = sum(v[1] ** 2 for v in vals) / len(vals)
            loud = _db(math.sqrt(power))
            bright = None
            if loud > SILENT_DB and power > 0:
                bright = round(sum(v[2] * v[1] ** 2 for v in vals) / (power * len(vals)))
            points.append([round((b + 0.5) * step, 2), _db(level), loud, bright])
        out["sound"] = {
            "of": "the piano's output as the synth makes it (before the computer's volume): level = peaks, "
                  "loudness = average, both in dB below the loudest possible (0); brightness = where the "
                  "sound's energy sits, in Hz (none when silent)",
            "every_s": step, "points": ["s_ago", "level_db", "loudness_db", "brightness_hz"],
            "values": points,
            "peak_db": max((p[1] for p in points), default=-100.0),
        }
        return out
