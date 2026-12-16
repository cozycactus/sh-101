"""Task 6 outputs of the front panels panels/sh101-panel-3u/ (default), panels/sh101-panel-1u/ (Task 5) and, by path,
sh101-panel-io/ and sh101-panel-blank/; run after the panel's make_panel*.py.  Reads the panel, never the control board.

  fab       fab/  Gerbers + drill + zip for JLCPCB aluminium 1.6 mm (USER decision 2026-11-07) and README.md with the
            order parameters.  Settings follow JLCPCB's "how to generate gerber and drill files in KiCad 9": Protel
            filename extensions, extended X2 format with netlist attributes, 4.6 mm coordinates; Excellon, absolute
            origin, mm, decimal zeros, alternate drill mode for oval holes, PTH and NPTH in separate files.  Layers of a
            1-layer aluminium board: F.Cu (empty: no copper on the panel), F.Mask (black, openings at the drilled
            holes), F.Silkscreen (white graphics), Edge.Cuts (outline + every milled slot / hole as a closed contour);
            KiCad's .gbrjob is left out (it declares 2 copper layers).
            Nothing is ordered or uploaded.
  step      <stem>.step: board (with mask and silkscreen faces) + the cap / knob models.
  renders   render_front.png, render_iso.png (full panel, >= 6000 px wide) and render_closeup_<section>.png, made with
            kicad-cli pcb render --quality high on a transparent background, then put on a light studio backdrop with
            the cut-outs filled dark (what an opening shows in the assembled module) and a soft shadow.

usage: mechanical/roland-copper/.venv/bin/python panels/tools/make_outputs.py [--project 3u|1u|PATH]
       [fab] [step] [renders | front iso closeups]
       (default: the 3U project, fab step renders; behaviour of the 3U project is unchanged)
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANELS = ROOT / "panels"
PROJECTS = {"3u": PANELS / "sh101-panel-3u", "1u": PANELS / "sh101-panel-1u"}
PROJECT = PROJECTS["3u"]
STEM = PROJECT.name
PCB = PROJECT / f"{STEM}.kicad_pcb"
FAB = PROJECT / "fab"
STEP = PROJECT / f"{STEM}.step"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
MODELS = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"
MODEL_VARS = ["-D", f"KICAD9_3DMODEL_DIR={MODELS}", "-D", f"KICAD10_3DMODEL_DIR={MODELS}"]
LAYERS = ["F.Cu", "F.Mask", "F.Silkscreen", "Edge.Cuts"]
ZIP = FAB / f"{STEM}-jlcpcb.zip"
MAX_COMMIT = 5 * 1024 * 1024


@dataclass(frozen=True)
class Paths:
    """Files of one panel project; default is the 3U panel (unchanged)."""
    dir: Path
    stem: str

    @property
    def pcb(self):
        return self.dir / f"{self.stem}.kicad_pcb"

    @property
    def fab(self):
        return self.dir / "fab"

    @property
    def step(self):
        return self.dir / f"{self.stem}.step"

    @property
    def zip(self):
        return self.fab / f"{self.stem}-jlcpcb.zip"


def paths(project=None):
    """Paths of the 3U project (None / "3u"), the 1U project ("1u"), or an explicit project directory / PCB."""
    if project is None or project == "3u":
        d = PROJECT
    elif project == "1u":
        d = PROJECTS["1u"]
    elif project in PROJECTS:
        d = PROJECTS[project]
    else:
        d = Path(project)
        d = d.parent if d.suffix == ".kicad_pcb" else d
    return Paths(d.resolve(), d.name)

PAN_MM = 41.22          # kicad-cli render: one --pan unit in board millimetres (measured on this board, any zoom)
PX_PER_MM_ZOOM_H = 0.00187   # panel pixels per mm per (zoom x image height), measured (top view, orthographic)


def cli(*args):
    r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"kicad-cli {' '.join(args[:3])}: {r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


# ----------------------------------------------------------------------------------------------- fab
def _panel_facts(P=Paths(PROJECT, STEM)):
    pj = json.loads((P.dir / "panel.json").read_text())
    x0, y0, x1, y1 = pj["outline"]
    ops = pj["openings"]
    if P.stem in ("sh101-panel-io", "sh101-panel-blank"):
        # These panels record NPTH mounting holes in one tagged table.
        pj["rail_holes"] = [dict(cx=x, cy=y, d=d) for x, y, d, ref in pj["holes"] if ref.startswith("RAIL")]
        pj["standoff_holes"] = [dict(cx=x, cy=y, d=d) for x, y, d, ref in pj["holes"] if not ref.startswith("RAIL")]
    milled = [o for o in ops if o["cut"] == "edge"]
    drilled = [h for h in pj["rail_holes"] + pj["standoff_holes"]] + [o for o in ops if o["cut"] == "npth"]
    return {"w": round(x1 - x0, 3), "h": round(y1 - y0, 3), "slots": [o for o in milled if o["shape"] == "slot"],
            "milled_round": [o for o in milled if o["shape"] == "circle"], "drilled": drilled,
            "rail": len(pj["rail_holes"]), "standoff": len(pj["standoff_holes"]),
            "pipe": [o for o in ops if o["kind"] == "led" and o["cut"] == "npth"],
            "label": {"sh101-panel-io": "1U 55HP", "sh101-panel-blank": "1U 21HP, blank"}.get(
                P.stem, "1U 28HP" if P.stem.endswith("-1u") else "3U 104HP")}


def _readme(files, facts, P=Paths(PROJECT, STEM)):
    import panel_geom as pg
    slots = facts["slots"]
    sw = sorted({o["width"] for o in slots})
    mr = ", ".join(f"{o['ref']} ⌀{o['d']:g}" for o in facts["milled_round"])
    ds = {}
    for h in facts["drilled"]:
        ds[h["d"]] = ds.get(h["d"], 0) + 1
    drilled = ", ".join(f"{n} × ⌀{d:g}" for d, n in sorted(ds.items()))
    detail = f"Eurorack rail holes ({facts['rail']}), panel standoff holes ({facts['standoff']})"
    if facts["pipe"]:
        detail += f", Bivar PLP2-125 light-pipe holes ({len(facts['pipe'])})"
    slots_tail = (f"  (slots {', '.join(f'{w:g}' for w in sw)} mm wide; JLC aluminium minimum slot width 1.6 mm) "
                  f"and the milled round\n  holes {mr} (JLC drills only up to {pg.MAX_DRILL:g} mm)."
                  if mr else
                  f"  (slots {', '.join(f'{w:g}' for w in sw)} mm wide; JLC aluminium minimum slot width 1.6 mm);\n"
                  f"  no milled round holes (JLC drills only up to {pg.MAX_DRILL:g} mm).")
    drilled_body = (f"Eurorack rail holes ({facts['rail']}), panel standoff holes\n"
                    f"  ({facts['standoff']}), Bivar PLP2-125 light-pipe holes ({len(facts['pipe'])}). Do not plate."
                    if facts["pipe"] else
                    f"Eurorack rail holes ({facts['rail']}), panel standoff holes ({facts['standoff']}). Do not plate.")
    final_check = (f"the outline is {facts['w']:g} × {facts['h']:g}, all {len(slots)} slots and "
                   f"{len(facts['milled_round'])} large\nround holes are cut" if facts["milled_round"] else
                   f"the outline is {facts['w']:g} × {facts['h']:g}, all {len(slots)} slots are cut")
    maker = {"sh101-panel-io": "make_panel_io.py", "sh101-panel-blank": "make_panel_blank.py"}.get(
        P.stem, "make_panel.py" if P.stem.endswith("-3u") else "make_panel_1u.py")
    cut_note = f"""- **NPTH milled slots/holes on Edge.Cuts** (`*-Edge_Cuts.gm1`): the {facts['w']:g} × {facts['h']:g} outline plus {len(slots)} slots
{slots_tail} Corners of the slots are rounded with r {pg.ROUTER_R:g} mm
  (JLC does not publish the aluminium router radius; a 1.6 mm cutter is assumed from the 1.6 mm minimum slot —
  confirm at the engineering review)."""
    silk_note = """- **F.Silkscreen** (`*-F_Silkscreen.gto`): white SH-101 graphics as filled outlines (no fonts needed): lines ≥ 0.15 mm,
  text ≥ 1.0 mm high (JLC legend minimums)."""
    remark = ("NPTH milled slots/holes on Edge.Cuts. All holes non-plated. No copper on this panel: the top copper file "
              "is intentionally empty.")
    face_check = "the silkscreen is complete and no order number is placed on the face."
    if not slots and not facts["milled_round"]:          # blank panel: outline and drilled holes only, bare face
        drilled_body = f"Eurorack rail holes ({facts['rail']}). Do not plate."
        cut_note = (f"- **Edge.Cuts** (`*-Edge_Cuts.gm1`): the {facts['w']:g} × {facts['h']:g} outline only; no slots and "
                    "no milled holes.")
        silk_note = "- **F.Silkscreen** (`*-F_Silkscreen.gto`): intentionally empty, the face stays plain black."
        remark = ("All holes non-plated. No copper and no silkscreen on this panel: the top copper and top silkscreen files "
                  "are intentionally empty.")
        final_check = f"the outline is {facts['w']:g} × {facts['h']:g}, the {len(facts['drilled'])} holes are there"
        face_check = "the face is plain black and no order number is placed on it."
    flist = "\n".join(f"| `{f.name}` | {_what(f.name)} |" for f in files)
    if not slots and not facts["milled_round"]:
        flist = flist.replace("outline + milled slots / holes", "outline").replace(
            "top silkscreen (white)", "top silkscreen — empty")
    return f"""# SH-101 front panel {facts['label']} — files for JLCPCB

Generated by `panels/tools/make_outputs.py fab` from `panels/{P.stem}/{P.stem}.kicad_pcb`
(itself generated by `panels/tools/{maker}`). **Nothing has been ordered or uploaded** — the order is placed by
the user. Fab choice: USER decision 2026-11-07 — JLCPCB, aluminium 1.6 mm, black mask, white silkscreen
(`panels/fab.md`; PCBWay 2.0 mm stays the documented alternative).

Upload: `{P.zip.name}` (all Gerbers and both drill files, plain English names, as JLCPCB asks).

## Order parameters (cart.jlcpcb.com/quote)

| Field | Value |
|---|---|
| Base Material | **Aluminum** |
| Layers | 1 |
| Dimensions | **{facts['w']:g} × {facts['h']:g} mm** (Edge.Cuts {facts['w']:g} × {facts['h']:g}; JLC aluminium max 602 × 506) |
| PCB Qty (Quantity) | — left to the user |
| Product Type | Industrial / Consumer electronics |
| Different Design | 1 |
| Delivery Format | Single PCB |
| PCB Thickness | **1.6 mm** |
| PCB Color (solder mask) | **Black** |
| Silkscreen | **White** |
| Surface Finish | HASL (lead free) — the only finish JLC offers on aluminium; there is no exposed copper |
| Outer Copper Weight | 1 oz |
| Thermal conductivity | default (1 W/m·K) |
| Remove Order Number | **Yes — remove it.** A 1-layer aluminium board has silkscreen on the front only, so a printed order number would land on the panel face. Do not use "Specify a location" (it needs a JLCJLCJLCJLC text on the face). If the option is not offered for aluminium, ask JLC support before paying. |
| Remark (order note) | "{remark}" |

## What the files contain

| File | Content |
|---|---|
{flist}

{cut_note}
- **Drilled, non-plated** (`*-NPTH.drl`): {drilled} — {drilled_body} `*-PTH.drl` is empty
  (KiCad writes it with separate PTH / NPTH files; JLC asks for both).
- **F.Mask** (`*-F_Mask.gts`): black mask over the whole face; openings only at the drilled holes.
{silk_note}
- **F.Cu** (`*-F_Cu.gtl`): intentionally empty.
- Gerber X2 with netlist attributes, Protel extensions, 4.6 mm; Excellon mm, decimal, absolute origin. No Gerber job
  file: KiCad's would declare 2 copper layers (KiCad always has two), which contradicts the 1-layer order.

Before paying, open the zip in JLC's Gerber viewer and check: {final_check}, {face_check}
"""


def _what(name):
    for k, v in (("F_Cu", "top copper — empty (no copper on the panel)"), ("F_Mask", "top solder mask (black)"),
                 ("F_Silkscreen", "top silkscreen (white)"), ("Edge_Cuts", "outline + milled slots / holes"),
                 ("NPTH", "non-plated drilled holes, Excellon"), ("PTH", "plated holes — none (empty)"),
                 ("gbrjob", "Gerber job file"), (".zip", "everything above, for upload")):
        if k in name:
            return v
    return ""


def fab(project=None):
    P = paths(project)
    if P.fab.exists():
        shutil.rmtree(P.fab)
    P.fab.mkdir(parents=True)
    out = str(P.fab) + "/"
    cli("pcb", "export", "gerbers", "-o", out, "--layers", ",".join(LAYERS), "--precision", "6", str(P.pcb))
    cli("pcb", "export", "drill", "-o", out, "--format", "excellon", "--drill-origin", "absolute",
        "--excellon-zeros-format", "decimal", "--excellon-oval-format", "alternate", "--excellon-units", "mm",
        "--excellon-separate-th", str(P.pcb))
    for p in P.fab.glob("*.gbrjob"):            # KiCad's job file says LayerNumber 2 (KiCad's two copper layers): left
        p.unlink()                              # out so that nothing contradicts the 1-layer aluminium order
    files = sorted(p for p in P.fab.iterdir() if p.is_file())
    with zipfile.ZipFile(P.zip, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.name)
    (P.fab / "README.md").write_text(_readme(files + [P.zip], _panel_facts(P), P))
    print("fab:", ", ".join(p.name for p in sorted(P.fab.iterdir())))


# ----------------------------------------------------------------------------------------------- step
def step(project=None):
    P = paths(project)
    cli("pcb", "export", "step", *MODEL_VARS, "-f", "--include-silkscreen", "--include-soldermask", "-o", str(P.step),
        str(P.pcb))
    size = P.step.stat().st_size
    if size >= MAX_COMMIT:                      # the silkscreen faces are the bulk: drop them rather than the knobs
        cli("pcb", "export", "step", *MODEL_VARS, "-f", "--include-soldermask", "-o", str(P.step), str(P.pcb))
        size = P.step.stat().st_size
    print(f"step: {P.step.name} {size / 1e6:.2f} MB")


# ----------------------------------------------------------------------------------------------- renders
BG_TOP, BG_BOT = (233, 234, 236), (196, 199, 204)
CUT = (12, 12, 13)


# Lights (kicad-cli defaults come mostly from four side lights at 60 deg, which throw a four-lobed shadow round every
# knob in the top view): top view - weak side lights from 80 deg; angled views - weak side lights plus top and camera.
LIGHT_FRONT = ("--light-side", "0.16", "--light-side-elevation", "80")
LIGHT_ANGLED = ("--light-side", "0.12", "--light-side-elevation", "70", "--light-top", "0.5", "--light-camera", "0.3")
LIGHT_CLOSE = ("--light-side", "0.1", "--light-side-elevation", "75", "--light-top", "0.5", "--light-camera", "0.3")


def _render(out, width, height, pcb, *view):
    cli("pcb", "render", *MODEL_VARS, "--use-board-stackup-colors", "--quality", "high", "--background",
        "transparent", "--width", str(width), "--height", str(height), *view, "-o", str(out), str(pcb))


def _studio(src, dst, flood="all", margin=0.03, shadow=True, crop=True):
    """Transparent render -> light backdrop; transparent pixels enclosed by the panel (cut-outs) -> dark."""
    import numpy as np
    from PIL import Image, ImageFilter
    from scipy import ndimage
    im = Image.open(src).convert("RGBA")
    a = np.asarray(im)[:, :, 3]
    clear = a < 250                     # the raytracer leaves cut-outs semi-transparent (slot walls, soft shadows)
    lab, _ = ndimage.label(clear)
    edge = set()
    rows = [lab[0, :], lab[-1, :]] + ([lab[:, 0], lab[:, -1]] if flood == "all" else [])
    for r in rows:
        edge |= set(np.unique(r[r > 0]).tolist())
    outside = np.isin(lab, list(edge))
    h, w = a.shape
    t = np.linspace(0, 1, h)[:, None, None]
    bg = (np.array(BG_TOP)[None, None, :] * (1 - t) + np.array(BG_BOT)[None, None, :] * t).repeat(w, axis=1)
    base = Image.fromarray(bg.astype(np.uint8))
    blur = max(4, w // 400) if shadow else 0
    if shadow:
        sil = Image.fromarray(((~outside) * 255).astype(np.uint8))
        sh = sil.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * 0.45))
        dark = Image.new("RGB", (w, h), (40, 42, 46))
        base.paste(dark, (0, int(blur * 1.2)), sh)
    hole = Image.fromarray(((~outside & clear) * 255).astype(np.uint8))
    base.paste(Image.new("RGB", (w, h), CUT), (0, 0), hole)        # what an opening shows: the dark module inside
    base.paste(im.convert("RGB"), (0, 0), im.getchannel("A"))
    if crop:
        ys, xs = np.nonzero(~outside)
        mx, my = int(w * margin), int(w * margin)
        box = (max(0, xs.min() - mx), max(0, ys.min() - my), min(w, xs.max() + mx), min(h, ys.max() + my + 2 * blur))
        base = base.crop(box)
    base.save(dst, optimize=True)
    return base.size


def _panel_frame(P):
    pj = json.loads((P.dir / "panel.json").read_text())
    x0, y0, x1, y1 = pj["outline"]
    return pj, ((x0 + x1) / 2, (y0 + y1) / 2)


# Close-ups: names are either section frames of panel.json (3U) or button openings (1U).  The 3U numbers keep the
# approved renders; the 1U zoom is measured on its 6000 x 3200 tilted view (0.0068 panel px per mm per zoom x height,
# the section ~90 % of the width).
RENDER = {
    "sh101-panel-io": {
        "front_h": 0.30, "front_zoom": 3.1, "closeups": {},
    },
    "sh101-panel-blank": {
        "front_h": 0.40, "front_zoom": 2.3, "closeups": {},
    },
    "sh101-panel-3u": {
        "front_h": 0.26, "front_zoom": 3.6, "closeup_px": PX_PER_MM_ZOOM_H, "closeup_fill": 1.0,
        "closeups": {"vco_mixer": (("VCO", "SOURCE MIXER"), 6.0), "vcf": (("VCF",), 8.0),
                     "env": (("VCA", "ENV"), 6.0)},
    },
    "sh101-panel-1u": {
        "front_h": 0.30, "front_zoom": 3.1, "closeup_px": 0.0068, "closeup_fill": 0.9,
        "closeups": {"buttons": (("SW13", "SW12", "SW11"), 6.0)},
    },
}


def _closeup_span(pj, secs, extra):
    """x range (mm) of a close-up: section frames, or opening centres + half the slot length for button refs."""
    frames = pj.get("graphics", {}).get("frames", {})
    if all(s in frames for s in secs):
        return (min(frames[s][0] for s in secs) - extra, max(frames[s][2] for s in secs) + extra)
    ops = {o["ref"]: o for o in pj["openings"]}
    spans = [(ops[s]["cx"] - ops[s]["length"] / 2, ops[s]["cx"] + ops[s]["length"] / 2) for s in secs]
    return min(a for a, _ in spans) - extra, max(b for _, b in spans) + extra


def renders(parts=("front", "iso", "closeups"), width=8000, project=None):
    P = paths(project)
    cfg = RENDER.get(P.stem, RENDER["sh101-panel-3u"])
    pj, (cx, cy) = _panel_frame(P)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # front: orthographic top view, the panel ~90 % of the width
        h = int(width * cfg["front_h"])
        if "front" in parts:
            _render(tmp / "front.png", width, h, P.pcb, "--side", "top", "--zoom", str(cfg["front_zoom"]), *LIGHT_FRONT)
            print("render_front.png", _studio(tmp / "front.png", P.dir / "render_front.png", margin=0.02))
        # angled: perspective 3/4 view from the front, slightly from the right
        if "iso" in parts:
            _render(tmp / "iso.png", 9000, 4500, P.pcb, "--side", "top", "--rotate", "-50,0,8", "--perspective",
                    "--zoom", "1.6", *LIGHT_ANGLED)
            print("render_iso.png", _studio(tmp / "iso.png", P.dir / "render_iso.png", margin=0.02))
        # close-ups: orthographic, tilted 30 deg, panned to the sections (full panel height in the frame)
        for name, (secs, extra) in (cfg["closeups"].items() if "closeups" in parts else ()):
            fx0, fx1 = _closeup_span(pj, secs, extra)
            cw, ch = 6000, 3200
            zoom = cfg["closeup_fill"] * cw / (fx1 - fx0) / (cfg["closeup_px"] * ch)
            pan = -((fx0 + fx1) / 2 - cx) / PAN_MM
            _render(tmp / f"{name}.png", cw, ch, P.pcb, "--side", "top", "--rotate", "-30,0,0", "--zoom",
                    f"{zoom:.3f}", "--pan", f"{pan:.4f},0,0", *LIGHT_CLOSE)
            print(f"render_closeup_{name}.png",
                  _studio(tmp / f"{name}.png", P.dir / f"render_closeup_{name}.png", flood="rows", shadow=False,
                          crop=False))
    for p in sorted(P.dir.glob("render_*.png")):
        if p.stat().st_size >= MAX_COMMIT:
            print(f"WARNING {p.name} {p.stat().st_size / 1e6:.1f} MB >= 5 MB (not for git)")


def main(argv=None, project=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for flag in ("--project", "-p"):
        if flag in argv:
            i = argv.index(flag)
            if i + 1 >= len(argv):
                raise SystemExit(f"{flag} needs a project: 3u, 1u or a path")
            project = argv[i + 1]
            del argv[i:i + 2]
    project = next((a.split("=", 1)[1] for a in argv if a.startswith("--project=")), project)
    argv = [a for a in argv if not a.startswith("--project=")]
    if project is None:
        pos = next((a for a in argv if a in PROJECTS), None)     # also accept `make_outputs.py 1u fab`
        if pos:
            project = pos
            argv.remove(pos)
    what = argv or ["fab", "step", "renders"]
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if "fab" in what:
        fab(project)
    if "step" in what:
        step(project)
    if "renders" in what:
        renders(project=project)
    sub = [w for w in what if w in ("front", "iso", "closeups")]
    if sub:
        renders(sub, project=project)


if __name__ == "__main__":
    main()
