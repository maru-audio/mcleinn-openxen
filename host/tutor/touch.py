"""The keyboard's touch for the tutor: how a stroke becomes loudness and what holding a key
does (aftertouch), read and switched through xentool's `/api/play`.

The openxen keys measure their depth continuously; xentool turns that into a note-on
strength (from the key's speed or its depth, through a curve) and, while a key is held, into
pressure (aftertouch) by one of several modes. Changes last until xentool restarts; its
settings file is not touched.
"""

from __future__ import annotations

from .xt import XentoolError


class TouchError(RuntimeError):
    pass


FIELDS = {
    "velocity_source": "what the stroke strength measures",
    "velocity_profile": "the curve from measured stroke to strength",
    "aftertouch_mode": "what holding a key does after the stroke",
    "velocity_speed_max": "key speed that gives the hardest stroke; lower makes loud notes come easier",
    "aftertouch_speed_max": "key speed that gives full pressure in speed-mapped aftertouch",
    "press_threshold": "how deep a key goes (0 top, 1 bottom) before its note starts",
}
CHOICES = {
    "velocity_source": {
        "speed": "how fast the key goes down, as on a piano",
        "depth": "how deep the key goes in the first moment",
    },
    "velocity_profile": {
        "linear": "strength in proportion to the stroke",
        "gamma=1.6": "soft strokes come out softer; loud needs a firm stroke (more control at the soft end)",
        "gamma=0.7": "soft strokes come out louder; loud comes easily",
        "log k=12": "lifts soft strokes strongly: nearly everything sounds medium to loud (evens out)",
        "invlog k=12": "lowers soft strokes strongly: only firm strokes get loud (the widest contrast)",
    },
    "aftertouch_mode": {
        "off": "holding a key changes nothing after the stroke",
        "speed-mapped": "a held note gets pressure from how fast the key went down; it only rises while held. "
                        "Lifting a held key a little ends the note and strikes it again at once (pumping)",
        "peak-mapped": "a held note gets pressure from the deepest point the key has reached; it only rises while held. "
                       "Lifting a held key a little strikes it again (pumping)",
        "depth": "pressure follows the key's depth all the time, down and up, and a note can swell from silence; "
                 "the start strength comes from the depth too. The note ends only when the key is nearly up, never re-struck",
    },
}
NOT_HERE = "this keyboard's touch cannot be read or changed from here (only the openxen keyboard's can so far)"


class Touch:
    def __init__(self, client):
        self.client = client
        self._undo: dict | None = None

    def _get(self) -> dict:
        try:
            return self.client.play()
        except XentoolError as e:
            raise TouchError(NOT_HERE if " 501 " in str(e) else str(e)) from e

    def touch(self, action: str = "show", change: dict | None = None) -> dict:
        if action == "show":
            return self.show()
        if action == "set":
            return self.set(change)
        if action == "undo":
            return self.undo()
        raise TouchError(f"unknown action {action!r}: show, set or undo")

    def show(self) -> dict:
        now = self._get()
        out = {}
        for field, about in FIELDS.items():
            if field not in now:
                continue
            entry: dict = {"now": now[field], "about": about}
            if field in CHOICES:
                offered = now.get(field + "s") or list(CHOICES[field])
                entry["choices"] = {c: CHOICES[field].get(c, "") for c in offered}
            out[field] = entry
        return {"touch": out, "lasts": "until xentool restarts"}

    def set(self, change: dict | None) -> dict:
        if not change:
            raise TouchError('give change, e.g. {"aftertouch_mode": "depth"} or {"velocity_profile": "gamma=1.6"}')
        unknown = [k for k in change if k not in FIELDS]
        if unknown:
            raise TouchError(f"no setting {', '.join(unknown)}: one of {', '.join(FIELDS)}")
        before = self._get()
        try:
            after = self.client.set_play(dict(change))
        except XentoolError as e:
            msg = str(e)
            raise TouchError(NOT_HERE if " 501 " in msg else "nothing changed: " + msg.split(" 400 ", 1)[-1]) from e
        self._undo = {k: before[k] for k in change if k in before}
        out = {"changed": {k: {"from": before.get(k), "to": after.get(k)} for k in change}, "undo": "action undo goes back"}
        if "aftertouch_mode" in change and before.get("aftertouch_mode") != after.get("aftertouch_mode"):
            out["note"] = "notes that were sounding were let go: the new mode ends notes by other rules"
        return out

    def undo(self) -> dict:
        if not self._undo:
            raise TouchError("nothing to undo: no touch setting was changed through the tutor since it started")
        back, self._undo = self._undo, None
        self.client.set_play(back)
        return {"back_to": back}
