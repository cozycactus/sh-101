# SH-101 1U tile board — files for JLCPCB

Generated from `sh101-sw-1u/sh101-sw-1u.kicad_pcb` with `mechanical/roland-copper/tools/export_fab.sh` (run from the repo root):

    bash mechanical/roland-copper/tools/export_fab.sh sh101-sw-1u sh101-sw-1u sh101-sw-1u/fab/sh101-sw-1u-jlcpcb.zip

The loose files here are the zip's contents. **Nothing has been ordered or uploaded** — the order is placed by the user.

Upload: `sh101-sw-1u-jlcpcb.zip`.

## Order parameters (cart.jlcpcb.com/quote)

| Field | Value |
|---|---|
| Base Material | **FR-4** |
| Layers | **2** |
| Dimensions | **140.0 × 21.6 mm** |
| PCB Qty | left to the user |
| Different Design | 1 |
| Delivery Format | Single PCB |
| PCB Thickness | **1.6 mm** |
| PCB Color, Silkscreen | left to the user (the board sits behind the panel) |
| Surface Finish | HASL (lead free) |
| Outer Copper Weight | 1 oz |
| Remove Order Number | left to the user (the board sits behind the panel) |

## What the files contain

| File | Content |
|---|---|
| `sh101-sw-1u-F_Cu.gtl`, `-B_Cu.gbl` | copper, 2 layers, no zones |
| `sh101-sw-1u-F_Mask.gts`, `-B_Mask.gbs` | solder mask |
| `sh101-sw-1u-F_Silkscreen.gto`, `-B_Silkscreen.gbo` | silkscreen, with the "1" marks at J1 and J2 on both sides |
| `sh101-sw-1u-Edge_Cuts.gm1` | outline 140.0 × 21.6 mm |
| `sh101-sw-1u-PTH.drl` | plated: 0.3 (2 vias), 0.9 (LEDs), 1.0 (J1, J2), 1.2 (buttons) |
| `sh101-sw-1u-NPTH.drl` | non-plated: 4 × ⌀3.2 (H1–H4), 14 × ⌀1.8 (button pegs) |

Excellon mm, decimal, absolute origin; PTH and NPTH separate. No Gerber job file. `mechanical/roland-copper/tests/test_tile_fab.py` checks the layers, the outline, the holes and the DRC gate.

Before paying, open the zip in JLC's Gerber viewer and check the outline, the four ⌀3.2 holes and both copper layers.
