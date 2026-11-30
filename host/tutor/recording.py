"""Recorded playing for the tutor: what was played in an earlier stretch of time, and playing it
back on the real instrument.

The source is the tutor's own log (calllog.py, build/tutor-log/*.jsonl): every key press and
release as xentool reported it (with the raw stroke - peak speed and deepest travel - where
xentool measures it), the pressure values xentool sent to the synth (fetched in batches), and
every tool call, so the touch and studio changes of the time are known. Files of the same form
may be added to the folder (an import of an older session); all are read.

`replay` sends the recorded strokes to xentool's `/api/replay`, which plays them through the
layout like presses: the real synth sounds them, `played` and `trace` see them as playing. A
stroke with its raw measurement gets its velocity from the touch settings in force now, so a
change of the touch can be heard on the same playing; without it the recorded velocity is used.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from .session import dynamic_mark
from .studio import parse_time
from .trace import _path
from .xt import XentoolError


class RecordingError(RuntimeError):
    pass


GAP_S = 300                 # a pause this long ends a stretch of playing
NOTES_MAX = 40              # notes in one `get` answer
REPLAY_MAX_S = 600          # longest window `replay` plays
BATCH_S = 0.01              # replay sends what is due every 10 ms
SETTINGS_TOOLS = ("touch", "studio")


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def parse_start(text: str, now: datetime | None = None) -> datetime:
    """A start time: '2026-11-29 22:36', '22:36' (today), 'yesterday 22:36', '2026-11-29' (that day's start)."""
    t = text.strip()
    if len(t) == 10 and t[4] == "-" and t[7] == "-":
        return datetime.strptime(t, "%Y-%m-%d")
    if t.lower() in ("yesterday", "today"):
        day = (now or datetime.now()) - timedelta(days=1 if t.lower() == "yesterday" else 0)
        return datetime(day.year, day.month, day.day)
    return parse_time(t, now)


class Recording:
    def __init__(self, tutor, log_dir: str | Path):
        self.tutor = tutor
        self.log_dir = Path(log_dir)
        self._replay: tuple[threading.Thread, threading.Event] | None = None

    # -- reading the logs --------------------------------------------------------------------------

    def _records(self, start: datetime | None = None, end: datetime | None = None, kinds=("key", "pressure", "call")):
        """Records of these kinds, oldest first, between start and end (a pressure batch is kept
        when any of its samples may fall inside)."""
        out = []
        if not self.log_dir.is_dir():
            return out
        lo = (start - timedelta(seconds=90)).isoformat() if start else ""
        hi = (end + timedelta(seconds=90)).isoformat() if end else "9999"
        for f in sorted(self.log_dir.glob("*.jsonl")):
            with f.open(encoding="utf-8") as fh:
                for line in fh:
                    if '"kind":"' not in line and '"kind": "' not in line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("kind") in kinds and lo <= r.get("t", "") <= hi:
                        out.append(r)
        out.sort(key=lambda r: r["t"])
        if "key" in kinds:
            spans = self._preview_spans(lo, hi)
            if spans:
                out = [r for r in out if r.get("kind") != "key" or not any(a <= r["t"] <= b for a, b in spans)]
        return out

    def _preview_spans(self, lo: str, hi: str) -> list[tuple[str, str]]:
        """(start, end) of every silent preview between lo and hi: its test strokes are not playing."""
        calls, spans = {}, []
        for f in sorted(self.log_dir.glob("*.jsonl")):
            with f.open(encoding="utf-8") as fh:
                for line in fh:
                    if '"preview"' not in line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if not lo <= r.get("t", "") <= hi:
                        continue
                    if r.get("kind") == "call":
                        calls[r.get("id")] = r["t"]
                    elif r.get("kind") == "result" and r.get("id") in calls:
                        spans.append((calls.pop(r["id"]), r["t"]))
        # a preview that never answered (the tutor stopped): at most its longest length
        return spans + [(a, (_when(a) + timedelta(seconds=120)).isoformat(timespec="milliseconds")) for a in calls.values()]

    @staticmethod
    def _pressure_samples(records) -> list[tuple[datetime, int, int, int]]:
        """(time, board, key, value) of every pressure value in these records."""
        out = []
        for r in records:
            if r.get("kind") != "pressure":
                continue
            t0, now_us = _when(r["t"]), r.get("now_us", 0)
            for t_us, b, k, v in r.get("samples") or []:
                out.append((t0 - timedelta(microseconds=now_us - t_us), b, k, v))
        out.sort()
        return out

    def _window(self, start: str | None, end: str | None, minutes: float | None) -> tuple[datetime, datetime]:
        now = datetime.now()
        if minutes is not None:
            if not 0 < float(minutes) <= 24 * 60:
                raise RecordingError("minutes must be between 1 and 1440")
            if start:
                s = parse_start(start, now)
                return s, s + timedelta(minutes=float(minutes))
            return now - timedelta(minutes=float(minutes)), now
        if not start:
            raise RecordingError("give start (and end), or minutes; list shows the recorded stretches")
        s = parse_start(start, now)
        e = parse_time(end, now) if end else s + timedelta(minutes=10)
        if e <= s:
            raise RecordingError("end must come after start")
        return s, e

    def _notes(self, records, start: datetime, end: datetime) -> list[dict]:
        """Notes struck inside the window: when, which key and pitch, how long, the stroke."""
        open_: dict[tuple[int, int], dict] = {}
        notes = []
        for r in records:
            if r.get("kind") != "key":
                continue
            t, addr = _when(r["t"]), (r.get("board"), r.get("key"))
            if r.get("event") == "on":
                n = {"t": t, "board": addr[0], "key": addr[1], "pitch": r.get("pitch"), "velocity": r.get("velocity"),
                     "speed": r.get("speed"), "depth": r.get("depth"), "end": None}
                open_[addr] = n
                if start <= t <= end:
                    notes.append(n)
            elif addr in open_:
                open_.pop(addr)["end"] = t
        return notes

    def _name(self, pitch: int | None) -> str:
        if pitch is None:
            return "?"
        try:
            return self.tutor._tuning_only().name(pitch)
        except Exception:
            return str(pitch)

    # -- the tool ----------------------------------------------------------------------------------

    def recording(self, action: str = "list", start: str | None = None, end: str | None = None,
                  minutes: float | None = None, offset: int = 0, speed: float = 1.0) -> dict:
        action = (action or "list").strip().lower()
        if action == "list":
            return self.list()
        if action == "get":
            return self.get(start, end, minutes, offset)
        if action == "replay":
            return self.replay(start, end, minutes, speed)
        if action == "stop":
            return {"replay": "stopped" if self.stop() else "none was running"}
        raise RecordingError("action must be list, get, replay or stop")

    def list(self) -> dict:
        strokes = [r for r in self._records(kinds=("key",)) if r.get("event") == "on"]
        stretches: list[dict] = []
        for r in strokes:
            t = _when(r["t"])
            if stretches and (t - stretches[-1]["_last"]).total_seconds() <= GAP_S:
                s = stretches[-1]
                s["_last"], s["notes"] = t, s["notes"] + 1
                s["raw"] |= r.get("speed") is not None
            else:
                stretches.append({"_first": t, "_last": t, "notes": 1, "raw": r.get("speed") is not None})
        pressure = self._pressure_samples(self._records(kinds=("pressure",)))
        out = []
        for s in stretches[-12:]:
            has_p = any(s["_first"] <= p[0] <= s["_last"] + timedelta(seconds=5) for p in pressure)
            out.append({"from": s["_first"].strftime("%Y-%m-%d %H:%M:%S"), "to": s["_last"].strftime("%H:%M:%S"),
                        "notes": s["notes"], "pressure": "recorded" if has_p else "not recorded",
                        "raw_strokes": "recorded" if s["raw"] else "not recorded (replay uses the recorded strength)"})
        if not out:
            return {"stretches": [], "message": "no playing has been recorded yet"}
        return {"stretches": out, "how": "get a stretch with start (its 'from') and end, or minutes; replay plays it on the instrument"}

    def get(self, start: str | None, end: str | None, minutes: float | None, offset: int = 0) -> dict:
        s, e = self._window(start, end, minutes)
        records = self._records(s - timedelta(minutes=2), e)
        notes = self._notes(records, s, e)
        pressure = self._pressure_samples(records)
        by_key: dict[tuple[int, int], list[tuple[datetime, int]]] = {}
        for t, b, k, v in pressure:
            by_key.setdefault((b, k), []).append((t, v))
        rows = []
        page = notes[max(0, int(offset)):max(0, int(offset)) + NOTES_MAX]
        for n in page:
            end_t = n["end"] or e
            row: dict = {"at": n["t"].strftime("%H:%M:%S.%f")[:11], "s_from_start": round((n["t"] - s).total_seconds(), 2),
                         "note": self._name(n["pitch"]), "held_s": round((end_t - n["t"]).total_seconds(), 2)}
            if n["velocity"]:
                row["stroke"] = [n["velocity"], dynamic_mark(n["velocity"])]
            if n["speed"] is not None:
                row["raw_stroke"] = {"speed": n["speed"], "depth": n["depth"]}
            mine = [((t - n["t"]).total_seconds(), v) for t, v in by_key.get((n["board"], n["key"]), [])
                    if n["t"] - timedelta(seconds=0.15) <= t <= end_t + timedelta(seconds=0.05)]
            if mine:
                row["pressure"] = {"max": max(v for _, v in mine), "path": _path(mine)}
            rows.append(row)
        changes = []
        for r in records:
            if r.get("kind") == "call" and r.get("tool") in SETTINGS_TOOLS and s <= _when(r["t"]) <= e:
                a = r.get("args") or {}
                if a.get("action") not in (None, "show", "list"):
                    changes.append({"at": _when(r["t"]).strftime("%H:%M:%S"), "tool": r["tool"],
                                    **{k: v for k, v in a.items() if v is not None}})
        out: dict = {"window": f"{s:%Y-%m-%d %H:%M:%S} to {e:%H:%M:%S}", "notes_in_window": len(notes), "notes": rows,
                     "pressure_scale": "0 (none) to 127 (full)",
                     "times": "at = clock time; s_from_start = seconds after the window's start; pressure path = seconds after the stroke"}
        if not pressure:
            out["pressure"] = "no pressure was recorded in this time"
        if len(notes) > offset + len(page):
            out["more"] = f"{len(notes) - offset - len(page)} more notes: call again with offset {offset + len(page)}"
        if changes:
            out["settings_changed"] = changes
        if not notes:
            out["message"] = "no notes in this window; list shows when there was playing"
        return out

    # -- playing it back ---------------------------------------------------------------------------

    def replay(self, start: str | None, end: str | None, minutes: float | None, speed: float = 1.0) -> dict:
        s, e = self._window(start, end, minutes)
        if (e - s).total_seconds() > REPLAY_MAX_S:
            raise RecordingError(f"a replay is at most {REPLAY_MAX_S // 60} minutes; give a shorter window")
        if not 0.25 <= float(speed) <= 4:
            raise RecordingError("speed must be between 0.25 and 4 (1 = as played)")
        records = self._records(s - timedelta(seconds=5), e)
        events: list[tuple[float, str, dict]] = []      # (seconds after start, kind, item)
        held: set[tuple[int, int]] = set()
        raw = 0
        for r in records:
            if r.get("kind") != "key":
                continue
            t = _when(r["t"])
            if not s <= t <= e:
                continue
            addr = (r.get("board"), r.get("key"))
            if r.get("event") == "on":
                on = {"board": addr[0], "key": addr[1], "ms": 60_000}
                if r.get("speed") is not None and r.get("depth") is not None:
                    on.update(speed=r["speed"], depth=r["depth"])
                    raw += 1
                else:
                    on["velocity"] = max(1, min(127, int(r.get("velocity") or 1)))
                events.append(((t - s).total_seconds(), "on", on))
                held.add(addr)
            elif addr in held:
                events.append(((t - s).total_seconds(), "off", list(addr)))
        for t, b, k, v in self._pressure_samples(records):
            if s <= t <= e:
                events.append(((t - s).total_seconds(), "pressure", {"board": b, "key": k, "value": v}))
        order = {"off": 0, "on": 1, "pressure": 2}
        events.sort(key=lambda x: (x[0], order[x[1]]))
        notes = sum(1 for x in events if x[1] == "on")
        if not notes:
            raise RecordingError("no notes in this window; list shows when there was playing")
        self.stop()
        stop = threading.Event()
        thread = threading.Thread(target=self._play, args=(events, float(speed), stop), name="tutor-replay", daemon=True)
        self._replay = (thread, stop)
        thread.start()
        length = events[-1][0] / float(speed)
        return {"replaying": f"{notes} notes from {s:%H:%M:%S} to {e:%H:%M:%S}", "takes_s": round(length, 1),
                "strength": ("from the recorded raw strokes with the touch settings in force now" if raw == notes else
                             "as recorded" if raw == 0 else f"{raw} from raw strokes with the current touch settings, the rest as recorded"),
                "pressure_values": sum(1 for x in events if x[1] == "pressure"),
                "note": "This plays the real instrument through the current sound settings; played and trace see it as playing. "
                        "recording stop (or stop) ends it."}

    def _play(self, events, speed: float, stop: threading.Event) -> None:
        client = self.tutor.client
        held: set[tuple[int, int]] = set()
        t0 = time.monotonic()
        i = 0
        try:
            while i < len(events) and not stop.is_set():
                due = (time.monotonic() - t0) * speed
                batch: dict = {"on": [], "off": [], "pressure": []}
                while i < len(events) and events[i][0] <= due + BATCH_S:
                    _, kind, item = events[i]
                    batch[kind].append(item)
                    if kind == "on":
                        held.add((item["board"], item["key"]))
                    elif kind == "off":
                        held.discard(tuple(item))
                    i += 1
                if any(batch.values()):
                    try:
                        client.replay({k: v for k, v in batch.items() if v})
                    except XentoolError:
                        return
                if i < len(events):
                    stop.wait(max(0.0, min(BATCH_S, events[i][0] / speed - (time.monotonic() - t0))))
        finally:
            if held:
                try:
                    client.replay({"off": [list(a) for a in sorted(held)]})
                except XentoolError:
                    pass

    def stop(self) -> bool:
        running = self._replay
        self._replay = None
        if not running or not running[0].is_alive():
            return False
        running[1].set()
        running[0].join(timeout=2)
        return True
