# sh101-sw-1u: SH-101 SW board as an Intellijel 1U tile

The SH-101 is going into a Eurorack "4U" case: a 3U row (104HP) plus an Intellijel 1U row (spec, amendment 1). The control board is cut down to the 3U row (Task 5a). Its seven buttons and seven LEDs now live on this tile, in the 1U row. The tile connects straight to the synth Rev-A board, J7 and J8 (spec, amendment 4).

The original part is the SW board, Roland 052H398-3, schematic sheet SW BOARD OPH177-3.

- **Schematic.** `sh101-sw-1u.kicad_sch` holds SW8–SW14, D40–D46 and the two cable headers J1 and J2.
  - SW8–SW14 and D40–D46 are the same symbol instances that were on `sh101-control`, with the same references, values, footprints and uuids.
  - J1 and J2 replace the old 2×8 ribbon header J1 (`mechanical/roland-copper/tools/task14_sch.py`, a text-level edit). Fields updated 8 November 2026 for the 1U panel: straight headers, B3F-4050 buttons with the B32-1310 cap.
- **PCB.** `sh101-sw-1u.kicad_pcb` (built by `mechanical/roland-copper/tools/task14_pcb.py`). Top view: `sh101-sw-1u-top.png`.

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
- **PCB:** 140.0 × 21.6 mm (x 100–240, y 100–121.6 in the KiCad file). It is 0.95 mm in from the panel's left and right edges. Its centre is 1.0 mm above the panel centre, so that it fits between the case bars with 0.425 mm on each side (`docs/superpowers/specs/2026-11-08-panel-1u-and-tile-design.md`, "Положение в корпусе").
- **Mounting:** four M3 standoff holes (⌀3.2, board-only footprints, not in the schematic): H1 and H2 at (104.5, 111) and (235.5, 111), H3 and H4 at (161.11, 103) and (178.89, 103).
- **Stack-up:** PCB front at 0, panel back at 7.0 mm on the Würth 970070321 standoffs (M3 F-F, 7 mm), panel face at 8.6 mm, cap top at 10.0 mm (cap protrudes 1.4 mm). On the board side the screws are M3 × 4 pan head, on the panel face black ISO 7380 M3 × 5.
- **H3 and H4 clearances:** the hex standoff (5.5 mm A/F, 6.35 mm across corners) on the F side and the M3 screw head (⌀5.6) on the B side touch no copper; `tests/test_task14.py` checks it.

The case (`mechanical/case/`) already assumes this panel: `panel_1u` 2.4–42.05 mm inside the 44.45 mm row (39.65 mm), with the rail axes at s = 5.4 and 39.05. Its 1U row depth of 35 mm is still an assumption.

**Position in the 104HP row: 55HP**, right after the I/O panel (user decision, 16 December 2026; it was 21HP). The tile panel's left edge is 279.40 mm from the 3U panel's left edge (control-frame x 316.30). J2 pin 1 is 33.42 mm from the tile panel's left edge, 172.72 mm to the right of synth J8.1 (control-frame x 177.00), so both cables run sideways behind the panels.

## Layout

Front view (F side towards the panel), left to right: SW14 LOAD, SW13 PLAY, SW12 DOWN, SW11 U&D, SW10 UP, SW9 HOLD, SW8 KEY TRANSP. This is the order on the Roland SW board copper. Above each button sits its LED, D(n + 32): D46 over SW14 … D40 over SW8.

- Buttons: Omron B3F-4050 (1.27 N) with the black 12 × 12 mm B32-1310 cap (`sh-101:SW_SPST_Omron_B3F-40xx_black_cap`). They are evenly spaced at 17.78 mm (3.5HP), with body centres at y = 115.
- LEDs: Kingbright WP113IDT, 2 × 5 mm (`LED_THT:LED_Rectangular_W5.0mm_H2.0mm`). Each sits 8.8 mm above its button centre, which is the closest the B3F courtyard allows. The lens top is in the panel window; no light pipes.
- Cable headers J2 (switch lines, to synth J8) and J1 (LED lines, to synth J7):
  - part: Würth 61300811121, a straight 1×8 2.54 mm pin header (post 3.0 mm), on B.Cu, pins pointing backward into the case;
  - pads: J2 x = 132.47…150.25, J1 x = 193.97…211.75, y = 103.9;
  - pin 1 is on the left, seen from the front. The silk has a "1" beside pin 1 on both sides; the back reads "J2 к synth J8" and "J1 к synth J7".
  - footprint: `Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical`.
- Copper: 2 layers, clearance 0.4 mm, signal tracks 0.3 mm, the button common bus 0.5 mm on B.Cu, 2 vias of 0.6/0.3 mm. Copper stays at least 0.5 mm from the board edges. No copper within 3.5 mm of the H3 and H4 centres.
- Routing is hand-planned: each header pin runs in a lane that does not cross another net on its layer (F.Cu: J1.1–J1.3, J2.1–J2.3; B.Cu: J1.4–J1.8, J2.5, J2.7, J2.8, J2.6). J2.4 and J2.5 change layer once.

## Assembly order

1. Solder J1 and J2 first, inserted from the B side, joints on the F side. Then the LEDs, then the buttons. The LED bodies sit only 0.45 mm from the F-side header joints, so the joints have to be done and inspected while there is still room for the iron.
2. Standoffs H3 and H4: turn the hex so that a **flat faces the top edge of the board**. That leaves 0.675 mm to the middle bar. With a corner towards the top edge it is 0.25 mm, about 0.15 mm with the play in the hole.

## Cables: tile J1 to synth J7, tile J2 to synth J8

There are two separate cables, wired straight through: pin k to pin k. Each is 1×8 with a 2.54 mm pitch, crimped by hand: Amphenol Mini-PV housing 65039-029LF and gold-plated contacts 47457-000LF on 26 AWG wire (see `panels/parts_1u.json` and the spec). Cut **16 pieces of 250 mm** (4 m in total), not one 16-way ribbon. The wires run sideways through the gap between the top edge of the I/O board and the synth headers; drawn that way in `mechanical/blender/add_panel_1u.py`, the longest wire is 212 mm between the housings (picture: `mechanical/blender/SH-101-panel-1u-cable-section.png`, seen from the rear). Synth Rev-A gets Würth 61300811021 right-angle headers in its existing J7 and J8 holes, inserted from the B side (the side facing the control board, joints on F), pins pointing down towards the 1U row. Rev-A itself is not changed.

Crimping (the tool is not in the BOM):

1. Cut 16 pieces of 26 AWG wire, 250 mm each (4 m total). With the main 3M 3801/08 ribbon the pitch is 1.27 mm: split the 8 conductors and re-space them to 2.54 mm before crimping. The Alpha Wire 3049 VI005 alternate is single wire, so no splitting is needed.
2. Strip 1.5–2 mm at each end. Crimp a Mini-PV contact 47457-000LF (gold, 40 µin; the Würth headers are gold too, and J8 carries low-level switch lines, so tin 47217-000LF is only a fallback) with a Mini-PV hand tool (Amphenol/FCI "Basics handtool PV"; any 26–22 AWG Mini-PV / 2.54 mm crimper with the correct nest will do). Check the crimp by pulling gently on the wire.
3. Insert each contact into the housing 65039-029LF until the latch clicks. Pull-test every wire. Fit one housing on a loose 61300811021 against a flat board before crimping the batch (see the spec, "Риски").
4. Mark wire 1 at both ends with tape or a marker before the contacts go in, and see "Plugging in" below. Pin 1 is on the left in the front view at both ends, so the wires need no crossing: with the sideways run, wire 1 keeps to the lower side and wire 8 to the upper side. The order is straight through, J1.k = J7.(48 + k) and J2.k = J8.k; the full order is in the table below.

Both ends have pin 1 on the left in the front view:

- On the synth, J7.49 is at control-frame x 238.52 and J8.1 at x 177.00 (`x_control = x_synth + 28.1`).
- On the tile, J1 pin 1 sits 61.5 mm right of J2 pin 1, the same spacing as J7.49 to J8.1, so the two cables run parallel, both shifted 172.72 mm to the left on the way up (J1.1 is at control-frame x 411.22, J7.49 at 238.52).

## Plugging in: the housing is not keyed to these headers

Both ends are bare, unshrouded pin rows, so the Mini-PV housing has nothing to key against and fits either way round. Its latch only holds the contact in the housing. A housing turned 180 degrees reverses the row: J7.56 (GNDPWR) lands on J1.1 and J8.5 (switch return) on J2.4. Nothing in the hardware prevents this, so pin 1 is marked by hand at both ends and then checked with a meter.

**Pin-1 convention.** Every pin 1 gets a visible mark, and the marked wire goes to the marked pin at both ends.

- **Cable.** Mark wire 1 with tape or a marker at both ends, and put a paint dot on the housing at the contact-1 end.
- **Tile.** The silk "1" beside J1.1 and J2.1 (both sides of the board) and the square pad. J1.1 and J2.1 are the left ends seen from the front.
- **Synth Rev-A.** There is no pin-1 mark on the B side, where the header goes, and J7 has no square pad at all. Use the F side and J11, then transfer the mark:
  - The F silk has "49" and "56" at the two ends of the J7 hole row, and "26" and "33" at the two ends of the J8 row (P26 = J8.1). J8.1 is also the only square pad of J8.
  - J11 sits between J8 and J7. **J7.49 is the end of J7 nearest J11** (16.2 mm from J11.7; J7.56 is 34.0 mm away). **J8.1 is the end of J8 farthest from J11** (30.1 mm from J11.1; J8.8 is 12.3 mm away).
  - **Before fitting the headers, mark pin 1 on the synth with a paint dot:** on the B side, on the bare mask 2.54 mm past the pin-1 hole along the row, at about (207.9, 178.7) for J7 and (146.4, 182.3) for J8 in the synth PCB file. No other pad or via lies within 4 mm of either point, and the dot stays visible because the header body ends 1.27 mm past pin 1.
  - With the B side facing you and the J7/J8 board edge at the bottom, the order from left to right is J8.1 … J8.8, J11, J7.49 … J7.56, so the dots are at the left end of each header.

**Check before power-up** (multimeter, continuity, synth unpowered):

1. Tile alone: J2.5 to the switch common (pin 2 of any button, for example SW8), and J1.1 to the D40 anode (the round pad of D40, the right-hand LED seen from the front). Both must beep. This proves that you are counting from the right pin on the tile.
2. Synth alone, after soldering the headers: the J7.49 joint to J11 pin 6 (the same net on Rev-A) must beep, and the J8.1 joint to the D19 cathode (the striped end). This proves the dots.
3. Cables plugged in at both ends: the J8.5 joint on the synth to the switch common on the tile, and the J7.49 joint to the D40 anode. Both must beep. J8.4 to the switch common must not. If one housing is reversed, J8.5 reads on SW11 pin 1 and J7.49 on the D46 cathode instead: turn that housing round and repeat.

Part numbers and stock are in `mechanical/roland-copper/bom.md`, section "Плитка 1U и кабели к synth J7, J8 (задача 7)".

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
| A | J1.8 | J7.56 | /SWB_J7_56 | D46 cathode | ground (GNDPWR on Rev-A) |
| B | J2.1 | J8.1 | /SWB_J8_1 | SW8 pin 1 (KEY TRANSP.) | switch line (D19–D25, R64) |
| B | J2.2 | J8.2 | /SWB_J8_2 | SW9 pin 1 (HOLD) | switch line |
| B | J2.3 | J8.3 | /SWB_J8_3 | SW10 pin 1 (UP) | switch line |
| B | J2.4 | J8.4 | /SWB_J8_4 | SW11 pin 1 (U&D) | switch line |
| B | J2.5 | J8.5 | /SWB_J8_5 | SW8–SW14 pin 2 (common) | switch return |
| B | J2.6 | J8.6 | /SWB_J8_6 | SW12 pin 1 (DOWN) | switch line |
| B | J2.7 | J8.7 | /SWB_J8_7 | SW13 pin 1 (PLAY) | switch line |
| B | J2.8 | J8.8 | /SWB_J8_8 | SW14 pin 1 (LOAD) | switch line |

Button names are the panel labels printed on the service-manual SW BOARD sheet. In the service-manual scan the J8 contacts are numbered P26–P33 (J8.k = P(25 + k)), and the J7 contacts P49–P56.

**Ground on the cable.** The LED chain ends in J7.56, which is GNDPWR on synth Rev-A: J1.8 is the ground of the tile. No supply rail comes through the cables. The moved parts touch only these 16 nets, the same as before the move: the LED chain is driven through J7.49–55, the buttons return through J8.5.

## Check

`mechanical/roland-copper/tools/verify.sh <control project> part1|final` checks two things on this tile:

- It runs ERC on this tile, which must show 0 errors.
- It compares the service-manual scan against one netlist made of both projects, side by side. The tile's J1 and J2 are renamed J1_tile and J2_tile (`verify_summary.py union`), and `compare.py` reads the SW-board contacts at the tile end of each cable: P49–P56 at J1_tile.1–8, P26–P33 at J2_tile.1–8. The expected result is `COMPARE split=2 merged=0 missing=['J7', 'J8', 'S1']`.

The tile PCB's own check is `kicad-cli pcb drc --schematic-parity` on `sh101-sw-1u.kicad_pcb`, which must show 0 errors, 0 unconnected items and 0 parity issues; `mechanical/roland-copper/tests/test_task14.py` checks the cable pin map, the header positions and orientation, the outline, the holes, the buttons and the clearances around H3 and H4.

`verify.sh` looks for this folder next to the control project folder. Set `SW1U=<dir>` to point it somewhere else.
