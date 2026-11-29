"""Client for xentool's local API (`xentool serve <layout> --api`, see xentool `src/api.rs`).

xentool is the only program that talks to the keyboard modules. From it the tutor gets the
description of the keyboard, the keys as they are pressed and released, and it asks for
LED colours on top of the layout and for notes to be sounded.

`FakeXentool` has the same methods and keeps everything in memory; tests and `--demo` use
it, so the tutor can be tried without a keyboard.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Callable

import requests

Rgb = tuple[int, int, int]
Address = tuple[int, int]   # (board, key): xentool's address of a key


class XentoolError(RuntimeError):
    """xentool cannot be reached or refused a request; the message says what to do."""


def _hex(rgb: Rgb) -> str:
    return "%02X%02X%02X" % rgb


class Xentool:
    def __init__(self, base_url: str = "http://127.0.0.1:9098", timeout: float = 3.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self._local = threading.local()     # one HTTP session per thread

    def _session(self) -> requests.Session:
        if not hasattr(self._local, "session"):
            self._local.session = requests.Session()
        return self._local.session

    def _call(self, method: str, path: str, json=None, params=None, timeout: float | None = None):
        try:
            r = self._session().request(method, self.base + path, json=json, params=params, timeout=timeout or self.timeout)
        except requests.RequestException as e:
            raise XentoolError(
                f"xentool is not reachable at {self.base}. Start it with the API switched on: "
                f"xentool serve <layout> --api  ({type(e).__name__})"
            ) from e
        if r.status_code != 200:
            detail = r.text[:200]
            raise XentoolError(f"xentool refused {method} {path}: {r.status_code} {detail}")
        return r.json()

    def setup(self) -> dict:
        return self._call("GET", "/api/setup")

    def held(self) -> list[Address]:
        return [tuple(a) for a in self._call("GET", "/api/keys/state")["held"]]

    def events(self, after: int | None, wait_ms: int = 0) -> dict:
        """Events numbered above `after` (see xentool `/api/events`); waits up to `wait_ms`."""
        params = {} if after is None else {"after": after, "wait_ms": wait_ms}
        return self._call("GET", "/api/events", params=params, timeout=self.timeout + wait_ms / 1000)

    def overlay(self, set: dict[Address, Rgb] | None = None, clear: list[Address] | str | None = None, dim_base: float | None = None) -> None:
        body: dict = {}
        if clear is not None:
            body["clear"] = clear if isinstance(clear, str) else [list(a) for a in clear]
        if set:
            body["set"] = [{"board": b, "key": k, "rgb": _hex(rgb)} for (b, k), rgb in set.items()]
        if dim_base is not None:
            body["dim_base"] = dim_base
        if body:
            self._call("POST", "/api/leds/overlay", json=body)

    def notes(self, on: list[tuple[Address, int, int | None]] | None = None, off: list[Address] | None = None) -> None:
        """Sound keys: `on` = (address, velocity, length in ms or None), `off` = addresses."""
        body = {
            "on": [{"board": b, "key": k, "velocity": v, **({"ms": ms} if ms is not None else {})} for (b, k), v, ms in (on or [])],
            "off": [list(a) for a in (off or [])],
        }
        self._call("POST", "/api/notes", json=body)

    def chord_names(self, edo: int, pitch_classes: list[int]) -> list[dict]:
        return self._call("POST", "/api/chords/name", json={"edo": edo, "pitch_classes": sorted(pitch_classes)})["chords"]

    def midi(self, notes: list[tuple[int, int, int, int]]) -> None:
        """Notes on a MIDI channel of their own, outside the layout: (channel 1..16, note,
        velocity, length in ms). For clicks and percussion."""
        self._call("POST", "/api/midi", json={"notes": [{"channel": c, "note": n, "velocity": v, "ms": ms} for c, n, v, ms in notes]})

    def layouts(self) -> dict:
        """`{"current": name, "available": [{"name", "edo"}], "switching", "last_error"}`."""
        return self._call("GET", "/api/layouts")

    def switch_layout(self, name: str, wait_s: float = 8.0) -> None:
        """Load another layout (and with it another tuning) and wait until it is in place."""
        self._call("POST", "/api/layout", json={"name": name})
        deadline = time.monotonic() + wait_s
        while True:
            state = self.layouts()
            if not state.get("switching"):
                if state.get("last_error"):
                    raise XentoolError(f"xentool could not load the layout {name}: {state['last_error']}")
                if state.get("current") == name:
                    return
            if time.monotonic() > deadline:
                raise XentoolError(f"xentool did not finish loading the layout {name} within {wait_s:.0f} s")
            time.sleep(0.1)

    def play(self) -> dict:
        """How strokes become velocity and pressure, with the choices (xentool `/api/play`)."""
        return self._call("GET", "/api/play")

    def pressure(self, seconds: float) -> dict:
        """Pressure values sent to the synth in the last `seconds`: `{"now_us", "samples":
        [[t_us, board, key, value], ..]}` (xentool `/api/pressure`)."""
        return self._call("GET", "/api/pressure", params={"seconds": seconds})

    def replay(self, batch: dict) -> None:
        """Play recorded strokes back as key presses (xentool `/api/replay`): `{"on": [{"board",
        "key", "velocity" | "speed"+"depth", "ms"}], "off": [[board, key]], "pressure": [{"board",
        "key", "value"}]}`."""
        self._call("POST", "/api/replay", json=batch)

    def set_play(self, change: dict, wait_s: float = 2.0) -> dict:
        """Change some play settings and wait until xentool has applied them; the new settings."""
        self._call("POST", "/api/play", json=change)
        deadline = time.monotonic() + wait_s
        while True:
            now = self.play()
            if all(now.get(k) == v for k, v in change.items()) or time.monotonic() > deadline:
                return now
            time.sleep(0.05)


class AnyXentool:
    """Several xentool instances (one per kind of keyboard: openxen, Wooting, Exquis), of
    which the tutor uses the one that has a keyboard connected. Which one that is can change
    while the tutor runs (a keyboard is plugged in or pulled out); the choice is looked at
    again every few seconds while the current one has no keys, and whenever it fails.

    Has the interface of `Xentool`. After a change, `events` reports one event of type
    "setup" so that the tutor reads the keyboard anew."""

    RECHECK_S = 3.0

    def __init__(self, clients: list):
        if not clients:
            raise ValueError("no xentool given")
        self.clients = list(clients)
        self._lock = threading.Lock()
        self._active = 0
        self._has_keys = False
        self._checked = 0.0
        self._announce = False

    def _choose(self, force: bool = False) -> int:
        with self._lock:
            now = time.monotonic()
            if not force and (self._has_keys or now - self._checked < self.RECHECK_S):
                return self._active
            self._checked = now
            first_alive = None
            for i, client in enumerate(self.clients):
                try:
                    setup = client.setup()
                except XentoolError:
                    continue
                first_alive = i if first_alive is None else first_alive
                if setup.get("keys"):
                    if i != self._active or not self._has_keys:
                        self._announce = True
                    self._active, self._has_keys = i, True
                    return i
            self._has_keys = False
            if first_alive is not None and first_alive != self._active:
                self._active, self._announce = first_alive, True
            return self._active

    @property
    def active(self):
        return self.clients[self._choose()]

    def _call(self, name: str, *args, **kwargs):
        client = self.active
        try:
            return getattr(client, name)(*args, **kwargs)
        except XentoolError:
            other = self.clients[self._choose(force=True)]
            if other is client:
                raise
            return getattr(other, name)(*args, **kwargs)

    def setup(self) -> dict:
        setup = self._call("setup")
        if self._has_keys and not setup.get("keys"):        # the keyboard was pulled out: look at the others
            with self._lock:
                self._has_keys = False
            setup = self.clients[self._choose(force=True)].setup()
        return setup

    def events(self, after: int | None, wait_ms: int = 0) -> dict:
        client = self.active
        with self._lock:
            announce, self._announce = self._announce, False
        if announce:        # numbers of another instance mean nothing here: start from its current one
            return {"next": client.events(None)["next"], "missed": True, "events": [{"type": "setup", "boards": []}]}
        if not self._has_keys:
            wait_ms = min(wait_ms, int(self.RECHECK_S * 1000))      # come back soon to look for a keyboard
        return client.events(after, wait_ms)

    def held(self):
        return self._call("held")

    def overlay(self, *args, **kwargs):
        return self._call("overlay", *args, **kwargs)

    def notes(self, *args, **kwargs):
        return self._call("notes", *args, **kwargs)

    def midi(self, *args, **kwargs):
        return self._call("midi", *args, **kwargs)

    def chord_names(self, *args, **kwargs):
        return self._call("chord_names", *args, **kwargs)

    def layouts(self):
        return self._call("layouts")

    def switch_layout(self, *args, **kwargs):
        return self._call("switch_layout", *args, **kwargs)

    def play(self):
        return self._call("play")

    def set_play(self, *args, **kwargs):
        return self._call("set_play", *args, **kwargs)

    def pressure(self, *args, **kwargs):
        return self._call("pressure", *args, **kwargs)

    def replay(self, *args, **kwargs):
        return self._call("replay", *args, **kwargs)


class EventPump:
    """Fetches key events from xentool on a background thread and hands each one to every
    subscriber's queue, so a waiting tool call sees a key press within milliseconds."""

    def __init__(self, client, on_setup: Callable[[], None] | None = None):
        self.client = client
        self.on_setup = on_setup
        self._subscribers: list[queue.Queue] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: str | None = None   # why events are not arriving, if they are not

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="xentool-events", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _run(self) -> None:
        after: int | None = None
        while not self._stop.is_set():
            try:
                if after is None:
                    after = self.client.events(None)["next"]
                    self.error = None
                    continue
                batch = self.client.events(after, wait_ms=2000)
                self.error = None
            except XentoolError as e:
                self.error = str(e)
                after = None
                self._stop.wait(1.0)
                continue
            after = batch["next"]
            for ev in batch["events"]:
                if ev.get("type") == "setup":
                    if self.on_setup:
                        self.on_setup()
                    continue
                with self._lock:
                    targets = list(self._subscribers)
                for q in targets:
                    q.put(ev)


class FakeXentool:
    """An in-memory xentool: holds a keyboard description, records what was asked of it,
    and lets a test (or a script) press and release keys."""

    def __init__(self, setup: dict, chord_names: Callable[[int, list[int]], list[dict]] | None = None,
                 layouts: dict[str, int] | None = None):
        self._setup = setup
        # layouts that can be switched to: name -> notes per octave
        self._layouts = dict(layouts) if layouts is not None else {f"{n}-bosanquet-sample": n for n in (12, 19, 22, 31, 41, 53)}
        self._layouts.setdefault(setup.get("layout", ""), setup.get("edo"))
        self._chord_names = chord_names
        self.overlay_state: dict[Address, Rgb] = {}
        self.dim_base: float | None = None
        self.overlay_calls = 0
        self.seen: set[tuple[Address, Rgb]] = set()     # every (key, colour) ever lit
        self.sounded: list[tuple[Address, int, int | None]] = []
        self.clicks: list[tuple[int, int, int, int]] = []      # (channel, note, velocity, ms) sent with midi()
        self.released: list[Address] = []
        self._held: set[Address] = set()
        self._events: list[dict] = []
        self._cond = threading.Condition()
        self._t0 = time.monotonic()
        self.pressure_log: list[tuple[int, int, int, int]] = []     # (t_us, board, key, value)
        self.replayed: list[dict] = []          # batches sent to replay()
        # play settings as the openxen backend publishes them (None: a keyboard that cannot change them)
        self.play_settings: dict | None = {
            "velocity_source": "speed", "velocity_sources": ["speed", "depth"],
            "velocity_profile": "linear", "velocity_profiles": ["linear", "gamma=1.6", "gamma=0.7", "log k=12", "invlog k=12"],
            "aftertouch_mode": "off", "aftertouch_modes": ["off", "speed-mapped", "peak-mapped", "depth"],
            "velocity_speed_max": 60.0, "aftertouch_speed_max": 100.0, "press_threshold": 0.1,
        }

    # --- the Xentool interface ---

    def setup(self) -> dict:
        return self._setup

    def held(self) -> list[Address]:
        return sorted(self._held)

    def events(self, after: int | None, wait_ms: int = 0) -> dict:
        with self._cond:
            if after is None:
                return {"next": len(self._events), "missed": False, "events": []}
            if len(self._events) <= after and wait_ms:
                self._cond.wait_for(lambda: len(self._events) > after, timeout=wait_ms / 1000)
            after = min(after, len(self._events))
            return {"next": len(self._events), "missed": False, "events": list(self._events[after:])}

    def overlay(self, set: dict[Address, Rgb] | None = None, clear: list[Address] | str | None = None, dim_base: float | None = None) -> None:
        self.overlay_calls += 1
        if clear == "all":
            self.overlay_state.clear()
        elif clear:
            for a in clear:
                self.overlay_state.pop(tuple(a), None)
        for a, rgb in (set or {}).items():
            self.overlay_state[tuple(a)] = rgb
            self.seen.add((tuple(a), rgb))
        if dim_base is not None:
            self.dim_base = dim_base

    def notes(self, on=None, off=None) -> None:
        self.sounded.extend(on or [])
        self.released.extend(off or [])

    def chord_names(self, edo: int, pitch_classes: list[int]) -> list[dict]:
        return self._chord_names(edo, sorted(pitch_classes)) if self._chord_names else []

    def midi(self, notes: list[tuple[int, int, int, int]]) -> None:
        self.clicks.extend(notes)

    def layouts(self) -> dict:
        return {"current": self._setup.get("layout", ""), "switching": False, "last_error": None,
                "available": [{"name": n, "edo": e} for n, e in sorted(self._layouts.items())]}

    def switch_layout(self, name: str, wait_s: float = 8.0) -> None:
        if name not in self._layouts:
            raise XentoolError(f"xentool refused POST /api/layout: 400 no layout '{name}'")
        from .sample import sample_setup
        setup = sample_setup(self._layouts[name], tuple(self._setup.get("boards", (0,))))
        setup["layout"] = name
        self.overlay_state.clear()
        self._held.clear()
        self.set_setup(setup)

    def play(self) -> dict:
        if self.play_settings is None:
            raise XentoolError("xentool refused GET /api/play: 501 the wooting backend cannot change its play settings while serving")
        return dict(self.play_settings)

    def set_play(self, change: dict, wait_s: float = 2.0) -> dict:
        """Checks as xentool does (choices, ranges, known fields), then applies."""
        now = self.play()
        lists = {"velocity_source": "velocity_sources", "velocity_profile": "velocity_profiles", "aftertouch_mode": "aftertouch_modes"}
        ranges = {"velocity_speed_max": (1, 1000), "aftertouch_speed_max": (1, 1000), "press_threshold": (0.02, 0.9)}
        if not change:
            raise XentoolError("xentool refused POST /api/play: 400 nothing to change")
        for k, v in change.items():
            if k in lists and v not in now[lists[k]]:
                raise XentoolError(f"xentool refused POST /api/play: 400 {k} '{v}' is not one of: {', '.join(now[lists[k]])}")
            if k in ranges and not ranges[k][0] <= v <= ranges[k][1]:
                raise XentoolError(f"xentool refused POST /api/play: 400 {k} {v} is not between {ranges[k][0]} and {ranges[k][1]}")
            if k not in lists and k not in ranges:
                raise XentoolError(f"xentool refused POST /api/play: 400 unknown field `{k}`")
        self.play_settings.update(change)
        return dict(self.play_settings)

    def pressure(self, seconds: float) -> dict:
        now_us = int((time.monotonic() - self._t0) * 1e6)
        since = now_us - int(seconds * 1e6)
        return {"now_us": now_us, "samples": [list(s) for s in self.pressure_log if s[0] >= since]}

    def press_down(self, board: int, key: int, value: int) -> None:
        """Pressure on a held key, as xentool records it when it sends it to the synth."""
        self.pressure_log.append((int((time.monotonic() - self._t0) * 1e6), board, key, value))

    def replay(self, batch: dict) -> None:
        """As xentool's `/api/replay` (openxen): releases, then presses (a raw stroke becomes the
        velocity round(speed) here, a stand-in for the touch settings), then pressure on held keys."""
        self.replayed.append(batch)
        for b, k in batch.get("off", []):
            if (b, k) in self._held:
                self.release(b, k)
        for n in batch.get("on", []):
            v = n.get("velocity") or max(1, min(127, round(n["speed"])))
            self.press(n["board"], n["key"], v)
        for pr in batch.get("pressure", []):
            if (pr["board"], pr["key"]) in self._held:
                self.press_down(pr["board"], pr["key"], pr["value"])

    # --- driving it ---

    def _pitch(self, address: Address) -> int:
        for k in self._setup["keys"]:
            if (k["board"], k["key"]) == address:
                return k["pitch"]
        raise KeyError(address)

    def _push(self, event: dict) -> None:
        with self._cond:
            event["seq"] = len(self._events) + 1
            self._events.append(event)
            self._cond.notify_all()

    def press(self, board: int, key: int, velocity: int = 90) -> None:
        self._held.add((board, key))
        self._push({"type": "key", "t_us": int((time.monotonic() - self._t0) * 1e6), "board": board, "key": key,
                    "kind": "on", "velocity": velocity, "pitch": self._pitch((board, key))})

    def release(self, board: int, key: int) -> None:
        self._held.discard((board, key))
        self._push({"type": "key", "t_us": int((time.monotonic() - self._t0) * 1e6), "board": board, "key": key,
                    "kind": "off", "velocity": 0, "pitch": self._pitch((board, key))})

    def set_setup(self, setup: dict) -> None:
        self._setup = setup
        self._push({"type": "setup", "boards": setup.get("boards", [])})
