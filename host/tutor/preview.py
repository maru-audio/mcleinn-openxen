"""Silent preview: how soft and hard strokes would sound with other sound settings, measured
without anyone hearing it, and the settings put back.

For each setting (the current one first) one key plays a ladder of strokes from very soft to
very hard, each held a moment, through xentool's `/api/replay` like presses. The piano's output
is muted at the very end of its chain (host/synth/sc_start.scd) and the output meter right
before the mute measures what would have sounded: each stroke's attack peak and its loudness
while held. The answer says how far apart the softest and the hardest stroke come out and
whether they stay in order.

It needs a quiet keyboard: it starts only when nobody has played for a few seconds, and it
stops (sound back, settings back) the moment another key is struck. The mute also ends by
itself in the piano after the preview's planned length, should the tutor die midway.
"""

from __future__ import annotations

import math
import time

from .studio import Studio, StudioError
from .trace import OutputMeter
from .xt import XentoolError


class PreviewError(RuntimeError):
    pass


STROKES = (8, 20, 40, 64, 90, 127)
HOLD_S = 1.0                # each stroke is held this long
GAP_S = 0.6                 # then silence before the next
SETTLE_S = 0.4              # after a settings change
ATTACK_S = 0.35             # the attack peak is looked for this long after the stroke
QUIET_S = 4.0               # nobody may have played for this long before a preview
MAX_CANDIDATES = 4
SILENT = 10 ** (-75 / 20)   # the sound comes back once the muted output is below -75 dB


def _db(x: float) -> float:
    return round(20 * math.log10(x), 1) if x > 1e-5 else -100.0


class Preview:
    def __init__(self, tutor, studio: Studio, meter: OutputMeter):
        self.tutor = tutor
        self.studio = studio
        self.meter = meter

    def preview(self, settings: list | dict | None = None, pressure: str = "full") -> dict:
        candidates = self._candidates(settings)
        pressure = (pressure or "full").strip().lower()
        if pressure not in ("full", "none"):
            raise PreviewError('pressure is "full" (pressed down after the stroke, as most players do) or "none"')
        kb = self.tutor.keyboard
        key = kb.centre()
        if self.tutor.recent_notes(QUIET_S) or self.tutor.client.held():
            raise PreviewError(f"the player is playing: ask for a pause of about {self._length(len(candidates) + 1):.0f} "
                               "seconds, then call again (the preview is silent, but it would silence their playing)")
        if self.meter.levels(1) is None:
            raise PreviewError("the piano's output meter does not answer: the piano must be started through sc_start.scd")
        state, _ = self.studio._state()
        touched = sorted({n for c in candidates for n in c["values"]})
        original = {n: state[n] for n in touched if n in state}
        length = self._length(len(candidates) + 1)
        if not self.meter.mute(length + 5):
            raise PreviewError("the piano cannot be muted for a preview: it needs the sc_start.scd of 2026-11-30 or later")
        results, stopped = [], None
        try:
            for c in [{"name": "now", "values": {}}] + candidates:
                if c["values"]:
                    self.studio._call("POST", "/api/batch", {"params": {**original, **c["values"]}})
                elif original:
                    self.studio._call("POST", "/api/batch", {"params": original})
                time.sleep(SETTLE_S)
                starts, stopped = self._ladder(key, pressure)
                if stopped:
                    break
                results.append(self._measure(c, starts))
        finally:
            try:
                if original:
                    self.studio._call("POST", "/api/batch", {"params": original})
            finally:
                self._wait_for_silence()
                self.meter.mute(0)
                self.tutor._checked = time.monotonic()     # the test strokes are not the player's playing
        if stopped:
            raise PreviewError(f"stopped: {stopped}. The sound and the settings are as before.")
        best = max(results, key=lambda r: (r["in_order"], r["soft_to_hard_db"]))
        return {
            "strokes": list(STROKES),
            "played": f"one key ({kb.tuning.name(key.pitch)}), each stroke held {HOLD_S} s"
                      + (", pressed down fully right after the stroke" if pressure == "full" else ", no pressure"),
            "results": results,
            "how_to_read": "attack_db / held_db per stroke, dB below the loudest possible (0); soft_to_hard_db = "
                           "hardest minus softest (about 20 is a piano's range); in_order = each stronger stroke "
                           "at least as loud as the one before; loudest_db near 0 is at the limit",
            "widest_in_order": "the current setting" if best["setting"] == "now" else best["setting"],
            "heard": "nothing: the output was muted; the settings are back as they were. "
                     "studio set applies the one you choose; let the player confirm by playing",
        }

    # -- parts --------------------------------------------------------------------------------

    def _wait_for_silence(self, limit_s: float = 3.0) -> None:
        """Keep the mute until the last test stroke has died away (its release and the room),
        so nothing of it is heard when the sound comes back."""
        end = time.monotonic() + limit_s
        while time.monotonic() < end:
            rows = self.meter.levels(0.2)
            if not rows or max(r[1] for r in rows) < SILENT:
                return
            time.sleep(0.1)

    def _candidates(self, settings) -> list[dict]:
        if not settings:
            raise PreviewError('give settings to compare with the current ones, e.g. [{"pressAmp": 0}, '
                               '{"pressAmp": 0.3, "velSensitivity": 1.3}] (studio names and ranges)')
        if isinstance(settings, dict):
            settings = [settings]
        if len(settings) > MAX_CANDIDATES:
            raise PreviewError(f"at most {MAX_CANDIDATES} settings at a time")
        out = []
        for i, s in enumerate(settings):
            if not isinstance(s, dict):
                raise PreviewError("each setting is an object of studio values")
            name = s.get("name") if isinstance(s.get("name"), str) else None
            values = s.get("values") if isinstance(s.get("values"), dict) else {k: v for k, v in s.items() if k != "name"}
            try:
                out.append({"name": name or ", ".join(f"{k} {v}" for k, v in values.items()), "values": self.studio._read(values)})
            except StudioError as e:
                raise PreviewError(f"setting {i + 1}: {e}") from e
        return out

    @staticmethod
    def _length(runs: int) -> float:
        return runs * (SETTLE_S + len(STROKES) * (HOLD_S + GAP_S) + 0.3)

    def _ladder(self, key, pressure: str) -> tuple[list[float], str | None]:
        client = self.tutor.client
        address = [key.board, key.key]
        starts = []
        try:
            for v in STROKES:
                starts.append(time.monotonic())
                client.replay({"on": [{"board": key.board, "key": key.key, "velocity": v, "ms": 5000}]})
                if pressure == "full":
                    for p in (60, 127):
                        time.sleep(0.02)
                        client.replay({"pressure": [{"board": key.board, "key": key.key, "value": p}]})
                time.sleep(HOLD_S - (0.04 if pressure == "full" else 0))
                client.replay({"off": [address]})
                time.sleep(GAP_S)
                others = [n for n in self.tutor.recent_notes(HOLD_S + GAP_S + 0.5) if n["key"] != key.id]
                if others or any(tuple(a) != (key.board, key.key) for a in client.held()):
                    return starts, "the player struck a key"
        except XentoolError as e:
            try:
                client.replay({"off": [address]})
            except XentoolError:
                pass
            return starts, f"the keyboard program refused the test strokes ({e})"
        time.sleep(0.3)
        return starts, None

    def _measure(self, c: dict, starts: list[float]) -> dict:
        asked = time.monotonic()
        rows = self.meter.levels(asked - starts[0] + 1) or []
        at = [(asked - age, level, rms) for age, level, rms, _ in rows]
        attack, held = [], []
        for s in starts:
            peaks = [lv for t, lv, _ in at if s <= t <= s + ATTACK_S]
            body = [r for t, _, r in at if s + HOLD_S / 2 <= t <= s + HOLD_S]
            attack.append(_db(max(peaks, default=0)))
            held.append(_db(math.sqrt(sum(r * r for r in body) / len(body))) if body else -100.0)
        return {"setting": c["name"], **({"values": c["values"]} if c["values"] else {}),
                "attack_db": attack, "held_db": held,
                "soft_to_hard_db": round(attack[-1] - attack[0], 1),
                "held_soft_to_hard_db": round(held[-1] - held[0], 1),
                "in_order": all(b >= a - 1.0 for a, b in zip(attack, attack[1:])),
                "loudest_db": max(attack)}
