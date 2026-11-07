# 3D models made from datasheets

The scripts here build the STEP models in `lib/3dmodels/sh101_made/` from manufacturer drawings and check them against those drawings. They were copied from the session scratchpad on 7 November 2026.

| Script | What it does |
|---|---|
| `build_kc34.py` | E-Switch KC34A30.001NPS (S2, S3 until Task 5g), drawing G510460 rev C |
| `build_grayhill56.py` | Grayhill 56DP30-01-2-AJN (S2, S3, Task 5g): Grayhill's STEP of the 1-pole sibling 56DP30-01-1-AJN with the two 2-pole commons instead of the centre one, in the footprint frame (`build_grayhill56.py 56dp30-01-1-ajn.stp out.step`) |
| `build_ckl.py` | C&K L203 / L102 / L202 with actuator 01, 02 or 03 (`build_ckl.py L203 out.step 03`): L203011MS02Q / L102011MS02Q (Task 5e), L203031MS02Q and L102021MS02Q (Task 5f); C&K L-series catalog pages 543, 544 and 546 |
| `build_ptv.py` | PTV09A-4020F-B104 / PTV09A-4025F-B104 (RV9; `build_ptv.py out.step 25`), from Bourns' PTV09A-4225F STEP with the shaft set to L = 20 or 25 |
| `build_pta.py` | PTA3043-2015DP (RV10–RV21, RV24): Bourns housing with a 15 mm DP metal lever |
| `measure.py`, `kicad_check.py` | Measure the saved STEP files, and check that model pins land on footprint pads using a KiCad STEP export |
| `render.py`, `compose.py`, `gen_report.py` | Comparison images and `mechanical/roland-copper/work/models3d/report.md` |
| `probe*.py`, `rtest.py`, `cqlib.py` | Helpers used while building the models |

The scripts run on CadQuery and FreeCAD. Paths inside them still point to the session's datasheet folder (`scratchpad/models3d/ds/`), so set them before re-running.
