#!/usr/bin/env python3
"""Build sh101-power/sh101-power.kicad_pcb.

Runs under KiCad's Python (pcbnew). Two stages, with the router between them:

    KIPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
    $KIPY mechanical/power/tools/build_power_pcb.py place      # writes work/pads.json
    mechanical/roland-copper/.venv/bin/python mechanical/power/tools/route_power_pcb.py
    $KIPY mechanical/power/tools/build_power_pcb.py finish     # adds tracks, pour, silk, saves

Coordinates in this file are mm from the board's rear-left corner (KiCad y grows towards the front of
the case). The rear edge (y = 0) lies against the back wall under the cable pass.
"""
import json
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET

import pcbnew

ROOT = pathlib.Path(__file__).resolve().parents[3]
PROJECT = ROOT / "sh101-power"
PCB = PROJECT / "sh101-power.kicad_pcb"
SCH = PROJECT / "sh101-power.kicad_sch"
WORK = ROOT / "mechanical/power/work"
PADS_JSON = WORK / "pads.json"
ROUTES_JSON = WORK / "routes.json"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
STOCK = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
LOCAL = ROOT / "lib/footprints/sh-101.pretty"

ORIGIN = (60.0, 60.0)  # page position of the rear-left board corner
W, H = 120.0, 80.0
HOLES = [("H1", 6.0, 6.0), ("H2", 114.0, 6.0), ("H3", 6.0, 74.0), ("H4", 114.0, 74.0)]

# Ground pour on B.Cu: module half and regulator half joined by one neck.
SLOT = (52.5, 55.5)
NECK = (10.0, 14.0)

# ref: (x, y, rotation) - pin 1 at (x, y), rotation in degrees counter-clockwise on screen
PLACEMENT = {
    # Connectors on the rear edge, under the cable pass
    "J_12V1": (13.0, 3.5, 90),
    "J_POWER1": (23.0, 3.5, 90),
    "J_RAW1": (70.0, 3.5, 270),
    "J_OP1": (76.5, 3.5, 270),
    "J_9V1": (101.5, 3.5, 270),
    # Input
    "F_IN1": (13.0, 11.0, 0),
    "D_REV1": (30.0, 14.5, 180),
    "C_IN1": (36.0, 11.0, 0),
    # Modules
    "M2": (12.0, 30.0, 90),
    "M1": (26.0, 30.0, 90),
    # Input fuses of the modules (Murata MEE1 p. 7), pin 1 to +12S at the top, pin 2 straight down to +Vin
    "F_M2": (14.0, 17.46, 270),
    "F_M1": (36.0, 17.46, 270),
    "C_12S1": (21.5, 34.0, 0),
    "R_PRE1": (6.5, 38.5, 0),
    # LC
    "L_M1": (14.0, 46.0, 0),
    "L_P1": (40.0, 30.0, 0),
    "C_LCP1": (47.5, 38.0, 0),
    # Raw - strip (C_LCM1 is the TPS7A3001 input capacitor: on the regulator half, next to IN, EN and GND)
    "C_LCM1": (57.6, 28.9, 90),
    "U_RAWM1": (60.0, 24.5, 180),
    "D_TVSM1": (59.5, 9.5, 0),
    "D_SM1": (58.5, 14.0, 0),
    "R_TPSBOT1": (64.34, 19.5, 0),
    "R_TPSTOP1": (74.5, 24.5, 180),
    "C_TPSO1": (65.6, 28.8, 90),
    "F_RAWM1": (77.5, 22.0, 90),
    "C_NR1": (56.05, 23.3, 90),
    # Raw + strip
    "U_RAWP1": (87.0, 30.0, 180),
    "F_RAWP1": (84.46, 25.5, 90),
    "R_RAWTOP1": (87.5, 26.5, 0),
    "R_RAWFIX1": (91.0, 38.0, 0),
    "RV_RAW1": (107.5, 38.0, 0),
    "D_TVSP1": (81.0, 9.5, 0),
    "D_SP1": (81.0, 14.5, 0),
    # +9 V strip
    "U_9": (108.0, 22.0, 180),
    "F_9": (102.92, 13.0, 270),
    "C_9": (107.5, 18.0, 0),
    "C_9IN1": (98.2, 22.0, 180),  # input capacitor at U_9 pin 3 (102.92, 22); pad 1 east
    "D_TVS9": (106.5, 9.5, 0),
    "D_S9": (106.5, 14.0, 0),
    "R_9TOP1": (100.0, 28.0, 0),
    "R_9BOT1": (110.16, 32.0, 180),
}

# Vias joining SMD ground pads to the B.Cu pour: board x, y
GND_VIAS = [
    (57.5, 11.3), (85.0, 9.5), (108.5, 11.3), (60.0, 24.0), (60.0, 25.0),
    (59.5, 30.46), (56.05, 21.4), (63.7, 30.36), (111.2, 18.0), (25.2, 34.0), (51.2, 38.0), (95.9, 22.0),
]
VIA_DIA, VIA_DRILL = 0.6, 0.3


def mm(value):
    return pcbnew.FromMM(float(value))


def vec(x, y):
    return pcbnew.VECTOR2I(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))


def to_board(point):
    return pcbnew.ToMM(point.x) - ORIGIN[0], pcbnew.ToMM(point.y) - ORIGIN[1]


def export_netlist():
    out = WORK / "net.xml"
    subprocess.run(
        [KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(SCH)],
        check=True, capture_output=True, text=True,
    )
    root = ET.parse(out).getroot()
    comps = {}
    for comp in root.find("components"):
        fields = {f.get("name"): (f.text or "") for f in comp.findall("fields/field")}
        comps[comp.get("ref")] = {
            "value": comp.findtext("value") or "",
            "footprint": comp.findtext("footprint") or "",
            "uuid": comp.findtext("tstamps").strip(),
            "fields": fields,
            "pins": {},
        }
    for net in root.find("nets"):
        name = net.get("name")
        for node in net.findall("node"):
            comps[node.get("ref")]["pins"][node.get("pin")] = name
    return comps


def load_footprint(lib_id):
    lib, name = lib_id.split(":", 1)
    directory = LOCAL if lib == "sh-101" else STOCK / f"{lib}.pretty"
    fp = pcbnew.FootprintLoad(str(directory), name)
    if fp is None:
        raise RuntimeError(f"footprint not found: {lib_id}")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def new_board():
    if PCB.exists():
        PCB.unlink()
    return pcbnew.NewBoard(str(PCB))


def add_outline(board):
    rect = pcbnew.PCB_SHAPE(board)
    rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetStart(vec(0, 0))
    rect.SetEnd(vec(W, H))
    rect.SetLayer(pcbnew.Edge_Cuts)
    rect.SetWidth(mm(0.05))
    board.Add(rect)


def add_holes(board):
    for ref, x, y in HOLES:
        fp = load_footprint("MountingHole:MountingHole_3.2mm_M3")
        fp.SetReference(ref)
        fp.SetValue("MountingHole_M3")
        fp.SetPosition(vec(x, y))
        fp.SetBoardOnly(True)
        fp.SetExcludedFromBOM(True)
        fp.SetExcludedFromPosFiles(True)
        board.Add(fp)


def place(board, comps):
    nets = {}

    def net_item(name):
        if name not in nets:
            nets[name] = pcbnew.NETINFO_ITEM(board, name)
            board.Add(nets[name])
        return nets[name]

    for ref, comp in sorted(comps.items()):
        x, y, rot = PLACEMENT[ref]
        fp = load_footprint(comp["footprint"])
        fp.SetReference(ref)
        fp.SetValue(comp["value"])
        fp.SetPosition(vec(x, y))
        fp.SetOrientationDegrees(rot)
        fp.SetPath(pcbnew.KIID_PATH("/" + comp["uuid"]))
        fp.SetSheetname("Root")
        fp.SetSheetfile(SCH.name)
        board.Add(fp)
        for name in ("MPN",):
            if comp["fields"].get(name):
                field = pcbnew.PCB_FIELD(fp, pcbnew.FIELD_T_USER, name)
                field.SetText(comp["fields"][name])
                field.SetVisible(False)
                field.SetLayer(pcbnew.F_Fab)
                field.SetPosition(fp.GetPosition())
                fp.Add(field)
        for pad in fp.Pads():
            if pad.GetNumber() in comp["pins"]:
                pad.SetNet(net_item(comp["pins"][pad.GetNumber()]))
    return nets


def dump_pads(board):
    """Pad and courtyard geometry for the router and the silk placer."""
    pads = []
    courts = {}
    for fp in board.Footprints():
        ref = fp.GetReference()
        box = fp.GetCourtyard(pcbnew.F_CrtYd).BBox()
        tl = to_board(pcbnew.VECTOR2I(box.GetX(), box.GetY()))
        br = to_board(pcbnew.VECTOR2I(box.GetRight(), box.GetBottom()))
        courts[ref] = [tl[0], tl[1], br[0], br[1]]
        for pad in fp.Pads():
            px, py = to_board(pad.GetPosition())
            size = pad.GetSize(pcbnew.F_Cu)
            sx, sy = pcbnew.ToMM(size.x), pcbnew.ToMM(size.y)
            if abs(pad.GetOrientationDegrees()) % 180 == 90:
                sx, sy = sy, sx
            shape = pad.GetShape(pcbnew.F_Cu)
            drill = pcbnew.ToMM(pad.GetDrillSize().x)
            pads.append({
                "ref": ref,
                "number": pad.GetNumber(),
                "x": round(px, 4),
                "y": round(py, 4),
                "sx": round(sx, 4),
                "sy": round(sy, 4),
                "round": bool(shape == pcbnew.PAD_SHAPE_CIRCLE),
                "drill": round(drill, 4),
                "smd": bool(pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD),
                "net": pad.GetNetname(),
                "npth": bool(pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH),
            })
    return {"pads": pads, "courtyards": courts, "width": W, "height": H,
            "slot": SLOT, "neck": NECK, "gnd_vias": GND_VIAS, "via": [VIA_DIA, VIA_DRILL]}


def stage_place():
    WORK.mkdir(parents=True, exist_ok=True)
    comps = export_netlist()
    board = new_board()
    add_outline(board)
    add_holes(board)
    place(board, comps)
    PADS_JSON.write_text(json.dumps(dump_pads(board), indent=1))
    pcbnew.SaveBoard(str(PCB), board)
    print("placed", len(comps), "parts")


def add_track(board, net, layer, a, b, width):
    track = pcbnew.PCB_TRACK(board)
    track.SetStart(vec(*a))
    track.SetEnd(vec(*b))
    track.SetWidth(mm(width))
    track.SetLayer(layer)
    track.SetNet(net)
    board.Add(track)


def add_via(board, net, x, y, dia=VIA_DIA, drill=VIA_DRILL):
    via = pcbnew.PCB_VIA(board)
    via.SetPosition(vec(x, y))
    via.SetDrill(mm(drill))
    via.SetWidth(mm(dia))
    via.SetNet(net)
    board.Add(via)


def add_gnd_pour(board, net):
    x0, x1 = SLOT
    n0, n1 = NECK
    e = 0.3
    outline = [
        (e, e), (x0, e), (x0, n0), (x1, n0), (x1, e), (W - e, e),
        (W - e, H - e), (x1, H - e), (x1, n1), (x0, n1), (x0, H - e), (e, H - e),
    ]
    zone = pcbnew.ZONE(board)
    zone.SetLayer(pcbnew.B_Cu)
    zone.SetNet(net)
    zone.SetMinThickness(mm(0.3))
    zone.SetLocalClearance(mm(0.4))
    zone.SetThermalReliefGap(mm(0.5))
    zone.SetThermalReliefSpokeWidth(mm(0.5))
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    zone.SetIsFilled(False)
    poly = zone.Outline()
    poly.NewOutline()
    for x, y in outline:
        poly.Append(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))
    zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(zone)
    return zone


TEXT_H = 1.0  # JLCPCB minimum, panels/fab.md
TEXT_T = 0.15
CHAR_W = 0.98  # stroke font advance per character at TEXT_H, measured on the 0.8 mm first pass x 1.25

# Silkscreen signal names by connector pin, read at the header side facing the cable
PIN_LABELS = {
    "J_12V1": {"1": "VIN", "2": "GND"},
    "J_POWER1": {"1": "P12", "2": "12S"},
    "J_RAW1": {"1": "RAW+", "2": "RAW-", "3": "GND"},
    "J_OP1": {"1": "RAW+", "2": "RAW-"},
    "J_9V1": {"1": "+9V", "2": "NC"},
}
LABEL_START_Y = 5.7  # first text row below the header courtyard, rotated text runs +y


def text_box(x, y, text):
    w = max(1, len(text)) * CHAR_W
    h = TEXT_H * 1.7
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def boxes_overlap(a, b, margin=0.0):
    return not (a[2] + margin <= b[0] or b[2] + margin <= a[0] or a[3] + margin <= b[1] or b[3] + margin <= a[1])


def add_pin_labels(board, data):
    """Vertical signal names under each connector pin; returns their boxes so references avoid them."""
    boxes = []
    pads = {(p["ref"], p["number"]): p for p in data["pads"]}
    for ref, labels in PIN_LABELS.items():
        for number, name in labels.items():
            pad = pads[(ref, number)]
            length = len(name) * CHAR_W
            cy = LABEL_START_Y + length / 2
            text = pcbnew.PCB_TEXT(board)
            text.SetText(name)
            text.SetLayer(pcbnew.F_SilkS)
            text.SetPosition(vec(pad["x"], cy))
            text.SetTextSize(pcbnew.VECTOR2I(mm(TEXT_H), mm(TEXT_H)))
            text.SetTextThickness(mm(TEXT_T))
            text.SetTextAngleDegrees(90)
            board.Add(text)
            half = TEXT_H * 1.7 / 2
            boxes.append((pad["x"] - half, cy - length / 2, pad["x"] + half, cy + length / 2))
    return boxes


def place_refs(board, data, taken):
    """Each reference outside the parts' pads, other parts' bodies and other references."""
    pads = data["pads"]
    courts = data["courtyards"]
    order = sorted(board.Footprints(), key=lambda f: f.GetReference())
    for fp in order:
        ref = fp.GetReference()
        if ref.startswith("H"):
            fp.Reference().SetVisible(False)
            fp.Value().SetVisible(False)
            continue
        cx0, cy0, cx1, cy1 = courts[ref]
        mx, my = (cx0 + cx1) / 2, (cy0 + cy1) / 2
        best = None
        bw = len(ref) * CHAR_W / 2 + 0.25
        bh = TEXT_H * 1.7 / 2 + 0.25
        candidates = []
        for off in [k * 0.25 for k in range(0, 33)]:
            for dx in (-off, off, 0):
                candidates.extend([(mx + dx, cy0 - bh - 0.05), (mx + dx, cy1 + bh + 0.05)])
            for dy in (-off, off, 0):
                candidates.extend([(cx0 - bw - 0.05, my + dy), (cx1 + bw + 0.05, my + dy)])
        for cx, cy in candidates:
            box = text_box(cx, cy, ref)
            if box[0] < 0.7 or box[1] < 0.7 or box[2] > W - 0.7 or box[3] > H - 0.7:
                continue
            if any(boxes_overlap(box, t, 0.3) for t in taken):
                continue
            if any(
                boxes_overlap(box, (p["x"] - p["sx"] / 2, p["y"] - p["sy"] / 2, p["x"] + p["sx"] / 2, p["y"] + p["sy"] / 2), 0.25)
                for p in pads
            ):
                continue
            if any(boxes_overlap(box, c, 0.1) for r, c in courts.items() if r != ref):
                continue
            best = (cx, cy, box)
            break
        if best is None:
            print("no room for reference", ref)
            continue
        taken.append(best[2])
        text = fp.Reference()
        text.SetTextSize(pcbnew.VECTOR2I(mm(TEXT_H), mm(TEXT_H)))
        text.SetTextThickness(mm(TEXT_T))
        text.SetPosition(vec(best[0], best[1]))
        text.SetTextAngleDegrees(0)


def stage_finish():
    board = pcbnew.LoadBoard(str(PCB))
    data = json.loads(PADS_JSON.read_text())
    routes = json.loads(ROUTES_JSON.read_text())
    nets = board.GetNetsByName()

    def net_item(name):
        for pair in nets.items():
            if str(pair[0]) == name:
                return pair[1]
        raise KeyError(name)

    for seg in routes["segments"]:
        layer = pcbnew.F_Cu if seg["layer"] == "F" else pcbnew.B_Cu
        add_track(board, net_item(seg["net"]), layer, (seg["x0"], seg["y0"]), (seg["x1"], seg["y1"]), seg["width"])
    for via in routes["vias"]:
        add_via(board, net_item(via["net"]), via["x"], via["y"], via.get("dia", VIA_DIA), via.get("drill", VIA_DRILL))

    gnd = net_item("GND")
    zone = add_gnd_pour(board, gnd)
    place_refs(board, data, add_pin_labels(board, data))

    title = pcbnew.PCB_TEXT(board)
    title.SetText("SH-101 POWER REV A")
    title.SetLayer(pcbnew.F_SilkS)
    title.SetPosition(vec(85.0, 62.0))
    title.SetTextSize(pcbnew.VECTOR2I(mm(1.5), mm(1.5)))
    title.SetTextThickness(mm(0.2))
    board.Add(title)

    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    pcbnew.SaveBoard(str(PCB), board)
    print("finished:", len(routes["segments"]), "segments,", len(routes["vias"]), "vias, zone filled:", zone.IsFilled())


if __name__ == "__main__":
    if sys.argv[1:] == ["place"]:
        stage_place()
    elif sys.argv[1:] == ["finish"]:
        stage_finish()
    else:
        raise SystemExit(__doc__)
