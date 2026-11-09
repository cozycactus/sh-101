#!/usr/bin/env python3
"""Build sh101-io-1u/sh101-io-1u.kicad_pcb.

Runs under KiCad's Python (pcbnew), two stages with the router between them:

    KIPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
    $KIPY mechanical/power/tools/build_io_pcb.py place      # writes work/io-pads.json
    mechanical/roland-copper/.venv/bin/python mechanical/power/tools/route_io_pcb.py
    $KIPY mechanical/power/tools/build_io_pcb.py finish     # adds tracks, pour, silk, saves

Coordinates in PLACEMENT are panel mm: x from the panel's left edge, y from its top edge, seen from the front.
The board's F side faces the panel. Board frame = panel - panel_offset. Controls and jacks stand inside the window
between the case bars (panel y 7.6 to 30.05); below that the board carries tracks and low parts only.
"""
import json
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET

import pcbnew

ROOT = pathlib.Path(__file__).resolve().parents[3]
PROJECT = ROOT / "sh101-io-1u"
PCB = PROJECT / "sh101-io-1u.kicad_pcb"
SCH = PROJECT / "sh101-io-1u.kicad_sch"
PANEL_MAP = PROJECT / "panel_map.json"
WORK = ROOT / "mechanical/power/work"
PADS_JSON = WORK / "io-pads.json"
ROUTES_JSON = WORK / "io-routes.json"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
STOCK = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
LOCAL = ROOT / "lib/footprints/sh-101.pretty"

ORIGIN = (60.0, 60.0)  # page position of the board's top-left corner
PANEL_OFFSET = (6.0, 7.6)  # panel = board + offset
W = 268.0
H = 25.45  # 7.6..33.05 on the panel: 3 mm below the window keep long tracks clear of the bars' parts; only tracks, no parts, past 30.05
ROW_Y = 18.85
PANEL_REAR_TO_F = 13.5  # panel rear plane to board F side: the jack seats on its 0.5 mm pin shoulders (CLIFF drawing, 13.5)
PANEL_FACE_FROM_F = PANEL_REAR_TO_F + 1.6
STANDOFF = (35.0, 18.85)  # panel: M3 hole for the left-end standoff, Task 6 adds the panel hole
STANDOFF_KEEPOUT = 3.6  # mm around the hole: no copper (screw head, hex corners)
GUARD_KEEPOUT = (81.7, 13.3, 95.0, 28.6)  # panel coords: rectangle kept clear of the B.Cu pour, around the ring
SIDE = {}  # ref -> "B" for parts on the back; filled below

# ref: (panel x, panel y, rotation); for two-lead parts the coordinate is pad 1
PLACEMENT = {
    # Controls and jacks
    "S_POWER1": (20.0, ROW_Y, 180),
    "RV_VOL1": (46.0, ROW_Y, 90),
    "J_OUT1": (68.0, ROW_Y, 0),
    "RV_PORT1": (98.0, ROW_Y, 270),
    "S_PORT1": (122.0, ROW_Y, 90),
    "J_VCFIN1": (140.0, ROW_Y, 0),
    "J_CVIN1": (152.0, ROW_Y, 0),
    "J_GATEIN1": (174.0, ROW_Y, 0),
    "J_CLKIN1": (196.0, ROW_Y, 0),
    "J_HOLD1": (218.0, ROW_Y, 0),
    "J_CVOUT1": (240.0, ROW_Y, 0),
    "J_GATEOUT1": (262.0, ROW_Y, 0),
    # Op-amp and the node inside the guard ring
    "U1": (83.82, 25.0, 180),
    "Q_TR1": (87.5, 20.87, 0),
    "C10": (87.7, 17.1, 90),
    "C_U1P1": (81.7, 17.38, 180),
    "C_U1M1": (79.04, 15.3, 180),
    # Portamento driver
    "D1": (103.56, 11.0, 180),
    "R17": (94.6, 27.1, 0),
    "Q_TR4": (107.5, 14.5, 90),
    "Q_TR5": (107.5, 23.5, 90),
    "R19": (110.85, 10.4, 0),
    "R23": (123.25, 10.4, 0),
    "R24": (110.85, 27.3, 0),
    "R16": (123.25, 27.3, 0),
    "R14": (135.65, 9.15, 0),
    "R18": (135.65, 12.25, 0),
    "R15": (153.16, 25.6, 180),
    "C11": (140.7, 25.6, 180),
    "D2": (99.16, 30.4, 180),
    # VCF IN (U1D): low bottom row, below the window
    "R_VCFFB1": (74.8, 31.5, 0),
    "R_VCFG1": (60.1, 31.5, 180),
    "R_VCFREF1": (101.5, 30.4, 0),
    "R_VCFIN1": (124.06, 30.4, 180),
    # VCO MOD
    "R_MODFB1": (63.85, 9.05, 0),
    "R_MODIN1": (62.4, 28.6, 0),
    "R_MODP1": (86.66, 28.4, 180),
    # Audio
    "R28": (62.4, 25.5, 0),
    "R29": (51.46, 10.2, 180),
    "R30": (41.3, 27.4, 0),
    "R35": (26.8, 23.9, 0),
    "C_AUD1": (56.4, 11.5, 0),
    "C12": (56.3, 21.9, 90),
    "Q_TR7": (55.1, 26.5, 0),
    # Mute
    "R36": (181.5, 23.0, 90),
    "D3": (184.7, 23.0, 90),
    "D4": (187.9, 23.0, 90),
    "D5": (203.5, 23.0, 90),
    "R37": (206.7, 23.0, 90),
    "C13": (226.0, 11.5, 0),
    "C14": (226.0, 20.0, 0),
    "Q_TR8": (248.6, 20.0, 90),
    # 15 V
    "U_P15": (26.95, 10.4, 0),
    "C_15": (35.4, 11.1, 0),
    "C_15IN1": (26.8, 14.5, 0),
    # Connectors on the back
    "J_POWER1": (10.5, 26.2, 0),
    "J_J6": (60.5, 18.0, 0),
    "J_J13": (159.86, 28.2, 270),
    "J_J14": (155.0, 28.2, 90),
    "J_J10": (160.0, 9.6, 90),
    "J_J4": (172.0, 9.6, 90),
    "J_OP1": (30.0, 28.2, 90),
}
SIDE.update({r: "B" for r in ("J_POWER1", "J_J6", "J_J13", "J_J14", "J_J10", "J_J4", "J_OP1", "C_U1P1", "C_U1M1")})

VIA_DIA, VIA_DRILL = 0.6, 0.3
SOLID_GND_PADS = {("J_VCFIN1", "4"), ("C10", "2")}


def mm(value):
    return pcbnew.FromMM(float(value))


def board_xy(px, py):
    return px - PANEL_OFFSET[0], py - PANEL_OFFSET[1]


def vec(x, y):
    """Board frame (mm from the outline corner) to page position."""
    return pcbnew.VECTOR2I(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))


def to_board(point):
    return pcbnew.ToMM(point.x) - ORIGIN[0], pcbnew.ToMM(point.y) - ORIGIN[1]


def export_netlist():
    out = WORK / "io-net.xml"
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
            "uuid": comp.findtext("tstamps").strip().split()[0],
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


def add_standoff_hole(board):
    fp = load_footprint("MountingHole:MountingHole_3.2mm_M3")
    fp.SetReference("H1")
    fp.SetValue("MountingHole_M3")
    fp.SetPosition(vec(*board_xy(*STANDOFF)))
    fp.SetBoardOnly(True)
    fp.SetExcludedFromBOM(True)
    fp.SetExcludedFromPosFiles(True)
    board.Add(fp)


def place_parts(board, comps):
    nets = {}

    def net_item(name):
        if name not in nets:
            nets[name] = pcbnew.NETINFO_ITEM(board, name)
            board.Add(nets[name])
        return nets[name]

    for ref, comp in sorted(comps.items()):
        px, py, rot = PLACEMENT[ref]
        bx, by = board_xy(px, py)
        fp = load_footprint(comp["footprint"])
        fp.SetReference(ref)
        fp.SetValue(comp["value"])
        fp.SetPosition(vec(bx, by))
        fp.SetPath(pcbnew.KIID_PATH("/" + comp["uuid"]))
        fp.SetSheetname("Root")
        fp.SetSheetfile(SCH.name)
        board.Add(fp)
        if SIDE.get(ref) == "B":
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        fp.SetOrientationDegrees(rot)
        if comp["fields"].get("MPN"):
            field = pcbnew.PCB_FIELD(fp, pcbnew.FIELD_T_USER, "MPN")
            field.SetText(comp["fields"]["MPN"])
            field.SetVisible(False)
            field.SetLayer(pcbnew.F_Fab if SIDE.get(ref) != "B" else pcbnew.B_Fab)
            field.SetPosition(fp.GetPosition())
            fp.Add(field)
        for pad in fp.Pads():
            if pad.GetNumber() in comp["pins"]:
                pad.SetNet(net_item(comp["pins"][pad.GetNumber()]))
    return nets


def dump_pads(board):
    pads = []
    courts = {}
    for fp in board.Footprints():
        ref = fp.GetReference()
        side = "B" if fp.GetLayer() == pcbnew.B_Cu else "F"
        layer = pcbnew.B_CrtYd if side == "B" else pcbnew.F_CrtYd
        box = fp.GetCourtyard(layer).BBox()
        tl = to_board(pcbnew.VECTOR2I(box.GetX(), box.GetY()))
        br = to_board(pcbnew.VECTOR2I(box.GetRight(), box.GetBottom()))
        courts[ref] = {"side": side, "box": [tl[0], tl[1], br[0], br[1]]}
        for pad in fp.Pads():
            px, py = to_board(pad.GetPosition())
            size = pad.GetSize(pcbnew.F_Cu)
            sx, sy = pcbnew.ToMM(size.x), pcbnew.ToMM(size.y)
            if abs(pad.GetOrientationDegrees()) % 180 == 90:
                sx, sy = sy, sx
            shape = pad.GetShape(pcbnew.F_Cu)
            drill = pad.GetDrillSize()
            ddx, ddy = pcbnew.ToMM(drill.x), pcbnew.ToMM(drill.y)
            if abs(pad.GetOrientationDegrees()) % 180 == 90:
                ddx, ddy = ddy, ddx
            pads.append({
                "ref": ref,
                "number": pad.GetNumber(),
                "x": round(px, 4),
                "y": round(py, 4),
                "sx": round(sx, 4),
                "sy": round(sy, 4),
                "round": bool(shape == pcbnew.PAD_SHAPE_CIRCLE),
                "oval": bool(shape == pcbnew.PAD_SHAPE_OVAL),
                "drill": round(max(ddx, ddy), 4),
                "smd": bool(pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD),
                "b_smd": bool(pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD and side == "B"),
                "net": pad.GetNetname(),
                "npth": bool(pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH),
            })
    return {"pads": pads, "courtyards": courts, "width": W, "height": H, "panel_offset": list(PANEL_OFFSET)}


def stage_place():
    WORK.mkdir(parents=True, exist_ok=True)
    comps = export_netlist()
    board = new_board()
    add_outline(board)
    place_parts(board, comps)
    add_standoff_hole(board)
    data = dump_pads(board)
    data["standoff"] = list(board_xy(*STANDOFF)) + [STANDOFF_KEEPOUT]
    PADS_JSON.write_text(json.dumps(data, indent=1))
    pcbnew.SaveBoard(str(PCB), board)
    print("placed", len(comps), "parts")
    overlap_report(data)


def overlap_report(data):
    courts = data["courtyards"]
    names = sorted(courts)
    bad = 0
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if courts[a]["side"] != courts[b]["side"]:
                continue
            ax0, ay0, ax1, ay1 = courts[a]["box"]
            bx0, by0, bx1, by1 = courts[b]["box"]
            if ax1 > bx0 and bx1 > ax0 and ay1 > by0 and by1 > ay0:
                print(f"OVERLAP {a} {b}: x {max(ax0,bx0)+6:.2f}..{min(ax1,bx1)+6:.2f} y {max(ay0,by0)+7.6:.2f}..{min(ay1,by1)+7.6:.2f}")
                bad += 1
    pads = data["pads"]
    for i, a in enumerate(pads):
        for b in pads[i + 1 :]:
            if a["net"] and a["net"] == b["net"]:
                continue
            ra = max(a["sx"], a["sy"]) / 2
            rb = max(b["sx"], b["sy"]) / 2
            if ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5 < ra + rb + 0.15 and not (a["smd"] and b["ref"] != a["ref"] and False):
                print(f"PADS {a['ref']}.{a['number']} {b['ref']}.{b['number']} at {a['x']+6:.2f},{a['y']+7.6:.2f}")
                bad += 1
    for ref, c in courts.items():
        x0, y0, x1, y1 = c["box"]
        if y0 < -1e-6 or y1 > H + 1e-6 or x0 < -1e-6 or x1 > W + 1e-6:
            print(f"OUTSIDE {ref} {x0+6:.2f},{y0+7.6:.2f} {x1+6:.2f},{y1+7.6:.2f}")
    print("problems:", bad)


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


def standoff_cut():
    """Square cut of the pour around the standoff screw: the screw must not ground the board to the panel."""
    x, y = board_xy(*STANDOFF)
    return x - STANDOFF_KEEPOUT, y - STANDOFF_KEEPOUT, x + STANDOFF_KEEPOUT, y + STANDOFF_KEEPOUT


def add_gnd_pour(board, net):
    x0, y0, x1, y1 = GUARD_KEEPOUT
    bx0, by0 = board_xy(x0, y0)
    bx1, by1 = board_xy(x1, y1)
    e = 0.3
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
    for x, y in [(e, e), (W - e, e), (W - e, H - e), (e, H - e)]:
        poly.Append(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))
    for rect in ((bx0, by0, bx1, by1), standoff_cut()):
        hole = poly.NewHole(0)
        for x, y in [(rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])]:
            poly.Append(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y), 0, hole)
    zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(zone)
    return zone


TEXT_H = 1.0
TEXT_T = 0.15
CHAR_W = 0.98

PIN_LABELS = {
    "J_J14": {"1": "MOD", "4": "5V", "6": "CV", "8": "GATE"},
    "J_J10": {"1": "14V", "2": "OCT", "4": "POFF"},
    "J_J4": {"1": "BEND", "2": "5V", "3": "MOD", "4": "CV"},
    "J_J6": {"111": "VCA"},
    "J_J13": {"3": "HOLD", "4": "CLKI", "5": "CLK", "6": "GATO", "7": "CVIN", "8": "GATI", "9": "CVO", "10": "GND", "11": "9V", "12": "-5V"},
    "J_OP1": {"1": "RAW+", "2": "RAW-"},
    "J_POWER1": {"1": "P12", "2": "12S"},
}


def text_box(x, y, text):
    w = max(1, len(text)) * CHAR_W
    h = TEXT_H * 1.7
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def boxes_overlap(a, b, margin=0.0):
    return not (a[2] + margin <= b[0] or b[2] + margin <= a[0] or a[3] + margin <= b[1] or b[3] + margin <= a[1])


def pad_boxes(data):
    boxes = []
    for p in data["pads"]:
        if p["smd"]:
            continue
        boxes.append((p["x"] - p["sx"] / 2, p["y"] - p["sy"] / 2, p["x"] + p["sx"] / 2, p["y"] + p["sy"] / 2))
    return boxes


def add_pin_labels(board, data):
    """Signal names beside each connector pin on the back silk, rotated, clear of pads and bodies."""
    boxes = []
    pad_list = pad_boxes(data)
    bodies = [c["box"] for r, c in data["courtyards"].items() if c["side"] == "B"]
    pads = {(p["ref"], p["number"]): p for p in data["pads"]}
    for ref, labels in PIN_LABELS.items():
        court = data["courtyards"][ref]["box"]
        for number, name in labels.items():
            pad = pads[(ref, number)]
            length = len(name) * CHAR_W
            half = TEXT_H * 1.7 / 2
            # Beyond the header body on the side towards the board's middle, then further out if that is taken.
            sign = 1 if pad["y"] < H / 2 else -1
            start = court[3] if sign > 0 else court[1]
            placed = None
            for offset in [0.3 + 0.5 * k for k in range(9)]:
                for direction in (sign, -sign):
                    if direction == sign:
                        cy = start + direction * (offset + length / 2)
                    else:
                        edge = court[1] if sign > 0 else court[3]
                        cy = edge + direction * (offset + length / 2)
                    box = (pad["x"] - half, cy - length / 2, pad["x"] + half, cy + length / 2)
                    if box[1] < 0.6 or box[3] > H - 0.6:
                        continue
                    if any(boxes_overlap(box, b, 0.2) for b in pad_list) or any(boxes_overlap(box, b, 0.2) for b in boxes):
                        continue
                    if any(boxes_overlap(box, b, 0.2) for b in bodies):
                        continue
                    placed = cy
                    break
                if placed is not None:
                    break
            if placed is None:
                print("no room for pin label", ref, number)
                continue
            text = pcbnew.PCB_TEXT(board)
            text.SetText(name)
            text.SetLayer(pcbnew.B_SilkS)
            text.SetMirrored(True)
            text.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
            text.SetPosition(vec(pad["x"], placed))
            text.SetTextSize(pcbnew.VECTOR2I(mm(TEXT_H), mm(TEXT_H)))
            text.SetTextThickness(mm(TEXT_T))
            text.SetTextAngleDegrees(90)
            board.Add(text)
            boxes.append((pad["x"] - half, placed - length / 2, pad["x"] + half, placed + length / 2))
    return boxes


def place_title(board, data, taken):
    label = "SH-101 1U IO REV A"
    length = len(label) * 1.5
    pad_list = pad_boxes(data)
    bodies = [c["box"] for r, c in data["courtyards"].items() if c["side"] == "B"]
    for cy in (0.9, 1.1, H - 1.0, H - 1.2):
        for x in [W / 2 + d * 8.0 for d in (0, -1, 1, -2, 2, -3, 3, -4, 4, -6, 6, -8, 8, -11, 11)]:
            box = (x - length / 2, cy - 0.9, x + length / 2, cy + 0.9)
            if box[0] < 0.7 or box[2] > W - 0.7 or box[1] < 0.2 or box[3] > H - 0.2:
                continue
            if any(boxes_overlap(box, b, 0.2) for b in pad_list + taken) or any(boxes_overlap(box, b, 0.2) for b in bodies):
                continue
            title = pcbnew.PCB_TEXT(board)
            title.SetText(label)
            title.SetLayer(pcbnew.B_SilkS)
            title.SetMirrored(True)
            title.SetPosition(vec(x, cy))
            title.SetTextSize(pcbnew.VECTOR2I(mm(1.5), mm(1.5)))
            title.SetTextThickness(mm(0.2))
            board.Add(title)
            taken.append(box)
            return
    print("no room for the title")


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

    # Tracks leave these two ground pads a single thermal spoke: connected solid to the pour.
    for fp in board.Footprints():
        for pad in fp.Pads():
            if (fp.GetReference(), pad.GetNumber()) in SOLID_GND_PADS:
                pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
    zone = add_gnd_pour(board, net_item("GND"))
    taken = add_pin_labels(board, data)
    place_refs(board, data, taken)

    place_title(board, data, taken)
    hide_cathode_marks(board)
    widen_silk(board)

    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    pcbnew.SaveBoard(str(PCB), board)
    write_panel_map(board)
    print("finished:", len(routes["segments"]), "segments,", len(routes["vias"]), "vias, zone filled:", zone.IsFilled())


GUARD_REFS = {"U1", "Q_TR1", "C10", "RV_PORT1"}


def place_refs(board, data, taken):
    """Designators outside pads and other parts' courtyards, kept 2 mm from the pads of the guarded node."""
    pads = data["pads"]
    courts = data["courtyards"]
    node = [p for p in pads if p["net"].lstrip("/") == "PORT_C"]
    for fp in sorted(board.Footprints(), key=lambda f: f.GetReference()):
        ref = fp.GetReference()
        side = courts[ref]["side"]
        cx0, cy0, cx1, cy1 = courts[ref]["box"]
        mx, my = (cx0 + cx1) / 2, (cy0 + cy1) / 2
        bw = len(ref) * CHAR_W / 2 + 0.25
        bh = TEXT_H * 1.7 / 2 + 0.25
        candidates = []
        for off in [k * 0.25 for k in range(0, 40)]:
            for dx in (-off, off, 0):
                candidates.extend([(mx + dx, cy0 - bh - 0.05), (mx + dx, cy1 + bh + 0.05)])
            for dy in (-off, off, 0):
                candidates.extend([(cx0 - bw - 0.05, my + dy), (cx1 + bw + 0.05, my + dy)])
        best = None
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
            if any(boxes_overlap(box, c["box"], 0.1) for r, c in courts.items() if r != ref and c["side"] == side):
                continue
            if any(((cx - n["x"]) ** 2 + (cy - n["y"]) ** 2) ** 0.5 < 3.0 for n in node):
                continue
            best = (cx, cy, box)
            break
        text = fp.Reference()
        text.SetTextSize(pcbnew.VECTOR2I(mm(TEXT_H), mm(TEXT_H)))
        text.SetTextThickness(mm(TEXT_T))
        if best is None:
            print("no room for reference", ref)
            text.SetVisible(False)
            continue
        taken.append(best[2])
        text.SetPosition(vec(best[0], best[1]))
        text.SetTextAngleDegrees(0)
        fp.Value().SetVisible(False)


SILK_LAYERS = {pcbnew.F_SilkS, pcbnew.B_SilkS}


def widen_silk(board):
    """Every silk stroke on the finished board at least 0.15 mm (JLCPCB), library footprints included."""
    minimum = mm(0.15)
    for fp in board.Footprints():
        for field in (fp.Reference(), fp.Value()):
            if field.GetTextThickness() < minimum:
                field.SetTextThickness(minimum)
        for item in fp.GraphicalItems():
            cast = item.Cast()
            if cast.GetLayer() not in SILK_LAYERS:
                continue
            if isinstance(cast, pcbnew.PCB_SHAPE):
                if cast.GetWidth() < minimum:
                    cast.SetWidth(minimum)
            elif isinstance(cast, pcbnew.PCB_TEXT):
                if cast.GetTextThickness() < minimum:
                    cast.SetTextThickness(minimum)
    for item in board.GetDrawings():
        cast = item.Cast()
        if cast.GetLayer() in SILK_LAYERS and isinstance(cast, pcbnew.PCB_SHAPE) and cast.GetWidth() < minimum:
            cast.SetWidth(minimum)


def hide_cathode_marks(board):
    """The DO-35 footprints carry a silk 'K' that collides with the next row of parts: the pad shape marks the cathode."""
    for fp in board.Footprints():
        for item in fp.GraphicalItems():
            cast = item.Cast() if hasattr(item, "Cast") else item
            if isinstance(cast, pcbnew.PCB_TEXT) and cast.GetText() == "K":
                cast.SetLayer(pcbnew.F_Fab)  # SetVisible does not persist for footprint text


def write_panel_map(board):
    controls = {}
    kinds = {"S_POWER1": "switch", "S_PORT1": "switch", "RV_VOL1": "pot", "RV_PORT1": "pot"}
    for fp in board.Footprints():
        ref = fp.GetReference()
        if ref in ("S_POWER1", "RV_VOL1", "J_OUT1", "RV_PORT1", "S_PORT1", "J_VCFIN1", "J_CVIN1", "J_GATEIN1", "J_CLKIN1", "J_HOLD1", "J_CVOUT1", "J_GATEOUT1"):
            bx, by = to_board(fp.GetPosition())
            controls[ref] = {
                "x": round(bx + PANEL_OFFSET[0], 3),
                "y": round(by + PANEL_OFFSET[1], 3),
                "rotation": fp.GetOrientationDegrees(),
                "kind": kinds.get(ref, "jack"),
            }
    PANEL_MAP.write_text(json.dumps({
        "note": "panel = board + panel_offset; board (0,0) is the outline's top-left corner, panel (0,0) the panel's top-left, seen from the front. F side of the board faces the panel; the panel rear plane is 13.5 mm in front of the F side.",
        "panel_size": [279.06, 39.65],
        "panel_offset": list(PANEL_OFFSET),
        "board_size": [W, H],
        "window_y": [7.6, 30.05],
        "panel_rear_to_board_f": PANEL_REAR_TO_F,
        "panel_face_from_board_f": PANEL_FACE_FROM_F,
        "standoff": {
            "x": STANDOFF[0], "y": STANDOFF[1], "drill_board": 3.2, "note": "Left-end M3 standoff; Task 6 adds a 3.2 mm panel hole here, black ISO 7380 M3x6 on the panel face. Standoff 970130321 (13.0 mm) plus nylon MFW030A 0.51 mm M3 washer on the board side, 13.51 mm in all.",
        },
        "controls": controls,
    }, indent=1) + "\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["place"]:
        stage_place()
    elif sys.argv[1:] == ["finish"]:
        stage_finish()
    else:
        raise SystemExit(__doc__)
