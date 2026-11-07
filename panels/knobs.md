# Slider caps and knobs for the 3U panel: BOM addition for approval

Date 2026-11-07. Basis: USER decision 2026-11-07 and Ruling P5.
- S2/S3 become Grayhill 56DP30-01-2-AJN.
- The panel face sits **11.6 mm** above the control board, on 10 mm standoffs (**update 2026-11-07:** USER decision —
  JLCPCB aluminium **1.6 mm** instead of PCBWay 2.0 mm; the face was 12.0, every height above the face below is now
  0.4 mm larger, the cap gap 1.0 → **1.4**).
- Caps are Davies 1300-F on the PTA levers and 1300-A on the PTL30 levers.
- **Update 2026-11-07 (panel Task 7; spec Amendment 2, Rulings P9–P12):**
  - the user chose to **print all 16 slider caps** at JLC3DP (MJF PA11, black), one outside for all 16:
    - the 1300-F envelope, 16 × 10 × 11, with a full 9.2 mm centre ridge and the low side wings;
    - the line runs across the travel on every cap, A/D/R included;
  - the caps sit **1.0** above the face (P10) and their tops are level;
  - order files, painting and the fit test are in `panels/caps-3dp/README.md`;
  - the Davies caps below stay as the recorded **fallback** (`knobs.json` → `fallback`): sample checks 1–2 and their
    order rows apply only if the fallback is used.

All stock figures were read on the distributor product page in the browser on 2026-11-07. Machine-readable data:
- `panels/knobs.json`: caps and knobs;
- `panels/parts.json`: the new parts;
- `panels/bom_plan.json`: the planned MPN per reference;
- `panels/stack.json`: heights;
- `panels/clearance.json`: every top-side part under the panel, at its BOM part's datasheet height.

## Before ordering: check on samples
1. **(Fallback only) 1300-F on a PTA lever.** The cap grips only by the blade taper at the slot bottom: the blade is 3.8 mm wide exactly where the 3.8 mm slot ends. Across the blade the slot is 1.6 mm against a 0.9 mm lever, so it has **0.7 mm of play**. Push one onto a PTA3043 and check that it does not rock. If it rocks, add a drop of thin CA glue (or order 1300-C, which has 4 interference ribs). Buy 1300-F only after that.
2. **(Fallback only) 1300-A on the PTL30 shows its white line ALONG the travel, not across it.**
   - Its 6 × 2.2 bore follows the 6 mm lever, and the Davies drawing puts the line along the 14 mm length and down both end faces.
   - On RV22, RV23 and RV25 the line therefore does not mark the position. The cap body does.
   - No other stocked cap fits the PTL30 lever. Options: accept it, or add a painted cross mark.
3. **Kilo knob pointer angle.**
   - Kilo does not say where the white line sits relative to the 6-32 set screw.
   - The set screw sits on the shaft flat, and Grayhill puts the flat opposite pole 1's contact.
   - So the knob angle is fixed by the shaft. Measure line-vs-flat on one OEJL-50-4-6 before the S2/S3 legend is drawn (Task 5); the detents are 30° apart.
4. **Lever heights.** PTA 21.0 and PTL 22.0 are ±0.5 (Bourns' PTL STEP shows 23.0). Every cap gap moves with them one-for-one, so measure one of each.

## What to order (addition to `mechanical/roland-copper/bom.md`)

| Qty | Part | MPN | Maker | Distributor (PN) | Stock | Fit |
|---:|---|---|---|---|---:|---|
| 13 (+1 spare, +2 test) | Slider cap, PTA3043 (RV10–RV21, RV24) — **printed** (Task 7) | **SH101-CAP-PTA** | printed, MJF PA11 black | JLC3DP (`panels/caps-3dp/`) | made to order | bore 3.8 × 8.4 deep with 4 crush ribs (gap 0.75) on the DP blade: **seat 8.4, gap +1.0** |
| 3 (+1 spare, +2 test) | Slider cap, PTL30 (RV22, RV23, RV25) — **printed** (Task 7) | **SH101-CAP-PTL30** | printed, MJF PA11 black | JLC3DP (`panels/caps-3dp/`) | made to order | bore 3.8 × 9.4 deep with 4 crush ribs (gap 1.90) on the 6.0 × 2.05 lever: **seat 9.4, gap +1.0** |
| (13) | fallback: Slider cap, PTA3043 | 1300-F | Davies Molding | DigiKey 1722-1330-ND | 477 | molded slot 3.8 × 1.6, 8 deep, on the DP lever (3.0→4.0 × 0.9): seat 8.0 |
| (3) | fallback: Slider cap, PTL30 | 1300-A | Davies Molding | DigiKey 1722-1325-ND | 68 | shaft ≈6 × 2.2 with 6 ribs, 9 deep, on the 6.0 × 2.05 lever: seat 9.0 |
| 2 | Knob, S2/S3 (Grayhill 1/8" D shaft) | **OEJL-50-4-6** | Kilo International | DigiKey 226-4084-ND | 825 | bore .125, 6-32 set screw onto the shaft flat |
| 1 | Knob, RV9 (PTV09 6 mm D shaft) | **OEJL-50-4-7** | Kilo International | DigiKey 226-4092-ND | 1 266 | bore 6 mm (.2375), 6-32 set screw onto the flat |
| 8 | Panel standoff M3 F-F 10 mm | **970100321** | Würth WA-SSTII | DigiKey 732-10541-ND | 25 860 | panel underside 10.0 |
| 2 | Light pipe over D36/D37 | **PLP2-125** | Bivar | Mouser 749-PLP2-125 | 92 636 | X = 3.175; lower end 8.83 above the PCB, dome +0.8 |

Look:
- **Caps:** black nylon with a white paint-filled line (printed caps: grainy matte MJF PA11, line painted by hand).
- **Knobs:** black matte anodised aluminium, diamond knurl, white line on top, Ø12.7 × 15.9. They are the same knob in two bores, so S2, S3 and RV9 match.

### Why 1300-F rather than 1300-C on the 0.9 mm PTA blade
Both caps seat at 8.0 and give a +1.0 gap at face 12.0 (+1.4 at face 11.6). Both are made for 1.6 mm-thick levers, so either is 0.7 mm loose across the 0.9 mm blade. 1300-F is the better fit:
1. **Defined, gripping seat.**
   - The DP blade widens from 3.0 at the tip to 4.0 at 10 mm. It is exactly 3.8 wide 8.0 mm below the tip.
   - So 1300-F's 3.8 mm slot wedges on the blade edges at the same moment the tip reaches the 8 mm slot bottom.
   - 1300-C's slot is ≈4 mm long, wider than any part of the blade, so it only bottoms out. Its grip depends on 4 interference ribs, whose size the drawing does not give.
2. **Split boss.** 1300-F's boss is split across the middle (drawing, bottom view), so the two halves can spring onto the blade.
3. **Size and look.**
   - 1300-F is 16 × 10 × 11, close to 1300-A (14 × 11 × 10) on the PTL30. 1300-C is 24 × 13 × 11.
   - The narrower cap leaves 4.9 mm between neighbours at the 14.9 mm pitch. 1300-C would leave 1.9 mm.

Check one sample first (see the top of this page).

## Panel stack at face 11.6 (`panels/tools/stack.py` → `stack.json`, ok = true; JLCPCB 1.6 mm panel, was 12.0)

- **Standoffs:** Würth **970100321**, 10 mm. The panel underside is at 10.0 and the face at 11.6 (1.6 mm aluminium).
- **What sets the floor:** the S2/S3 Grayhill mounting face at 9.58. The 0.42 gap takes the supplied internal-tooth lockwasher, behind the panel.

| Control group | Part | Top above the PCB | Above the face | Notes |
|---|---|---:|---:|---|
| RV10–RV21, RV24 | PTA3043-2015DP + SH101-CAP-PTA (printed) | lever 21.0 | lever +9.4 | **cap gap +1.0** (P10, window 0.5–1.5; 1300-F fallback: +1.4); cap top 23.6 |
| RV22, RV23, RV25 | PTL30-15O0-105A2 + SH101-CAP-PTL30 (printed) | lever 22.0 | lever +10.4 | **cap gap +1.0** (1300-A fallback: +1.4); cap top 23.6, level with the PTA caps |
| S2, S3 | Grayhill 56DP30-01-2-AJN + OEJL-50-4-6 | shaft 25.46 | shaft +13.86, bushing +4.33 | knob underside **2.8** above the face (allowed 2.76–4.87: above the 2.26 mm nut); knob top +18.7; set screw at +10.0 on the flat (+7.5…+13.9); 7.1 mm of shaft held; **no shaft cut** |
| RV9 | PTV09A-4025F-B104 + OEJL-50-4-7 | shaft 25.0 | +13.4 | knob underside **2.8** (allowed 0.5–4.4), the same height as S2/S3; set screw on the 12 mm flat; **no shaft cut** |
| SW4, SW5, S7 | L203031MS02Q (actuator 03) | 18.62 | **+7.02** | L203021MS02Q (02) is not stocked (Mouser non-stocked, no DigiKey listing), so the approved 03 stays |
| S6 | L102021MS02Q (actuator 02) | 17.60 | **+6.00** | DigiKey 1 157 |
| D36, D37 | WP113IDT + PLP2-125 | lens ≤ 8.0 | dome **+0.8** | pipe lower end 8.43, 0.43 above the lens (PLP2 panel 1.19–2.36 mm: 1.6 fits) |

The 8 standoff places in `standoffs.json` (requested from the control board) stay. They were re-checked against the new openings and the real cap sweeps, and all are fine.

## Every top-side part under the panel (`panels/tools/clearance.py` → `clearance.json`, fix round 1)
**Rule:** underside 10.0, at least 0.5 mm clearance. Exempt are parts that pass through the panel (levers, actuators, shafts, bushings, light pipes); their housings are checked.

**Heights now come from the BOM part, not the 3D model.**
- **MPN:** `bom_plan.json` first (now only S2/S3, which wait for Task 5g), then the board's MPN property, then `bom.csv` (main).
- **Height:** the datasheet or product-page seated height, recorded in `parts.json` with its source. An `MPN@footprint` entry wins when the mounting sets the height (C61 lying).
- **3D model:** used only when no datasheet height exists, and marked `model_only`. No part needed it.
- The model height is recorded next to each part. Eleven parts are taller than their generic KiCad models, and the first, model-based check missed the standing C61 (11.2 against its 7.0 model).

**Result: 80 F-side parts, no collisions.** C61 now lies on its side (Ruling C2, control-board Task 5f).

| Part (MPN) | Height used (source) | Clearance |
|---|---:|---:|
| S2, S3 Grayhill 56DP30-01-2-AJN | mounting face 9.58 (datasheet) | 0.42, panel-mounted (lockwasher), exempt |
| C61 ECE-A1HN100U, **lying on its side** (Ruling C2, footprint `C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying`) | **6.8** max (6.39 typ.; footprint description and task-5f-report) | 3.2 |
| *history:* C61 standing (bom.md before Ruling C2) | 11.2 (Mouser: ⌀6.3 × 11.2) | −1.2: collision, fixed by C2 |
| SW4, SW5, S7, S6 housings | 9.09 (C&K catalogue) | 0.91 |
| C64 KEMET ESS105M050AB2AA, ⌀4 × 7 | 8.50 seated max (DigiKey) | 1.5 |
| Q38–Q42 2SC1815 / 2SA1015 (JSCJ, TO-92) | 8.33 (JEDEC TO-92 body max 5.33 + 3.0 assumed lead forming; no drawing in the JSCJ datasheet) | 1.67 |
| D36, D37 WP113IDT lens; RV9 housing | 8.0 | 2.0 |
| C63 Panasonic EEA-GA1H2R2, ⌀4 × 7 | 7.00 seated max (DigiKey) | 3.0 |
| PTL30 / PTA housings | 7.0 / 6.5 | 3.0 / 3.5 |
| C162 K103K15X7RF5TL2, C60 FG28X7R1H103KNT06 | 5.60 / 5.50 seated max (DigiKey) | 4.4 / 4.5 |
| U18 TL022CP, U17 CD4013BE (PDIP) | 5.33 (JEDEC MS-001 max) / 4.57 (Mouser) | 4.7 / 5.4 |
| R × 33 MFR-25FBF52 (lying); D35/38/39 1N4148 (DO-35, lying) | 2.40 (DigiKey ⌀2.40) / 2.28 (JEDEC DO-35 max) | 7.6 / 7.7 |
| H1–H7 screw heads | 2.4 (assumed M3 pan head) | 7.6 |

Assembly rules that follow from this:
- **C61:** mount it lying on its side as the footprint shows. Bend the leads 90° about 2 mm from the can, can towards +y. Never mount it standing.
- **TO-92s:** seat with the body top ≤ 9.5 above the board.
- **C63/C64:** these are 4 × 7 mm cans with 1.5 mm leads, formed to the 2.0 mm footprint (bom.md).

## 3D models (built from the drawings: no manufacturer STEP found)
Files in `lib/3dmodels/sh101_made/knobs/`. Builder: `panels/tools/knob_models.py`. Measurements: `panels/knob_models.json`. Images (drawing next to the STEP read back from disk): `mechanical/roland-copper/work/models3d/knobs/*.png`.

| Model | Drawing → STEP (mm) | max \|diff\| |
|---|---|---:|
| `Davies_1300-F.step` | 16 × 10 × 11 → 16 × 10 × 11; slot 3.8 × 1.6 × 8 → 3.81 × 1.61 × 8.0; boss 3 → 3.0 | 0.01 |
| `Davies_1300-A.step` | 14 × 11 × 10, top 4 → same; shaft 6 × 2.2 × 9 → 6.01 × 2.21 × 9.0 | 0.01 |
| `Kilo_OEJL-50-4-6.step` | Ø12.7 × 15.88; bore .125 × 12.95; counterbore 9.53 × 3.99; set screw at 7.24 → 12.7 × 15.88; 3.18 × 12.95; 9.54 × 3.99; 7.24 | 0.015 |
| `Kilo_OEJL-50-4-7.step` | the same with bore 6.03 → 6.04 | 0.015 |

The differences are the 0.005 mm probing step. Not in the drawings, so traced or assumed and marked in the builder:
- the 1300-F saddle profile and boss split;
- the Kilo base ring (Ø11.9 × 2.0) and its knurl (not modelled);
- the line and set-screw angles.

Frames:
- **Caps:** origin on the slot axis at the cap's lowest point, length along y. Place at the lever tip minus insert_depth.
- **Knobs:** origin on the bore axis at the underside, line toward +y, set screw on +x.

## For approval / open points
1. **Sample checks** (cap grip, 1300-A line direction, Kilo pointer angle, lever heights): see the top of this page.
2. **Grayhill 56DP30 has adjustable stops.** Fit the two stop pins for 4 positions at assembly.
3. **1300-A stock is low:** 68 at DigiKey; 3 are needed.
4. **C61** stays ECE-A1HN100U, mounted lying on its side (Ruling C2): top 6.8 max. Standing, it would hit the panel.
