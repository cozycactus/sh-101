import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "tools"))
import case_geom as cg  # noqa: E402
import case_out as co  # noqa: E402

MODES = ["raise", "tail"]
PT = 72 / 25.4


def mk(mode="raise", **kw):
    return cg.build(cg.Params(power_zone_mode=mode, **kw))


# ---------- tiny readers for our own output files ----------

def dxf_entities(path):
    lines = Path(path).read_text().splitlines()
    pairs = [(int(lines[i].strip()), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]
    i = next(k for k, (c, v) in enumerate(pairs) if c == 2 and v == "ENTITIES")
    ents, cur = [], None
    for c, v in pairs[i + 1:]:
        if c == 0 and v == "ENDSEC":
            break
        if c == 0:
            cur = {"type": v, "g": {}}
            ents.append(cur)
        else:
            cur["g"].setdefault(c, []).append(v)
    out = []
    for e in ents:
        g = e["g"]
        d = {"type": e["type"], "layer": g[8][0]}
        if e["type"] == "LINE":
            d["p"] = [(float(g[10][0]), float(g[20][0])), (float(g[11][0]), float(g[21][0]))]
        elif e["type"] == "CIRCLE":
            d["c"] = (float(g[10][0]), float(g[20][0]))
            d["r"] = float(g[40][0])
        elif e["type"] == "TEXT":
            d["text"] = g[1][0]
        out.append(d)
    return out


def pdf_pages(path):
    raw = Path(path).read_bytes().decode("latin-1")
    boxes = [tuple(float(v) for v in m) for m in
             re.findall(r"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", raw)]
    streams = re.findall(r"stream\n(.*?)\nendstream", raw, re.S)
    return raw, boxes, streams


def rulers(stream):
    out = []
    for m in re.finditer(r"% RULER-100MM\n([\d.\-]+) ([\d.\-]+) m ([\d.\-]+) ([\d.\-]+) l", stream):
        x0, y0, x1, y1 = (float(v) for v in m.groups())
        out.append(math.hypot(x1 - x0, y1 - y0))
    return out


# ---------- tests ----------

@pytest.mark.parametrize("mode", MODES)
def test_pdf_is_1to1(mode, tmp_path):
    c = mk(mode)
    p = tmp_path / "t.pdf"
    info = co.write_template_pdf(c, p)
    raw, boxes, streams = pdf_pages(p)
    assert raw.startswith("%PDF-1.")
    assert len(boxes) == info["sheets"] == 1
    w_mm, h_mm = info["page_mm"]
    assert boxes[0] == pytest.approx((w_mm * PT, h_mm * PT), abs=0.01)
    assert (w_mm, h_mm) == (297.0, 210.0)
    rs = rulers(streams[0])
    assert len(rs) == 1 and rs[0] == pytest.approx(100 * PT, abs=0.005)
    assert "PRINT AT 100%" in raw
    assert "COUNTERSINK" in raw and "MIRROR" in raw
    assert all(ord(ch) < 128 for ch in raw)       # ruling M9: Latin text only


@pytest.mark.parametrize("mode", MODES)
def test_dxf_matches_geometry(mode, tmp_path):
    c = mk(mode)
    p = tmp_path / "cheek.dxf"
    co.write_dxf(c, p)
    text = p.read_text()
    assert "AC1009" in text
    ents = dxf_entities(p)
    assert {e["type"] for e in ents} == {"LINE", "CIRCLE"}
    layers = {e["layer"] for e in ents}
    assert {"CHEEK", "HOLES_M4", "HOLES_SCREW", "CSK"} <= layers
    holes = [e for e in ents if e["type"] == "CIRCLE" and e["layer"] in ("HOLES_M4", "HOLES_SCREW")]
    assert len(holes) == len(c.cheek_holes)
    for e in holes:
        want = 5.5 if e["layer"] == "HOLES_M4" else 4.5
        assert 2 * e["r"] == pytest.approx(want, abs=1e-6)
    csk = [e for e in ents if e["layer"] == "CSK"]
    # M15: only the wood-screw holes are countersunk; rail M4 holes are plain clearance holes
    assert len(csk) == sum(1 for h in c.cheek_holes if h[3] == "screw")
    assert sorted(round(2 * e["r"], 3) for e in csk if True)[-1] >= c.params.screw_csk_d - 1e-6
    pts = [q for e in ents if e["layer"] == "CHEEK" for q in e["p"]]
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    cx, cy = [q[0] for q in c.cheek], [q[1] for q in c.cheek]
    assert min(xs) == pytest.approx(min(cx), abs=0.01) and max(xs) == pytest.approx(max(cx), abs=0.01)
    assert min(ys) == pytest.approx(min(cy), abs=0.01) and max(ys) == pytest.approx(max(cy), abs=0.01)
    assert sum(1 for e in ents if e["layer"] == "CHEEK") == len(c.cheek)


@pytest.mark.parametrize("mode", MODES)
def test_template_fits_a4(mode, tmp_path):
    c = mk(mode)
    xs = [q[0] for q in c.cheek]
    ys = [q[1] for q in c.cheek]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    # branch 1: the real cheek fits one A4 landscape sheet with >= 10 mm margins
    assert w <= 297 - 20 and h <= 210 - 20
    info = co.write_template_pdf(c, tmp_path / "a4.pdf")
    assert info["mode"] == "single" and info["sheets"] == 1
    for (x0, y0, x1, y1) in info["bbox_mm"]:
        assert x0 >= 10 - 1e-6 and y0 >= 10 - 1e-6
        assert x1 <= 297 - 10 + 1e-6 and y1 <= 210 - 10 + 1e-6
    # branch 2: a page too small for the cheek -> tiles with alignment marks
    info2 = co.write_template_pdf(c, tmp_path / "tiles.pdf", page=(210.0, 148.0))
    assert info2["mode"] == "tiles" and info2["sheets"] >= 2
    raw, boxes, streams = pdf_pages(tmp_path / "tiles.pdf")
    assert len(boxes) == info2["sheets"] + 1      # notes page + tiles
    assert all(b == pytest.approx((210 * PT, 148 * PT), abs=0.01) for b in boxes)
    assert raw.count("% ALIGN-MARK") >= 2 * info2["sheets"]
    assert "TILE 1/" in raw and "OVERLAP" in raw
    for (x0, y0, x1, y1) in info2["bbox_mm"]:
        assert x0 >= 10 - 1e-6 and y0 >= 10 - 1e-6
        assert x1 <= 210 - 10 + 1e-6 and y1 <= 148 - 10 + 1e-6
    # tiles cover the whole cheek with the overlap
    cover = sorted(info2["tile_x_ranges"])
    assert cover[0][0] <= min(xs) + 1e-6 and cover[-1][1] >= max(xs) - 1e-6
    for a, b in zip(cover, cover[1:]):
        assert a[1] - b[0] >= 10 - 1e-6
    assert len(rulers(streams[0])) == 1


@pytest.mark.parametrize("mode", MODES)
def test_cutting_list(mode, tmp_path):
    c = mk(mode)
    p = tmp_path / "cutting.md"
    co.write_cutting_md(c, p)
    t = p.read_text()
    for name in ("floor", "back", "plank", "cheek"):
        assert name in t.lower()
    w_cut = c.inner_w + 1.0                          # M18: nominal + 1 mm
    for part in c.parts:
        row = next(l for l in t.splitlines() if l.startswith("|") and f"| {part['name']} |" in l)
        assert f"{w_cut:.2f}" in row, row
        assert f"{part['w']:.2f}" in row            # nominal quoted next to the cut size
    plank = next(q for q in c.parts if q["name"] == "plank")
    t_ = c.params.ply_t
    assert f"{plank['h']:.2f}" in t and f"{plank['h'] - t_ * math.tan(math.radians(20)):.2f}" in t
    assert "2440" in t and "1220" in t and "3.0" in t
    assert "1:1" in t or "100%" in t
    assert "cheek-template.pdf" in t and "cheek.dxf" in t
    for tag in ("cheek_L", "cheek_R"):
        assert tag in t                             # sheet layout rows
    assert "без масштабирования" in t
    xs = [x for x, _ in c.cheek]
    ys = [y for _, y in c.cheek]
    blank = f"{max(xs) - min(xs) + 3:.2f} x {max(ys) - min(ys) + 3:.2f}"      # M5: bbox + 3 mm
    for tag in ("cheek_L", "cheek_R"):
        assert blank in next(l for l in t.splitlines() if l.startswith(f"| {tag} |"))
    assert "ШИРЕ" in t and "БЕЗ зенковки" in t and "дома" in t


def _bars(tmp_path, mode="raise"):
    c = mk(mode)
    d = tmp_path / "bars.dxf"
    co.write_bars_dxf(c, d)
    return c, dxf_entities(d)


@pytest.mark.parametrize("mode", MODES)
def test_bars_drawing(mode, tmp_path):
    c, ents = _bars(tmp_path, mode)
    assert {e["type"] for e in ents} <= {"LINE", "CIRCLE", "TEXT"}
    circles = [e for e in ents if e["type"] == "CIRCLE"]
    layers = {b["name"]: l for b, l in zip(c.bars, ("BAR_1U_BOTTOM", "BAR_MID", "BAR_3U_TOP"))}
    for b in c.bars:
        lay = layers[b["name"]]
        mine = [e for e in circles if e["layer"] == lay]
        m4 = [e for e in mine if abs(2 * e["r"] - 3.3) < 1e-6]
        m3 = [e for e in mine if abs(2 * e["r"] - 2.5) < 1e-6]
        assert len(m4) == 2
        assert len(m3) == len(b["m3_tap_cols_x"]) * len(b["m3_tap_axes"])
        assert len(mine) == len(m4) + len(m3)
        top = [q for e in ents if e["type"] == "LINE" and e["layer"] == lay + "_TOP" for q in e["p"]]
        x_left, x_right = min(q[0] for q in top), max(q[0] for q in top)
        assert x_right - x_left == pytest.approx(528.3, abs=0.01)
        xs_m3 = sorted({round(e["c"][0], 3) for e in m3})
        if not b["m3_tap_axes"]:
            assert m3 == []                          # 1U-bottom: only the two M4 end holes
            continue
        assert [round(x - x_left, 3) for x in xs_m3] == pytest.approx(b["m3_tap_cols_x"], abs=0.002)
        assert len({round(e["c"][1], 3) for e in m3}) == len(b["m3_tap_axes"])
    assert len(circles) == sum(len(b["m3_tap_cols_x"]) * len(b["m3_tap_axes"]) + 2 for b in c.bars)
    assert sum(1 for b in c.bars for _ in b["m3_tap_axes"]) == 2
    texts = [e["text"] for e in ents if e["type"] == "TEXT"]
    # NOT MACHINED labelled construction lines for the two 1U axes, with the planned home columns
    assert sum(t.startswith("NOT MACHINED: tap at home after the 1U panel spec") for t in texts) == 2
    assert sum("planned x = 10.18, 139.65, 269.12, 287.02, 414.02, 431.82, 518.04" in t for t in texts) == 2
    # the planned home-tapped holes are crosses on a _HOME layer (no circles: nothing to drill)
    for name in ("BAR_1U_BOTTOM", "BAR_MID"):
        home = [e for e in ents if e["type"] == "LINE" and e["layer"] == name + "_HOME"]
        assert len(home) == 14                        # 7 crosses x 2 lines
        assert not [e for e in circles if e["layer"] == name + "_HOME"]
    assert not [e for e in ents if e["layer"] == "BAR_3U_TOP_HOME"]
    assert any("thread >= 5 mm full from the TOP face, drill 8 mm deep" in t for t in texts)
    assert any("thread 4 mm full, tap drill 3.3 x 5 mm deep" in t and "axis 4 mm below the top face" in t
               for t in texts)
    # PDF 1:1 with a 100 mm ruler, page = content size, text Latin only
    pdf = tmp_path / "bars.pdf"
    info = co.write_bars_pdf(c, pdf)
    raw, boxes, streams = pdf_pages(pdf)
    w_mm, h_mm = info["page_mm"]
    assert boxes[0] == pytest.approx((w_mm * PT, h_mm * PT), abs=0.01)
    assert w_mm > 528.3
    rs = rulers(streams[0])
    assert len(rs) == 1 and rs[0] == pytest.approx(100 * PT, abs=0.005)
    assert "528.3" in raw and "M4" in raw and "M3" in raw
    assert all(ord(ch) < 128 for ch in raw)


def test_parts_pdf(tmp_path):
    for mode in MODES:
        c = mk(mode)
        p = tmp_path / f"parts-{mode}.pdf"
        info = co.write_parts_pdf(c, p)
        raw, boxes, streams = pdf_pages(p)
        assert len(boxes) == 3 and info["sheets"] == 3
        for s in streams:
            assert len(rulers(s)) == 1
        for needle in ("FLOOR", "BACK WALL", "FRONT PLANK", "SCALE 1:2", "528.72", "529.72"):
            assert needle in raw
        assert "527.72" not in raw          # M18: parts are ordered +1 mm, never 1 mm short
        assert all(ord(ch) < 128 for ch in raw)


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed: cadquery is only reachable via uv")
@pytest.mark.parametrize("mode", MODES)
def test_step(mode, tmp_path):
    c = mk(mode)
    gj = tmp_path / "geometry.json"
    cg.write_geometry(c, gj)
    out = tmp_path / "case.step"
    cmd = ["uv", "run", "--offline", "--with", "cadquery", "python",
           str(HERE.parent / "tools" / "case_step.py"), str(gj), str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-2000:]
    assert out.exists() and out.stat().st_size < 5_000_000
    chk = (
        "import cadquery as cq, json, sys\n"
        f"s = cq.importers.importStep({str(out)!r})\n"
        "bb = s.val().BoundingBox()\n"
        "vol = sum(v.Volume() for v in s.solids().vals())\n"
        "print(json.dumps([bb.xmin, bb.xmax, bb.ymin, bb.ymax, bb.zmin, bb.zmax, vol, len(s.solids().vals())]))\n"
    )
    r2 = subprocess.run(["uv", "run", "--offline", "--with", "cadquery", "python", "-c", chk],
                        capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r2.returncode == 0, r2.stderr[-2000:]
    x0, x1, y0, y1, z0, z1, vol, n = json.loads(r2.stdout.strip().splitlines()[-1])
    dm = json.loads(gj.read_text())["dimensions_mm"]
    assert z1 - z0 == pytest.approx(dm["outer_width"], abs=0.05)
    assert x1 - x0 == pytest.approx(dm["cheek_depth"], abs=0.05)
    assert y1 - y0 == pytest.approx(dm["cheek_back_height"], abs=0.05)
    assert vol > 0 and n == 5                      # 2 cheeks, floor, back wall, plank; no bars
    # volume sanity: hole-free upper bound of the five plywood parts
    t = c.params.ply_t
    import shapely.geometry as sg
    cheek_a = sg.Polygon(c.cheek).area * t * 2
    upper = cheek_a + sum(q["w"] * q["h"] * t for q in c.parts)
    assert 0.9 * upper < vol <= upper + 1.0


def test_geometry_json_is_current():
    """out/geometry.json (input of case_step.py) must equal a fresh build from its own params."""
    doc = json.loads((HERE.parent / "out" / "geometry.json").read_text())
    prm = dict(doc["params"])
    prm.pop("jack")
    for k in ("power_zone", "m3_axes", "m3_tap", "panels_1u", "panel_1u", "panel_3u"):
        prm[k] = tuple(tuple(v) if isinstance(v, list) else v for v in prm[k]) if k in ("m3_axes", "m3_tap", "panels_1u") else tuple(prm[k])
    c = cg.build(cg.Params(**prm))
    for a, b in zip(doc["cheek"], c.cheek):
        assert a == pytest.approx(list(b), abs=1e-6)
    assert len(doc["cheek"]) == len(c.cheek)
    assert len(doc["cheek_holes"]) == len(c.cheek_holes)
    for a, b in zip(doc["cheek_holes"], c.cheek_holes):
        assert a[:3] == pytest.approx(list(b[:3]), abs=1e-6) and a[3] == b[3]
    for a, b in zip(doc["parts"], c.parts):
        assert a["name"] == b["name"]
        assert a["w"] == pytest.approx(b["w"], abs=1e-6) and a["h"] == pytest.approx(b["h"], abs=1e-6)
    assert len(doc["parts"]) == len(c.parts) and len(doc["bars"]) == len(c.bars)
    for a, b in zip(doc["bars"], c.bars):
        assert a["name"] == b["name"] and a["m3_cols_x"] == pytest.approx(b["m3_cols_x"], abs=1e-6)
        assert a["m4_cheek"] == pytest.approx(list(b["m4_cheek"]), abs=1e-6)
        assert a["m3_tap_axes"] == b["m3_tap_axes"]
        assert a["m3_axis_cols_x"] == [pytest.approx(r, abs=1e-6) for r in b["m3_axis_cols_x"]]
        assert a["m3_tap_cols_x"] == pytest.approx(b["m3_tap_cols_x"], abs=1e-6)
    for k in ("x", "y", "y_abs", "hole_d", "cb_d", "cb_depth", "remaining", "nut_depth", "nut_r"):
        assert doc["dc_jack"][k] == pytest.approx(c.dc_jack[k], abs=1e-6), k
    for k in ("w", "depth", "h", "x0", "x1", "u0", "v0"):
        assert doc["power_zone"][k] == pytest.approx(c.power_zone[k], abs=1e-6), k
    assert len(doc["power_zone"]["holes"]) == len(c.power_zone["holes"])
    for a, b in zip(doc["power_zone"]["holes"], c.power_zone["holes"]):
        assert a == pytest.approx(list(b), abs=1e-6)


def test_cutting_supersedes_and_assumed(tmp_path):
    c = mk()
    co.write_cutting_md(c, tmp_path / "c.md")
    t = (tmp_path / "c.md").read_text()
    assert "ЗАМЕНЯЕТ" in t and "sheet_layout" in t and "ДОПУЩЕНИЕ" in t and "```" not in t
    co.write_template_pdf(c, tmp_path / "t.pdf")
    raw = (tmp_path / "t.pdf").read_bytes().decode("latin-1")
    assert "NO countersink" in raw and "ASSEMBLY ORDER" in raw and "CHEEK BLANK" in raw
    assert ("DXF point \\(%.3f" % c.cheek[0][0]) in raw
    co.write_dxf(c, tmp_path / "c.dxf")
    assert "CENTER" not in (tmp_path / "c.dxf").read_text()
