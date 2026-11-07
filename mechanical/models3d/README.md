# 3D models made from datasheets

The scripts here build the STEP models in `lib/3dmodels/sh101_made/` from manufacturer drawings and check them against those drawings. They were copied from the session scratchpad on 7 November 2026.

| Script | What it does |
|---|---|
| `build_kc34.py` | E-Switch KC34A30.001NPS (S2, S3), drawing G510460 rev C |
| `build_ckl.py` | C&K L203011MS02Q (SW4, SW5, S7) and L102011MS02Q (S6), C&K L-series catalog pages 544 and 546 |
| `build_ptv.py` | PTV09A-4020F-B104 (RV9), from Bourns' PTV09A-4225F STEP with the shaft cut to L = 20 |
| `build_pta.py` | PTA3043-2015DP (RV10–RV21, RV24): Bourns housing with a 15 mm DP metal lever |
| `measure.py`, `kicad_check.py` | Measure the saved STEP files, and check that model pins land on footprint pads using a KiCad STEP export |
| `render.py`, `compose.py`, `gen_report.py` | Comparison images and `mechanical/roland-copper/work/models3d/report.md` |
| `probe*.py`, `rtest.py`, `cqlib.py` | Helpers used while building the models |

The scripts run on CadQuery and FreeCAD. Paths inside them still point to the session's datasheet folder (`scratchpad/models3d/ds/`), so set them before re-running.
