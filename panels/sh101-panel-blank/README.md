# SH-101 blank front panel, 1U 21HP

106.34 × 39.65 mm, aluminium 1.6 mm, black solder mask, no legend, no copper. It closes the right end of the 1U
row: left edge at 83HP = 421.64 mm from the 3U panel's left edge, after the I/O panel (55HP) and the button tile
(28HP). Its right edge is flush with the 3U panel.

- **Holes:** four drilled NPTH ⌀3.2 mm, 10.06 mm from the short edges and 3.0 mm from the long ones. The plate is
  symmetric, so it cannot be fitted the wrong way round.
- **Why 10.06 and not 7.5 mm:** at 7.5 mm the right column would break into the M4 bore in the end of the bar
  (wall −1.10 mm). At 10.06 mm the wall is 1.40 mm, 1.0 mm required (`mechanical/case/tools/case_geom.py`).
- **Screws:** 4 black ISO 7380 M3 × 6 into the bars, at 431.82 and 518.04 mm from the bars' left end
  (`mechanical/case/out/bars.pdf`).

From the repository root (KiCad commands go through `mechanical/roland-copper/synth/tools/klock.sh`):

```sh
mechanical/roland-copper/.venv/bin/python panels/tools/make_panel_blank.py
mechanical/roland-copper/.venv/bin/python panels/tools/make_outputs.py --project panels/sh101-panel-blank fab step renders
mechanical/roland-copper/.venv/bin/python -m pytest panels/tests/test_panel_blank.py -q
```

Order parameters for JLCPCB are in `fab/README.md`. Nothing has been ordered.
