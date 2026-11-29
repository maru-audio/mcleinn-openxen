"""The piano studio's sound settings for the tutor: read, change, save and restore them.

The piano studio (xentool's supercollider/piano_studio/server.py, http://127.0.0.1:9101) holds
the sound settings of the piano patch and saves them as presets (presets/preset_<time>.json
with a note). The tutor uses its HTTP API as it is: a saved setting's name is the preset's
note, and restoring by time picks the newest preset saved at or before that time.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import requests


class StudioError(RuntimeError):
    pass


# name: (what it does, slider range, highest value accepted, words for the values of a choice)
PARAMS: dict[str, tuple[str, tuple[float, float], float | None, dict[str, float] | None]] = {
    "voice": ("the instrument", (0, 2), None, {"piano": 0, "organ": 1, "electric piano": 2}),
    "velSensitivity": ("how far apart soft and hard strokes sound: softest to hardest is about 22 dB times this value",
                       (0.4, 2.5), None, None),
    "attackTime": ("seconds until a note reaches full loudness", (0.001, 0.5), None, None),
    "decayTime": ("seconds from the first loudness down to the held loudness", (0.01, 1.5), None, None),
    "sustainLevel": ("loudness while the key is held, 0 to 1", (0, 1), None, None),
    "releaseTime": ("seconds a note rings on after the key is let go", (0.05, 4), None, None),
    "dampScale": ("piano only: damping of the string sound", (0.3, 2.5), None, None),
    "brightScale": ("piano only: brightness of the sound", (0.3, 3.0), None, None),
    "hammerHardness": ("piano only: hammer hardness, higher is a harder, thinner attack", (20, 800), None, None),
    "detuneAmt": ("piano only: detuning of the three strings of a note, 0 pure, 0.01 honky-tonk", (0, 0.012), None, None),
    "droneAmt": ("how much a key held down keeps sounding", (0, 2), None, None),
    "droneType": ("the sound of that held part", (0, 2), None, {"resonance": 0, "sine": 1, "off": 2}),
    "pressSwellLo": ("loudness factor of a held key under light pressure", (0, 2), None, None),
    "pressSwellHi": ("loudness factor of a held key under full pressure", (0, 4), None, None),
    "pressAmp": ("pressing on after the stroke lifts the note toward a hard stroke's loudness and brightness: 0 off, "
                 "1 fully; this evens out soft and hard strokes when keys are held down firmly", (0, 1), None, None),
    "droneGain": ("loudness of the held part", (1, 20), None, None),
    "yMode": ("the effect of the keyboard's brightness control, where it sends one", (0, 5), None,
              {"low-pass": 0, "tremolo": 1, "leslie": 2, "chorus": 3, "vibrato": 4, "off": 5}),
    "yRate": ("speed of tremolo, chorus or vibrato in Hz", (0.5, 12), None, None),
    "leslieMin": ("leslie: slow speed in Hz", (0.3, 3), None, None),
    "leslieMax": ("leslie: fast speed in Hz", (4, 12), None, None),
    "yMin": ("that effect at the control's low end, 0 to 1", (0, 1), None, None),
    "yCenter": ("that effect at the control's middle, 0 to 1", (0, 1), None, None),
    "yMax": ("that effect at the control's high end, 0 to 1", (0, 1), None, None),
    "yPitchTrack": ("how much weaker that effect is on high notes, 0 to 1", (0, 1), None, None),
    "yPitchRefHz": ("the pitch in Hz above which it gets weaker", (50, 2000), None, None),
    "reverbMix": ("how much room sound, 0 dry to 1", (0, 1), None, None),
    "reverbRoom": ("size of the room, 0 to 1", (0, 1), None, None),
    "masterAmp": ("overall loudness (a limiter keeps it below full scale); raise it in small steps, "
                  "about 1.25 times per step (+2 dB)", (0, 2), 24.0, None),
}

TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d")


def _word(name: str, value: float):
    """A choice's value as its word, other values rounded for reading."""
    choices = PARAMS.get(name, ("", (0, 0), None, None))[3]
    if choices:
        for word, v in choices.items():
            if abs(v - value) < 0.5:
                return word
    return round(float(value), 4)


def parse_time(text: str, now: datetime | None = None) -> datetime:
    """'2026-11-24 20:30', '2026-11-24', '20:30' (today), 'yesterday 20:30', 'today'."""
    now = now or datetime.now()
    t = text.strip().lower()
    day = None
    for word, back in (("yesterday", 1), ("today", 0)):
        if t.startswith(word):
            day, t = (now - timedelta(days=back)).date(), t[len(word):].strip()
    if day is not None or (len(t) <= 8 and ":" in t):
        day = day or now.date()
        if not t:
            return datetime.combine(day, datetime.max.time())    # the whole day
        for f in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.combine(day, datetime.strptime(t, f).time())
            except ValueError:
                pass
    for f in TIME_FORMATS:
        try:
            moment = datetime.strptime(t.upper() if "t" in t else t, f)
            return moment.replace(hour=23, minute=59, second=59) if f == "%Y-%m-%d" else moment
        except ValueError:
            pass
    raise StudioError(f"cannot read the time {text!r}: give it as 2026-11-24 20:30, 2026-11-24, 20:30 or yesterday 20:30")


class Studio:
    def __init__(self, base_url: str = "http://127.0.0.1:9101", timeout: float = 3.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._undo: tuple[str, dict[str, float]] | None = None   # what the last change replaced

    def _call(self, method: str, path: str, json=None) -> dict:
        try:
            r = requests.request(method, self.base_url + path, json=json, timeout=self.timeout)
        except requests.RequestException as e:
            raise StudioError("the piano studio is not running: start it (play-studio.bat, or the studio tab of play.bat)") from e
        if r.status_code >= 400:
            raise StudioError(f"the piano studio refused: {r.text.strip()[:200]}")
        return r.json()

    # -- the tool --------------------------------------------------------------------------

    def studio(self, action: str = "show", values: dict | None = None, name: str | None = None,
               at: str | None = None, limit: int = 15) -> dict:
        actions = {"show": self.show, "set": lambda: self.set(values), "save": lambda: self.save(name),
                   "list": lambda: self.list(limit), "restore": lambda: self.restore(name, at),
                   "undo": self.undo, "reset": self.reset, "make_default": self.make_default}
        if action not in actions:
            raise StudioError(f"unknown action {action!r}: one of {', '.join(actions)}")
        return actions[action]()

    def _state(self) -> tuple[dict[str, float], dict[str, float]]:
        got = self._call("GET", "/api/state")
        return got.get("state") or {}, got.get("defaults") or {}

    def show(self) -> dict:
        state, defaults = self._state()
        settings = {}
        for n, (about, rng, hard, choices) in PARAMS.items():
            if n not in state:
                continue
            entry = {"value": _word(n, state[n]), "about": about}
            entry["choices" if choices else "range"] = list(choices) if choices else list(rng)
            if n in defaults and abs(defaults[n] - state[n]) > 1e-9:
                entry["default"] = _word(n, defaults[n])
            settings[n] = entry
        return {"settings": settings,
                "changed_from_default": [n for n, e in settings.items() if "default" in e]}

    def _read(self, values: dict | None) -> dict[str, float]:
        if not values:
            raise StudioError('give values, e.g. {"reverbMix": 0.3, "voice": "organ"}')
        out, problems = {}, []
        for n, v in values.items():
            if n not in PARAMS:
                problems.append(f"{n}: no such setting (show lists them)")
                continue
            about, (lo, hi), hard, choices = PARAMS[n]
            if choices and isinstance(v, str):
                if v.strip().lower() not in choices:
                    problems.append(f"{n}: one of {', '.join(choices)}")
                    continue
                out[n] = float(choices[v.strip().lower()])
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                problems.append(f"{n}: a number{' or one of ' + ', '.join(choices) if choices else ''}")
                continue
            top = hard if hard is not None else hi
            if not lo <= f <= top:
                problems.append(f"{n}: between {lo} and {top}")
                continue
            out[n] = f
        if problems:
            raise StudioError("nothing changed; " + "; ".join(problems))
        return out

    def _apply(self, what: str, params: dict[str, float]) -> None:
        before, _ = self._state()
        self._call("POST", "/api/batch", {"params": params})
        self._undo = (what, before)

    def set(self, values: dict | None) -> dict:
        params = self._read(values)
        state, _ = self._state()
        self._apply("set " + ", ".join(params), params)
        return {"changed": {n: {"from": _word(n, state.get(n, 0)), "to": _word(n, v)} for n, v in params.items()},
                "undo": "action undo goes back"}

    def _presets(self) -> list[dict]:
        return self._call("GET", "/api/presets").get("presets") or []

    def save(self, name: str | None) -> dict:
        name = (name or "").strip()
        if not name:
            raise StudioError("give the settings a name, e.g. \"warm rhodes\"")
        got = self._call("POST", "/api/save", {"note": name})
        saved = next((p for p in self._presets() if p.get("filename") == got.get("filename")), {})
        return {"saved": name, "at": saved.get("saved_at"),
                "also_named": sum(1 for p in self._presets() if (p.get("note") or "").strip().lower() == name.lower()) - 1}

    def list(self, limit: int = 15) -> dict:
        presets = self._presets()
        state, _ = self._state()
        out = []
        for p in presets[:max(1, min(limit, 100))]:
            params = p.get("params") or {}
            differ = [n for n in PARAMS if n in params and n in state and abs(float(params[n]) - state[n]) > 1e-9]
            out.append({"name": (p.get("note") or "").strip() or "(no name)", "at": p.get("saved_at"),
                        "differs_from_now": differ[:8] + (["..."] if len(differ) > 8 else [])})
        return {"saved": out, "total": len(presets)}

    def _pick(self, name: str | None, at: str | None) -> dict:
        presets = self._presets()      # newest first
        if not presets:
            raise StudioError("no settings have been saved yet")
        if name:
            want = name.strip().lower()
            exact = [p for p in presets if (p.get("note") or "").strip().lower() == want]
            if exact:
                return exact[0]
            part = [p for p in presets if want in (p.get("note") or "").lower()]
            names = sorted({p["note"].strip() for p in part})
            if len(names) == 1:
                return part[0]
            if names:
                raise StudioError(f"{name!r} fits several: {', '.join(names)}")
            raise StudioError(f"no saved settings named {name!r} (list shows the names)")
        if at:
            if at.strip().lower() in ("latest", "last", "newest"):
                return presets[0]
            moment = parse_time(at)
            for p in presets:
                try:
                    if datetime.fromisoformat(p.get("saved_at") or "") <= moment:
                        return p
                except ValueError:
                    continue
            raise StudioError(f"nothing was saved at or before {moment:%Y-%m-%d %H:%M}; the oldest is from {presets[-1].get('saved_at')}")
        raise StudioError("give name or at (a time, or \"latest\")")

    def restore(self, name: str | None, at: str | None) -> dict:
        p = self._pick(name, at)
        label = (p.get("note") or "").strip() or "(no name)"
        before, _ = self._state()
        self._call("POST", "/api/load", {"filename": p["filename"]})
        self._undo = (f"restore {label}", before)
        return {"restored": label, "saved_at": p.get("saved_at"), "undo": "action undo goes back"}

    def undo(self) -> dict:
        if self._undo is None:
            raise StudioError("nothing to undo: no change was made through the tutor since it started")
        what, params = self._undo
        self._apply("undo", params)
        return {"undone": what}

    def reset(self) -> dict:
        before, _ = self._state()
        self._call("POST", "/api/reset")
        self._undo = ("reset", before)
        return {"reset": "to the player's default settings (the factory settings if none are made)", "undo": "action undo goes back"}

    def make_default(self) -> dict:
        self._call("POST", "/api/save-default")
        return {"default": "the current settings; the studio starts with them and reset goes back to them"}
