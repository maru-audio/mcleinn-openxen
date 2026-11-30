"""The tutor's tools as an MCP server (streamable HTTP).

The server runs on the machine the keyboard is plugged into, next to `xentool serve --api`.
The MCP client (an agent such as Claude Code) may run on another machine of the local
network: it sends `Authorization: Bearer <token>` with every request. Without a token the
server only listens on this machine.

    python -m tutor                              this machine only, port 9097
    python -m tutor --host 0.0.0.0               local network; token from OPENXEN_TUTOR_TOKEN
    python -m tutor --fake 31                    no keyboard: a made-up 31-tone module
"""

from __future__ import annotations

import argparse
import hmac
import inspect
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from .board import LUMATONE_TILT_DEG, BoardError
from .calllog import CallLog
from .osc import Sender
from .player import Player
from .session import PRACTICE_NOTE, Tutor, TutorError
from .studio import Studio, StudioError
from .theory import TheoryError
from .touch import Touch, TouchError
from .preview import Preview, PreviewError
from .recording import Recording, RecordingError
from .trace import OutputMeter, Trace
from .xt import AnyXentool, FakeXentool, Xentool, XentoolError

TOKEN_ENV = "OPENXEN_TUTOR_TOKEN"
DEFAULT_PORT = 9097
EXPECTED = (TutorError, BoardError, TheoryError, XentoolError, StudioError, TouchError, RecordingError, PreviewError)
LOG_DIR = Path(__file__).resolve().parents[2] / "build" / "tutor-log"

INSTRUCTIONS = """\
You are teaching someone to play a hexagonal microtonal keyboard that is in front of them.
These tools are your eyes and hands on it: you can light keys, hear what was played and
look things up in the current tuning. Call keyboard_info first. Never work out key ids,
neighbours or chord notes yourself: ask keys, theory and find_shape. The player sees
lights and hears you, not key ids: speak in note names or note numbers, whichever the
player uses, and directions ("the key to the upper right of your C").
The player does not wait for you: everything they play is remembered. When they ask about
something they played, or a result says `unheard`, call played; never ask them to repeat
something only because you were not listening.
"""


def build_server(tutor: Tutor, log: CallLog | None = None, studio: Studio | None = None,
                 meter: OutputMeter | None = None, recording: Recording | None = None) -> MCPServer:
    studio_tool = studio or Studio()      # the tool below is called studio too
    touch_tool = Touch(tutor.client)
    trace_tool = Trace(tutor, meter)
    recording_tool = recording or Recording(tutor, log.path.parent if log else LOG_DIR)
    preview_tool = Preview(tutor, studio_tool, trace_tool.meter)
    server = MCPServer(name="openxen-tutor", instructions=INSTRUCTIONS + (PRACTICE_NOTE + "\n" if tutor.practice else ""))

    def guard(fn, *args, **kwargs) -> str:
        """Run a tool; its result goes out as compact JSON (every token travels to the
        model and back), its expected errors as a message that says how to fix the call."""
        if log is None:
            return answer(fn, *args, **kwargs)
        given = inspect.signature(fn).bind(*args, **kwargs).arguments
        n = log.call(fn.__name__, {k: v for k, v in given.items() if k != "progress"})
        began = time.monotonic()
        try:
            text = answer(fn, *args, **kwargs)
        except BaseException as e:
            log.result(n, fn.__name__, time.monotonic() - began, False, str(e) if isinstance(e, ToolError) else repr(e))
            raise
        log.result(n, fn.__name__, time.monotonic() - began, True, text)
        return text

    def answer(fn, *args, **kwargs) -> str:
        try:
            result = fn(*args, **kwargs)
        except EXPECTED as e:
            raise ToolError(str(e)) from e
        if isinstance(result, dict) and fn.__name__ not in ("played", "listen", "run_exercise", "play_along"):
            unheard = tutor.unheard()
            if unheard:
                result["unheard"] = (f"the player has played {unheard} note{'' if unheard == 1 else 's'} "
                                     f"you have not been told about; call played to hear them")
        # the key maps are easier to read as plain lines than as a JSON string
        extra = "\n\nmap:\n" + result.pop("map") if isinstance(result, dict) and "map" in result else ""
        return json.dumps(result, ensure_ascii=False, separators=(",", ":")) + extra

    async def blocking(ctx: Context | None, fn, **kwargs) -> str:
        """Run a tool that waits for the player on a worker thread; pass its progress on."""
        def progress(done: float, total: float, message: str) -> None:
            if ctx is not None:
                try:
                    anyio.from_thread.run(ctx.report_progress, done, total or None, message)
                except Exception:
                    pass    # progress is a courtesy; the client may not have asked for it

        return await anyio.to_thread.run_sync(lambda: guard(fn, progress=progress, **kwargs), abandon_on_cancel=True)

    @server.tool()
    def keyboard_info(include_map: bool = True) -> str:
        """The keyboard the player has in front of them: tuning, range, what interval each
        of the six directions is, which chord qualities the tuning offers, what the light
        colours mean, and a map of the keys by note name. Call this first in every session
        and again if modules are plugged in or removed. If the answer has `practice_mode`,
        no real keyboard is attached: read what it says before teaching."""
        return guard(tutor.keyboard_info, include_map)

    @server.tool()
    def tuning(to: str | None = None, include_map: bool = True) -> str:
        """The tuning of the whole keyboard. Without `to`: which tunings it can be switched
        to. With `to` (a layout name from that list, or a number of notes per octave such
        as "31"): switch now and get the new keyboard description, as keyboard_info gives it.
        Switch when the player asks for it, or for a demonstration when it helps the lesson:
        hearing the same chord in two tunings, or comparing its shape and fingering. Say what
        you are about to do first. Your lights go off, and every note name, number, key id,
        chord shape and fingering is different afterwards, so look them up again. After a
        demonstration switch back to the player's tuning unless they want to stay."""
        return guard(tutor.tuning, to, include_map)

    @server.tool()
    def harmony(action: str = "overview", key: str = "C", chord: str | None = None, chords: list[str] | None = None,
                limit: int = 6, voicing: str = "shell", to: str | None = None, max_cents: float | None = None, length: int = 5,
                via: str | None = None, seed: int = 0, roots: str = "any", sizes: str = "same", name: str | None = None) -> str:
        """Which chord can follow which. Two sources: the tuning itself, and the habits of
        one repertoire.

        From the tuning (works for every chord the tuning has, also those no piano has;
        `chord` is a root and a quality, "C major", "vE neutral", "Bb harmonic7"):
        "neighbours" with `chord`: the chords closest to it by the smallest movement of the
        voices: which notes stay, which move and how far (in steps of this tuning, with the
        step's name: a comma, a diesis, a chromatic semitone), how the root moves, and what
        kind of move it is. `max_cents` (default 240): how far all voices together may
        move; `roots` any | same | other; `sizes` same | triads | sevenths | any; `limit`.
        With `to` (a second chord): that one move described. "path" with `chord`: a
        progression of `length` chords (default 5) made of such moves, back to the start or
        to `to`, no chord twice, each step within `max_cents`; `via` a quality that must
        occur, or "xen" for any chord a piano does not have; `seed` for another way.
        "xen": progressions and chord vocabularies microtonal musicians have written for
        this tuning (Xenharmonic Wiki); with `name` one of them as chord steps on the home
        note `key`. Every neighbour and every step of a path or xen entry is a chord step
        for demo, fingering, run_exercise and improvise. These are the actions for harmony
        that does not exist on a piano: let the player hear a move before you name it.

        From the repertoire (about 1,100 jazz standards, twelve-tone chords spelled for the
        current tuning). `key`: C, Eb, "G minor". action "overview";
        "next" with `chord` (a symbol such as Dm7, or a degree such as IIm7): what usually
        follows and precedes it, with its role, how the root moves and how many notes are
        shared; "common": frequent runs of three and four chords; "analyse" with `chords`:
        how usual each step of a progression is; "steps" with `chords`: any progression as
        chord steps (voicing full, shell, guide, root) for demo and improvise; "tuning":
        what this tuning does to progressions (the comma, sevenths, chords that do not
        close). The counts describe one repertoire, not a law: say "usually", and never
        call an unusual step wrong. Makam and raga have no chord progressions."""
        return guard(tutor.harmony, action, key, chord, chords, limit, voicing, to, max_cents, length, via, seed, roots, sizes, name)

    @server.tool()
    def tuning_notes(query: str | None = None, page: str | None = None, section: str | None = None, part: int = 1, limit: int = 6) -> str:
        """What the microtonal community has written about a tuning: a local copy of the
        Xenharmonic Wiki (the pages of each tuning this keyboard offers, e.g. "53edo" and
        "31edo" with their intervals, notation, chords, scales, temperaments, history and
        music; notation; the chain of fifths; commas; beginners' guides). `query`: search,
        optionally within `page`. `page` alone: its sections. `page` with `section`: the
        text (long sections come in parts). Use it for background and for the peculiarities
        of a tuning; for the notes of a chord or a scale on this keyboard ask theory and
        keys, which know the layout. The wiki's wording is its own: put it in your words."""
        return guard(tutor.tuning_notes, query, page, section, part, limit)

    @server.tool()
    def keys(key: str | None = None, note: str | None = None, near: str | None = None) -> str:
        """Look up keys. With `key` (an id from another tool result): its note, the key in
        each of the six directions with the interval to it, and the other keys that sound
        the same note. With `note` (a name: C4, vE4, Eb; or a number: 17, 17(4); without
        an octave: every octave): the keys that play it, nearest to `near` first."""
        return guard(tutor.keys, key, note, near)

    @server.tool()
    def theory(op: str, root: str | None = None, quality: str = "major", inversion: int = 0,
               notes: list[str] | None = None, keys: list[str] | None = None, mode: str = "major",
               numerals: list[str] | None = None, sevenths: bool = False) -> str:
        """Music theory in the current tuning; answers give every note as name and number.
        op "chord": root + quality (+ inversion 0-3) -> the notes, spelled for this tuning.
        op "identify": notes (with octave) or keys -> what chord that is.
        op "scale": root + mode -> the notes and the chord on each degree (sevenths=true for seventh chords).
        op "progression": root + mode + numerals (["I","IV","V7","I"]) -> the chords.
        op "tuning": what this tuning offers compared with 12-tone."""
        return guard(tutor.theory, op, root, quality, inversion, notes, keys, mode, numerals, sevenths)

    @server.tool()
    def find_shape(root: str | None = None, quality: str = "major", inversion: int = 0,
                   notes: list[str] | None = None, near: str | None = None, hand: str = "right", limit: int = 3) -> str:
        """Where to put the fingers: the ways to play a chord (root + quality + inversion) or
        a list of notes close together, nearest to key `near` first. Each way lists its keys
        with note, the path from the first key in the six directions, and how wide the
        reach is; a finger per key for `hand` (1 thumb .. 5 little finger) with how it
        feels and why, plus other good fingerings of the same keys. For the fingers of
        several steps in a row (a melody, a progression) ask fingering instead."""
        return guard(tutor.find_shape, root, quality, inversion, notes, near, hand, limit)

    @server.tool()
    def fingering(steps: list[dict], hand: str = "right", legato: bool = True) -> str:
        """Which finger on which key for a whole phrase: a melody, a chord progression, or
        both mixed. Steps as in demo. The phrase is fingered as a whole, so the same chord
        can get different fingers depending on what comes before and after; a note two
        steps share stays on its finger where that pays. `legato` false: detached playing,
        where moving the hand costs less. Per step: the keys with their finger, how it
        feels, what the context changed, and other good fingerings of that step alone.
        This is a computed starting point for an average hand, not a rule: present it as
        a suggestion, offer the alternatives, and take the player's own choice over it.
        A trill step gets a finger pair for trilling (`trill.fingers`): the player's own
        for that shape if fingering_book has one (`yours`), else a computed, untried one
        with `ask`, a sentence to ask the player for theirs; `other_pairs` are alternatives."""
        return guard(tutor.fingering, steps, hand, legato)

    @server.tool()
    def library(action: str = "overview", id: str | None = None, phrase: int | None = None, phrases: int = 1,
                tradition: str | None = None, mode: str | None = None, form: str | None = None, level: int | None = None,
                text: str | None = None, limit: int = 10, name: str | None = None, root: str | None = None,
                scale: str = "major", theory_pitches: bool = False, part: str = "auto", voicing: str = "full",
                sevenths: str = "auto", plain_roots: bool = False, direction: str = "up", count: int | None = None,
                rhythm: str = "half", nearest: bool = False, section: str | int | None = None, bars: int | None = None,
                quality: str = "major", inversion: int = 1, chords: list[str] | None = None, seed: int = 0,
                interval: str | None = None, hand: str = "right") -> str:
        """Music to teach with, ready as steps. action "overview": what there is.
        "search": pieces by tradition (makam, chant, jazz), mode (a makam such as Rast, or
        "mode 1"), form, level (1 easiest .. 5; gives that level and below) or text;
        easiest first. For jazz, form also finds the form of the tune ("AABA", "ABAC",
        "blues") and bars its length (12, 16, 32); results show it as `structure`. "get" with id: the piece and its phrases; with phrase=N (phrases=how
        many in a row): the notes as steps with their lengths, for demo, run_exercise and
        fingering. "raga" with name (and root = where Sa lies): scale, ascent, descent,
        characteristic phrase and drone on the nearest steps of this tuning; a model, say so.
        "pattern": beginner patterns (steps, doubles, threes, fours, thirds, turns) with
        name = the pattern, root and scale = a mode; or name = a raga and scale = the pattern.
        Ready drills are patterns too. Inversions (an inversion of a chord quality is one
        hand shape on this keyboard, wherever it is played): name "inversions" = all
        inversions of root + `quality` up the keyboard and back, voicing full (solid) or
        arpeggio (broken), count = octaves; "inversion_through" = every chord of a
        progression in `inversion` 1, 2 or 3 (`chords` = Roman numerals in the key root +
        scale, or chord names; none = the chords of the scale; or id and section = a jazz
        tune); "nearest_inversions" = the same progression with each chord in the inversion
        nearest to the one before, each step saying which notes stay and which move;
        "name_inversions" = inversions in an order shuffled by `seed`, each with its answer,
        to show and ask, or to name and let the player play. Each step has `say`: the
        inversion, the lowest note, the root. Trills: name "trill" = two notes `interval`
        apart (step, comma, semitone, whole tone ... or a number of steps) above root, per
        finger pair of `hand` (count = how many pairs; the player's own pair for that
        shape first and, without count, alone) at three speeds; "tremolo" = two
        notes further apart, or `chords`. A trill step is {"trill": [main, other]}: demo
        alternates evenly, run_exercise judges the effect and never counts strokes.
        "fifths": the circle of fifths in this tuning as an exercise: root, name = chord
        quality (major, minor7, ...), voicing (full, shell, guide, root, arpeggio), direction
        up (up a fifth, down a fourth, ...) or down (the jazz cycle), count = how many
        moves (0 = the whole circle until it is home), rhythm = half, whole, charleston
        or reverse_charleston; with what the circle does in this tuning. "comma": listening
        experiments on the chain of fifths, name = twelve_fifths, third, schismatic,
        minor_third, thirds_cycle or pump (count = rounds): notes to demo and a pair to
        compare. "cycle": scales and progressions around the circle, name = scales,
        two_five_one (root = first key, scale = order of keys: fourths, fifths, whole_steps,
        half_steps, count = how many keys), diatonic, minor_diatonic, dominants, bridge
        (root = the key), major_thirds, spoke, rings; with voicing as for jazz changes.
        Jazz: tunes come as chord changes (get with phrase=N gives section N as chord steps;
        voicing full, shell = root-third-seventh, guide = third and seventh, root; sevenths
        auto, harmonic or plain; part "changes" or "melody" for lead sheets that have both).
        get with the id alone also gives the tune's `outline`: the form ("32 bars, AABA",
        "12-bar blues"), each section with its bars in the form as played, what repeats what
        (the same changes, another ending, a fourth higher), key areas, and a practice order.
        For standards the form is the source's own (labels, repeats, endings); for tunes
        without labels and for lead sheets it is computed, and says so. Then get with
        `section` = a letter (A; A2 = the second A; bridge) or number gives that section
        with the same options (voicing, sevenths, part).
        Compositions (tradition "composition"): get with the id alone gives an OUTLINE and no
        notes: sections (bar ranges, labels A, B, A' ..., what each is made of, how hard),
        what repeats what ("bars 4-5 = bars 2-3", also transposed: the same hand shape on
        other keys), and a practice order. Read it before teaching the piece. Then fetch by
        `section` (its number or label): the whole section as steps if it is short, else its
        first phrase; `phrase` = which phrase of the section, `phrases` = how many in a row.
        Without `section`, phrase = a bar number and phrases = how many bars (up to 4).
        part = upper, lower or both. Fetched bars say what they repeat. A trill or tremolo
        the score writes out stroke by stroke comes as ONE step ("trill": the side it starts
        on and the side it alternates with, "lasts": its beats; steps marked "over_trill"
        enter while it goes on): teach its effect, not a number of strokes. The outline is
        computed from the notes, not a musician's analysis, and its phrases are suggestions.
        Makam pieces are written in 53 steps per octave: switch the tuning, or pass
        nearest=true to play a piece written for another tuning on the nearest notes of
        this one (an approximation; the result says how far off). One phrase at a time."""
        return guard(tutor.library, action, id, phrase, phrases, tradition, mode, form, level, text, limit, name, root, scale, theory_pitches,
                     part, voicing, sevenths, plain_roots, direction, count, rhythm, nearest, section, bars, quality, inversion, chords, seed,
                     interval, hand)

    @server.tool()
    async def hand(ctx: Context, action: str = "status", hand: str = "right", fingers: list[int] | None = None,
                   size: str | None = None, wait_s: float = 30) -> str:
        """Measure the player's hand, so that fingerings are computed for it and not for an
        average hand. Offer this once, early, and whenever fingerings feel wrong to them.
        action "status": what is known. "rest": the player lays the relaxed `hand` on the
        keys, one finger per key, and keeps all five keys down; returns when they have been
        held still for a second (up to `wait_s`). "stretch": the player holds two keys as
        far apart as they can reach without strain, with `fingers` [1, 5] (thumb and little
        finger) or [2, 5] (index and little finger). "size": small, medium or large instead
        of measuring. "reset": back to the average hand. Explain what to do before calling."""
        return await blocking(ctx, tutor.hand, action=action, hand=hand, fingers=fingers, size=size, wait_s=wait_s)

    @server.tool()
    def fingering_book(action: str = "list", fingers: list[int] | None = None, hand: str = "right", keys: list[str] | None = None,
                       root: str | None = None, quality: str = "major", inversion: int = 0, notes: list[str] | None = None,
                       trill: bool = False) -> str:
        """The player's own fingerings, kept between sessions. When the player settles on a
        fingering ("I play this with 1-2-4"), save it: action "save" with `fingers` (lowest
        note first) and the shape as a chord (root, quality, inversion), notes, or keys.
        It then comes first in find_shape and fingering, for the same hand shape on every
        root. "forget" removes one, "list" shows all. Never overrule an entry of this book.
        Trills have entries of their own (`trill` true): "save" with two `keys` or `notes`,
        the MAIN note first, `hand` and the two `fingers` (main note's first). The entry
        is for where the other key lies from the main one (to the upper right, two keys to
        the left ...) under that hand: it is used for every trill of that shape, from any
        key and in every tuning, in fingering, demo, the trill drill and pieces, and the
        computed pair becomes an alternative. The trill back from the other key, the other
        hand, and the two keys held as a chord are separate entries. "forget" with `trill`
        removes one; "list" shows them with the interval each shape is in the current
        tuning. "trill_shapes" (hand left, right or both): the shapes to ask about once
        (the six neighbours of a key, and the keys of the next ring up to a whole tone
        away), each with the two keys to light, its interval now, the player's pair if
        they have one, and the computed pair, which nobody has tried on this keyboard."""
        return guard(tutor.fingering_book, action, fingers, hand, keys, root, quality, inversion, notes, trill)

    @server.tool()
    def set_lights(lights: list[dict] | None = None, clear: list[str] | str | None = None) -> str:
        """Light keys or switch lights off. `lights`: [{"key": id} or {"note": "E4"}, plus
        "role" (target, next, root, lh, rh, finger1..finger5, correct, wrong) or "color"
        (RRGGBB)]. `clear`: "all" or a list of key ids; cleared keys show their normal
        colour again. Lights stay until cleared or until an exercise or demo starts."""
        return guard(tutor.set_lights, lights, clear)

    @server.tool()
    async def demo(ctx: Context, steps: list[dict], tempo_bpm: float = 60, beats_per_step: float = 2,
                   hand: str = "right", fingers: bool = False, repeat: int = 1, outline: bool = False,
                   trill_rate: float | None = None) -> str:
        """Play and light steps for the player to watch and hear (listen first, then
        repeat). A step is {"chord": "C major"} (optional "inversion"), {"notes": ["C4","E4"]},
        {"note": "E4"}, {"keys": [ids]} or {"trill": ["A4", "B4"]} (a trill or tremolo: the
        note it starts on and the note it alternates with, each a note or a list of notes;
        "lasts" = beats it goes on). A trill sounds as an even alternation with both keys
        lit, at its written speed at this tempo (thirty-second notes if it has none): lower
        tempo_bpm or give `trill_rate` (strokes a second) to show it slowly.
        "beats" in a step gives it its own length, and
        {"rest": true, "beats": 1} is a silence, so an arpeggio or a rhythm is shown as it
        goes: each key lights for as long as its note lasts. A low tempo_bpm slows it down
        for practice; `repeat` plays the figure several times in a row; `outline` keeps
        the keys of the whole figure dimly lit while the sounding one is bright. Takes len(steps) * beats_per_step beats; at most
        60 seconds per call. `fingers` colours the keys by finger."""
        return await blocking(ctx, tutor.demo, steps=steps, tempo_bpm=tempo_bpm, beats_per_step=beats_per_step, hand=hand, fingers=fingers,
                              repeat=repeat, outline=outline, trill_rate=trill_rate)

    @server.tool()
    async def rhythm(ctx: Context, action: str = "patterns", pattern: str | None = None, tempo_bpm: float = 90, cycles: int = 2,
                     level: str = "beginner", onsets: list[int] | None = None, pulses: int | None = None, beats: int | None = None,
                     sound: str = "auto", tap: str | None = None, variant: int | None = None) -> str:
        """Rhythm practice with a click; the player taps on any key. action "patterns":
        what there is (even notes, offbeats, Charleston, tresillo, claves, bossa, three
        against two; and the cycles of the rhythm library by name: Hindustani talas with
        their theka, Carnatic talas with their hand gestures, mridangam lessons, the usul
        of Turkish makam music, each with how well the sources agree). "patterns" with
        `pattern`: that cycle in full (sections, claps and waves, the drum's syllables,
        what the sources disagree on, variants). "calibrate": 20 clicks to tap along to; measures
        how far this player's taps lie from the click on this equipment and takes that away
        from then on. Do it once before the first take. "play": a count-in, then `cycles`
        of `pattern` (or your own: `onsets` out of `pulses` equal parts, `beats` clicks per
        cycle) at `tempo_bpm`; returns how many taps were on it, close, near, off, missed
        or extra for `level` (beginner, intermediate, advanced), whether the player is
        ahead or behind, how steady, and the weakest taps. "demo": plays the pattern itself
        for the player to hear before they try. `sound`: "auto" (a cycle on the drum of
        its tradition where one is set up: a tala's theka on the tabla, a mridangam lesson
        on the mridangam, an usul as dum and tek; else the click), "click", "mridangam" or
        "tabla" (recorded drum strokes: the pulse in play and calibrate, the pattern in
        demo). For a cycle, `tap` says what the player taps in play: "beats" (every beat
        of the cycle), "claps" (only its claps) or "strokes" (every stroke of the drum);
        `variant`: the number of one of its variants. Say what a result reports under
        sources_disagree and sound_note. "status", "reset". Explain or demo the pattern
        before a take; up to 60 seconds per call."""
        return await blocking(ctx, tutor.rhythm, action=action, pattern=pattern, tempo_bpm=tempo_bpm, cycles=cycles, level=level,
                              onsets=onsets, pulses=pulses, beats=beats, sound=sound, tap=tap, variant=variant)

    @server.tool()
    def play_piece(action: str = "start", id: str | None = None, from_bar: int = 1, to_bar: int | None = None, part: str = "both",
                   speed: float = 1.0, tempo_bpm: float | None = None, nearest: bool = False, lights: bool = False,
                   octave: int | None = None, section: str | int | None = None) -> str:
        """Play a composition of the library (tradition "composition") from one bar to another
        (or `section` = a section of its outline, by number or label, instead of the bars),
        as written: every note at its time and with its own length, held notes held, both
        hands or one (`part` upper = right hand, lower = left hand, both). The server does the
        timing, so fast passages come out even; you do not fetch or pass the notes. It
        returns at once with the seconds it will take and plays by itself; action "stop" (or
        the stop tool) ends it, "status" says what is playing. `speed` is a share of the
        piece's own tempo (0.5 = half speed, for practice); `tempo_bpm` sets quarter notes per
        minute instead. If the keyboard is in another tuning than the piece, pass
        nearest=true to hear it on the nearest notes (say that it is an approximation), or
        switch the tuning first. The piece is moved by octaves where the keyboard is too
        small, and single notes outside it are played in a neighbouring octave: the result
        says so (`moved`, `moved_single_notes`); `octave` forces the shift. `lights` shows
        the struck keys, useful at slow speed only. Use it to let the player hear a passage
        before and after practising it; use library get + demo when you want to teach the
        notes step by step with fingers and names."""
        return guard(tutor.play_piece, action, id, from_bar, to_bar, part, speed, tempo_bpm, nearest, lights, octave, section)

    @server.tool()
    async def play_along(ctx: Context, id: str | None = None, from_bar: int = 1, to_bar: int | None = None, part: str = "both",
                         mode: str = "click", speed: float = 1.0, tempo_bpm: float | None = None, nearest: bool = False,
                         count_in: int = 1, click: bool = True, accompany: bool = False, level: str = "beginner",
                         pause_s: float = 6.0, section: str | int | None = None) -> str:
        """The player plays bars of a composition of the library IN TIME, and you get their rhythm
        judged against the score (run_exercise judges only the notes; play_piece only plays).
        `id`, `from_bar`, `to_bar` (or `section` of the piece's outline instead of the bars),
        `part` (upper = right hand, lower = left hand, both),
        `speed` (share of the piece's tempo; start at 0.5 to 0.7) or `tempo_bpm`, `nearest` as
        in play_piece. `mode` "click" (default): after `count_in` bars of clicks (0 to 2) the
        click goes on at the tempo and the player follows it; click=false leaves only the
        count-in. `mode` "follow": no click, the player starts when ready and sets the tempo;
        the take ends at the last note, or when they stop for `pause_s` seconds. `accompany`
        (with part upper or lower): the keyboard plays the other hand, in follow mode waiting
        for the player. It waits until the bars are over (at most 60 seconds; `continue_with`
        says where to go on); stop ends it. Tell the player before calling what will happen:
        "one bar of clicks, then you start". Result: `notes` (right, missing, wrong, extra and
        where), `timing` (how many notes per band, as in rhythm), `sits` (early, late or on it
        against the click) or `evenness` (follow), `tempo_played` (rushing, dragging, bars
        that ran away, the tempo against the target), `by_bar` (per bar and hand: early, late,
        on it), `hands` (together or not), `rhythms` (figures played out of proportion, such
        as a dotted rhythm played even), `chords`, `held`, `stops`, `ornaments` (grace notes
        and trills are never judged for time) and `practise_next`. Early and late are measured
        after taking the player's offset away (rhythm action calibrate, once). Teach the notes
        first with run_exercise; use this when they are safe."""
        return await blocking(ctx, tutor.play_along, id=id, from_bar=from_bar, to_bar=to_bar, part=part, mode=mode, speed=speed,
                              tempo_bpm=tempo_bpm, nearest=nearest, count_in=count_in, click=click, accompany=accompany, level=level,
                              pause_s=pause_s, section=section)

    @server.tool()
    def drone(action: str = "status", raga: str | None = None, root: str | None = None, notes: list[str] | None = None,
              pace_s: float = 1.0, octave: int = 0, loudness: int = 50) -> str:
        """A drone under the playing, as a tanpura gives it for a raga. action "start" with
        `raga` (one of the library's) and `root` (where Sa lies, e.g. "C4"): the four
        strings in the tuning the raga asks for (the fifth below Sa, Sa, Sa, low Sa; the
        fourth or another note instead of the fifth where the raga has no Pa), struck one
        after the other every `pace_s` seconds, round and round. Or `notes`: your own, in
        the order they are struck. It returns at once and keeps sounding under demos,
        exercises and the player's own playing until action "stop" (the stop tool ends it
        too). `octave` -1 moves it an octave down, out of the way of the hands; `loudness`
        1 to 127. "status": what is sounding. It sounds on a tanpura of its own, apart
        from the keyboard's instrument (the result's `sound` says "keyboard" if none is
        set up and held keyboard notes are used instead); the result names the rule
        behind the tuning and where the sources disagree: say so."""
        return guard(tutor.drone, action, raga, root, notes, pace_s, octave, loudness)

    @server.tool()
    async def improvise(ctx: Context, changes: list[dict] | None = None, rule: str = "free", allowed: list[str] | None = None,
                        tempo_bpm: float = 90, backing: str = "chords", count_in: int = 4, choruses: int = 1,
                        lights: bool = True, click: bool = True, sound: str = "click", id: str | None = None,
                        section: str | int | None = None, voicing: str = "full") -> str:
        """The player improvises while you keep time and listen. `changes`: chord steps with
        their length in beats (a section from library get, or [{"notes": [...], "beats": 4,
        "label": "C7"}]). Or, instead of `changes`, `id` of a jazz tune of the library with
        `section` of its outline (A, bridge, a number; without it the whole form) and
        `voicing` of the backing: `choruses` then loops that section, e.g. the bridge four
        times. The server counts in, sounds the `backing` (chords, roots, drone,
        none), lights the notes of the chord that is sounding (root orange), and records
        what is played against which chord. `rule` is what you asked of the player:
        "free"; "only" with `allowed` (notes that may be used, any octave); "chord_tones"
        (only notes of the current chord); "chord_tone_first" (the first note on each chord
        is one of its notes); "guide_tone_first" (it is the third or the seventh). Returns
        per chord what was played, how much of it belonged to the chord, what each chord
        started on, and whether the rule was met. Up to 150 seconds; tell the player the
        task and the tempo first. `lights` false to practise by ear; `click` false for
        no metronome on the beats (the count-in stays); `sound` "mridangam" plays the
        beats on the drum where one is set up. The result also says how the notes
        sat on the beat (`timing`)."""
        return await blocking(ctx, tutor.improvise, changes=changes, rule=rule, allowed=allowed, tempo_bpm=tempo_bpm,
                              backing=backing, count_in=count_in, choruses=choruses, lights=lights, click=click, sound=sound,
                              id=id, section=section, voicing=voicing)

    @server.tool()
    async def listen(ctx: Context, max_seconds: float = 20, stop_after_silence: float = 2.0) -> str:
        """Wait for the player to play something from now on. Returns once they have played
        and then paused for `stop_after_silence` seconds, or after `max_seconds` (at most 60):
        the notes in order, which were struck together and what chord that makes. For what
        they have already played, call played instead: it does not wait."""
        return await blocking(ctx, tutor.listen, max_seconds=max_seconds, stop_after_silence=stop_after_silence)

    @server.tool()
    def played(seconds: float | None = None) -> str:
        """What the player has played since you were last told, also while you were talking
        or another tool ran: everything is remembered, nothing is lost by not listening.
        Returns at once: the notes in order, which were struck together and what chord that
        makes, how long ago. Call this whenever the player asks about something they just
        played ("was that right?") instead of asking them to repeat it. `seconds` looks
        back that far instead (at most 600), including what you were already told."""
        return guard(tutor.played, seconds)

    @server.tool()
    async def run_exercise(ctx: Context, steps: list[dict] | None = None, hints: str = "always", hint_delay_s: float = 4.0,
                           exact_keys: bool = False, max_extra: int = 0, timeout_s: float = 45, start_at: int = 1,
                           hand: str = "right", fingers: bool = False, pause_s: float = 12.0,
                           tempo_bpm: float | None = None) -> str:
        """Practise steps in order; each step waits until the player has played it. Steps as
        in demo: chords, inversions, a progression, or single notes for a melody. `hints`:
        "always" lights the keys of each step, "after_delay" only after `hint_delay_s` or a
        failed try, "never" not at all. Pressed keys turn green (right) or red (wrong).
        Any key that sounds the right note counts unless `exact_keys`. Returns per step:
        result, seconds, attempts, wrong notes. Ends after `timeout_s` (at most 60) at the
        latest: then call again with start_at as returned and no steps to continue.
        Also ends with outcome "player paused" when the player tried a step, let go of all
        keys and then played nothing for `pause_s` seconds (0 = never): the step then lists
        what they played and what was expected, so you can respond instead of waiting.
        Searching for the first key of a step is never taken as a pause.
        A trill step ({"trill": [main, other]}) is judged by its effect once the player
        stops trilling: the two keys (or chords) taking turns at least three times, both
        struck, begun on the main note, no other key, not too lumpy; with `tempo_bpm` also
        at least half its written length. The number of strokes is never counted. Its
        `trill` line says how it went: slow or fast, even or lumpy, which note is weaker."""
        return await blocking(ctx, tutor.run_exercise, steps=steps, hints=hints, hint_delay_s=hint_delay_s, exact_keys=exact_keys,
                              max_extra=max_extra, timeout_s=timeout_s, start_at=start_at, hand=hand, fingers=fingers, pause_s=pause_s,
                              tempo_bpm=tempo_bpm)

    @server.tool()
    def studio(action: str = "show", values: dict | None = None, name: str | None = None,
               at: str | None = None, limit: int = 15) -> str:
        """The sound of the keyboard's piano: its settings, changed live, saved and restored.
        "show": every setting with its value, what it does and its range (or its choices),
        and which differ from the player's default. "set" with `values` ({"reverbMix": 0.3,
        "voice": "organ"}): change them at once; held notes follow. "save" with `name`: keep
        the current settings under that name. "list": saved settings, newest first, with
        their time and which settings differ from now (`limit`). "restore" with `name` (the
        newest saved under it; part of a name is enough if it fits one) or `at` (a time:
        "2026-11-24 20:30", "20:30" for today, "yesterday", "latest": the newest saved then
        or before). "undo": back to before the last set, restore or reset made here.
        "reset": the player's default settings. "make_default": the current settings become
        that default. Change the sound when the player asks, or suggest it when it helps
        (a softer attack for legato, less room for fast passages); say what you change, and
        raise loudness (masterAmp) only in small steps. Before changing how loud soft and
        hard strokes sound (velSensitivity, pressAmp), ask the player to play soft and hard
        notes and look at `stroke_strength` from played: strokes that hardly differ are the
        keyboard's doing; strokes that differ but sound alike are these settings'."""
        return guard(studio_tool.studio, action, values, name, at, limit)

    @server.tool()
    def touch(action: str = "show", change: dict | None = None) -> str:
        """How the keys respond: what a stroke's strength measures (key speed or depth), the
        curve from stroke to strength, and what holding a key does afterwards (aftertouch:
        off, pressure from the stroke's speed or the deepest point, or pressure that follows
        the key's depth all the time). "show": each setting now, what it does and its
        choices explained. "set" with `change` ({"aftertouch_mode": "depth"},
        {"velocity_profile": "gamma=1.6"}): switch now; a new aftertouch mode lets go of
        sounding notes. "undo": back to before the last set. Lasts until the keyboard program
        restarts. This is the keyboard's side; the piano sound's side (how loud a strength
        or a pressure sounds) is studio. When strokes "all sound the same", look at
        `stroke_strength` from played first: strokes that hardly differ are fixed here (curve,
        speed for the hardest stroke), strokes that differ but sound alike in studio.
        Switch when the player asks or agrees; say what will feel different."""
        return guard(touch_tool.touch, action, change)

    @server.tool()
    def trace(seconds: float = 10) -> str:
        """What happened in the last `seconds` (1-60), what went in next to what came out:
        each note with when, how long it was held, its stroke strength and its pressure over
        time (aftertouch: highest value and a few points after the stroke), and the piano's
        sound as the synth made it: level, loudness and brightness every fraction of a
        second (measured inside the synth, no microphone). Use it to see what a setting does
        to real playing: a drone that swells or dies, held notes that get louder with
        pressure, soft and hard strokes that end up equally loud. Ask the player to play
        what bothers them, call trace, change touch or studio, let them play again and
        compare. The sound is the whole piano at once, not per note: read it against the
        times of the notes."""
        return guard(trace_tool.trace, seconds)

    @server.tool()
    def recording(action: str = "list", start: str | None = None, end: str | None = None,
                  minutes: float | None = None, offset: int = 0, speed: float = 1) -> str:
        """What the player played earlier, and playing it back on the instrument. Every
        stroke is recorded (with its strength, the raw measurement behind it, and the
        pressure after it), and so is every change you made with touch or studio.
        "list": the stretches of recorded playing (when, how many notes). "get" with `start`
        ("2026-11-29 22:36", "22:36" for today, "yesterday 22:36") and `end`, or `minutes`
        (the last minutes, or that long from `start`): each note with its time, held length,
        stroke, raw stroke and pressure path as trace gives them, 40 per answer (`offset` for
        the next ones), and the touch and studio changes made in that time. "replay" with the
        same window (at most 10 minutes; `speed` 0.5 slower, 2 faster): plays those strokes
        on the real instrument, through the current touch and sound settings, as if played
        now; played and trace see them. Use it to hear and measure what a change does to the
        player's own playing without asking them to repeat it: replay, trace, change, replay,
        trace again. Tell the player first: it sounds. "stop" ends a replay."""
        return guard(recording_tool.recording, action, start, end, minutes, offset, speed)

    @server.tool()
    def preview(settings: list[dict], pressure: str = "full") -> str:
        """Silent preview of sound settings: how far apart soft and hard strokes would sound,
        measured without anyone hearing it. `settings`: up to 4 sets of studio values to
        compare with the current ones, e.g. [{"pressAmp": 0}, {"name": "wider", "values":
        {"velSensitivity": 1.4, "masterAmp": 8}}]. For each (and the current one) a ladder of
        six strokes, softest to hardest, plays on one key with the output muted while the
        meter measures each stroke's attack and held loudness; then everything is put back.
        `pressure` "full" (default: each key pressed fully down after the stroke, as most
        players do) or "none". Takes about 10 seconds per setting and needs the player to
        pause (it refuses while they play and stops if they strike a key). Use it to choose
        among settings before the player hears any; then set the best with studio and let
        the player confirm by playing."""
        return guard(preview_tool.preview, settings, pressure)

    def stop_all():
        recording_tool.stop()
        return tutor.stop()
    stop_all.__name__ = "stop"

    @server.tool()
    def stop() -> str:
        """End a running demo, listen, exercise or replay and switch all tutor lights off."""
        return guard(stop_all)

    return server


class BearerToken:
    """ASGI wrapper: every HTTP request must carry `Authorization: Bearer <token>`."""

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            given = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(given, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b"missing or wrong bearer token"})
                return
        await self.app(scope, receive, send)


def build_app(tutor: Tutor, host: str, token: str | None, log: CallLog | None = None, studio: Studio | None = None,
              meter: OutputMeter | None = None, recording: Recording | None = None):
    """The ASGI app: the MCP endpoint at /mcp, behind the token if one is set."""
    local = host in ("127.0.0.1", "localhost", "::1")
    # Host-header checking guards browsers against DNS rebinding on localhost. Clients on
    # the local network address this machine by many names; there the token is the guard.
    security = None if local else TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = build_server(tutor, log, studio, meter, recording).streamable_http_app(host=host, transport_security=security)
    return BearerToken(app, token) if token else app


def parse_tilt(text: str) -> float:
    if text.strip().lower() == "lumatone":
        return LUMATONE_TILT_DEG
    return float(text)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tutor", description="openxen tutor MCP server")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on; 0.0.0.0 for the local network (needs a token)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--xentool", default="http://127.0.0.1:9098",
                   help="xentool's local API (xentool serve <layout> --api). Several, separated by commas, when more than one "
                        "xentool runs (one per kind of keyboard): the tutor uses the one that has a keyboard connected")
    p.add_argument("--tilt", type=parse_tilt, default=0.0,
                   help="how far the keyfield is turned anticlockwise in front of the player, in degrees; "
                        "'lumatone' for the assembled five-module case (%.1f)" % LUMATONE_TILT_DEG)
    p.add_argument("--fake", type=int, metavar="EDO", help="no keyboard: serve a made-up single module in this tuning")
    p.add_argument("--log", metavar="FILE", help="record of every tool call, its answer and the key presses, one JSON "
                                                 "object per line (default: build/tutor-log/<date>.jsonl in the repository)")
    p.add_argument("--no-log", action="store_true", help="keep no record of tool calls")
    p.add_argument("--mridangam", metavar="HOST:PORT", nargs="?", const="127.0.0.1:57141",
                   help="a mridangam patch (host/synth/mridangam.scd) takes strokes here; without this option the rhythm tools use the click only")
    p.add_argument("--tanpura", metavar="HOST:PORT", nargs="?", const="127.0.0.1:57145",
                   help="a tanpura patch (host/synth/tanpura.scd) sounds the drone here, apart from the keyboard's instrument; "
                        "without this option the drone is held notes of the keyboard's own sound")
    p.add_argument("--tabla", metavar="HOST:PORT", nargs="?", const="127.0.0.1:57143",
                   help="a tabla patch (host/synth/tabla.scd) takes strokes here: the thekas of Hindustani talas and, as a stand-in, usul")
    p.add_argument("--player", metavar="FILE", help="the player's measured hand and own fingerings "
                                                    "(default: host/tutor/state/player.json; 'none' keeps them in memory only)")
    p.add_argument("--studio", default="http://127.0.0.1:9101",
                   help="the piano studio (xentool's supercollider/piano_studio/server.py) whose sound settings the studio tool changes")
    p.add_argument("--piano-meter", metavar="HOST:PORT", default="127.0.0.1:57120",
                   help="the piano's output meter (host/synth/sc_start.scd answers on the piano sclang's ports) for the trace tool")
    args = p.parse_args(argv)

    token = os.environ.get(TOKEN_ENV, "").strip() or None
    if args.host not in ("127.0.0.1", "localhost", "::1") and not token:
        print(f"refusing to listen on {args.host} without a token: set {TOKEN_ENV} first "
              f"(any long random string; the MCP client sends it as a bearer token)", file=sys.stderr)
        return 2
    if args.fake:
        from .sample import sample_setup
        client = FakeXentool(sample_setup(args.fake))
    else:
        urls = [u.strip() for u in args.xentool.split(",") if u.strip()]
        client = Xentool(urls[0]) if len(urls) == 1 else AnyXentool([Xentool(u) for u in urls])
    if (args.player or "").strip().lower() == "none" or (args.fake and not args.player):
        player = Player()
    else:
        player = Player(args.player or Path(__file__).resolve().parent / "state" / "player.json")
    drum = None
    if args.mridangam:
        host, _, port = args.mridangam.rpartition(":")
        drum = Sender(host or "127.0.0.1", int(port))
    tabla = None
    if args.tabla:
        host, _, port = args.tabla.rpartition(":")
        tabla = Sender(host or "127.0.0.1", int(port))
    tanpura = None
    if args.tanpura:
        host, _, port = args.tanpura.rpartition(":")
        tanpura = Sender(host or "127.0.0.1", int(port))
    tutor = Tutor(client, tilt_deg=args.tilt, practice=bool(args.fake), player=player, mridangam=drum, tabla=tabla, tanpura=tanpura)

    log = None
    if not args.no_log:
        path = Path(args.log) if args.log else LOG_DIR / f"{date.today().isoformat()}.jsonl"
        log = CallLog(path)
        log.write("start", host=args.host, port=args.port, tilt_deg=args.tilt,
                  keyboard="made-up module, %d notes per octave" % args.fake if args.fake else args.xentool)
        log.follow_keys(tutor.pump)
        log.follow_pressure(client)

    import uvicorn
    print(f"openxen tutor: MCP at http://{args.host}:{args.port}/mcp "
          f"({'bearer token required' if token else 'no token, this machine only'}); "
          f"keyboard from {'a made-up module' if args.fake else args.xentool}; "
          f"{'calls recorded in ' + str(log.path) if log else 'calls not recorded'}", file=sys.stderr)
    meter_host, _, meter_port = args.piano_meter.rpartition(":")
    meter = OutputMeter(meter_host or "127.0.0.1", int(meter_port))
    recording = Recording(tutor, log.path.parent if log else LOG_DIR)
    uvicorn.run(build_app(tutor, args.host, token, log, Studio(args.studio), meter, recording), host=args.host, port=args.port, log_level="warning")
    return 0
