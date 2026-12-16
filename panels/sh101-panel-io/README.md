# SH-101 I/O front panel, 1U 55HP

279.06 × 39.65 mm, aluminium 1.6 mm, black solder mask and white silkscreen,
without copper or a maker logo. Front-view coordinates: POWER on the left,
GATE OUT on the right. The panel stands at the left end of the 1U row, flush with the
3U panel's left edge; the button tile follows it at 55HP (decision of 16 December 2026). The horizontal portamento legend is OFF / ON / AUTO.

From the repository root:

```sh
mechanical/roland-copper/.venv/bin/python panels/tools/make_panel_io.py --preview
mechanical/roland-copper/.venv/bin/python -m pytest panels/tests/test_panel_io.py -q
mechanical/roland-copper/.venv/bin/python panels/tools/check_panel_io.py
/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli pcb drc --severity-all --exit-code-violations -o panels/sh101-panel-io/drc.txt panels/sh101-panel-io/sh101-panel-io.kicad_pcb
```

`--preview` uses the existing KiCad SVG layer renderer (`preview.py`), requiring
KiCad CLI, rsvg-convert, Pillow, OpenCV and NumPy. Graphics use the same Helvetica
Bold polygon outlines and fabrication rules as the existing panels. The native
PCB, project, rules and `panel.json` are generated; `preview.png` shows actual
KiCad layers. Preview generation does not produce assembly or physical-fit evidence.

The eight CLIFF FC681375V jack holes are routed circles, ⌀8.4 mm for M8×0.75 (ISO 273 close clearance; not a CLIFF drawing dimension).
The two bushingless PTV09A shafts use routed ⌀6.4 mm holes: VOLUME 30 mm shaft, PORTAMENTO 25 mm shaft. Final knob seats (VOLUME about 2.0 mm, PORTAMENTO 0.7 mm above the panel face) are in `mechanical/power/README.md`.
The L102 / L203 windows are 10.49 / 14.81 × 3.78 mm, radius 0.8 mm, oriented
vertically / horizontally from the board footprints. Six rail holes and one
standoff hole are drilled NPTH ⌀3.2 mm. The standoff at (35, 18.85) takes a black
ISO 7380 M3×6 on the face; its 5.7 mm head is included in the graphics checks.
The screw itself is not embedded as a 3D model.

The source board and `panel_map.json` are read only. Board absolute origins are
normalised by the board Edge.Cuts bounding box, then translated by (+6, +7.6).
See `panels/fab.md` for fabrication minimums and the assumed router radius, which
still requires confirmation with the manufacturer. No Gerber order or physical
assembly validation is implied by the clean DRC.

| JLCPCB order option | Setting |
|---|---|
| Remove Order Number | **Yes — remove it.** A 1-layer aluminium board has silkscreen on the front only, so a printed order number would land on the panel face. Do not use "Specify a location" (it needs a JLCJLCJLCJLC text on the face). If the option is not offered for aluminium, ask JLC support before paying. |
