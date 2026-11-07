# Eurorack rails for the SH-101 4U case (104HP 3U row + 104HP Intellijel 1U row)

Research date: 2026-11-07. Prices were read from the product pages in the browser unless marked otherwise. Nothing was added to a cart, so no shipping quote to Israel was seen anywhere.

## 1. Comparison table

| Vendor / product | Standard | Length, price | Nut system | Drawing | Shipping to Israel | URL | Read |
|---|---|---|---|---|---|---|---|
| **Tiptop Audio Z-Rails 104HP** via Analogue Haven | Any row (3U or 1U); one profile for both | Pair (2 rails) of 528.3 mm, no cutting. Silver $48.00, black $52.00. Stock not shown | M3 threaded brass strip, 5.08 mm pitch, fitted | **Yes**: maker data sheet `downloads/tiptop/Tiptop_Audio_z-rails_data_sheet.pdf` (p.1), plus community DXF of the profile | Not shown | https://analoguehaven.com/tiptop-audio/z-rails | 2026-11-07 |
| Tiptop Z-Rails 104HP Silver via Thomann US | same | Pair, $55 (black $55); "in stock within 7-9 weeks" | same | same | Cost "calculated at checkout"; the page is the US store, so Israel not checked | https://www.thomannmusic.com/tiptop_audio_z_rails_104hp_silver.htm | 2026-11-07 |
| Tiptop official page | same | no price | | data sheet | | https://tiptopaudio.com/z-rails/ (data sheet: https://www.tiptopaudio.com/manuals/Tiptop_Audio_z-rails_data_sheet.pdf) | 2026-11-07 (data sheet only) |
| **SynthRacks Eurorack Mounting Rails, SKU SRSMR1** | Either row (double-sided profile: lip face and lipless face) | Pair of 104HP: £28 no fixings, £33 square M3 nuts, £39 threaded strips. In stock. Cut-to-length on request | M3 square sliding nuts or M3 threaded strip, as chosen | No (photo only: `downloads/synthracks/1u-eurorack-rail.jpeg`) | "Rest of world: get in touch for a quote"; ex-UK-VAT, you pay local VAT and a courier fee of about £11 | https://synthracks.com/shop/eurorack-rails | 2026-11-07 |
| SynthRacks 1U Eurorack Frame, SKU SREF1U | **Intellijel 1U** (they state Pulp Logic format will not fit) | 104HP assembled frame (2 rails): £46 sliding nuts, £51 threaded strips. In stock | M3, 50 nuts supplied for 104HP | No | same as above | https://synthracks.com/shop/1u-eurorack-frame | 2026-11-07 |
| **Vector T-Strut TS209** (Mouser 574-TS209) | Generic 1" card-cage strut, used by DIYers as a rail | 20.85" = 529.6 mm, no insert, **$15.72** each (5+: $13.44); 17 in stock; 3-week lead for more | Open T-slot, 4-40 hardware (Vector kit HD34). Not a Eurorack M3 system | Yes: Vector drawing 5280006 (Mouser datasheet link; blocked for download, only viewed) plus community DXF | Mouser ships to Israel, cost shown only in cart (not checked) | https://www.mouser.com/en/ProductDetail/Vector/TS209?qs=QCwzx4SrlQvFA%252BpW2%2FjbWg%3D%3D | 2026-11-07 |
| Vector TS300 (30"), TS600 (4 x 60"), TS169 (16.85") | same | TS300 $20.31 (55 in stock), TS600 $87.68 (41), TS169 $14.83 (123) | same | same | same | https://www.mouser.com/en/c/?q=Vector%20T-STRUT | 2026-11-07 |
| Doepfer profile set (2 front rails, ~427 mm = 84HP) | 3U | 35.00 EUR. **No 104HP.** Doepfer sells no single rails, only this set | Threaded inserts | No dimensioned drawing (only frame assembly diagram `downloads/doepfer/A100G6_e.pdf`) | not checked | https://doepfer.de/preise.htm | 2026-11-07 |
| Intellijel | 1U | Sells no loose rails; only whole cases (Palette 4U, 7U Performance) | | 1U panel/hole drawings only: `downloads/intellijel/` | | https://intellijel.com/support/1u-technical-specifications/ | 2026-11-07 |
| Synthrotek Eurorack Rails | 3U / 1U (Synthrotek or Vector rails) | Page blocked (Cloudflare 403); I did not try to bypass. Prices from resellers only, unverified | slide nuts or threaded | Community DXF only | | https://store.synthrotek.com/Eurorack-Rails_p_379.html | not read |
| Mouser / DigiKey / LCSC | | Only the Vector struts above (Mouser, and DigiKey lists TS209 as Vector Electronics item 341218, price not read). LCSC: 0 results for "eurorack". DigiKey and Mouser have no Eurorack-specific rail | | | | | 2026-11-07 |
| Thonk | | Search for "rails" shows no rails any more | | | | | 2026-11-07 |
| synthCube extruded rails pair | | Page shows "Sold Out" | | | | https://synthcube.com/extruded-aluminum-rails-pair-for-diy-modular-synth-mounting/ | 2026-11-07 |
| Modular Addict | | Site would not load in the browser; not checked | | | | | |

## 2. Dimensions for modelling

### 2a. Tiptop Z-Rail (best documented). Use this for both rows.

Source A = maker data sheet `downloads/tiptop/Tiptop_Audio_z-rails_data_sheet.pdf`, page 1 (render: `downloads/tiptop/zrail-1.png`).
Source B = community DXF `downloads/other/rahji-eurorack-ears/rail_profiles/profile_2d_files/tip top audio zrail profile.dxf` (units mm; a single closed polyline, bounding box 23.8 x 10.0, matches A). Also a Fusion `.f3d` of it in the same repo (GPL licence in repo, see LICENSE).

Read from the data sheet (A):
- Profile overall: 23.8 mm wide x 10.0 mm high.
- Flange (lip) width 17.8 mm, the remaining body 6.0 mm.
- Flange end step 2.8 mm; left foot 2.5 mm, then 21 mm base.
- Base segments 6.5 + 5 + 9.5 mm.
- Height split on the right side: 5 mm above the M4 slot centre, 3.8 mm below it (to the base), 10 mm total.
- Round slot for the M4 end screw (keyhole, sized for M4; diameter not printed).
- Material anodised aluminium, matt. Lengths 84HP/427 mm, 104HP/528.3 mm, 126HP/640 mm, 168HP/853.4 mm.
- Threaded strip: M3 tapped holes, pitch 5.08 mm, plated mild steel. Strip width and thickness are not printed.

Read from the DXF (B), not on the sheet (take the polyline coordinates, origin at the M4 slot region):
- Flange plate: 1.2 mm thick (y 3.8 to 5.0), x -14.3 to +3.5.
- Strip pocket: about 7.6 mm wide (x -11.5 to -3.9), about 4 mm tall (y -2 to +2), with a ~1.25 mm wider T-step at x -9.41 to -6.96 (y to +-3.25).
- Radii: only the M4 slot has arc segments in the DXF; wall corners are sharp polyline corners in this file.
Inferred, not read: where the tapped-hole axis sits across the flange (the DXF has the pocket, but the strip itself is not drawn). **Revised 2026-11-07:** the first guess, the pocket centre 6.6 mm from the lip end, cannot be right: stacked rows put the middle rails' axes only 10.825 mm apart (3U to 1U: 5.425 + 5.4 mm; 3U to 3U: 10.85 mm), and no orientation of a profile with 6.6 mm of lip on its axis side fits that gap. The only arrangement that fits is lip to lip at the shared row edge, which needs the axis at **5.4 mm or less from the lip end** (u = -8.9, inside the pocket and its T-groove u -9.41..-6.96). The modelling uses 5.4 mm: the lips of the 3U-bottom and 1U-top rails then end 0.025 mm apart (no intersection) and each rail's lip end sits on the row's edge. Still not read from a drawing; measure a real rail. Consequence of lip to lip: those two rails have their 18.4 mm body (foot end u = +9.5) pointing into their rows, and the foot lies on the control board's top plane (the panel stands 10 mm above the board); see `mechanical/blender/add_panel.py` checks. Hole-end offset along the length is not shown in any file; the strip has 5.08 mm pitch and 104HP = 528.32 mm gives 104 holes, first hole probably 2.54 mm from the end (inferred).

### 2b. Panel and row geometry

3U (Doepfer standard; from Intellijel's own 3U drawing, `downloads/intellijel/1U-vs-3U-01.png`):
- Row 133.35 mm (5.25 in); panel 128.5 mm; hole-to-hole 122.5 mm, so holes 3.0 mm from panel top and bottom edge; PCB zone 110 mm.
- Hole diameter 3.2 mm; first hole 7.5 mm from the module's left edge (Doepfer, same as Intellijel hole sheet). Pitch 5.08 mm.
- Rail axes therefore 122.5 mm apart, with the row envelope 133.35 mm. Space per side beyond the hole axis = (133.35 - 122.5)/2 = 5.425 mm (derived).

Intellijel 1U (source `downloads/intellijel/1U-HOLES-01-01.png` and `1U-vs-3U-01.png`; page https://intellijel.com/support/1u-technical-specifications/):
- Row 44.45 mm (1.75 in); panel 39.65 mm; hole-to-hole 33.65 mm; holes 3.0 mm from the top and bottom edges; 7.5 mm from the left edge; hole diameter 3.2 mm (4 holes); PCB zone 22.5 mm.
- Rail axes 33.65 mm apart. Space per side = (44.45 - 33.65)/2 = 5.4 mm (derived).
- Note: rails in the 1U row sit tighter than the 3U row's standard; same rail profile and 5.08 mm pitch is used.

### 2c. Vector T-strut (only if Tiptop/SynthRacks are rejected)

Source: Vector drawing 5280006 (Mouser datasheet link; I could view it but not read its dimensions at this zoom, so it is not stored) and the community DXF `.../vector rail profile.dxf`, which is in **inches**: bounding box 1.000 in wide x 0.291 in tall (25.4 x 7.39 mm), a centre groove. Lengths from the Vector table: TS169 16.85 in, TS209 20.85 in (+-0.030), TS300 30.00 in. Material 6063-T6 aluminium, clear chem film. The slot is for 4-40 nuts, not M3. I could not verify that M3 nuts fit this slot. I have not checked the 1.2 mm-class lip that Eurorack modules rely on.

### 2d. SynthRacks rail

No drawing exists. It is a double-sided profile (one lipped face, one lipless face), M3 tapped, fixed with M5 x 35 mm screws. Only useful as a price reference unless you measure one.

### 2e. Synthrotek profile (reference)

Community DXF only: bounding box 22.25 x 7.4 mm (`.../synthrotek rail profile.dxf`, mm). Their shop page was blocked; not priced.

## 3. Recommendation

Cheapest complete set with an official dimensioned drawing: **Tiptop Z-Rails 104HP silver, 2 pairs (4 rails), Analogue Haven, 2 x $48.00 = $96.00** (black $104.00), plus Israel shipping and VAT/duty that I could not see. Two pairs cover the 3U row (2 rails) and the 1U row (2 rails). The M3 threaded strip is already fitted. End fixing needs 8 M4 screws (not included).

Alternatives:
- Cheapest in absolute terms with Eurorack nuts: SynthRacks 2 pairs 104HP with square nuts = £66 (about $85; the currency conversion is mine), or £78 with threaded strips. In stock, but no drawing, and the Israel shipping needs a quote.
- Cheapest in parts: Mouser Vector TS209 x 4 = $62.88, but 4-40 slot, no M3 nuts, shape unverified for lip fit, and Israel shipping not seen. Not recommended.
- Thomann US is dearer ($55 per pair) and "7-9 weeks".

Could not verify: shipping cost to Israel for any shop; Analogue Haven stock level; Tiptop's flange-to-thread-axis offset; the Vector drawing's dimension values; Synthrotek, Modular Addict prices; DigiKey's TS209 price.
