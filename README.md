<div align="center">

# SH-101 · open hardware

**The Roland SH-101 monosynth, redrawn in KiCad: a Eurorack-sized desktop instrument, and replacement boards that keep Roland's original copper**

[![License: CC0-1.0](https://img.shields.io/badge/license-CC0%201.0-lightgrey.svg)](LICENSE)
[![KiCad 10](https://img.shields.io/badge/KiCad-10-314cb0.svg)](https://www.kicad.org/)
[![Synth board Rev-A: fabricated](https://img.shields.io/badge/synth%20board%20Rev--A-fabricated-2ea44f.svg)](https://github.com/cozycactus/sh-101/releases/tag/Rev-A)
[![Eurorack set: ready to order](https://img.shields.io/badge/Eurorack%20set-ready%20to%20order-e3b341.svg)](#status)
[![Roland-size boards: in progress](https://img.shields.io/badge/Roland--size%20boards-in%20progress-8957e5.svg)](#2-roland-size-replacement-boards)

<img src="docs/images/case-front.jpg" alt="Rendered SH-101 in a slanted birch-plywood case: black 3U front panel with sliders above a 1U row of buttons and jacks" width="100%">

</div>

---

The SH-101 (1982) is a one-oscillator analog monosynth with a sub-oscillator, a noise source, a 24 dB/oct filter, an
arpeggiator and a step sequencer. This repository rebuilds it in two ways:

1. **Eurorack 4U desktop version.** The two main boards sit behind a 3U, 104HP front panel. Below them is a
   104HP Intellijel 1U row with the sequencer buttons and the jacks. Everything lives in a slanted plywood case. There
   is no keyboard: you play it from **CV IN** and **GATE IN**.
2. **Roland-size replacement boards.** The synth board 052H398-2 and the control board 052H398-1 have Roland's outline,
   mounting holes and wire pads. Their copper is traced from the service-manual drawing as smooth arcs, teardrops and
   pours, so the boards look like the originals.

The electronic parts for both versions come from **Mouser, DigiKey or LCSC**.

## Contents

- [Gallery](#gallery)
- [Status](#status)
- [1. Eurorack 4U version](#1-eurorack-4u-version)
- [2. Roland-size replacement boards](#2-roland-size-replacement-boards)
- [How the copper comes off the scan](#how-the-copper-comes-off-the-scan)
- [Checks and simulation](#checks-and-simulation)
- [Repository map](#repository-map)
- [Opening the files](#opening-the-files)
- [Branches](#branches)
- [License and credits](#license-and-credits)

## Gallery

<table>
  <tr>
    <td width="50%"><img src="docs/images/panels-4u.jpg" alt="3U front panel above the 1U row with the I/O panel, the button tile and a blank panel"></td>
    <td width="50%"><img src="docs/images/panel-3u-boards.jpg" alt="3U front panel with knobs and slider caps, control and synth boards behind it"></td>
  </tr>
  <tr>
    <td align="center"><sub>The 4U front: 3U panel over the 1U row of buttons and jacks</sub></td>
    <td align="center"><sub>3U panel with the control and synth boards behind it</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/orig-pair-assembled.jpg" alt="Roland-size synth and control boards folded together on flexible flat cables, with all parts"></td>
    <td width="50%"><img src="docs/images/orig-pair-bottom.jpg" alt="Underside of the folded Roland-size pair: the synth board 052H398-2 with its parts"></td>
  </tr>
  <tr>
    <td align="center"><sub>Roland-size pair folded on its flat cables, as in the original</sub></td>
    <td align="center"><sub>Underside of the pair: synth board 052H398-2</sub></td>
  </tr>
</table>

<img src="docs/images/control-copper.png" alt="Bottom copper of the Eurorack control board: Roland-style curved tracks and pours" width="100%">
<p align="center"><sub>Bottom copper of the Eurorack control board, carried over from Roland drawing 052H398-1</sub></p>

## Status

| Part | Folder | State |
|---|---|---|
| Synth board **Rev-A** (Eurorack format) | [`sh-101.kicad_pro`](sh-101.kicad_pro) at the root | ✅ **Fabricated**, tag and release [`Rev-A`](https://github.com/cozycactus/sh-101/releases/tag/Rev-A) |
| Control board, Roland copper | [`sh101-control/`](sh101-control) | 🟡 Gerbers checked 28 Nov 2026, not ordered yet |
| 1U button tile (LOAD … KEY TRANSP, 7 LEDs) | [`sh101-sw-1u/`](sh101-sw-1u) | 🟡 Gerbers checked, not ordered yet |
| 1U I/O board: jacks, VOLUME, PORTAMENTO, power switch | [`sh101-io-1u/`](sh101-io-1u) | 🟡 Gerbers checked, not ordered yet |
| Power board (12 V adapter, isolated DC-DC + linear regulators) | [`sh101-power/`](sh101-power) | 🟡 Gerbers checked, not ordered yet |
| Front panels 3U and 1U (1.6 mm aluminium PCB) | [`panels/`](panels) | 🟡 Gerbers ready |
| Slanted birch-plywood case | [`mechanical/case/`](mechanical/case) | 🟡 Cutting plan and parts list ready |
| Roland-size control board 052H398-1 | [`sh101-control-orig/`](sh101-control-orig) | 🟣 In progress. **Do not order:** fit in a real SH-101 is unchecked |
| Roland-size synth board 052H398-2 | [`sh101-synth-rb-orig/`](sh101-synth-rb-orig) | 🟣 In progress. Schematic and board are in git. DRC with the build rules: 2 errors (both the accepted +15 V clearance), 0 unconnected, 0 parity. **Do not order:** fit in a real SH-101 is unchecked |

Only the Rev-A synth board has been fabricated so far.

## 1. Eurorack 4U version

<img src="docs/images/panel-3u.jpg" alt="3U 104HP front panel: modulator, VCO, source mixer, VCF, VCA and envelope sections" width="100%">

- **Form factor.** One 3U row, 104HP wide, holds the synth board and the control board, stacked 12 mm apart. A 104HP
  Intellijel 1U row sits below it. The control board is at most 108 mm high.
- **Synth ↔ control.** Six pin-header pairs (51 contacts) and seven shared mounting holes. A fit check confirms all of
  them sit within **0.000 mm** of the fabricated Rev-A board.

<img src="docs/images/case-section.jpg" alt="Section through the slanted plywood case with the front panel and the board stack" width="100%">
<p align="center"><sub>Section through the case on its 20° slant</sub></p>

- **Schematic.** The control schematic matches the service-manual sheet, except S1, J7 and J8, which move off the board.
  The check lives in [`mechanical/service-manual-check/`](mechanical/service-manual-check).
- **Front panels.** 1.6 mm aluminium-core PCBs with black mask and white legend, generated from the board files. Slider
  caps are 3D-printed. The slide pots have 30 mm travel, as on the original.
- **1U row**, from the left: the I/O panel, the button tile and a 21HP blank panel.
  - Button tile with the sequencer and arpeggio keys: LOAD, PLAY, DOWN, U&D, UP, HOLD and KEY TRANSP, each with its
    LED.
  - 55HP I/O panel with POWER, VOLUME, OUT, PORTAMENTO (OFF / ON / AUTO), VCF IN, CV IN, GATE IN, EXT CLK IN, HOLD,
    CV OUT and GATE OUT. It replaces the original bender and jack boards.

<p>
  <img src="docs/images/panel-1u-buttons.jpg" alt="1U button tile panel: SEQUENCER and ARPEGGIO keys" width="49%">
  <img src="docs/images/panel-1u-io.jpg" alt="1U I/O panel: power, output, portamento, inputs, CV/GATE out" width="49%">
</p>

- **Power.** A 12 V wall adapter feeds a board on the case floor. On that board, two isolated DC-DC modules drive linear
  regulators. Roland's T1 inverter circuit is not copied.
- **Case.** Birch plywood with a 20° slant, all cut from one sheet. It has natural oil or lacquer finish and Eurorack
  rails for both rows. Cutting templates and a priced parts list are in [`mechanical/case/`](mechanical/case).
- **Parts.** The approved BOM, with stock read from the distributor pages, is in
  [`mechanical/roland-copper/bom.md`](mechanical/roland-copper/bom.md). The only exceptions are the printed slider
  caps, the panel screws, one hook-up wire and the case fasteners.

## 2. Roland-size replacement boards

This pair keeps Roland's dimensions. The synth board 052H398-2 and the control board 052H398-1 fold onto each other and
connect with flexible flat cables on Roland's pads. The goal is a pair that fits a real SH-101.

<img src="docs/images/orig-pair-top.jpg" alt="Roland-size control board 052H398-1 with sliders, switches and parts, top view" width="100%">
<p align="center"><sub>Control board 052H398-1, top view of the folded pair</sub></p>

- **Copper.** Traced from a 300 dpi scan of service-manual page 8 and drawn as smooth arcs, teardrops and local pours.
  Roland's copper is not moved without a recorded decision. Where a part from today's distributors has different pins,
  only the copper around its pads is adapted, and every such change is listed in an `adaptations.md` file.
- **Nets.** They follow the schematic of the fabricated Rev-A board. Each copper island is compared with the netlist,
  and every copper edit is re-checked in ngspice.
- **Status.** Work in progress. See [`sh101-control-orig/README.md`](sh101-control-orig/README.md) for the open points.

## How the copper comes off the scan

The pipeline lives in [`mechanical/roland-copper/`](mechanical/roland-copper). It is a Python package (`rc/`) with its
own tools and tests.

1. **Register.** An affine transform maps the scanned drawing to board millimetres, using reference points.
2. **Vectorise.** Tracks, lands and pours are turned into vectors. On the Roland-size boards the tracks are also fitted
   with arcs and teardrops.
3. **Splice.** Only the changed blocks go into the KiCad files. The board is never re-saved by pcbnew, so thousands of
   unrelated lines stay byte-identical.
4. **Prove.** The pipeline runs DRC with schematic parity, extracts copper islands and compares them with the netlist
   (0 shorts, 0 opens on the Eurorack control board), then compares against the service-manual sheet. Each step is a
   script with an exit code: 0 pass, 1 fail, 2 could not check.

## Checks and simulation

- **Service-manual check** ([`mechanical/service-manual-check/`](mechanical/service-manual-check)). The schematic is
  compared net by net with the service-manual sheet. Known errors in the sheet are taken from the Open Music Labs
  errata.
- **ngspice simulation of every block** ([`mechanical/sim/`](mechanical/sim)). All parts, values and nets are read from
  the netlists of the board pair. The blocks are the envelope, LFO, VCO, VCF, VCA, mixer, sub-oscillator, noise, DAC,
  I/O and power, plus the full chain from gate and CV to sound. Each block's results are compared with Roland's
  published figures where they exist. CEM3340, IR3109 and BA662 are behavioural models. Some blocks, the VCO, VCF and
  LFO among them, still show measured deviations; the
  [results table](mechanical/sim/synth/README.md) lists them. Run everything with:

  ```bash
  sh mechanical/sim/synth/run_all.sh
  ```

- **3D.** KiCad STEP exports and Blender scenes of both stacks and the case are in [`mechanical/`](mechanical). The
  large `.blend` files are not in git; only the renders are.

## Repository map

```text
sh-101.kicad_*          synth board Rev-A (Eurorack format, fabricated)
sh101-control/          control board with Roland 052H398-1 copper (Eurorack)
sh101-sw-1u/            1U sequencer/arpeggio button tile
sh101-io-1u/            1U jacks, VOLUME, PORTAMENTO, power switch
sh101-power/            power board on the case floor
panels/                 3U and 1U front panels + panel generator, 3D-printed caps
sh101-control-orig/     Roland-size control board 052H398-1 (in progress)
sh101-synth-rb-orig/    Roland-size synth board 052H398-2 (in progress)
lib/                    shared symbols, footprints and 3D models
mechanical/
  roland-copper/        scan-to-copper pipeline, BOM, reports
  service-manual-check/ schematic vs. service-manual comparison
  sim/                  ngspice models and test benches for every block
  case/ rails/ power/   case, rails and power research
  blender/              renders of the assemblies
docs/                   specs, plans and order checklists
```

## Opening the files

- Install **[KiCad 10](https://www.kicad.org/download/)** and open any `.kicad_pro`. Libraries load through relative
  paths in `fp-lib-table` and `sym-lib-table`, so clone the whole repository.
- The Eurorack boards and the panels each have a `fab/` folder with a ready JLCPCB zip.
- The copper pipeline needs Python 3 and the packages in
  [`mechanical/roland-copper/requirements.txt`](mechanical/roland-copper/requirements.txt). Tools that edit boards use
  KiCad's bundled Python (`pcbnew`). The simulations need [ngspice](https://ngspice.sourceforge.io/).

## Branches

| Branch | What is there |
|---|---|
| `roland-orig-boards` (default) | Everything: Eurorack set, Roland-size pair, simulations |
| `fit-control-to-rev-a` | Eurorack set only (control board, 1U tiles, power, panels, case) |
| `rev-a-branch` | Synth board as fabricated (Rev-A) |
| `main` | A separate line after Rev-A (Feb–May 2026): boards moved into `sh101-synth/` and `sh101-control/`, KiCad 10.0.1. Not merged into the other branches |

## License and credits

The original design files in this repository are dedicated to the public domain under
**[CC0 1.0](LICENSE)**. That covers the KiCad projects, generators and scripts, panels, case and documentation.

Third-party material is included for reference only and **is not** covered by CC0; it keeps its owners' rights:

- service-manual page scans and crops of the SH-101 schematics and board drawings: © Roland Corporation
  (`mechanical/routing/`, `mechanical/service-manual-check/`);
- the SH-101 schematic errata: Open Music Labs (`mechanical/service-manual-check/errata/`);
- datasheets, vendor drawings, 3D models and SPICE models: their makers (`mechanical/datasheets/`,
  `mechanical/case/downloads/`, `mechanical/rails/downloads/`, `lib/3dmodels/`, `mechanical/sim/vendor-models/`,
  `mechanical/sim/synth/refs/`);
- footprints and symbols based on the KiCad standard libraries: the KiCad library licence;
- any other file that was not made for this project, whether or not it is listed here.

This is an independent hobby project. It is not affiliated with, endorsed by or supported by Roland Corporation.
*Roland* and *SH-101* are trademarks of Roland Corporation and are used here only to name the instrument this work
is compatible with.

Thanks to the people who have documented the SH-101 over the years, and to Open Music Labs for the schematic errata.
