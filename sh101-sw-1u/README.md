# sh101-sw-1u: SH-101 SW board as an Intellijel 1U tile

The SH-101 is going into a Eurorack "4U" case: a 3U row (104HP) plus an Intellijel 1U row (spec, amendment 1). The control board is cut down to the 3U row (Task 5a). Its seven buttons and seven LEDs now live on this tile, in the 1U row.

The original part is the SW board, Roland 052H398-3, schematic sheet SW BOARD OPH177-3.

- **Schematic.** `sh101-sw-1u.kicad_sch` holds SW8–SW14 and D40–D46.
  - These are the same symbol instances that were on `sh101-control`, with the same references, values, footprints and uuids.
  - The drawing between them is the same too.
  - J1 is the ribbon header.
- **PCB.** None yet. The PCB is plan Task 14.

## Ribbon: tile J1 to control J20

The cable is a 16-way IDC flat cable with a 2.54 mm pitch. It runs straight through: tile J1 pin k goes to control J20 pin k.

| Board | Ref | Part (MPN) | Footprint |
|---|---|---|---|
| control (`sh101-control`) | J20 | Würth 61201621721, shrouded box header 2×8, right angle | `Connector_IDC:IDC-Header_2x08_P2.54mm_Horizontal`, on B.Cu at the bottom edge; the opening faces down (towards the 1U row) |
| tile (`sh101-sw-1u`) | J1 | Würth 61201621621, shrouded box header 2×8, vertical | `Connector_IDC:IDC-Header_2x08_P2.54mm_Vertical` (Task 14 may change it) |

Each net is a local label of the same name on both sheets. On the control sheet, the label sits on the J7 or J8 pin that the moved parts used to touch.

| Pin | Net | Control board (J20 pin k, and) | Tile (J1 pin k, and) |
|---|---|---|---|
| 1 | /SWB_J7_49 | J7.49 | D40 anode |
| 2 | /SWB_J7_50 | J7.50 | D40 cathode, D41 anode |
| 3 | /SWB_J7_51 | J7.51 | D41 cathode, D42 anode |
| 4 | /SWB_J7_52 | J7.52 | D42 cathode, D43 anode |
| 5 | /SWB_J7_53 | J7.53 | D43 cathode, D44 anode |
| 6 | /SWB_J7_54 | J7.54 | D44 cathode, D45 anode |
| 7 | /SWB_J7_55 | J7.55 | D45 cathode, D46 anode |
| 8 | /SWB_J7_56 | J7.56 | D46 cathode |
| 9 | /SWB_J8_1 | J8.1 | SW8 pin 1 (KEY TRANSP.) |
| 10 | /SWB_J8_2 | J8.2 | SW9 pin 1 (HOLD) |
| 11 | /SWB_J8_3 | J8.3 | SW10 pin 1 (UP) |
| 12 | /SWB_J8_4 | J8.4 | SW11 pin 1 (U&D) |
| 13 | /SWB_J8_5 | J8.5 | SW8–SW14 pin 2 (common) |
| 14 | /SWB_J8_6 | J8.6 | SW12 pin 1 (DOWN) |
| 15 | /SWB_J8_7 | J8.7 | SW13 pin 1 (PLAY) |
| 16 | /SWB_J8_8 | J8.8 | SW14 pin 1 (LOAD) |

Button names are the panel labels printed on the service-manual SW BOARD sheet.

**No supply or ground on the ribbon.** The moved parts touch only these 16 nets. The LED chain is driven through J7.49–56, and the buttons return through J8.5. This is the same as before the move.

## Check

`mechanical/roland-copper/tools/verify.sh <control project> part1` checks two things on this tile:

- It runs ERC on this tile, which must show 0 errors.
- It compares the service-manual scan against one netlist made of both projects. In that netlist, control J20 pin k and tile J1 pin k are the same net, and the two connectors are dropped. The expected result is the one from before the move: `COMPARE split=2 merged=0 missing=['S1']`.

`verify.sh` looks for this folder next to the control project folder. Set `SW1U=<dir>` to point it somewhere else.
