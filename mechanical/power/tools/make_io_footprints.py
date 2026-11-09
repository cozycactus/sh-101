#!/usr/bin/env python3
"""Footprints of the 1U jack board that are not in KiCad's library or the project's library yet.

Writes into lib/footprints/sh-101.pretty/:
- Jack_CLIFF_FC681375V: from the CLIFF drawing, mechanical/datasheets/cliff-fc681375v/FC681375V-VH.pdf (ISS.5, 09/2022);
- PinHeader_*_J6_P110-111 and PinHeader_*_J13_P3-12: stock headers with the Rev-A pin numbers;
- *_Guard: copies of the parts on the portamento node with the silk near that node removed
  (spec: no silk within 1 mm of the pads of the 1 Mohm node; a board-level edit would be a library mismatch in DRC).
"""
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
LIB = ROOT / "lib/footprints/sh-101.pretty"
STOCK = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
PY = 'generator "make_io_footprints"'


def jack():
    body_w = (-5.0, 5.5)  # about the socket axis, drawing top view: 5.0 side (chamfered) on the left
    body_h = 4.5
    chamfer = 1.2
    pads = [
        ("1", -0.6, -3.7, "h"),
        ("2", -3.8, 0.0, "v"),
        ("3", 4.3, 0.0, "v"),
        ("4", -0.6, 3.5, "h"),
    ]
    lines = []

    def fp_line(a, b, layer, width):
        lines.append(
            f'\t(fp_line\n\t\t(start {a[0]} {a[1]})\n\t\t(end {b[0]} {b[1]})\n\t\t(stroke\n\t\t\t(width {width})\n'
            f'\t\t\t(type solid)\n\t\t)\n\t\t(layer "{layer}")\n\t)'
        )

    x0, x1 = body_w
    outline = [
        (x0, -body_h + chamfer), (x0 + chamfer, -body_h), (x1, -body_h), (x1, body_h),
        (x0 + chamfer, body_h), (x0, body_h - chamfer),
    ]
    for i, a in enumerate(outline):
        fp_line(a, outline[(i + 1) % len(outline)], "F.Fab", 0.1)
    # Silk outline clears the pads of pins 1 and 4, which reach 4.6 mm from the axis.
    silk_h = 4.85
    silk = [
        (x0, -silk_h + chamfer), (x0 + chamfer, -silk_h), (x1, -silk_h), (x1, silk_h),
        (x0 + chamfer, silk_h), (x0, silk_h - chamfer),
    ]
    for i, a in enumerate(silk):
        fp_line(a, silk[(i + 1) % len(silk)], "F.SilkS", 0.12)
    court = [(x0 - 0.25, -5.0), (x1 + 0.25, -5.0), (x1 + 0.25, 5.0), (x0 - 0.25, 5.0)]
    for i, a in enumerate(court):
        fp_line(a, court[(i + 1) % len(court)], "F.CrtYd", 0.05)
    pad_text = []
    for number, x, y, orient in pads:
        size = (3.3, 1.8) if orient == "h" else (1.8, 3.3)
        drill = (2.5, 1.0) if orient == "h" else (1.0, 2.5)
        pad_text.append(
            f'\t(pad "{number}" thru_hole oval\n\t\t(at {x} {y})\n\t\t(size {size[0]} {size[1]})\n'
            f"\t\t(drill oval {drill[0]} {drill[1]})\n"
            f'\t\t(layers "*.Cu" "*.Mask")\n\t\t(remove_unused_layers no)\n\t)'
        )
    text = (
        '(footprint "Jack_CLIFF_FC681375V"\n\t(version 20260206)\n\t(generator "make_io_footprints")\n\t(layer "F.Cu")\n'
        '\t(descr "CLIFF FC681375V 3.5 mm vertical switched stereo jack, M8x0.75 panel thread, CLIFF drawing '
        "'3.5mm VERTICAL JACK SOCKET' ISS.5 09/2022, mechanical/datasheets/cliff-fc681375v/FC681375V-VH.pdf: "
        "PCB layout (bottom view) re-read as a top view, origin on the socket axis, with the chamfered 5.0 mm body side on the left; "
        "pins 1 sleeve, 2 ring, 3 tip, 4 tip switch. Bottom-view drawing: pin 4 up 3.50, pin 1 down 3.70, "
        "2 at -3.80, 3 at +4.30, slots 2.5 x 1.0 (4x), 1 and 4 on 0.60 left of the axis. In the top view the rows swap "
        "(the side view shows the 3.70 row uppermost): 1 up, 4 down, 2 left, 3 right. Slots drilled 1.0 x 2.5, annular 0.4.\")\n"
        '\t(tags "CLIFF FC681375V jack 3.5mm vertical")\n'
        '\t(property "Reference" "REF**"\n\t\t(at 0 -6.2 0)\n\t\t(layer "F.SilkS")\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1 1)\n\t\t\t\t(thickness 0.15)\n\t\t\t)\n\t\t)\n\t)\n'
        '\t(property "Value" "Jack_CLIFF_FC681375V"\n\t\t(at 0 6.2 0)\n\t\t(layer "F.Fab")\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1 1)\n\t\t\t\t(thickness 0.15)\n\t\t\t)\n\t\t)\n\t)\n'
        '\t(attr through_hole)\n\t(duplicate_pad_numbers_are_jumpers no)\n'
        + "\n".join(lines)
        + "\n"
        + "\n".join(pad_text)
        + "\n\t(embedded_fonts no)\n)\n"
    )
    (LIB / "Jack_CLIFF_FC681375V.kicad_mod").write_text(text)


def renumber_header(stock_name, new_name, mapping):
    text = (STOCK / "Connector_PinHeader_2.54mm.pretty" / f"{stock_name}.kicad_mod").read_text()
    text = text.replace(f'"{stock_name}"', f'"{new_name}"')
    for old, new in sorted(mapping.items(), key=lambda kv: -int(kv[0])):
        text = text.replace(f'(pad "{old}" ', f'(pad "{new}" ')
    (LIB / f"{new_name}.kicad_mod").write_text(text)


def strip_silk(source_path, new_name, near=None, radius=None):
    """Copy a footprint with silk items removed: all of them, or those within `radius` of the point `near`."""
    text = pathlib.Path(source_path).read_text()
    old_name = re.search(r'\(footprint "([^"]+)"', text).group(1)
    text = text.replace(f'"{old_name}"', f'"{new_name}"', 1)
    tag = r"\t\(fp_(?:line|rect|circle|arc|poly)\n(?:\t\t.*\n)+?\t\)\n"

    def keep(match):
        block = match.group(0)
        if 'layer "F.SilkS"' not in block:
            return block
        if near is None:
            return ""
        points = [(float(a), float(b)) for a, b in re.findall(r"\((?:start|end|center|mid) ([-\d.]+) ([-\d.]+)\)", block)]
        for i in range(1, len(points)):
            ax, ay = points[i - 1]
            bx, by = points[i]
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy or 1.0
            t = max(0.0, min(1.0, ((near[0] - ax) * dx + (near[1] - ay) * dy) / length2))
            if math.hypot(ax + t * dx - near[0], ay + t * dy - near[1]) < radius:
                return ""
        return block

    text = re.sub(tag, keep, text)
    (LIB / f"{new_name}.kicad_mod").write_text(text)


def main():
    jack()
    renumber_header("PinHeader_1x02_P2.54mm_Vertical", "PinHeader_1x02_P2.54mm_Vertical_J6_P110-111", {"1": "110", "2": "111"})
    renumber_header("PinHeader_1x10_P2.54mm_Vertical", "PinHeader_1x10_P2.54mm_Vertical_J13_P3-12",
                    {str(i): str(i + 2) for i in range(1, 11)})
    strip_silk(STOCK / "Package_DIP.pretty/DIP-14_W7.62mm.kicad_mod", "DIP-14_W7.62mm_Guard")
    strip_silk(STOCK / "Package_TO_SOT_SMD.pretty/SOT-23.kicad_mod", "SOT-23_Guard")
    strip_silk(STOCK / "Capacitor_THT.pretty/C_Rect_L7.2mm_W4.5mm_P5.00mm_FKS2_FKP2_MKS2_MKP2.kicad_mod",
               "C_Rect_L7.2mm_W4.5mm_P5.00mm_Guard")
    # The pot keeps its outline except near pin 1 (pad 1.9 mm, centre at -2.5, 7): 1.0 mm + half the pad + margin.
    strip_silk(LIB / "Potentiometer_Bourns_PTV09A-4_Single_RearMount.kicad_mod",
               "Potentiometer_Bourns_PTV09A-4_Single_RearMount_Guard", near=(-2.5, 7.0), radius=2.1)
    print("footprints written")


if __name__ == "__main__":
    main()
