"""Per part: datasheet drawing crops (top row) next to orthographic views of the written STEP
(bottom row, footprint drills overlaid in red on the top view)."""
import sys, os, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont
from render import render
from cqlib import read_pads

S = "/private/tmp/claude-501/-Users-ruslanmigirov-cozycactus-sh-101/a384957a-5749-4619-b9a1-ff7691a1e79b/scratchpad/models3d/"
R = S + "render/"
OUT = "/Users/ruslanmigirov/cozycactus/sh-101/mechanical/roland-copper/work/models3d/"
M = "/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/sh101_made/"
FP = "/Users/ruslanmigirov/cozycactus/sh-101/lib/footprints/sh-101.pretty/"
PDFTOPPM = "/opt/homebrew/bin/pdftoppm"

def crops_5e():
    """extra hi-res crops (Task 5e)"""
    subprocess.run([PDFTOPPM, "-r", "400", "-f", "1", "-l", "1", "-png", S + "ds/PTV09.pdf", R + "ptvhi1"], check=True)
    k = 400 / 110
    im = Image.open(R + "ptvhi1-1.png")
    im.crop((int(330 * k), int(765 * k), int(585 * k), int(955 * k))).save(R + "ptv_layout.png")
    im.crop((int(60 * k), int(665 * k), int(305 * k), int(1135 * k))).save(R + "ptv_order.png")
    im = Image.open(R + "ptvhi-2.png")
    im.crop((int(60 * k), int(880 * k), int(320 * k), int(1118 * k))).save(R + "ptv_F.png")
    im.crop((int(330 * k), int(300 * k), int(590 * k), int(790 * k))).save(R + "ptv_a4.png")
    im = Image.open(R + "ck544hi-544.png")
    im.crop((int(140 * k), int(490 * k), int(600 * k), int(640 * k))).save(R + "ck_ms3.png")


def label(img, text):
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 28)
    except Exception:
        f = ImageFont.load_default()
    d.rectangle((0, 0, img.width, 40), fill="white")
    d.text((8, 4), text, fill="black", font=f)
    return img


def compose(name, ds_crops, step, fp, views, title, H=900):
    tmp = S + "out/views_%s.png" % name
    render(M + step, tmp, pads=read_pads(FP + fp), views=views, suptitle=title)
    tiles = []
    for path, cap in ds_crops:
        im = Image.open(path).convert("RGB")
        im = im.resize((int(im.width * H / im.height), H), Image.LANCZOS)
        canvas = Image.new("RGB", (im.width, H + 44), "white")
        canvas.paste(im, (0, 44))
        tiles.append(label(canvas, cap))
    top_w = sum(t.width for t in tiles) + 20 * (len(tiles) - 1)
    top = Image.new("RGB", (top_w, H + 44), "white")
    x = 0
    for t in tiles:
        top.paste(t, (x, 0)); x += t.width + 20
    v = Image.open(tmp).convert("RGB")
    W = max(top.width, v.width)
    if top.width > W: pass
    v = v.resize((W, int(v.height * W / v.width)), Image.LANCZOS)
    if top.width < W:
        t2 = Image.new("RGB", (W, top.height), "white"); t2.paste(top, ((W - top.width) // 2, 0)); top = t2
    vv = Image.new("RGB", (W, v.height + 44), "white"); vv.paste(v, (0, 44))
    label(vv, "STEP %s read back from disk: orthographic views (KiCad frame, mm); red = footprint %s drills" % (step, fp.replace(".kicad_mod", "")))
    full = Image.new("RGB", (W, top.height + vv.height + 10), "white")
    full.paste(top, (0, 0)); full.paste(vv, (0, top.height + 10))
    if full.width > 2600:
        full = full.resize((2600, int(full.height * 2600 / full.width)), Image.LANCZOS)
    out = OUT + name + ".png"
    full.save(out, optimize=True)
    print(out, full.size, os.path.getsize(out))


V4 = ("top (from +z)", "front (from -y)", "side (from +x)", "bottom (from -z)")
V3 = ("top (from +z)", "front (from -y)", "side (from +x)")


def task5f():
    """Task 5f: actuator 03 / 02 C&K models and the 25 mm PTV09 (usage: compose.py 5f)."""
    act = R + "ck_act03.png"
    if not os.path.exists(act):
        im = Image.open(R + "ck543hi-543.png")
        k = 400 / 72
        im.crop((int(45 * k), int(395 * k), int(560 * k), int(520 * k))).save(act)
    compose("L203031MS02Q", [(act, "C&K L series p.I-20 (pdf p.543): actuator 03 = .375 (9,53) high"),
                             (R + "ck_ms3.png", "p.I-21 (pdf p.544): MS, 3 position models"),
                             (R + "ck_term02.png", "p.I-23 (pdf p.546): termination 02")],
            "L203031MS02Q.step", "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T.kicad_mod", V4,
            "L203031MS02Q model (actuator 03 in the middle position)")
    compose("L102021MS02Q", [(act, "C&K L series p.I-20 (pdf p.543): actuator 02 = .335 (8,51) high"),
                             (R + "ck_ms2.png", "p.I-21 (pdf p.544): MS, 2 position models"),
                             (R + "ck_term02.png", "p.I-23 (pdf p.546): termination 02")],
            "L102021MS02Q.step", "SW_Slide_CK_L102011MS02Q_SPDT.kicad_mod", V4,
            "L102021MS02Q model (actuator 02 thrown to the pad-1 end)")
    compose("PTV09A-4025F-B104", [(R + "ptv_a4.png", "Bourns PTV09 p.2: PTV09A-4 (rear mount, bushingless)"),
                                  (R + "ptv_F.png", "p.2: F-type shaft (L=25 -> F=12)"),
                                  (R + "ptv_layout.png", "p.1: PCB layout (horizontal/rear mount)")],
            "PTV09A-4025F-B104.step", "Potentiometer_Bourns_PTV09A-4_Single_RearMount.kicad_mod", V3,
            "PTV09A-4025F-B104 model (Bourns PTV09A-4225F STEP, tip set to the nominal L=25, F=12)")


def task5e():
    crops_5e()
    compose("KC34A30.001NPS", [(R + "kc34cfg-rot.png", "E-Switch drawing G510460 rev C (KC34A30.001NPS configured drawing), page rotated")],
            "KC34A30.001NPS.step", "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap.kicad_mod",
            ("top (from +z)", "front (from -y)", "side (from +x)", "rear (from -z, y up, as datasheet rear view)"),
            "KC34A30.001NPS model: top = front (shaft) view; rear view drawn like the datasheet terminal view")
    compose("L203011MS02Q", [(R + "ck_ms3.png", "C&K L series p.I-21 (LCSC C2817536 pdf p.544): MS, 3 position models"),
                             (R + "ck_term02.png", "p.I-23 (pdf p.546): termination 02 PC thru-hole")],
            "L203011MS02Q.step", "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T.kicad_mod", V4, "L203011MS02Q model (actuator in the middle position)")
    compose("L102011MS02Q", [(R + "ck_ms2.png", "C&K L series p.I-21 (pdf p.544): MS, 2 position models"),
                             (R + "ck_term02.png", "p.I-23 (pdf p.546): termination 02 PC thru-hole")],
            "L102011MS02Q.step", "SW_Slide_CK_L102011MS02Q_SPDT.kicad_mod", V4, "L102011MS02Q model (actuator thrown to the pad-1 end)")
    compose("PTV09A-4020F-B104", [(R + "ptv_a4.png", "Bourns PTV09 p.2: PTV09A-4 (rear mount, bushingless)"),
                                  (R + "ptv_F.png", "p.2: F-type shaft (L=20 -> F=7)"),
                                  (R + "ptv_layout.png", "p.1: PCB layout (horizontal/rear mount)")],
            "PTV09A-4020F-B104.step", "Potentiometer_Bourns_PTV09A-4_Single_RearMount.kicad_mod", V3,
            "PTV09A-4020F-B104 model (Bourns PTV09A-4225F STEP, shaft cut to L=20, F=7)")
    compose("PTA3043-2015DP", [(R + "pta_dp.png", "Bourns PTA p.1: DP metal lever (L=15 -> H=10)"),
                               (R + "pta_dims.png", "p.2: PTAxx43 dimensions (PTA3043: A=45, C=32.8, D=35.2, E=43.5, travel 30)")],
            "PTA3043-2015DP.step", "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5.kicad_mod", V3,
            "PTA3043-2015DP model (Bourns PTA3043 STEP, CP 10 mm lever replaced by DP 15 mm metal lever)")


if __name__ == "__main__":
    task5f() if sys.argv[1:] == ["5f"] else task5e()
