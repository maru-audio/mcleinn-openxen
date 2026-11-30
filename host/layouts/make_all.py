"""Make every layout openxen plays, in one go (Windows and the Pi alike):

- the Lumatone presets of freexen, converted (from_lumatone.py: 12ET-bosanquet, -harmonicaxis,
  -multimanual, 19/22/29/31/53ET-bosanquet, 24ET-isomorphic and 31ET-bosanquet filled to 280 keys, 56ET-polychromatic)
- the isomorphic layouts generated here (isomorphic.py: 17ET-bosanquet, 16ET-mavila, 12ET-janko)

    python host/layouts/make_all.py                       into build/layouts
    python host/layouts/make_all.py --presets DIR --out DIR

The presets come from the freexen repository (https://github.com/mcleinn/freexen,
xenAssist/static/ltn); on the Pi host/tools/pi_setup.sh fetches them.
"""
import argparse, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import from_lumatone, isomorphic  # noqa: E402

# isomorphic.py calls: (arguments) - add a layout here to have it made everywhere
GENERATED = [["17"], ["16"], ["12", "--name", "12ET-janko"]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--presets", type=pathlib.Path, default=from_lumatone.PRESETS)
    ap.add_argument("--out", type=pathlib.Path, default=from_lumatone.OUT)
    a = ap.parse_args(argv)
    from_lumatone.main(["--presets", str(a.presets), "--out", str(a.out)])
    for args in GENERATED:
        isomorphic.main(args + ["--out", str(a.out)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
