import json, sys, os
D = json.load(open(sys.argv[1]))
K = json.load(open(sys.argv[2]))
OUT = sys.argv[3]

PATH = "lib/3dmodels/sh101_made/"
INFO = {
 "KC34A30.001NPS": dict(
   title="E-Switch KC34A30.001NPS — rotary switch 3P4T (S2, S3)",
   src="Built from scratch (CadQuery/OCCT) from E-Switch configured drawing **G510460 rev C** "
       "\"KC-34-A (30.0mm)-01-N-P-S\" (`KC34A30.001NPS.pdf`) and the KC series catalog pp.232–234 (`KC.pdf`). "
       "Colours from the catalog photo/materials: glass-filled nylon housing (light tan) and shaft (black), "
       "brass bushing, nickel plate/lug/nut/straps, silver terminals.",
   frame="origin = shaft axis; z = 0 = seating plane (tips of the 4 rear strap tabs, which are the rear-most "
         "body points: 14.10 below the mounting face); +z = shaft. Front view = KiCad top view.",
   fps=["SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap.kicad_mod"],
   notes=[
    "**Footprint vs datasheet (finding, footprint not edited):** the footprint puts the 12 terminals on Ø22.0 and the commons on Ø8.0 "
    "with Ø1.3 drills; the configured drawing and the catalog (p.234) give **Ø22.20 / Ø7.70** and recommend **Ø1.50 holes (15 PL)**. "
    "With the real pin positions the 1.1 × 0.51 blades sit 0.10 mm (outer) / 0.15 mm (commons) off the pad centres and their corners "
    "reach 0.005 / 0.033 mm past the Ø1.3 drill wall, i.e. the commons will not enter a Ø1.3 plated hole. Suggested fix: pads on Ø22.2 / Ø7.7, drill 1.5.",
    "The pin pattern, lug and D-flat are mirror-symmetric about the vertical axis, so the model fits the footprint whichever way the "
    "drawing view side is read (the footprint descr says \"view side to be confirmed on a sample\"); only terminal numbering depends on it.",
    "Not dimensioned in the drawing, scaled from it (1.5:1) or assumed: **D-flat length 10 mm (assumed, not given)**; front plate Ø16.0; "
    "hex nut 14.29 AF × 2.4 (scaled 14.2 × 2.3); strap width 2.5, rivet heads Ø3.3 on R10.8; terminals modelled straight (no shoulder); "
    "no thread on the bushing; lockring/lockwasher not modelled.",
    "The hex nut is placed against the mounting face, as drawn. In the panel it sits in front of the panel — remove/move it in Blender if needed.",
   ]),
 "L203011MS02Q": dict(
   title="C&K L203011MS02Q — slide switch DP3T, MS PC thru-hole, actuator 01 (SW4, SW5, S7)",
   src="Built from scratch from the C&K L-series catalog pages **I-21 (MS, 3 position models)** and **I-23 (termination 02 PC thru-hole)** "
       "— LCSC-hosted copy of the C&K catalog (C2817536, pdf pp.544/546; the same pages the footprints cite). "
       "The Littelfuse URL from the brief returned *403 Access Denied* (Akamai) to a plain download; the 2003 C&K L-series "
       "catalog copy in the session (`ckl.pdf`) has the identical MS 3-position drawing. Black nylon housing/actuator, silver-plated terminals.",
   frame="origin = body centre; z = 0 = seating plane (bottom of the 1.78 stand-offs); actuator in the middle position.",
   fps=["SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T.kicad_mod", "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap.kicad_mod"],
   notes=["Not dimensioned (scaled from the top/bottom views): top window (W−3.0) × (L−3.0) × 0.8 deep, slider plate = actuator width × "
          "(actuator length + total travel), stand-off bars 9.0 × 1.2 at 1.6 from each end, knurl grooves; terminal 02 eyelet head drawn as a "
          "solid 2.03 × 1.52 tab. One model serves both footprints (same pad positions)."]),
 "L102011MS02Q": dict(
   title="C&K L102011MS02Q — slide switch SPDT, MS PC thru-hole, actuator 01 (S6)",
   src="Built from scratch from C&K catalog page **I-21 (MS, 2 position models)** and **I-23 (termination 02)**, LCSC copy C2817536 pdf pp.544/546 "
       "(the 2003 `ckl.pdf` has no 2-position MS drawing). Housing .425 × .752, height .288 + .070 stand-off, terminals .221 below the housing.",
   frame="origin = body centre (centre of the 2-column pattern); z = 0 = seating plane; the 3 terminals in the footprint's right column (x = +2.8575).",
   fps=["SW_Slide_CK_L102011MS02Q_SPDT.kicad_mod"],
   notes=["Actuator position: the drawing shows it centred; a 2-position switch is never centred, so it is modelled thrown to the pad-1 end "
          "(±1.905 = travel .150/2). Which column an SP model uses is not stated in the catalog; the model follows the footprint (right column).",
          "Same undimensioned details as the L203 (window, slider plate, stand-off bars)."]),
 "PTV09A-4020F-B104": dict(
   title="Bourns PTV09A-4020F-B104 — 9 mm pot, rear mount, bushingless, 20 mm F-type shaft (RV9)",
   src="Adapted from the Bourns STEP of **PTV09A-4225F-B104** (lib/3dmodels/Potentiometer_THT.3dshapes). Per the PTV09 datasheet the two "
       "differ in shaft length (L 25 → 20) and flat length (F-type table: F 12 → 7); detent 2 → 0 is internal. The Bourns shaft has L = 25.5, "
       "flat 12.0: a 5.0 mm slab was removed inside the flat and 0.5 mm inside the round part, giving the nominal **L = 20.0, F = 7.0**. "
       "Bracket, body, pins, colours: Bourns geometry unchanged.",
   frame="Bourns frame (shaft +y, seating y = 0) rotated Rx(+90) into the KiCad frame: origin = shaft axis on the PCB, +z = shaft, pins at footprint y = +7.",
   fps=["Potentiometer_Bourns_PTV09A-4_Single_RearMount.kicad_mod"],
   notes=["Bracket legs (Bourns geometry) are sprung sheet tabs that press against the **outer** wall of the slots: at mid-board their centre is "
          "0.6 mm outside the slot centre (±4.4) and the sheet reaches ±5.457, 0.107 past the Ø1.9 × 2.3 drilled slot (outer edge ±5.35) and 0.157 past "
          "the datasheet nominal 10.6 over the outer edges. That is a snap-in fit, not a placement error; the three pins are 0.006 from their pads "
          "with 0.138 clearance in Ø1.1.",
          "The Bourns pin cross-section at the PCB is 0.8 × 0.2 mm (Bourns' modelling)."]),
 "PTA3043-2015DP": dict(
   title="Bourns PTA3043-2015DPB104 / -2015DPA104 — 30 mm slide pot, 15 mm DP metal lever (RV10–RV21, RV24)",
   src="Adapted from the Bourns STEP **PTA3043-2010CIB104.STEP** (internally PTA3043-2010CPB103: 10.4 mm CP lever moulded into the slider solid). "
       "The old lever (slider solid above y = 6.0, the underside of the frame top plate) was cut off and a **DP metal lever** per PTA datasheet p.1 "
       "was added: L = 15 (from the flange bottom), H = 10, flange 6.6 × 1.0, shank 5.0, 45° notch 1.0, taper 4.0 → 3.0, thickness 0.9, metal colour. "
       "Housing, base, pins, lugs: Bourns geometry and colours unchanged. A (audio) and B (linear) taper variants are geometrically identical.",
   frame="KiCad frame of footprint ..._Rows8.5: origin = pin 1, z = 0 = seating plane; Bourns frame → Rx(+90) then (+21.75, −1.75, 0). "
         "Lever at the pin-1 end of travel (x = 6.75), as in the Bourns STEP and the datasheet side view.",
   fps=["Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5.kicad_mod"],
   notes=["**Dust cover:** in the datasheet ordering key the \"4\" in PTA30**4**3 is \"Dust Cover Option: 4 = No Dust Cover\" — the part has no dust "
          "cover, so none is modelled.",
          "Not dimensioned: DP lever thickness (0.9 is the only lever thickness in the datasheet, from the p.2 end view); neck width at the 45° notch "
          "(3.0, scaled); the dashed 3.0-wide feature in the DP drawing (rib/fold?) is not modelled.",
          "Lug width at mid-board is 1.23 (Bourns tabs taper), within the datasheet 1.5 ± 0.3."]),
}

L = []
A = L.append
A("# 3D models (STEP) for SH-101 control board parts without models — datasheet comparison\n")
A("Date 2026-11-07. STEP files in `lib/3dmodels/sh101_made/`; images in this folder. All values in mm. "
  "Every \"STEP\" value below was measured by script on the **written STEP file read back from disk** (OCCT XCAF reader: bounding boxes, "
  "sections, vertices), not taken from build parameters. Pin positions: section of the model at z = −0.8 (mid-board of a 1.6 mm PCB), "
  "centroid of each pin section vs the footprint pad; \"clearance\" = smallest gap between the pin section and the drill wall (negative = the pin "
  "corner is outside the drill).\n")
A("For the three models built from scratch (KC34, L203, L102) a near-zero difference shows that the written file carries the drawing "
  "values in the right units, frame and place (it cannot catch a misread drawing — the side-by-side images are for that). For the two Bourns-"
  "derived models it also checks Bourns' own housing geometry against the datasheet.\n")
A("## (model …) entries — the same for all five\n")
A("All STEP files are in the KiCad footprint frame (mm, +z up from the board top, model y = −footprint y, origin = footprint origin), so:\n")
A("```\n(model \"${KIPRJMOD}/../lib/3dmodels/sh101_made/<file>.step\"\n\t(offset (xyz 0 0 0))\n\t(scale (xyz 1 1 1))\n\t(rotate (xyz 0 0 0))\n)\n```\n")
A("| Footprint | STEP file | offset | rotate |\n|---|---|---|---|")
for k, v in INFO.items():
    for f in v["fps"]:
        A("| `%s` | `%s%s.step` | 0 0 0 | 0 0 0 |" % (f.replace(".kicad_mod", ""), PATH, k))
A("\nThe PTA3043 footprint currently points at `PTA3043-2010CIB104.STEP` with offset (21.75 −1.75 0), rotate (−90 0 0); the new file needs offset 0 / rotate 0.\n")
A("**KiCad end-to-end check:** a scratch board with copies of the footprints and these (model) entries (offset 0, rotate 0) was exported with "
  "`kicad-cli pcb export step` (KiCad 10.0.7); pins were sectioned at mid-board in the exported assembly and compared with the pads, including a "
  "PTA placed at 90°. Worst pin-to-pad distance per part: " +
  ", ".join("%s %.3f" % (r, d) for r, d in K["worst"].items()) +
  " (S2 = KC34, SW4/SW5 = L203 on both footprints, S6 = L102, RV9 = PTV09 — the 0.645 is the bracket legs vs the slot centres, pins 0.006 — RV10/RV11 = PTA at 0°/90°). "
  "Renders by `kicad-cli pcb render`: `kicad_render_iso.png`, `kicad_render_top.png`.\n")
A("![KiCad render](kicad_render_iso.png)\n")

for k, v in INFO.items():
    d = D[k]
    A("---\n## %s\n" % v["title"])
    A("**STEP:** `%s%s.step` (%.2f MB, %d solids). " % (PATH, k, d["size"] / 1e6, len(d["solids"])))
    A(v["src"] + "\n")
    A("**Frame:** " + v["frame"] + "\n")
    A("### Datasheet vs STEP\n")
    A("| Feature | Datasheet | STEP (measured) | Diff | How measured |\n|---|---:|---:|---:|---|")
    for r in d["dims"]:
        A("| %s | %.3f | %.3f | %+.3f | %s |" % (r["feature"], r["ds"], r["meas"], r["diff"], r["how"]))
    dimrows = [r for r in d["dims"] if "not dimensioned" not in r["feature"]]
    mx = max(dimrows, key=lambda r: abs(r["diff"]))
    if abs(mx["diff"]) < 0.0005:
        A("\nMax deviation on dimensioned values: **0.000** (all within 0.001).\n")
    else:
        A("\nMax deviation on dimensioned values: **%.3f** (%s)%s.\n" % (abs(mx["diff"]), mx["feature"],
          "; within the datasheet tolerance, Bourns geometry; DP lever values within 0.003" if k.startswith("PTA") else "; Bourns geometry"))
    A("### Pins vs footprint pads\n")
    for f, c in d["pins"].items():
        rows = c["pins"]
        A("`%s`: %d pin/lug sections, max distance **%.3f**, min clearance %.3f%s\n" % (
            f.replace(".kicad_mod", ""), len(rows), max(r["dist"] for r in rows), min(r["clear"] for r in rows),
            ("; pads without a pin: %s" % c["unmatched"]) if c["unmatched"] else "; every pad has its pin"))
        A("| Pad | Pad x, y (fp) | Pin centroid x, y (fp) | Distance | Drill | Clearance |\n|---|---|---|---:|---|---:|")
        for r in rows:
            A("| %s | %.4f, %.4f | %.4f, %.4f | %.3f | %s | %.3f |" % (r["pad"], r["pad_xy"][0], r["pad_xy"][1], r["pin_xy"][0], r["pin_xy"][1],
                                                                    r["dist"], r["drill"], r["clear"]))
        A("")
    A("### Notes, assumptions, not determined\n")
    for n in v["notes"]:
        A("- " + n)
    A("\n### Image\n")
    A("Datasheet drawing (top) and orthographic views of the STEP (bottom, footprint drills in red on the top view):\n")
    A("![%s](%s.png)\n" % (k, k))

A("---\n## Method and files\n")
A("- Datasheets downloaded to the session scratchpad `models3d/ds/` (E-Switch KC34A30.001NPS configured drawing and KC.pdf from "
  "configured-product-images.s3.amazonaws.com; Bourns ptv09.pdf and pta.pdf from bourns.com; C&K catalog from datasheet.lcsc.com, C2817536). "
  "Pages rendered with pdftoppm.")
A("- Models built/edited with CadQuery 2.8 / OCCT (scratch venv), written as coloured AP214 STEP (XCAF colours per part, names per part). "
  "Measurement, section and projection scripts are in the session scratchpad `models3d/scripts/` (`build_*.py`, `measure.py`, `compose.py`, `kicad_check.py`).")
A("- No .kicad_mod, PCB, schematic, candidate/ or other work/ files were changed; footprints were read only (KC34 footprint was re-committed by "
  "another task during this work — pad numbers changed, positions unchanged).")
open(OUT, "w").write("\n".join(L) + "\n")
print("wrote", OUT)
