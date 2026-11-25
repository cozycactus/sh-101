#!/bin/bash
# 3D models of the orig boards -> Roland holes.  Run AFTER every build / publish of an orig board (idempotent):
#   mechanical/roland-copper/synth/tools/apply_model_fit.sh BOARD.kicad_pcb synth|control
# 1) fit_models.py  : per-instance (offset)(scale)(rotate) of the library model  (data/model_fit.json: two_lead / inline / model_swap)
# 2) make_models.py : own coloured models in models-fit/ for parts the library cannot give (generic)
# Only the (model ...) entries of the listed footprints change; copper, holes and the library are not touched.
set -e
cd "$(dirname "$0")/.."
BOARD="$1"; PROFILE="$2"
[ -f "$BOARD" ] && [ -n "$PROFILE" ] || { echo "usage: $0 BOARD.kicad_pcb synth|control" >&2; exit 2; }
../.venv/bin/python tools/fit_models.py "$BOARD" --profile "$PROFILE"
../.venv/bin/python tools/make_models.py "$BOARD" --profile "$PROFILE"
