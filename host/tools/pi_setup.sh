#!/usr/bin/env bash
# Set up the openxen keyboard stack on a Raspberry Pi (Patchbox OS), after xentool's own
# installer (xentool: scripts/install-linux-*.sh, which builds xentool and sets up xenharm, the
# Exquis/Wooting stacks and the studio's Python). See docs/pi.md for the whole order.
#
#   bash host/tools/pi_setup.sh             set up / update everything, then (re)start it
#   bash host/tools/pi_setup.sh --check     only compare: what would change (writes nothing)
#   bash host/tools/pi_setup.sh --edo 53    start in another tuning (layout <N>ET-bosanquet.otn)
#   --layout NAME.otn                       another start layout from build/layouts
#   --no-synths                             without the tanpura/mridangam/tabla programs
#
# What it does (each step only if something differs; safe to run again):
#   1. udev rule for the modules (USB 1209:0000) - asks for sudo
#   2. the tutor's Python (~/openxen/.venv, host/tutor/requirements.txt)
#   3. the tutor's token (~/.config/openxen/tutor.env), only if there is none
#   4. the layouts (build/layouts): the Lumatone presets fetched from the public freexen
#      repository (sparse clone in ~/.cache/openxen/freexen) and converted, plus the generated
#      ones - host/layouts/make_all.py, the same bytes as on Windows
#   5. the user services: xentool-openxen (API 9096), xentool-openxen-supercollider (piano,
#      server 57150, tuning 57151), xentool-openxen-studio (9101), openxen-tutor (9097)
#   6. host/tools/pi_synths.sh: tanpura, mridangam, tabla (needs their kits)
# Copied by hand, not here: build/tutor-library and build/tutor-wiki (the tutor's pieces and
# wiki, made from private reference material), reference/music/{mridangam,tabla}/kit (private,
# gitignored) and the pinned boards in xentool's settings.json (per keyboard). Missing ones are named.
# The instrument defaults (studio start settings, keyboard touch: host/defaults) are installed
# where missing by host/tools/install_defaults.py; what a machine already has is kept.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
UNITS="$HOME/.config/systemd/user"
XENTOOL_BIN="$HOME/.cargo/bin/xentool"
XENTOOL_REPO=/opt/xentool
STUDIO_PY="$HOME/.local/share/xentool/venv/bin/python"
ENV_FILE="$HOME/.config/openxen/tutor.env"
UDEV=/etc/udev/rules.d/71-openxen.rules
# ports of the openxen stack (the Exquis stack has the defaults 57110/57120, its API 9094;
# the Wooting stack's API is 9098)
API_PORT=9096 SC_SERVER_PORT=57150 SC_TUNING_PORT=57151 TUTOR_PORT=9097
# the piano's sclang gets a port of its own: left to pick, it takes the first free from 57120 on,
# which belongs to the Exquis synth. The output meter (sc_start.scd) answers on all its ports.
PIANO_LANG_PORT=57163

CHECK=0 SYNTHS=1 EDO=31 LAYOUT=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --check) CHECK=1 ;;
        --no-synths) SYNTHS=0 ;;
        --edo) EDO="$2"; shift ;;
        --layout) LAYOUT="$2"; shift ;;
        *) echo "unknown option $1 (see the top of $0)" >&2; exit 2 ;;
    esac
    shift
done
LAYOUT=${LAYOUT:-${EDO}ET-bosanquet.otn}
FREEXEN_URL=https://github.com/mcleinn/freexen
FREEXEN="$HOME/.cache/openxen/freexen"         # sparse clone: only the Lumatone presets
# the tutor is pointed at tanpura/mridangam/tabla only when they can run (their kits are there)
KITS=0
[[ -f "$REPO/reference/music/mridangam/kit/kit.scd" && -f "$REPO/reference/music/tabla/kit/kit.scd" ]] && KITS=1

say() { printf '%s\n' "$*"; }
problems=0
need() { [[ -e "$1" ]] || { say "MISSING: $1 - $2"; problems=1; }; }
need "$XENTOOL_BIN" "build and install xentool first (xentool: scripts/install-linux-*.sh)"
need "$XENTOOL_REPO/supercollider/midi_piano_xentool.scd" "xentool's repository belongs in $XENTOOL_REPO"
need "$STUDIO_PY" "the studio's Python comes with xentool's installer (studio option)"
for cmd in sclang tmux jack_lsp aconnect curl python3 git; do
    command -v "$cmd" >/dev/null || { say "MISSING: command $cmd"; problems=1; }
done
# not needed to start, but the tutor is poorer without them: name what is missing
for f in build/tutor-library/index.json build/tutor-library/rhythm.json build/tutor-wiki/pages.json; do
    [[ -e "$REPO/$f" ]] || say "NOTE: no $f - the tutor works without it, but copy build/tutor-library and build/tutor-wiki from Windows (docs/pi.md)"
done
((KITS)) || say "NOTE: no drum kits in reference/music - tanpura, mridangam and tabla are left out until they are copied (docs/pi.md)"
if [[ $problems == 1 && $CHECK == 0 ]]; then
    say "fix the above first"; exit 1
fi

# --- the service files ------------------------------------------------------------------------

unit_xentool() { cat <<UNIT
[Unit]
Description=xentool serve (openxen boards, control API on 127.0.0.1:$API_PORT)
After=network.target sound.target xenharm.service
Wants=xenharm.service

[Service]
Type=oneshot
RemainAfterExit=yes
# Wait for xenharm HTTP to actually answer (process startup != port ready).
# Without this, the HUD's one-shot health probe fails and glyphs stay disabled
# until the service is restarted.
ExecStartPre=/bin/sh -c 'for i in \$(seq 1 60); do curl -sf http://127.0.0.1:3199/health >/dev/null && exit 0; sleep 1; done; exit 0'
ExecStart=/usr/bin/tmux -L xentool-openxen new-session -d -s xentool-openxen 'env XENTOOL_SC_TUNING_TARGET=127.0.0.1:$SC_TUNING_PORT $XENTOOL_BIN serve $REPO/build/layouts/$LAYOUT --tune-supercollider --api --api-port $API_PORT'
ExecStop=-/usr/bin/tmux -L xentool-openxen kill-session -t xentool-openxen

[Install]
WantedBy=default.target
UNIT
}

unit_piano() { cat <<UNIT
[Unit]
Description=SuperCollider piano for the openxen boards (midi_piano_xentool.scd, own sound server next to the Exquis synth)
After=xentool-openxen.service sound.target
Wants=xentool-openxen.service

[Service]
Type=simple
Environment=QT_QPA_PLATFORM=offscreen
Environment=XENTOOL_SC_SERVER_PORT=$SC_SERVER_PORT
Environment=XENTOOL_SC_MIDI_MATCH=xentool-openxen
Environment=XENTOOL_SC_TUNING_PORT=$SC_TUNING_PORT
Environment=XENTOOL_SC_EDO=${LAYOUT_EDO:-$EDO}
# JACK must be up, and xentool's MIDI port for the boards must exist before the patch looks for it
ExecStartPre=/bin/sh -c 'for i in \$(seq 1 60); do jack_lsp >/dev/null 2>&1 && aconnect -l 2>/dev/null | grep -q xentool-openxen && exit 0; sleep 1; done; exit 1'
# through openxen's launcher: the patch unchanged, plus an output meter for the tutor's trace
ExecStart=/usr/bin/sclang -u $PIANO_LANG_PORT $REPO/host/synth/sc_start.scd $XENTOOL_REPO/supercollider/midi_piano_xentool.scd piano
WorkingDirectory=$XENTOOL_REPO/supercollider
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
UNIT
}

unit_studio() { cat <<UNIT
[Unit]
Description=piano studio web UI for the openxen boards (http://localhost:9101/), pushes the saved settings to the synth
After=xentool-openxen-supercollider.service
Wants=xentool-openxen-supercollider.service

[Service]
Type=simple
ExecStart=$STUDIO_PY $XENTOOL_REPO/supercollider/piano_studio/server.py
WorkingDirectory=$XENTOOL_REPO/supercollider/piano_studio
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
}

unit_tutor() { cat <<UNIT
[Unit]
Description=openxen tutor (MCP server for lessons at the keyboard; needs a keyboard served by xentool with --api)
After=network-online.target xentool-wooting.service xentool-openxen.service xentool.service
Wants=network-online.target

[Service]
WorkingDirectory=$REPO/host
EnvironmentFile=$ENV_FILE
ExecStart=$REPO/.venv/bin/python -m tutor --host 0.0.0.0 --port $TUTOR_PORT --xentool http://127.0.0.1:9098,http://127.0.0.1:$API_PORT,http://127.0.0.1:9094 --piano-meter 127.0.0.1:$SC_TUNING_PORT$( ((SYNTHS && KITS)) && printf ' --mridangam --tabla --tanpura')
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
}

udev_rule() { cat <<'RULE'
# openxen keyboard modules (USB 1209:0000): let the logged-in user read their analog stream and set their LEDs
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="0000", MODE="0660", GROUP="plugdev", TAG+="uaccess"
SUBSYSTEM=="usb", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="0000", MODE="0660", GROUP="plugdev", TAG+="uaccess"
RULE
}

# --- compare / write ----------------------------------------------------------------------------

changed=()
# same content: 0. A byte-order mark or Windows line ends left by a hand edit do not count.
plain() { sed '1s/^\xEF\xBB\xBF//; s/\r$//' "$1" 2>/dev/null; }
same() { cmp -s <(plain "$1") <(cat); }
place() {   # place <path> <generator>
    local path="$1" gen="$2"
    if "$gen" | same "$path"; then
        say "  same:    $path"
        return
    fi
    changed+=("$path")
    if ((CHECK)); then
        say "  differs: $path"
        diff <(plain "$path") <("$gen") | sed 's/^/      /' || true
    else
        [[ -e "$path" ]] && cp "$path" "$path.before-pi-setup"
        "$gen" > "$path"
        say "  wrote:   $path"
    fi
}

say "== udev rule"
if udev_rule | same "$UDEV"; then
    say "  same:    $UDEV"
elif ((CHECK)); then
    say "  differs: $UDEV"; changed+=("$UDEV")
else
    udev_rule | sudo tee "$UDEV" >/dev/null && sudo udevadm control --reload-rules && sudo udevadm trigger
    id -nG | grep -qw plugdev || sudo usermod -aG plugdev "$USER"
    say "  wrote:   $UDEV"; changed+=("$UDEV")
fi

say "== tutor Python"
if [[ -x "$REPO/.venv/bin/python" ]] && "$REPO/.venv/bin/python" -c 'import mcp, uvicorn, requests' 2>/dev/null; then
    say "  present: $REPO/.venv"
elif ((CHECK)); then
    say "  missing: $REPO/.venv (or its packages)"; changed+=(venv)
else
    python3 -m venv "$REPO/.venv"
    "$REPO/.venv/bin/pip" install -q -r "$REPO/host/tutor/requirements.txt"
    say "  made:    $REPO/.venv"; changed+=(venv)
fi

say "== tutor token"
if [[ -s "$ENV_FILE" ]] && grep -q '^OPENXEN_TUTOR_TOKEN=.' "$ENV_FILE"; then
    say "  present: $ENV_FILE"
elif ((CHECK)); then
    say "  missing: $ENV_FILE"; changed+=(token)
else
    mkdir -p "$(dirname "$ENV_FILE")"
    ( umask 077; printf 'OPENXEN_TUTOR_TOKEN=%s\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" > "$ENV_FILE" )
    say "  made:    $ENV_FILE (the MCP client needs this token as its bearer token)"; changed+=(token)
fi

say "== layouts (build/layouts: the freexen presets converted, and the generated ones - host/layouts/make_all.py)"
if ((CHECK)); then PRESET_REPO=$(mktemp -d); else PRESET_REPO="$FREEXEN"; fi
if [[ -d "$PRESET_REPO/.git" ]]; then
    git -C "$PRESET_REPO" pull -q --ff-only
else
    rm -rf "$PRESET_REPO"; mkdir -p "$(dirname "$PRESET_REPO")"
    git clone -q --depth 1 --filter=blob:none --sparse "$FREEXEN_URL" "$PRESET_REPO"
    git -C "$PRESET_REPO" sparse-checkout set xenAssist/static/ltn
fi
MADE=$(mktemp -d)
python3 "$REPO/host/layouts/make_all.py" --presets "$PRESET_REPO/xenAssist/static/ltn" --out "$MADE" >/dev/null
mkdir -p "$REPO/build/layouts"
for f in "$MADE"/*.otn; do
    n=$(basename "$f") dest="$REPO/build/layouts/$(basename "$f")"
    if cmp -s "$f" "$dest"; then continue; fi
    changed+=("$dest")
    if ((CHECK)); then
        say "  $([[ -e $dest ]] && echo differs || echo missing): $n"
    else
        [[ -e "$dest" ]] && cp "$dest" "$dest.before-pi-setup"
        cp "$f" "$dest"; say "  wrote:   $n"
    fi
done
say "  $(ls "$MADE"/*.otn | wc -l) made; others in build/layouts are kept: $(cd "$REPO/build/layouts" && comm -23 <(ls *.otn | sort) <(cd "$MADE" && ls *.otn | sort) | tr '\n' ' ')"
((CHECK)) && rm -rf "$PRESET_REPO"
[[ -e "$REPO/build/layouts/$LAYOUT" || -e "$MADE/$LAYOUT" ]] || { say "no layout $LAYOUT (made: $(cd "$MADE" && ls | tr '\n' ' '))"; exit 1; }
LAYOUT_EDO=$(grep -m1 -oE '^Edo=[0-9]+' "$MADE/$LAYOUT" "$REPO/build/layouts/$LAYOUT" 2>/dev/null | head -1 | cut -d= -f2)
rm -rf "$MADE"

say "== instrument defaults (host/defaults: studio start settings, keyboard touch; kept where present)"
DEFAULTS_OUT=$(python3 "$REPO/host/tools/install_defaults.py" $( ((CHECK)) && printf -- --check ))
say "$DEFAULTS_OUT"
grep -qE "^  (wrote|added|missing)" <<<"$DEFAULTS_OUT" && changed+=(defaults)

say "== services (layout $LAYOUT, ${LAYOUT_EDO:-$EDO} notes per octave)"
mkdir -p "$UNITS"
place "$UNITS/xentool-openxen.service" unit_xentool
place "$UNITS/xentool-openxen-supercollider.service" unit_piano
place "$UNITS/xentool-openxen-studio.service" unit_studio
place "$UNITS/openxen-tutor.service" unit_tutor

if ((CHECK)); then
    ((SYNTHS)) && say "== tanpura, mridangam, tabla: host/tools/pi_synths.sh (not compared here)"
    say ""
    if ((${#changed[@]})); then say "would change: ${changed[*]}"; else say "nothing would change"; fi
    exit 0
fi

systemctl --user daemon-reload
systemctl --user enable xentool-openxen.service xentool-openxen-supercollider.service xentool-openxen-studio.service openxen-tutor.service >/dev/null
if ((${#changed[@]})); then
    # in order: xentool, its synth (waits for xentool's MIDI port), the studio (sends its settings to the synth)
    systemctl --user restart xentool-openxen.service
    sleep 3
    systemctl --user restart xentool-openxen-supercollider.service
    sleep 12
    systemctl --user restart xentool-openxen-studio.service
fi
if ((SYNTHS)); then
    if ((KITS)); then
        say "== tanpura, mridangam, tabla"
        bash "$REPO/host/tools/pi_synths.sh"           # also restarts the tutor
    else
        say "== tanpura, mridangam, tabla: SKIPPED - copy the kits first (docs/pi.md), then: bash host/tools/pi_synths.sh"
        ((${#changed[@]})) && systemctl --user restart openxen-tutor.service
    fi
elif ((${#changed[@]})); then
    systemctl --user restart openxen-tutor.service
fi
say ""
say "done. Check: XENTOOL_SC_SERVER_PORT=$SC_SERVER_PORT XENTOOL_SC_TUNING_PORT=$SC_TUNING_PORT python3 host/tools/play_status.py --programs piano$( ((SYNTHS)) && printf ',mridangam,tabla,tanpura') --xentool http://127.0.0.1:$API_PORT --no-chime"
