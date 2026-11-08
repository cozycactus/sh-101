# sh101-sw-1u: SH-101 SW board as an Intellijel 1U tile

The SH-101 is going into a Eurorack "4U" case: a 3U row (104HP) plus an Intellijel 1U row (spec, amendment 1). The control board is cut down to the 3U row (Task 5a). Its seven buttons and seven LEDs now live on this tile, in the 1U row. The tile connects straight to the synth Rev-A board, J7 and J8 (spec, amendment 4).

The original part is the SW board, Roland 052H398-3, schematic sheet SW BOARD OPH177-3.

- **Schematic.** `sh101-sw-1u.kicad_sch` holds SW8–SW14, D40–D46 and the two cable headers J1 and J2.
  - SW8–SW14 and D40–D46 are the same symbol instances that were on `sh101-control`, with the same references, values, footprints and uuids.
  - J1 and J2 replace the old 2×8 ribbon header J1 (Task 14, `mechanical/roland-copper/tools/task14_sch.py`, a text-level edit).
- **PCB.** `sh101-sw-1u.kicad_pcb` (Task 14, built by `mechanical/roland-copper/tools/task14_pcb.py`). Top view: `sh101-sw-1u-top.png`.

## Size: 28HP Intellijel 1U

Source: Intellijel, "1U Technical Specifications", https://intellijel.com/support/1u-technical-specifications/ (read 8 November 2026; the numbers are in the two drawings on that page). The panel width per HP comes from the Doepfer A-100 table, which Intellijel's page names as its basis: https://www.doepfer.de/a100_man/a100m_e.htm.

| Item | Value | Source |
|---|---|---|
| 1U row height | 44.45 mm | Intellijel drawing "1U vs. 3U" |
| Panel height | 39.65 mm | Intellijel drawings |
| Space for the PCB between the rails | 22.5 mm ("typical PCB") | Intellijel drawing "1U vs. 3U" |
| Rail holes | Ø 3.2 mm, 4 holes, centres 3.0 mm from the top and bottom edges (33.65 mm apart), 7.5 mm from the left edge | Intellijel hole drawing |
| Hole spacing across | a whole number of HP (5.08 mm) | Doepfer |
| Panel width | **28HP**, 141.90 mm (142.24 mm nominal) | Doepfer table |

The tile uses:

- **Panel (drawn on Dwgs.User):** 141.90 × 39.65 mm. The rail holes sit at 7.5 mm and at 7.5 + 25 × 5.08 = 134.5 mm from the left edge, 3.0 mm from the top and bottom edges.
- **PCB:** 140.0 × 22.0 mm, centred on the panel. It is 0.95 mm in from the panel's left and right edges and 8.825 mm from its top and bottom edges. It fits the 22.5 mm between the rails.
- **Mounting:** two M3 holes, H1 and H2, at 4.5 mm from the PCB ends on the centre line. They take standoffs to the panel. They are board-only footprints, not in the schematic. The standoff length depends on the button cap height, which the 1U panel spec will set.

The case (`mechanical/case/`) already assumes this panel: `panel_1u` 2.4–42.05 mm inside the 44.45 mm row (39.65 mm), with the rail axes at s = 5.4 and 39.05. Its 1U row depth of 35 mm is still an assumption. It assumes no width or position for the tile in the 104HP row. The jacks share the row.

## Layout

Front view (F side towards the panel), left to right: SW14 LOAD, SW13 PLAY, SW12 DOWN, SW11 U&D, SW10 UP, SW9 HOLD, SW8 KEY TRANSP. This is the order on the Roland SW board copper. Above each button sits its LED, D(n + 32): D46 over SW14 … D40 over SW8.

- Buttons: Omron B3F-40xx with the 12 mm white cap (`sh-101:SW_SPST_Omron_B3F-40xx_white_cap`). They are evenly spaced at 17.78 mm (3.5HP), with body centres 15.0 mm below the PCB top edge.
- LEDs: Kingbright WP113IDT, 2 × 5 mm (`LED_THT:LED_Rectangular_W5.0mm_H2.0mm`). Each sits 8.8 mm above its button centre, which is the closest the B3F courtyard allows.
- Cable headers J2 (switch lines, to synth J8) and J1 (LED lines, to synth J7):
  - part: Würth 61300811021, a 1×8 2.54 mm right-angle pin header, on B.Cu at the top edge (pad row 3.9 mm below the edge);
  - the pins point up, towards the 3U row, and stick 6 mm out past the board edge;
  - pin 1 is on the left, seen from the front;
  - the footprint is `sh-101:PinHeader_1x08_P2.54mm_Horizontal_Mirror`. It is KiCad's horizontal header mirrored along the row, with the pad numbers kept. With the stock footprint on B.Cu, pin 1 would land on the right.
- Copper: 2 layers, clearance 0.4 mm, signal tracks 0.3 mm, the button common bus 0.5 mm on B.Cu, 16 vias of 0.6/0.3 mm. There is no ground or supply on the tile.

## Cables: tile J1 to synth J7, tile J2 to synth J8

There are two separate cables. Each is a 1×8 female–female jumper with a 2.54 mm pitch, wired straight through: pin k to pin k. Synth Rev-A gets Würth 61300811021 right-angle headers in its existing J7 and J8 holes, on the side facing the control board, pins pointing down towards the 1U row. Rev-A itself is not changed. The cables run sideways in the 12 mm gap between the synth and the control board, past the control board's bottom edge, and down to the tile.

Both ends have pin 1 on the left in the front view, so the ribbon runs flat with no twist:

- On the synth, J7.49 is at control-frame x 238.52 and J8.1 at x 177.00 (`x_control = x_synth + 28.1`).
- On the tile, J1 pin 1 sits 61.5 mm right of J2 pin 1, the same spacing as J7.49 to J8.1, so the two cables hang parallel.
- Seen from the front, J2 pin 1 is 31.31 mm from the tile panel's left edge.
- The cables are vertical when the tile panel's left edge is at control-frame x 145.69, which is 108.79 mm (21.4HP) from the 3U panel's left edge (x 36.9). On the HP grid, 21HP puts them 2.1 mm off vertical.

Part numbers and stock are in `mechanical/roland-copper/bom.md`, section "Разъёмы плитки 1U и кабели к synth J7, J8".

Synth contact numbers are the pad numbers of the synth Rev-A footprints (`sh-101.kicad_pcb`, read only). J7 pads are numbered 49–56, J8 pads 1–8, left to right in the front view. Each net is a local label on the tile sheet. The name carries the synth contact.

| Cable | Tile pin | Synth pin | Net | Tile end | Synth side (Rev-A) |
|---|---|---|---|---|---|
| A | J1.1 | J7.49 | /SWB_J7_49 | D40 anode | LED line (Q15–Q21) |
| A | J1.2 | J7.50 | /SWB_J7_50 | D40 cathode, D41 anode | LED line |
| A | J1.3 | J7.51 | /SWB_J7_51 | D41 cathode, D42 anode | LED line |
| A | J1.4 | J7.52 | /SWB_J7_52 | D42 cathode, D43 anode | LED line |
| A | J1.5 | J7.53 | /SWB_J7_53 | D43 cathode, D44 anode | LED line |
| A | J1.6 | J7.54 | /SWB_J7_54 | D44 cathode, D45 anode | LED line |
| A | J1.7 | J7.55 | /SWB_J7_55 | D45 cathode, D46 anode | LED line |
| A | J1.8 | J7.56 | /SWB_J7_56 | D46 cathode | LED line |
| B | J2.1 | J8.1 | /SWB_J8_1 | SW8 pin 1 (KEY TRANSP.) | switch line (D19–D25, R64) |
| B | J2.2 | J8.2 | /SWB_J8_2 | SW9 pin 1 (HOLD) | switch line |
| B | J2.3 | J8.3 | /SWB_J8_3 | SW10 pin 1 (UP) | switch line |
| B | J2.4 | J8.4 | /SWB_J8_4 | SW11 pin 1 (U&D) | switch line |
| B | J2.5 | J8.5 | /SWB_J8_5 | SW8–SW14 pin 2 (common) | switch return |
| B | J2.6 | J8.6 | /SWB_J8_6 | SW12 pin 1 (DOWN) | switch line |
| B | J2.7 | J8.7 | /SWB_J8_7 | SW13 pin 1 (PLAY) | switch line |
| B | J2.8 | J8.8 | /SWB_J8_8 | SW14 pin 1 (LOAD) | switch line |

Button names are the panel labels printed on the service-manual SW BOARD sheet. In the service-manual scan the J8 contacts are numbered P26–P33 (J8.k = P(25 + k)), and the J7 contacts P49–P56.

**No supply or ground on the cables.** The moved parts touch only these 16 nets. The LED chain is driven through J7.49–56, and the buttons return through J8.5. This is the same as before the move.

## Check

`mechanical/roland-copper/tools/verify.sh <control project> part1|final` checks two things on this tile:

- It runs ERC on this tile, which must show 0 errors.
- It compares the service-manual scan against one netlist made of both projects, side by side. The tile's J1 and J2 are renamed J1_tile and J2_tile (`verify_summary.py union`), and `compare.py` reads the SW-board contacts at the tile end of each cable: P49–P56 at J1_tile.1–8, P26–P33 at J2_tile.1–8. The expected result is `COMPARE split=2 merged=0 missing=['J7', 'J8', 'S1']`.

The tile PCB's own check (Task 14) is `kicad-cli pcb drc --schematic-parity` on `sh101-sw-1u.kicad_pcb`, which must show 0 errors, 0 unconnected items and 0 parity issues; `mechanical/roland-copper/tests/test_task14.py` checks the cable pin map, the header orientation and the button order.

`verify.sh` looks for this folder next to the control project folder. Set `SW1U=<dir>` to point it somewhere else.
