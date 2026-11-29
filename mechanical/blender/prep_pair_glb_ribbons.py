"""Prepare the R21 ribbon geometry with the roland-copper project venv."""

import hashlib
import json
import sys
from pathlib import Path
from statistics import mean

SYNTH = Path(__file__).resolve().parents[1] / "roland-copper" / "synth"
WORK = SYNTH / "work" / "view-3d-2026-11-29"
FOLD = SYNTH / "data" / "pair-fold.json"
GROUPS = ((1, 12), (42, 48), (57, 61), (62, 69), (74, 82), (83, 92))
LENGTH, THICKNESS, BEND, PITCH = 50.8, 1.6, 2.0, 2.54


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    # The fold module is read-only in this workflow, including its bytecode cache.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SYNTH))
    from sc.fold import path_length, ribbon_min_length, ribbon_path

    coords_path = WORK / "pair-coords.json"
    coords = json.loads(coords_path.read_text())
    fold = json.loads(FOLD.read_text())
    k, gap = (fold["fold"][key] for key in ("K_mm", "g_mm"))
    if (k, gap) != (518.30, 10.0):
        raise ValueError(f"R21 requires K=518.30 and g=10.00 mm, got {k=}, {gap=}")
    spine = {item["group"]: item["y_turn_mm"] for item in fold["ribbons"]}
    boards = coords["boards"]
    expected = {f"P{pin}" for first, last in GROUPS for pin in range(first, last + 1)}
    common = boards["synth"].keys() & boards["control"].keys()
    if common != expected:
        raise ValueError(f"Unexpected common contacts: {sorted(common ^ expected)}")

    ribbons = []
    for first, last in GROUPS:
        group = f"{first}-{last}"
        pads = [f"P{pin}" for pin in range(first, last + 1)]
        xy = {
            "control": [boards["control"][pad] for pad in pads],
            "synth": [[x, k - y] for x, y in (boards["synth"][pad] for pad in pads)],
        }
        xs = {side: [x for x, _ in row] for side, row in xy.items()}
        yc, ysf = (mean(y for _, y in xy[side]) for side in ("control", "synth"))
        turn = spine[group]
        minimum = ribbon_min_length(yc, ysf, turn, gap, THICKNESS, BEND)
        if minimum > LENGTH:
            raise ValueError(f"Ribbon {group}: L_min {minimum:.6f} mm exceeds {LENGTH} mm")
        # The helper repeats tangent points at the joins. Keep one copy each.
        path = [list(map(float, point)) for point in
                ribbon_path(yc, ysf, turn, gap, LENGTH, THICKNESS, BEND, n=192)]
        path = [point for index, point in enumerate(path)
                if index == 0 or any(abs(a - b) > 1e-10 for a, b in zip(point, path[index - 1]))]
        dx = [sx - cx for sx, cx in zip(xs["synth"], xs["control"])]
        drawn = path_length(path)
        ribbons.append({
            "group": group, "mpn": "A9AAT-1202F", "pads": pads, "conductors": len(pads),
            "pad_xy_fold_mm": xy, "conductor_x_mm": xs,
            "strip_x_span_mm": {side: [min(x) - PITCH / 2, max(x) + PITCH / 2]
                                for side, x in xs.items()},
            "y_control_mm": yc, "y_synth_fold_mm": ysf, "y_turn_mm": turn,
            "row_offset_after_fold_mm": ysf - yc,
            "dx_synth_minus_control_mm": {"mean": mean(dx), "min": min(dx), "max": max(dx)},
            "path_yz_mm": path, "nominal_length_mm": LENGTH, "drawn_length_mm": drawn,
            "drawn_minus_nominal_mm": drawn - LENGTH, "length_min_mm": minimum,
            "spare_mm": LENGTH - minimum,
        })

    result = {
        "frame": "fold_mm, y down; synth (x, y) -> (x, K - y)",
        "K_mm": k, "g_mm": gap, "path_board_t_mm": THICKNESS, "r_b_mm": BEND,
        "pitch_mm": PITCH, "strip_thickness_mm": 0.178,
        "input_sha256": {
            path.name: sha256(path)
            for path in (WORK / "synth.glb", WORK / "control.glb", coords_path, FOLD)
        },
        "source_boards": coords["source"],
        "ribbons": ribbons,
    }
    output = WORK / "pair3d-ribbons.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"{output}: {len(ribbons)} ribbons, {len(expected)} paired contacts")


if __name__ == "__main__":
    main()
