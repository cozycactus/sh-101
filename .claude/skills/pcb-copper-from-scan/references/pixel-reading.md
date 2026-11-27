# Reading copper, paper and ink from pixel values

Read this before the first pixel map of a new scan. The numbers are from the SH-101 scans and are examples: calibrate again
for every scan.

## Calibrate first

1. **Thresholds.** `pixmap.py calibrate` over a window with ink, copper and paper gives three peaks. On the SH-101 300 dpi
   grey scan: ink below 118, solid copper 130–180, paper above 230. Pass them as `--ink` and `--paper`.
2. **Pixel size on the board.** `pixmap.py map` prints it. The SH-101 "300 dpi" page is reduced, so one pixel is 0.12 mm on
   the board, not 0.085. An agent that assumed 0.085 read every repeated value as three samples and misjudged widths.
   Never sample finer than one pixel and then count the samples as evidence.
3. **Mapping.** A scanned page is warped. Take the control points (pad centres in mm and in pixels) around the place being
   read. The script warns when the points disagree with one affine by more than 1.5 px.
4. **Second scan.** If there is a b/w or halftone scan of the same page, find its raster first: on the SH-101 400 ppi b/w
   scan copper is a dot checkerboard with a pitch of about 0.36 mm in x and 0.18 mm in y. A strip narrower than 0.15 mm can
   miss every dot, and a blank row 0.12 mm high occurs inside solid copper, so count white as paper only from 0.3 mm up.
   Check that the two scans are the same printing at the spot: at SH-101's R10 the 300 dpi scan shows a line and a bracket
   that the 400 ppi scan does not have, and the registration score there was 0.78 instead of 0.9 and more.

## Signs

| What you see in the map | What it means |
|---|---|
| Copper values on both sides of an ink line, in the same rows (or columns), with the same edges on both sides | The strip runs under the line. A bridge under ink |
| Paper in every gap between the glyphs of a label, on one line that continues as an open wedge beyond the label | Two strips, separate under the label. A join there is ours and wrong |
| Copper values in the gaps between glyphs, on the line between two visible strip ends | The strip runs under the label |
| An ink line that sweeps obliquely across a strip, copper visible left of it in one row and right of it in the next | Continuous copper under the line |
| A strip that ends flat at an ink line with paper on the other side | It really ends, or turns under the line: follow the line |
| A copper edge 0.2–0.35 mm wide along one side of an outline line, between two visible pieces | The path runs along the line, half hidden. Lay the bridge on that edge, not on the line's centre |
| A white spot about 1 mm across inside a land | The hole. Compare its centre with the model's pad before reading anything around it |

## Traps

- **One edge pixel is not copper.** A pixel half on ink and half on paper reads 5–7 with no copper there. A single column
  of "6" along a glyph proves nothing; ask for two pixels, or for the same on the second scan.
- **Light copper is still copper.** Between two ink strokes copper reads 156–207 (digits 6–7), lighter than in the open.
  A paper gap of 0.4 mm between the same strokes reads above 208. Compare a doubtful patch with `pixmap.py box` against a
  patch of known copper and a patch of known paper a millimetre away, under the same kind of ink.
- **Dark dots inside copper are raster, not ink.** Single "#" samples inside a strip on a grey scan do not cut it.
- **A gate number computed by a tool undercounts paper next to ink.** If a script reports "paper under the bridge: 0",
  open the map where the bridge crosses the gaps between glyphs.
- **Do not judge from a composite frame.** The frame is for showing the user; the decision is in the rows.

## How to write the evidence

Give the window, the rows, the x range and the values, then the conclusion:

> Map 160.4–166.6 × 321.6–326.4. Between "R" and "1": paper in rows 323.47–324.23 at x 161.75–162.05 (300: `88.7`, `...7`;
> 400: white). Between "1" and "3": paper 323.81–324.23 at x 162.6–162.9. Beyond "3": an open wedge 1.2–1.4 mm wide.
> The lower strip is separate from the upper band along the whole label.

For a place that cannot be seen, say so in the same form: "under the '6' of TR6, 1.74 mm, nothing visible on either scan;
the link rests on both ends being proven and on the reference route."
