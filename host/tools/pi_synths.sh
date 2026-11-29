#!/usr/bin/env bash
# Run openxen's own instruments on the Pi (Patchbox OS) as on Windows: the tanpura drone, the
# mridangam and the tabla, each its own SuperCollider program (host/synth/*.scd through
# host/synth/sc_start.scd: chime and output meter), apart from the keyboard's piano. The tutor
# then sends its drone and drum strokes there instead of playing them on the keyboard's sound.
#
#   bash host/tools/pi_synths.sh            write the user services, start them, point the tutor at them
#   bash host/tools/pi_synths.sh --remove   stop and remove them, the tutor back to the keyboard's sound
#
# Ports as on Windows: sound servers 57140 / 57142 / 57144, commands 57141 / 57143 / 57145.
# Each sclang gets a fixed port of its own (-u 57160..57162): a sclang left to pick one takes the
# first free from 57120 on and could take a port the piano or the Exquis synth opens later.
# A program counts as started once its command port is open; one that hangs on the way is stopped
# and started again by systemd (as sc_run.ps1 does on Windows).
# The kits (reference/music/{mridangam,tabla}/kit, gitignored) must be copied over first.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
UNITS="$HOME/.config/systemd/user"
TUTOR="$UNITS/openxen-tutor.service"
NAMES=(tanpura mridangam tabla)
declare -A LANG_PORT=([tanpura]=57160 [mridangam]=57161 [tabla]=57162)
declare -A CMD_PORT=([tanpura]=57145 [mridangam]=57141 [tabla]=57143)

if [[ "${1:-}" == "--remove" ]]; then
    for n in "${NAMES[@]}"; do
        systemctl --user disable --now "openxen-$n.service" 2>/dev/null || true
        rm -f "$UNITS/openxen-$n.service"
    done
    sed -i 's/ --mridangam --tabla --tanpura//' "$TUTOR"
    systemctl --user daemon-reload
    systemctl --user restart openxen-tutor.service
    echo "removed; the tutor plays drone and drums on the keyboard's sound again"
    exit 0
fi

for k in mridangam tabla; do
    [[ -f "$REPO/reference/music/$k/kit/kit.scd" ]] || { echo "missing $REPO/reference/music/$k/kit (copy it from Windows first)" >&2; exit 1; }
done

for n in "${NAMES[@]}"; do
    cat > "$UNITS/openxen-$n.service" <<UNIT
[Unit]
Description=openxen $n (host/synth/$n.scd, own SuperCollider server; the tutor's drone and drum strokes)
After=xentool-openxen-supercollider.service xentool-supercollider.service sound.target
Wants=xentool-openxen-supercollider.service

[Service]
Type=simple
Environment=QT_QPA_PLATFORM=offscreen
ExecStartPre=/bin/sh -c 'for i in \$(seq 1 60); do jack_lsp >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1'
ExecStart=/usr/bin/sclang -u ${LANG_PORT[$n]} $REPO/host/synth/sc_start.scd $REPO/host/synth/$n.scd $n
# up = its command port is open (the patch opens it last). A start that hangs on the way (seen
# at boot: sync never answered while everything starts at once) fails here and is started again.
ExecStartPost=/bin/sh -c 'for i in \$(seq 1 60); do ss -uln | grep -q ":${CMD_PORT[$n]} " && exit 0; sleep 1; done; echo "$n: no command port ${CMD_PORT[$n]} after 60 s"; exit 1'
TimeoutStartSec=90
WorkingDirectory=$REPO/host/synth
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
done

# the tutor: send drone and strokes to these programs (once)
grep -q -- '--tanpura' "$TUTOR" || sed -i 's#^\(ExecStart=.* -m tutor .*\)$#\1 --mridangam --tabla --tanpura#' "$TUTOR"

systemctl --user daemon-reload
for n in "${NAMES[@]}"; do
    systemctl --user enable --now "openxen-$n.service"
done
systemctl --user restart openxen-tutor.service
echo "started: ${NAMES[*]}; tutor: $(grep -o -- '--mridangam --tabla --tanpura' "$TUTOR")"
