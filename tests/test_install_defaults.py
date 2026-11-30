"""The instrument defaults (host/defaults, host/tools/install_defaults.py): written where missing,
missing touch settings added, a machine's own settings and pinned boards kept, --check writes nothing."""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "host" / "tools"))
import install_defaults as inst  # noqa: E402

OURS = json.loads((inst.DEFAULTS / "xentool_openxen_touch.json").read_text())["openxen"]
STUDIO = json.loads((inst.DEFAULTS / "piano_studio_default.json").read_text())


def run(tmp_path, *extra):
    s, x = tmp_path / "presets" / "_default.json", tmp_path / "settings.json"
    inst.main(["--studio-default", str(s), "--xentool-settings", str(x), *extra])
    return s, x


def test_the_defaults_are_the_chosen_dynamics():
    assert STUDIO["params"]["pressAmp"] == 0 and STUDIO["params"]["pressSwellLo"] == 1 == STUDIO["params"]["pressSwellHi"]
    assert (OURS["velocity_source"], OURS["velocity_profile"], OURS["aftertouch_mode"]) == ("speed", 3, "depth")


def test_a_bare_machine_gets_both(tmp_path):
    s, x = run(tmp_path)
    assert json.loads(s.read_text())["params"] == STUDIO["params"]
    assert json.loads(x.read_text())["openxen"] == OURS


def test_what_a_machine_has_is_kept(tmp_path, capsys):
    s, x = tmp_path / "presets" / "_default.json", tmp_path / "settings.json"
    s.parent.mkdir()
    s.write_text(json.dumps({"params": {**STUDIO["params"], "masterAmp": 3.0}}))
    x.write_text(json.dumps({"openxen": {"velocity_source": "depth", "boards": [{"serial": "X", "board": 2}]}, "wooting": {"a": 1}}))
    run(tmp_path)
    assert json.loads(s.read_text())["params"]["masterAmp"] == 3.0
    got = json.loads(x.read_text())
    assert got["openxen"]["velocity_source"] == "depth" and got["openxen"]["boards"] == [{"serial": "X", "board": 2}]
    assert got["openxen"]["velocity_profile"] == 3 and got["wooting"] == {"a": 1}, "missing ones added, others untouched"
    assert (tmp_path / "settings.json.before-defaults").is_file()
    out = capsys.readouterr().out
    assert "masterAmp 3.0 here, 6.0 default" in out and "velocity_source depth here, speed default" in out


def test_check_writes_nothing(tmp_path, capsys):
    s, x = run(tmp_path, "--check")
    assert not s.exists() and not x.exists()
    assert capsys.readouterr().out.count("missing") == 2
