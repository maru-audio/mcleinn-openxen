"""Convert Lumatone .ltn presets (the freexen ones) 1:1 into xentool openxen layouts (.otn).

openxen key indices are Lumatone key indices, so keys, channels and colours stay unchanged.
Only the two header lines xentool needs are added: `Edo=` (from the file name, "53ET-...")
and `PitchOffset=` = 2 * EDO, which reproduces freexen's pitch convention (xenAssist
server.py: pitch = (chan + 1) * edo + key; xentool: (chan - 1) * edo + key + PitchOffset).

A preset that leaves keys of the keyfield empty (FILL) gets those keys from its own
isomorphic pattern (isomorphic.py), so all 280 keys sound; colours stay as in the preset. Where
a filled note lies below channel 1's range (often why the preset left it empty), the file's
channels move up and its PitchOffset down by one EDO: every key keeps its pitch.

The presets live in the freexen repository (xenAssist/static/ltn); their converted copies go
to build/layouts/ (gitignored). Files are written with Windows line ends, as the presets have
them, so every machine makes the same bytes.

    python host/layouts/from_lumatone.py                 convert every preset
    python host/layouts/from_lumatone.py 53              only the 53ET ones
    python host/layouts/from_lumatone.py --presets DIR   presets from elsewhere (e.g. a freexen clone on the Pi)
"""
import argparse, collections, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
PRESETS = pathlib.Path(r"C:\Dev-Free\freexen\xenAssist\static\ltn")
OUT = ROOT / "build" / "layouts"

# Presets with empty keys (Chan_n=0) on the openxen keyfield, and the isomorphic pattern their
# other keys follow (found by matching every sounding key; tests/test_layouts_from_lumatone.py).
FILL = {"24ET-isomorphic": dict(right=4, upper_right=1, origin_pitch=55),
        "31ET-bosanquet": dict(right=5, upper_right=2, origin_pitch=62)}   # two corner keys of board 0 empty


def fill(text: str, edo: int, offset: int, pattern: dict) -> tuple[str, int]:
    """Give every empty key the note of `pattern`: on its board's channel, or the next one up
    (down) where the key number would pass 127 (fall below 0). Channel 0 means "no note" to
    xentool, so where a note lies below what channel 1 reaches (key 0 on channel 1 is
    `offset`), every channel of the file moves up and the offset down by one EDO, as often as
    needed: each key keeps its pitch. Returns the text and the offset to write."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import isomorphic
    pitch = isomorphic.pitches(edo, **pattern)
    chans: dict[tuple[int, int], int] = {}
    board = None
    for line in text.split("\n"):
        if m := re.match(r"\[Board(\d+)\]", line):
            board = int(m.group(1))
        elif (m := re.match(r"Chan_(\d+)=(\d+)", line)) and board is not None:
            chans[board, int(m.group(1))] = int(m.group(2))
    empty = [(b, k) for (b, k), c in chans.items() if c == 0 and (b, k) in pitch]
    shift = 0
    while empty and min(pitch[c] for c in empty) < offset - shift * edo:
        shift += 1
    offset -= shift * edo
    if shift and max(chans.values()) + shift > 16:
        raise SystemExit(f"cannot fill: the channels would pass 16 when moved up by {shift}")
    usual = {b: collections.Counter(c for (bb, _), c in chans.items() if bb == b and c).most_common(1)[0][0] + shift
             for b in {b for b, _ in chans}}
    new: dict[tuple[int, int], tuple[int, int]] = {}
    for b, k in empty:
        if b in usual:
            ch = usual[b]
            while pitch[b, k] - offset - (ch - 1) * edo > 127:
                ch += 1
            while ch > 1 and pitch[b, k] - offset - (ch - 1) * edo < 0:
                ch -= 1
            new[b, k] = (pitch[b, k] - offset - (ch - 1) * edo, ch)
    out, board = [], None
    for line in text.split("\n"):
        if m := re.match(r"\[Board(\d+)\]", line):
            board = int(m.group(1))
        elif (m := re.match(r"(Key|Chan)_(\d+)=(\d+)", line)) and board is not None:
            cell = (board, int(m.group(2)))
            if cell in new:
                key, ch = new[cell]
                line = f"{m.group(1)}_{m.group(2)}={key if m.group(1) == 'Key' else ch}"
            elif m.group(1) == "Chan" and shift and int(m.group(3)):
                line = f"Chan_{m.group(2)}={int(m.group(3)) + shift}"
        out.append(line)
    return "\n".join(out), offset


def convert(src: pathlib.Path, out_dir: pathlib.Path = OUT) -> pathlib.Path:
    m = re.match(r"(\d+)ET-", src.name)
    if not m:
        raise SystemExit(f"cannot read the EDO from {src.name}")
    edo = int(m.group(1))
    text = src.read_text()
    if re.search(r"^\s*Edo\s*=", text, re.M):
        raise SystemExit(f"{src} already has an Edo line")
    name = src.name.replace(".default.ltn", "").replace(".ltn", "")
    offset = 2 * edo
    if name in FILL:
        text, offset = fill(text, edo, offset, FILL[name])
    out = out_dir / (name + ".otn")
    out.write_text(f"Edo={edo}\nPitchOffset={offset}\n\n" + text, newline="\r\n")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("edo", nargs="?", help="only the presets of this tuning (e.g. 53)")
    ap.add_argument("--presets", type=pathlib.Path, default=PRESETS, help="folder of the .ltn presets (default %(default)s)")
    ap.add_argument("--out", type=pathlib.Path, default=OUT, help="directory (default build/layouts)")
    a = ap.parse_args(argv)
    pattern = f"{a.edo}ET-*.ltn" if a.edo else "*.ltn"
    files = sorted(a.presets.glob(pattern))
    if not files:
        raise SystemExit(f"no presets matching {pattern} in {a.presets}")
    a.out.mkdir(parents=True, exist_ok=True)
    for f in files:
        out = convert(f, a.out)
        print(f"{f.name} -> {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
