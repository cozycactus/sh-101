# Printed slider caps (JLC3DP): order files

Panel Task 7 (spec Amendment 2, USER decision 2026-11-07: print all 16 slider caps; Rulings P9–P12). **Nothing has
been uploaded or ordered**: the user places the order. Design, models and these files: `panels/tools/printed_caps.py`.

## What to order

One order for production caps, spares and fit test pieces. Ordering everything at once avoids paying for a second
$28 shipment.

| File | Cap | Qty |
|---|---|---|
| `SH101_cap_PTA.stl` | PTA3043 sliders RV10–RV21, RV24: 13 + 1 spare; rib gap 0.75 | 14 |
| `SH101_cap_PTA_tight.stl` | PTA test piece, tighter ribs (gap 0.60), 1 dot under a wing | 1 |
| `SH101_cap_PTA_loose.stl` | PTA test piece, looser ribs (gap 0.90), 2 dots under a wing | 1 |
| `SH101_cap_PTL30.stl` | PTL30 sliders RV22, RV23, RV25 (A, D, R): 3 + 1 spare; rib gap 1.90 | 4 |
| `SH101_cap_PTL30_tight.stl` | PTL30 test piece, tighter ribs (gap 1.75), 1 dot under a wing | 1 |
| `SH101_cap_PTL30_loose.stl` | PTL30 test piece, looser ribs (gap 2.05), 2 dots under a wing | 1 |

22 parts in all. All six files have the same outside; only the bore, the ribs and the dots differ. The dots sit on the
underside of one wing, which faces the panel, so they cannot be seen once the cap is fitted.

### JLC3DP quote form (jlc3dp.com/3d-printing-quote)

1. Upload the six STL files. The page accepts "STL, STP, STEP, OBJ, 3MF, IGS, IGES" and asks for "Wall thickness >
   1.2mm, Thinnest part ≥ 0.8mm". The material and quantity fields appear only after an upload; the page was read on
   2026-11-07 without uploading.
2. For every file, choose:
   - **3D Technology: MJF**, **Material: PA11-HP Nylon**, **Colour: Black**. Black is a colour of the material
     itself, so no dyeing or painting option is needed.
   - **Quantity**: from the table above.
   - Finish: standard (bead-blasted). Do not choose oil or spray finishes: JLC asks for holes ≥ 2.0 mm with them, and
     paint would change the rib fit.
3. If JLC's file check flags the PTL30 cap: its thinnest place is the 0.8 mm roof under the line groove, which is
   exactly the "thinnest part ≥ 0.8" limit (see "Walls" below).
4. Shipping to Israel: FedEx about $28.40, 6–9 business days (controller, 2026-11-07). Customs and VAT are extra.

## The cap

- **Outside, the same for all 16:** the Davies 1300-F envelope (16 along the travel × 10 across × 11 tall) with the
  1300-F's low side wings and end lips.
  - In the middle is a full ridge, 9.2 long along the travel, from the cap bottom to the top (Ruling P11). The
    1300-F's thin fin cannot hold either lever with MJF walls, Task 7 step 1.
  - Concave fillets r 1.2 run from the wings into the ridge; the top edges are rounded r 0.4.
  - The line groove runs across the travel at mid-length: 1.0 wide, 0.8 deep, 8.8 long, with closed ends.
- **Height (Ruling P10):** the lever tip bottoms in the bore, so the cap's underside is 1.0 above the panel face at
  the nominal lever height. The lever tolerance ±0.5 keeps it within 0.5–1.5. All tops are level, 23.6 above the
  control board (12.0 above the face).
- **Bores:**

| | PTA3043-2015DP (DP metal blade) | PTL30-15O0-105A2 (lever with LED) |
|---|---|---|
| Lever (datasheet, `panels/parts.json`) | 0.9 thick; 3.0 wide at the tip, 4.0 at 10 below | 2.05 ±0.1 thick; 5.5 at the tip, 6.0 ±0.1 from 3.0 below; LED inside the head |
| Bore depth = insert depth | 8.4 (lever top 21.0 − face 11.6 − gap 1.0) | 9.4 (22.0 − 11.6 − 1.0) |
| Bore across the lever | 3.8 | 3.8 |
| Depth : width (JLC 3 : 1) | **2.2 : 1** | **2.5 : 1** |
| Crush ribs | 2 per face at ±0.9, 1.0 wide, 45° lead-in from 0.5 above the bottom | 2 per face at ±2.0, 1.0 wide (beside the LED pocket, inside the 5.0 notch) |
| Rib crest gap: production / tight / loose | 0.75 / 0.60 / 0.90 (interference 0.15 / 0.30 / 0) | 1.90 / 1.75 / 2.05 |
| Bore along the travel | blade width + 2 × 0.3: 4.44 at the mouth, 3.60 at the tip | lever width + 0.1 + 2 × 0.3: 6.70, 6.20 at the tip |

- **Bore width across the lever:** it is as wide as the 1.2 mm walls of the 6.2 mm lower ridge allow. The ribs alone
  touch the lever, so the print tolerance changes the grip but not the seat.
- **Bore length along the travel:** it never binds on the lever. The cap is located by the bore end at the top and
  by the ribs.

### Walls (JLC3DP MJF: 1.2 mm for a part of about 10 mm, thinnest part 0.8 mm, details ≥ 0.8 × 0.8)

| Place | PTA | PTL30 |
|---|---|---|
| Ridge end walls, along the travel | 2.38 | 1.25 |
| Lower-ridge side walls, across the travel | 1.20 | 1.20 |
| Roof over the bore | 2.6 | 1.6 |
| Roof under the line groove | 1.8 | **0.8** (thinnest part; Ruling P11) |
| Wing thickness, and under a test-piece dot | 2.7, 1.9 | 2.7, 1.9 |
| Ribs (width × height) | 1.0 × 1.45–1.6 | 1.0 × 0.875–1.025 |
| Line groove; test-piece dots | 1.0 × 0.8; Ø1.0 × 0.8 | same |

These are the design values. `panels/caps-3dp/printed_caps.json` has the same values measured on the STEP models
read back from disk.

### Powder in the deep bore

JLC's hole guideline is depth : diameter ≤ 3 : 1, so that unfused powder can be cleaned out. The bores are deep and
blind (8.4 and 9.4 mm), so they were made 3.8 wide across. That gives 2.2 : 1 and 2.5 : 1, inside the guideline.

The ribs narrow the bore only locally, to the 0.75 / 1.90 crest gaps over 1.0 mm. Beside them it stays 3.8 wide, and
the two ribs of a face are 0.8 (PTA) and 3.0 (PTL30) apart.

Risk that remains: powder packed between the PTA rib crests or in the bore end. A cap with powder in its bore end sits
higher. The test pieces check it (step 2 below).

## Painting the line

1. Wipe the groove with isopropyl alcohol.
2. Fill it with white paint, slightly proud:
   - a white enamel or acrylic paint marker (fine tip), or
   - model enamel applied with a toothpick.

   The groove ends are closed, so the paint stays in.
3. After 1–2 minutes, scrape the excess off the top with the edge of a plastic card, or wipe it across the groove
   with a cloth wetted in the paint's thinner.
4. Let it cure as the paint says. MJF nylon is slightly porous and grainy, so a second thin fill may be needed for a
   crisp line.

## Fit test on arrival (before fitting all 16)

Use a real slider of each type: a PTA3043 on the board, or a loose one, and a PTL30.

1. **Push-on.** Press the production cap (no dots) straight down onto the lever by hand.
   - It should go on with a firm push and stop when the tip reaches the bore end.
   - Then try the tight piece (1 dot) and the loose piece (2 dots).
2. **Seat and powder.** With the cap on, measure the gap between the cap's underside and the panel face, or the cap
   top above the board.
   - Expected: 1.0 ± 0.5 (lever tolerance) ± 0.3 (print) above the face; top 23.6 above the board.
   - If a cap sits clearly higher than the others, look into its bore with a light. Clear powder from the bore end
     with a 0.6 mm wire or a needle, then refit.
3. **Grip.**
   - Move the slider end to end ten times: the cap must not loosen or rock.
   - Pull it straight up by hand: it should need a clear pull, but come off without tools.
4. **Choose:**
   - nominal fits → fit the 13 + 3 production caps;
   - nominal is loose → fit the caps with a drop of thin CA glue on the lever, or reorder at the tight gap (rib gap
     in `panels/tools/printed_caps.py` INTERFERENCE);
   - nominal is tight or hard to push → shave the rib crests lightly with a craft knife (the ribs are 1.0 wide), or
     reorder at the loose gap.

   The test pieces are full caps and can serve as spares.
5. **PTL30 only:** the ribs press beside the LED pocket of the lever head (the pocket is 2.76 wide, the ribs sit at
   ±1.5–2.5). The LED is not used on this board (BOM), but check that the head shows no crack after fitting.

## Files

- **STL to order:** the six files above (black body, empty groove), binary, in mm.
- **STEP for KiCad and Blender:** `lib/3dmodels/sh101_made/knobs/SH101_cap_PTA.step` and `SH101_cap_PTL30.step`
  (production fit). Each has a black body and a separate white line solid in the groove. The panel footprints are
  `Panel_Knob_SH101_cap_PTA` / `_PTL30`.
- **Data:**
  - `panels/caps-3dp/printed_caps.json`: the design, every STEP and STL read back from disk, the JLC rules;
  - `panels/knobs.json` `slider_cap` / `slider_cap_ptl`: the caps, with the Davies 1300-F / 1300-A as `fallback`.
- **Regenerate:** `<python with CadQuery/OCP> panels/tools/printed_caps.py`, then `panels/tools/stack.py`,
  `panels/tools/make_panel.py` and `panels/tools/make_outputs.py`.
- **Picture:** `mechanical/roland-copper/work/models3d/knobs/printed_caps.png` (sections of each cap on its lever and
  the lever-vs-bore table).

## JLC3DP rules (read in the browser on 2026-11-07)

Sources:
- [PA11-HP Nylon](https://jlc3dp.com/help/article/pa11-hp-nylon) (page "last updated Jun 25, 2025");
- [MJF capabilities](https://jlc3dp.com/3d-printing/multi-jet-fusion/), table "Design Guidelines for MJF";
- [3D Printing Design Guideline](https://jlc3dp.com/help/article/3d-printing-design-guideline) (page "last updated
  Nov 04, 2026");
- [3D printing capabilities](https://jlc3dp.com/capabilities/3d-printing-service);
- the [instant-quote page](https://jlc3dp.com/3d-printing-quote) (read without uploading).

| Rule | MJF PA11-HP (nylon) | SLA resin (fallback) | Source |
|---|---|---|---|
| Colours | Black, Natural Gray | per resin | PA11 page |
| Price, build time | from $1.00; 72 h | — | PA11 page |
| Tolerance | ±0.3 mm within 100 mm (±0.4 % above) | ±0.2 mm within 100 mm (±0.3 % above) | PA11 page; guideline §10A |
| Hole tolerance | ±0.3 mm; "holes will shrink and become smaller" | ±0.3 mm | guideline §10B |
| Wall thickness, part of about 10 × 10 mm | **1.2 mm** (1.0 for 5 × 5 mm) | 0.8 mm (0.5 for 5 × 5 mm) | guideline §2 |
| Recommended wall thickness | 1.0 mm ("> 1.0 mm" on the PA11 page) | — | MJF table; PA11 page |
| Quote page | "Wall thickness > 1.2mm, Thinnest part ≥ 0.8mm" | — | quote page |
| Protrusions, snaps, fasteners | ≥ 1.5 mm | ≥ 1.5 mm | guideline §2 |
| Engraved / embossed detail (the line groove, ribs) | ≥ 0.8 mm deep and 0.8 mm wide | ≥ 0.8 mm deep and 0.8 mm wide | guideline §3; MJF table |
| Minimum hole | 1.5 mm | 1.0 mm | MJF table; guideline §7 |
| Hole depth for a diameter | Ø1.5: 1.5–4.5 mm; Ø2.0: 2.0–6.0 mm (3 : 1) | Ø1.0: 1–3 mm; Ø1.5: 1.5–4.5; Ø2.0: 2–6 | guideline §7; capabilities page "Depth-to-Diameter Ratio of Hole 3:1" |
| Escape hole for a hollow part | ≥ 2.5 mm; two holes if < 3 mm | same | guideline §6; MJF table |
| Clearance, parts assembled together | 0.2–0.4 mm | 0.2 mm | guideline §5A |
| Clearance, moving parts | 0.6 mm | 0.5 mm | guideline §5B |
| Smallest column | Ø2.0 mm, 2–4 mm tall | Ø1.0, 1 mm tall | guideline §8 |
| Build size | min 5 × 5 × 5 mm or 10 × 2 × 2 mm; max 370 × 276 × 360 mm | min 5 × 5 × 5 / 10 × 2 × 2 | PA11 page; guideline §1 |
| Files | STL, STP, STEP, OBJ, 3MF, IGS, IGES | same | quote page |
| Shipping to Israel, caps only (0.1 kg) | FedEx $28.40, 6–9 business days | same | controller, 2026-11-07 |

The ribs are crush ribs: they are meant to give a little as the lever goes in. They follow the 0.8 × 0.8 detail rule,
not the 1.5 mm rule for snaps and fasteners, which would make them too stiff to give and too wide for the 3.0 mm blade
tip.
