---
name: pcb-copper-from-scan
description: >-
  Read the copper of a printed circuit board off a scanned drawing (service manual, old artwork) and rebuild or check it as a
  KiCad board, with every net proven against a reference. Use whenever someone transfers tracks, lands and wire jumpers from a
  scan, or debugs a board rebuilt that way: an open net, two nets merged, a clearance error at a label, copper that disappears
  under the silkscreen legend, a jumper that looks too short, any proposal to add a wire the original lacks. Also when writing
  the pipeline that vectorises such a scan, briefing an agent to trace copper on scan crops, or deciding copper, paper or ink
  at one spot. Russian requests count: "перенеси медь со скана", "плата из сервис-мануала", "на плате со скана обрыв", "под
  надписью не видно меди", "нужен ли здесь провод", "сверь с изготовленной платой". Sets the rules: reference board first, ink
  means unknown, numbers not pictures, no change to the original copper without asking. Not for schematics
  (kicad-schematic-from-scan) or new layouts.
---

# PCB copper from a scanned drawing

A service-manual board drawing shows the copper with the component legend printed over it. Every label, part outline and
jumper dash hides a few tenths of a millimetre of copper or paper, and that is exactly where a rebuilt board goes wrong.
The goal is a board whose copper is the original's, with each place under ink either proven or openly marked as assumed.

Talk to the user in their language. This skill is distilled from one job, the Roland SH-101 boards (synth 052H398-2,
control 052H398-1); where a number below is SH-101's, it says so. Treat those numbers as examples to re-measure.

## Rules

1. **Find a reference board before reading a single pixel.** A reference is any trusted board that keeps the original part
   and jumper positions: a manufactured redraw, a clone, a later revision, somebody's KiCad project. Its nets are the truth
   and its routing says where to look. On SH-101 the manufactured Rev-A board sat in the repository root for the whole job
   and was opened only at the end; in one day it closed three nets for which agents had proposed 41 mm and 11 mm wires and
   "wait for a photo". If no such board exists, say so plainly: the schematic netlist then gives the nets, nothing gives the
   routing, and every under-ink decision rests on the scan alone.
2. **Ink means "unknown", not copper and not paper.** A pipeline that joins copper across a label, or cuts it under a part
   outline to settle a net conflict, has made a decision the scan does not support. Copper continues under ink when it shows
   on both sides in the same rows with matching edges. Two strips are separate when paper shows in the gaps between the
   glyphs. Anything else is assumed, and has to be written down as assumed.
3. **An open net beside another oddity is one reading error, not a missing wire.** Before proposing a wire, look for: a strip
   that starts at a part outline or a label with no pad behind it; a dead end with no pad; two open nets in the same few
   square centimetres; a jumper clearly shorter than the board's usual pitch; a floating piece 0.1 mm from a pad; your own
   wire lying along a line where the reference has copper. `references/misread-catalogue.md` lists the cases met so far.
4. **Decide from pixel values, not from pictures.** A downscaled crop blurs a 0.2 mm gap away, and a b/w panel turns light
   copper between two ink strokes into "paper". Print the raw values with `scripts/pixmap.py`, calibrate the thresholds for
   this scan, know the size of one pixel on the board, and quote rows, columns and values as the evidence.
   `references/pixel-reading.md` has the method and the traps.
5. **Read a jumper to its last dash.** Count every dash; the letter drawn beside it sits near the middle; the far end lands on
   a strip of the jumper's own net and the dashes in between cross foreign strips. SH-101's J-1381 had been cut at its letter:
   5.5 mm and "ground" instead of 12 mm to the +14 V bus, which left one island without supply and another grounded through
   the wrong conductor.
6. **Write two readings and a table of links.** For a doubtful area state reading M (what the model has) and reading N (the
   candidate), then list each link of N as *confirmed by the pixel map*, *under ink, not visible* or *refuted*, with the
   rows that say so. Look for what speaks against N as hard as for what supports it, and say how strong the result is.
   "Medium: both ends proven, the middle 1.7 mm rests on the reference" is a useful answer; "found" is not.
7. **Never change the original's copper without asking.** Bridges under ink and cuts of our own wrong joins are restorations;
   moving, narrowing or removing copper that the scan shows, adding a wire, or changing what a drawn jumper connects is the
   user's decision. Ask with a sheet (scan | now | after) and two to four options with a recommendation, and do not apply a
   question you have announced until it is answered.
8. **After every edit, check against sources that cannot agree by construction, and report only what was checked.**
   Copper islands against the reference nets for the whole board, ngspice with nodes taken once from the reference netlist
   and once from the copper, and a DRC run that lists every error. A deck in which you switch one resistor between "closed"
   and "open" proves only what you already believed.
9. **Hand a hypothesis to an agent as a hypothesis.** A reader who is told the conclusion returns it confirmed. Give the two
   readings, the reference route and the question, and require evidence against. On SH-101 the orchestrator's own guess about
   a floating piece at R10.2 ("edge of the ground land") was refuted by an independent reader with a row-by-row profile.

## Workflow

1. **Before any pipeline:** ask about the form factor and what must not move, then run the whole chain on one small window
   and see where it breaks. Measure thresholds and limits on the real scan instead of fixing them in the plan.
2. **Dump both boards** with `scripts/board_dump.py` (KiCad's Python, read-only). The rebuilt board must be filled.
3. **Whole-board comparison:** `ref_compare.py nets` gives the open and the merged nets; `ref_compare.py jumpers` gives every
   reference jumper with no partner, a partner on another net, or a partner of another length. That list is the worklist.
4. **For each item:** `ref_compare.py route NET` and `ref_compare.py at X Y` show how the reference does it in the rebuilt
   board's coordinates; then pixel maps at every place where the reference route and the model disagree.
5. **Ask what hung on it.** For every conductor whose net, length or ends change in the candidate reading, run
   `what_if.py --drop` on the current board. The pads that fall off were connected *through* it and need another source,
   named and shown on the scan. Take connectivity from the board's own engine: in a test run of this skill a hand-made
   union of outlines missed a via and declared "nothing splits" for a jumper that was the only ground link of nine pads.
6. **Prepare, do not apply:** records for the candidate reading, a forecast (nets closed, conflicts 0, new clearances),
   squares of the new path for the simulation, and the question sheet. `references/briefs-and-sheets.md` has the brief for
   a read-only analysis agent, the sheet layout and the acceptance checklist.
7. **Ask, apply, build, verify** (the table below), and write the decision and the numbers into the project's log the
   same hour. One area at a time: two edits in one build cannot be told apart when something moves.

## Scripts

All five were run on the SH-101 boards. Paths are relative to this skill.

| Script | Run with | What it gives |
|---|---|---|
| `scripts/board_dump.py BOARD.kicad_pcb OUT.json` | KiCad's Python (pcbnew) | Pads with nets and values, tracks, vias, and the copper island of every pad. Same format for the reference and the rebuilt board |
| `scripts/ref_compare.py nets REF NEW` | python3 | Reference nets split over islands (open) and islands holding several reference nets (merged), over every pin both boards share. Exit code 1 if any |
| `scripts/ref_compare.py jumpers REF NEW` | python3 | Each reference jumper against the rebuilt ones: same place and net, one end only, other net, no partner |
| `scripts/ref_compare.py route REF NEW NET…` / `at REF NEW X Y [R]` | python3 | The reference's route of a net, or what the reference has at a point, in rebuilt-board coordinates |
| `scripts/what_if.py BOARD --drop X1 Y1 X2 Y2 [--layer F.Cu] [--drop-via X Y]` | KiCad's Python (pcbnew) | Which pads fall off their island if this track, jumper or via is taken away. Works on a temporary copy; the named board is not written |
| `scripts/pixmap.py map / box / calibrate IMAGE X0 X1 Y0 Y1 --points P.json` | python3 + numpy + Pillow | Character map of raw grey values in board millimetres; mean and ink / paper shares of a box; histogram for thresholds |
| `scripts/spice_two_sources.py REF NEW CASES.json --ground-net NAME` | python3 + ngspice | The same cut-out simulated with nodes from the reference netlist and from the copper islands, compared |

`--pinmap MAP.json` on the comparison scripts renames pins whose names differ between the boards, for example wire pads
`P21.1` against connector pins `J10.1`. Coordinates of the two boards are tied by the median offset of the eight nearest
shared pads, because a redraw is never an exact copy; far from shared pads expect ±1 mm.

```bash
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 scripts/board_dump.py reference.kicad_pcb ref.json
```

```bash
python3 scripts/ref_compare.py jumpers ref.json rebuilt.json --pinmap pinmap.json
```

```bash
python3 scripts/pixmap.py map scan.jpg 160.4 166.6 322.5 324.5 --points points.json
```

Never save a working board through pcbnew `Board.Save()`: it rewrites thousands of unrelated lines. `board_dump.py` only
reads, and `what_if.py` writes nothing but a temporary copy that it deletes.

## Definition of done

Every item must hold on the final files, in a run made after the last edit.

| Check | Must show |
|---|---|
| `ref_compare.py nets` | 0 open, 0 merged; parts present on one board only are listed and explained |
| `ref_compare.py jumpers` | Every line read and explained: short links inside footprints, jumpers drawn in pieces, wires added by decision |
| DRC with `--all-track-errors` | 0 unconnected, 0 parity errors; each clearance error named with its place and the decision that keeps it. Without this flag KiCad shows one error per track pair, and the worst gap can hide |
| `spice_two_sources.py` | No differing case; each edited link has a case; the run on the build before the edit showed the difference |
| Board against the previous build | Copper changed only where the edit was made |
| `what_if.py` for each conductor that changed net or ends | Every pad that depended on it has its new source named, or nothing split |
| Under-ink list | Every place decided without visible evidence is written down with what it rests on |
| User decisions | Each change to the original's copper has an answer on record, with the sheet that was shown |

If there is no reference board, the first two rows cannot run. Replace them with the schematic netlist check and say in
the report that routing was never cross-checked.

## Limits

- It cannot see what the scan does not show. A link under solid ink stays "by topology and the reference".
- Without a reference board the strongest check is gone; the pixel rules and the catalogue still apply.
- Two scans of "the same" page can be different printings. Check that they agree at the spot before using one to confirm the other.
- The rules come from one manufacturer's drawing style (dashed jumpers with a letter, 10 mm pitch, vertical labels). On another style, re-derive the signs before trusting them.

## Reference implementation

The SH-101 repository (this skill lives in its `.claude/skills/`; on the author's machine `~/cozycactus/sh-101`), branch
`roland-orig-boards`. Read the project's `CLAUDE.md`
first; it holds the rules for KiCad files, agents and git there.

| Path | What it is |
|---|---|
| `mechanical/roland-copper/synth/sc/`, `data/curation.json`, `data/build.json` | The pipeline: scan to pieces to nets to board, and the hand-made repairs (bridge, cut, drop, wire) with the decision behind each |
| `sh-101.kicad_pcb` | The reference: manufactured Rev-A synth board. Read only |
| `.superpowers/sdd/2026-11-15-synth-board-rev-b/progress.md` | The log: decisions R1…R66 and the acceptance of each build |
| `sh101-synth-rb-orig/adaptations.md` | Every difference from the drawing, and what was assumed under ink |
| `mechanical/roland-copper/synth/work/` | Briefs, reports, question sheets, builds. Not in git: do not expect it on another machine |

Further reading in this skill, load when needed:

- `references/pixel-reading.md` — thresholds, pixel size, the signs of copper under ink, and the traps. Read before the first pixel map of a new scan.
- `references/misread-catalogue.md` — the misreadings found on SH-101: symptom, cause, how it was found, kind of fix. Read when a net is open or a clearance error sits at a label.
- `references/briefs-and-sheets.md` — brief for a read-only analysis agent, record kinds, the question sheet, acceptance. Read before delegating or asking the user.
