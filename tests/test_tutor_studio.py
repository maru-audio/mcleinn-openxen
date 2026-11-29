"""The tutor's studio tool (host/tutor/studio.py): the piano studio's sound settings read,
changed, saved under a name, restored by name or by time, undone, and a clear message when
the studio is not running. The studio is replaced by an in-memory stand-in with its HTTP API."""
from __future__ import annotations

import json
import socket
import sys
from datetime import datetime, timedelta
from pathlib import Path

import anyio
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from tutor.studio import PARAMS, Studio, StudioError, parse_time  # noqa: E402

DEFAULTS = {"voice": 0.0, "attackTime": 0.001, "reverbMix": 0.18, "masterAmp": 1.0, "yMode": 5.0}


class FakeStudio(Studio):
    """The piano studio's HTTP API (xentool supercollider/piano_studio/server.py) in memory."""

    def __init__(self):
        super().__init__("http://fake")
        self.state = dict(DEFAULTS)
        self.user_default = None
        self.presets = []                     # newest first, as the studio lists them
        self.clock = datetime(2026, 11, 24, 20, 0, 0)

    def save_at(self, when: datetime, note: str, **params):
        self.presets.insert(0, {"filename": f"preset_{when:%Y%m%d-%H%M%S}.json", "saved_at": when.isoformat(timespec="seconds"),
                                "note": note, "params": {**self.state, **params}})
        self.presets.sort(key=lambda p: p["filename"], reverse=True)

    def _call(self, method, path, json=None):
        if (method, path) == ("GET", "/api/state"):
            return {"state": dict(self.state), "defaults": dict(DEFAULTS)}
        if (method, path) == ("POST", "/api/batch"):
            self.state.update({k: float(v) for k, v in json["params"].items()})
            return {"ok": True}
        if (method, path) == ("POST", "/api/save"):
            self.clock += timedelta(minutes=1)
            self.save_at(self.clock, json.get("note", ""))
            return {"ok": True, "filename": f"preset_{self.clock:%Y%m%d-%H%M%S}.json"}
        if (method, path) == ("GET", "/api/presets"):
            return {"presets": [dict(p) for p in self.presets]}
        if (method, path) == ("POST", "/api/load"):
            p = next(p for p in self.presets if p["filename"] == json["filename"])
            self.state.update(p["params"])
            return {"ok": True}
        if (method, path) == ("POST", "/api/reset"):
            self.state = {**DEFAULTS, **(self.user_default or {})}
            return {"ok": True}
        if (method, path) == ("POST", "/api/save-default"):
            self.user_default = dict(self.state)
            return {"ok": True}
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture()
def studio():
    return FakeStudio()


def test_show_explains_every_setting_and_what_differs(studio):
    studio.state["reverbMix"] = 0.4
    shown = studio.studio("show")
    assert shown["settings"]["voice"] == {"value": "piano", "about": PARAMS["voice"][0], "choices": ["piano", "organ", "electric piano"]}
    assert shown["settings"]["reverbMix"]["range"] == [0, 1] and shown["settings"]["reverbMix"]["default"] == 0.18
    assert shown["changed_from_default"] == ["reverbMix"]


def test_set_takes_numbers_and_words_and_checks_all_before_changing(studio):
    got = studio.studio("set", values={"reverbMix": 0.3, "voice": "Organ"})
    assert studio.state["reverbMix"] == 0.3 and studio.state["voice"] == 1.0
    assert got["changed"]["voice"] == {"from": "piano", "to": "organ"}
    with pytest.raises(StudioError, match="nothing changed.*reverbMix: between 0 and 1.*colour: no such setting"):
        studio.studio("set", values={"reverbMix": 3, "colour": 1, "attackTime": 0.2})
    assert studio.state["attackTime"] == 0.001            # one bad value: nothing applied
    studio.studio("set", values={"masterAmp": 20})         # beyond the slider, still allowed (a limiter guards the output)
    with pytest.raises(StudioError, match="masterAmp: between 0 and 24"):
        studio.studio("set", values={"masterAmp": 30})


def test_save_and_restore_by_name(studio):
    studio.studio("set", values={"voice": "electric piano", "reverbMix": 0.5})
    assert studio.studio("save", name="warm rhodes")["saved"] == "warm rhodes"
    studio.studio("set", values={"voice": "piano", "reverbMix": 0.1})
    listed = studio.studio("list")["saved"]
    assert listed[0]["name"] == "warm rhodes" and set(listed[0]["differs_from_now"]) == {"voice", "reverbMix"}
    assert studio.studio("restore", name="Warm")["restored"] == "warm rhodes"     # part of a name is enough
    assert studio.state["voice"] == 2.0 and studio.state["reverbMix"] == 0.5
    studio.studio("save", name="warm organ")
    with pytest.raises(StudioError, match="fits several: warm organ, warm rhodes"):
        studio.studio("restore", name="warm")
    with pytest.raises(StudioError, match="no saved settings named"):
        studio.studio("restore", name="bright")
    with pytest.raises(StudioError, match="give the settings a name"):
        studio.studio("save", name="  ")


def test_restore_by_time_takes_the_newest_saved_then_or_before(studio):
    studio.save_at(datetime(2026, 11, 23, 19, 0), "monday", reverbMix=0.2)
    studio.save_at(datetime(2026, 11, 24, 20, 30), "", reverbMix=0.6)
    studio.save_at(datetime(2026, 11, 24, 21, 15), "late", reverbMix=0.9)
    assert studio.studio("restore", at="2026-11-24 21:00")["saved_at"] == "2026-11-24T20:30:00"
    assert studio.state["reverbMix"] == 0.6
    assert studio.studio("restore", at="2026-11-23")["restored"] == "monday"    # a whole day: its newest
    assert studio.studio("restore", at="latest")["restored"] == "late"
    with pytest.raises(StudioError, match="nothing was saved at or before 2026-11-01"):
        studio.studio("restore", at="2026-11-01 10:00")
    with pytest.raises(StudioError, match="cannot read the time"):
        studio.studio("restore", at="teatime")


def test_times_in_the_players_words():
    now = datetime(2026, 11, 29, 18, 0)
    assert parse_time("20:30", now) == datetime(2026, 11, 29, 20, 30)
    assert parse_time("yesterday 20:30", now) == datetime(2026, 11, 28, 20, 30)
    assert parse_time("yesterday", now).date() == datetime(2026, 11, 28).date()
    assert parse_time("2026-11-24T20:30", now) == datetime(2026, 11, 24, 20, 30)


def test_undo_reset_and_default(studio):
    studio.studio("set", values={"reverbMix": 0.7})
    assert studio.studio("undo")["undone"] == "set reverbMix"
    assert studio.state["reverbMix"] == 0.18
    studio.studio("set", values={"attackTime": 0.05})
    studio.studio("make_default")
    studio.studio("set", values={"attackTime": 0.3})
    studio.studio("reset")
    assert studio.state["attackTime"] == 0.05             # the player's default, not the factory one
    studio.studio("undo")
    assert studio.state["attackTime"] == 0.3
    with pytest.raises(StudioError, match="nothing to undo"):
        FakeStudio().studio("undo")
    with pytest.raises(StudioError, match="unknown action 'louder'"):
        studio.studio("louder")


def test_a_studio_that_is_not_running_gives_a_clear_message():
    with socket.socket() as s:                 # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(StudioError, match="piano studio is not running: start it"):
        Studio(f"http://127.0.0.1:{port}", timeout=1).studio("show")


def test_the_tool_over_mcp(studio):
    pytest.importorskip("mcp.server.mcpserver", reason="the mcp package (>= 2) is not installed")
    from mcp.client import Client
    from tutor import server as tutor_server
    from tutor.sample import sample_setup
    from tutor.session import Tutor
    from tutor.xt import FakeXentool

    tutor = Tutor(FakeXentool(sample_setup(31, (0,))))
    studio.save_at(datetime(2026, 11, 24, 20, 0), "warm rhodes")
    try:
        async def go():
            async with Client(tutor_server.build_server(tutor, studio=studio)) as client:
                ok = await client.call_tool("studio", {"action": "set", "values": {"voice": "organ"}})
                bad = await client.call_tool("studio", {"action": "restore", "name": "nothing"})
                return ok, bad
        ok, bad = anyio.run(go)
    finally:
        tutor.pump.stop()
    assert json.loads(ok.content[0].text)["changed"]["voice"]["to"] == "organ" and studio.state["voice"] == 1.0
    assert bad.is_error and "no saved settings named" in bad.content[0].text
