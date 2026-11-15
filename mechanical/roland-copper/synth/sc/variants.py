"""Task 5b: composition of the variants `orig` / `euro` (data/variants.json) and the placement picture
(work/placement-overlay.png).

Everything is computed in roland_mm and, for `euro`, also given in euro_mm (euro = roland + shift of frame-euro.json).
Reads data/placement.json (sc.place), work/reva.json, data/reva-extras.json, data/wire_pads_mm.json,
data/outline_mm.json, data/frame-euro.json and the Roland copper raster of Task 5a (sc.euro.cached_copper).

Checks of a proposed place (connector, mounting hole, protoboard pad), all in roland_mm:
  bus      : the body (pins +- 1.27 + 0.2 mm) meets the reserve of the euro buses (Task 5a, F.Cu, one rectangle per
             ribbon group: its draft lines +- 1.0 mm, from the connector body to the ribbon pads + 0.3 mm);
  copper   : Roland copper (scan mask, Task 5a raster) closer than pad radius + 0.2 mm to a pin centre;
  parts    : a pad of a placed Rev-A part (placement.json) closer than 1.7 + 0.2 mm (pad + clearance) to a pin;
  holes    : an unused Roland hole (jumper or part not in Rev-A) closer than 1.7 mm to a pin.
"""
import json
import math
import pathlib

import numpy as np

from . import geom
from .euro import cached_copper, load_inputs, similarity_matrix
from .euro import keepout_radius as _keepout
from .place import PIN_TOL, draw_parts, rel, sha256

SYNTH = pathlib.Path(__file__).resolve().parents[1]
DATA, WORK = SYNTH / "data", SYNTH / "work"
PLACEMENT_JSON = DATA / "placement.json"
VARIANTS_JSON = DATA / "variants.json"
OVERLAY_PNG = WORK / "placement-overlay.png"
REVA_JSON = WORK / "reva.json"
EXTRAS_JSON = DATA / "reva-extras.json"
WIRE_PADS_JSON = DATA / "wire_pads_mm.json"
OUTLINE_JSON = DATA / "outline_mm.json"
FRAME_EURO_JSON = DATA / "frame-euro.json"
FRAME_ORIG_JSON = DATA / "frame-orig.json"

INTERBOARD = ("J15", "J11", "J5", "J3", "J2", "J1")
OTHER_CONN = ("J4", "J6", "J7", "J8", "J9", "J10", "J12", "J13", "J14")
CONN_PAD = 1.7            # Rev-A header pad
CLEAR = 0.2
BODY_HALF = 1.27
RESERVE_X_MARGIN = 1.0
RESERVE_Y_MARGIN = 0.3
PROTO_PAD = 1.6
HEADER_PITCH = 2.54
RIBBON_OFFSET = (-0.44, -0.84)


def load(p):
    return json.loads(pathlib.Path(p).read_text())


def keepout_radius():
    return _keepout()[0]


# ------------------------------------------------------------------------------------------------ geometry helpers

def rect_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def body_rect(pins, half=BODY_HALF + CLEAR):
    P = np.asarray(pins, float)
    return [float(P[:, 0].min() - half), float(P[:, 1].min() - half),
            float(P[:, 0].max() + half), float(P[:, 1].max() + half)]


def header_on_pads(pads):
    """Best 1 x N header (pitch 2.54, axis along the pad row) on pads (in pin order): positions and deviations."""
    Q = np.asarray(pads, float)
    n = len(Q)
    c = Q.mean(axis=0)
    if n == 1:
        return Q.copy(), np.zeros(1), 0.0
    u, s, vt = np.linalg.svd(Q - c)
    ax = vt[0]
    if np.dot(Q[-1] - Q[0], ax) < 0:
        ax = -ax
    k = np.arange(n) - (n - 1) / 2
    H = c + np.outer(k * HEADER_PITCH, ax)
    dev = np.hypot(*(H - Q).T)
    return H, dev, math.degrees(math.atan2(ax[1], ax[0]))


class Context:
    def __init__(self):
        self.pl = load(PLACEMENT_JSON)
        self.reva = load(REVA_JSON)
        self.extras = load(EXTRAS_JSON)
        self.wp = load(WIRE_PADS_JSON)
        self.outline = load(OUTLINE_JSON)
        self.fe = load(FRAME_EURO_JSON)
        self.dx, self.dy = self.fe["transform"]["dx"], self.fe["transform"]["dy"]
        self.cr = cached_copper(load_inputs(), log=lambda *a: None)
        self.part_pads = np.array([[r["x"], r["y"]] for p in self.pl["parts"] for r in p["pins"]], float)
        self.part_pad_ref = [p["ref"] for p in self.pl["parts"] for r in p["pins"]]
        self.unused = np.array([h["xy_mm"] for h in self.pl["unused_holes"]], float).reshape(-1, 2)
        self.wire = {p["roland_no"]: p for p in self.wp["pads"]}
        self.reserve = self._reserve()
        self.h_refs = [h["ref"] for h in self.reva["holes"]]
        self.h_roland = [self.to_roland([h["x"], h["y"]]) for h in self.reva["holes"]]

    # frames
    def to_roland(self, xy):
        return [round(float(xy[0]) - self.dx, 4), round(float(xy[1]) - self.dy, 4)]

    def to_euro(self, xy):
        return [round(float(xy[0]) + self.dx, 4), round(float(xy[1]) + self.dy, 4)]

    def wire_xy(self, p):
        xy = np.asarray(p["xy_mm"], float)
        if p["group"].startswith("control_"):
            xy = xy + RIBBON_OFFSET
        return xy

    def _reserve(self):
        """Reserve of the euro buses on F.Cu (Task 5a recommendation): one rectangle per ribbon group, euro_mm."""
        out = []
        for g in self.fe["groups"]:
            pts = np.array([c for ln in g["lines"] for c in ln["coords"]], float)
            pin_y = min(ln["coords"][0][1] for ln in g["lines"])
            pads = [r for r in self.fe["ribbon_pads"] if r["connector"] == g["ref"]]
            pad_y = max(r["pad_xy"][1] + r["pad_d"] / 2 for r in pads)
            rect = [float(pts[:, 0].min() - RESERVE_X_MARGIN), float(pin_y - BODY_HALF - CLEAR),
                    float(pts[:, 0].max() + RESERVE_X_MARGIN), float(pad_y + RESERVE_Y_MARGIN)]
            out.append({"group": g["group"], "connector": g["ref"], "rect_euro": [round(v, 3) for v in rect],
                        "rect_roland": [round(rect[0] - self.dx, 3), round(rect[1] - self.dy, 3),
                                        round(rect[2] - self.dx, 3), round(rect[3] - self.dy, 3)]})
        return out

    # checks (roland_mm)
    def check_pins(self, pins_roland, own_refs=(), own_wire=(), pad_d=CONN_PAD):
        P = np.asarray(pins_roland, float).reshape(-1, 2)
        body = body_rect(P)
        bus = [r["connector"] for r in self.reserve if rect_overlap(body, r["rect_roland"])]
        dcu = self.cr.dist_at(P, outside=np.inf)
        cu_hits = int(np.sum(dcu < pad_d / 2 + CLEAR))
        hits = []
        for k, q in enumerate(P):
            d = np.hypot(*(self.part_pads - q).T)
            for j in np.nonzero(d < pad_d / 2 + 0.8 + CLEAR)[0]:   # placed part pad ~1.6 mm
                if self.part_pad_ref[j] not in own_refs:
                    hits.append(self.part_pad_ref[j])
        uh = 0
        if len(self.unused):
            for q in P:
                uh += int(np.sum(np.hypot(*(self.unused - q).T) < 1.7))
        wire_hits = []
        for no, wpd in self.wire.items():
            if no in own_wire:
                continue
            q = self.wire_xy(wpd)
            if np.min(np.hypot(*(P - q).T)) < pad_d / 2 + float(wpd.get("d_mm") or 1.7) / 2 + CLEAR:
                wire_hits.append(f"P{no}")
        Hs = np.array([ctx_h for ctx_h in self.h_roland])
        rk = keepout_radius()
        h_hits = [self.h_refs[k] for k, h in enumerate(Hs) if np.min(np.hypot(*(P - h).T)) < rk + pad_d / 2]
        return {"bus_reserve": bus, "h_keepout": h_hits, "copper_pins": cu_hits, "part_pads": sorted(set(hits)),
                "unused_holes_near": uh, "wire_pads": wire_hits, "body_rect_roland": [round(v, 3) for v in body]}


# ------------------------------------------------------------------------------------------------ connectors

def connector_rows(ctx):
    rows = {}
    for c in ctx.extras["connector_pins"]:
        rows.setdefault(c["ref"], []).append(c)
    for k in rows:
        rows[k].sort(key=lambda c: c["ordinal"])
    return rows


def propose_connectors(ctx):
    parts = {p["ref"]: p for p in ctx.reva["parts"]}
    rows = connector_rows(ctx)
    out = []
    for ref in OTHER_CONN:
        rp = parts[ref]
        pins = sorted(rp["pads"], key=lambda q: [c["pin"] for c in rows[ref]].index(q["num"]))
        A_euro = [[q["x"], q["y"]] for q in pins]
        A_rol = [ctx.to_roland(q) for q in A_euro]
        chkA = ctx.check_pins(A_rol)
        nos = [c["roland_no"] for c in rows[ref]]
        pads = [ctx.wire.get(n) for n in nos]
        rec = {"ref": ref, "value": rp["value"], "side": rp["side"], "n_pins": len(pins),
               "function": sorted({c["group_ru"] for c in rows[ref]}),
               "roland_pads": [f"P{n}" for n in nos],
               "A_reva_place": {"pins_euro": A_euro, "pins_roland": A_rol, "check": chkA}}
        if all(p is not None for p in pads):
            Q = np.array([ctx.wire_xy(p) for p in pads])
            H, dev, ang = header_on_pads(Q)
            chkB = ctx.check_pins(H, own_wire=set(nos))
            status = sorted({p.get("coordinate_status") for p in pads})
            rec["B_roland_pads"] = {
                "pins_roland": [[round(float(v), 4) for v in h] for h in H],
                "pins_euro": [ctx.to_euro(h) for h in H], "axis_deg": round(ang, 2),
                "pad_pitch_mm": round(float(np.mean(np.hypot(*np.diff(Q, axis=0).T))), 3) if len(Q) > 1 else None,
                "max_pin_to_pad_mm": round(float(dev.max()), 3), "pad_coordinate_status": status,
                "check": chkB}
        def issues(chk, own=False):
            out = []
            if chk["bus_reserve"]:
                out.append("резерв шин " + "/".join(chk["bus_reserve"]))
            if chk["h_keepout"]:
                out.append("зона " + "/".join(chk["h_keepout"]))
            if chk["part_pads"]:
                out.append("площадки " + ", ".join(chk["part_pads"][:6]))
            if not own and chk["copper_pins"]:
                out.append(f"медь Roland у {chk['copper_pins']} выводов")
            return out
        iA = issues(chkA)
        B = rec.get("B_roland_pads")
        iB = None
        if B is not None:
            iB = issues(B["check"], own=True)
            if B["max_pin_to_pad_mm"] > 0.3:
                iB.append(f"шаг площадок {B['pad_pitch_mm']} мм: вывод до {B['max_pin_to_pad_mm']} мм от площадки")
        rec["issues"] = {"A": iA, "B": iB}
        if iB == []:
            rec["recommendation"] = "B"
            why = (f"на площадках Roland того же назначения ({rec['roland_pads'][0]}–{rec['roland_pads'][-1]}): медь Roland "
                   f"уже подходит к ним; шаг площадок {B['pad_pitch_mm']} мм против 2.54 — вывод до "
                   f"{B['max_pin_to_pad_mm']} мм от центра площадки")
        elif iA == []:
            rec["recommendation"] = "A"
            why = "место Rev-A свободно; от площадок Roland к разъёму нужны новые дорожки"
        else:
            rec["recommendation"] = "5c"
            why = "у обоих мест помехи — решение пользователя на 5c"
        rec["why"] = why
        out.append(rec)
    return out


def interboard(ctx):
    parts = {p["ref"]: p for p in ctx.reva["parts"]}
    out = []
    for ref in INTERBOARD:
        p = parts[ref]
        pins = [[q["x"], q["y"]] for q in sorted(p["pads"], key=lambda q: int(q["num"]))]
        out.append({"ref": ref, "mate": ctx.fe["connectors"][ref]["mate"], "side": p["side"],
                    "x_euro": p["x"], "y_euro": p["y"], "rot": p["rot"], "pins_euro": pins,
                    "pins_roland": [ctx.to_roland(q) for q in pins], "place": "Rev-A, как есть"})
    return out


# ------------------------------------------------------------------------------------------------ questions

MH_SIGN_R = 0.9          # mm, the drawn MH ring (outer d 1.2-1.4) is copper-coloured: copper inside it is the sign


def ring_free_copper_dist(cr, q, r_sign=MH_SIGN_R, r_max=6.0):
    """Distance from q to the nearest Roland copper cell farther than r_sign (the MH sign itself excluded)."""
    sub, (ox, oy) = cr.crop(q[0] - r_max, q[1] - r_max, q[0] + r_max, q[1] + r_max)
    ii, jj = np.nonzero(sub)
    if not len(ii):
        return float(r_max)
    d = np.hypot(ox + jj * cr.res - q[0], oy + ii * cr.res - q[1])
    d = d[d > r_sign]
    return float(d.min()) if len(d) else float(r_max)


def q_mounting(ctx):
    Hs = {h["ref"]: (h["x"], h["y"]) for h in ctx.reva["holes"]}
    r_keep = keepout_radius()
    rows = []
    for m in ctx.outline["mounting_holes"]:
        q = np.asarray(m["xy_mm"], float)
        e = ctx.to_euro(q)
        dH = {k: float(np.hypot(e[0] - v[0], e[1] - v[1])) for k, v in Hs.items()}
        nH = min(dH, key=dH.get)
        dcu = ring_free_copper_dist(ctx.cr, q, r_sign=MH_SIGN_R, r_max=r_keep + 2.0)
        dpart = float(np.min(np.hypot(*(ctx.part_pads - q).T)))
        bus = [r["connector"] for r in ctx.reserve
               if rect_overlap([q[0] - r_keep, q[1] - r_keep, q[0] + r_keep, q[1] + r_keep], r["rect_roland"])]
        x0, y0, x1, y1 = ctx.fe["outline"]["reva_bbox"]
        inside = x0 + r_keep <= e[0] <= x1 - r_keep and y0 + r_keep <= e[1] <= y1 - r_keep
        rows.append({"id": m["id"], "roland_xy": [round(float(v), 3) for v in q], "euro_xy": e,
                     "nearest_H": nH, "dist_to_H_mm": round(dH[nH], 2),
                     "overlaps_H_keepout": dH[nH] < 2 * r_keep,
                     "copper_dist_mm": round(dcu, 2), "part_pad_dist_mm": round(dpart, 2),
                     "bus_reserve": bus, "inside_reva_outline": bool(inside),
                     "free_for_screw": bool(dcu >= r_keep and dpart >= r_keep and not bus and inside)})
    n_free = sum(r["free_for_screw"] for r in rows)
    return {
        "id": "Q1", "question": "Крепёжные отверстия Roland MH1–MH7 в варианте euro — ставить?",
        "context": (f"В euro плата крепится к control board через H1–H7 Rev-A (стойки, как у Rev-A). MH1–MH7 — крепёж "
                    f"в корпусе SH-101; в 4U-корпусе Eurorack ответных стоек нет. Зона под винт r {r_keep:.2f} мм "
                    f"(Task 5a). Медь Roland обходит MH по рисунку (кольцо без меди)."),
        "per_hole": rows,
        "options": [
            {"id": "a", "text": "не ставить (только H1–H7)",
             "consequences": "ничего не мешает; 0 лишних отверстий; плата euro не встаёт в корпус SH-101 (и не должна)"},
            {"id": "b", "text": "поставить все MH1–MH7 как NPTH 3.2 (без винтов)",
             "consequences": (f"+7 отверстий; рядом с H: {', '.join(r['id'] + '→' + r['nearest_H'] + ' ' + str(r['dist_to_H_mm']) for r in rows)} мм; "
                              f"свободно под винт {n_free} из 7; механического смысла в euro нет, только «как у Roland»")},
            {"id": "c", "text": "поставить только свободные (без меди, деталей и резерва шин в r 3.8 мм)",
             "consequences": f"{n_free} отверстий: {', '.join(r['id'] for r in rows if r['free_for_screw']) or '—'}"},
        ],
        "recommendation": "a",
    }


def q_breadboard(ctx):
    from shapely.geometry import Point, Polygon
    proto = [u for u in ctx.reva["unnamed_pads"] if u["group"] == "protoboard"]
    P_e = np.array([[u["x"], u["y"]] for u in proto])
    P_r = P_e - [ctx.dx, ctx.dy]
    dcu = ctx.cr.dist_at(P_r, outside=np.inf)
    cu_hit = dcu < PROTO_PAD / 2 + CLEAR
    dpart = np.array([np.min(np.hypot(*(ctx.part_pads - q).T)) for q in P_r])
    part_hit = dpart < PROTO_PAD + CLEAR
    edge_poly = Polygon(np.asarray(ctx.outline["edge"]["polygon_mm"], float))
    inside_roland = np.array([edge_poly.contains(Point(*q)) for q in P_r])
    d_edge = np.array([edge_poly.exterior.distance(Point(*q)) for q in P_r])
    bus = np.array([any(rect_overlap([q[0] - 0.8, q[1] - 0.8, q[0] + 0.8, q[1] + 0.8], r["rect_roland"])
                        for r in ctx.reserve) for q in P_r])
    Hs = np.array(ctx.h_roland)
    dH = np.array([np.min(np.hypot(*(Hs - q).T)) for q in P_r])
    h_hit = dH < keepout_radius() + PROTO_PAD / 2
    conn = []
    for c in ctx.reva["connectors"]:
        pins = [ctx.to_roland([q["x"], q["y"]]) for q in next(p for p in ctx.reva["parts"]
                                                              if p["ref"] == c["ref"])["pads"]]
        if any(rect_overlap([q[0] - 0.8, q[1] - 0.8, q[0] + 0.8, q[1] + 0.8], body_rect(pins)) for q in P_r):
            conn.append(c["ref"])
    free = ~cu_hit & ~part_hit & ~bus & ~h_hit
    clean = int(free.sum()) == len(proto) and not conn and not inside_roland.any()
    return {
        "id": "Q2", "question": "Макетное поле Rev-A (156 площадок, 12 × 13, шаг 2.54) в варианте euro — ставить?",
        "context": ("На рисунке Roland макетного поля нет; в orig его нет по спецификации. На месте Rev-A поле лежит "
                    "в вырезе под S1 (левый верхний угол), вне края Roland."),
        "reva_place": {"bbox_euro": [22.86, 177.8, 50.8, 208.28],
                       "bbox_roland": [round(22.86 - ctx.dx, 2), round(177.8 - ctx.dy, 2),
                                       round(50.8 - ctx.dx, 2), round(208.28 - ctx.dy, 2)],
                       "pads": len(proto), "inside_roland_edge": int(inside_roland.sum()),
                       "min_dist_to_roland_edge_mm": round(float(d_edge.min()), 2),
                       "min_dist_to_roland_copper_mm": round(float(dcu.min()), 2),
                       "on_roland_copper": int(cu_hit.sum()), "near_part_pads": int(part_hit.sum()),
                       "in_bus_reserve": int(bus.sum()), "in_H_keepout": int(h_hit.sum()),
                       "connector_bodies": conn, "free": int(free.sum())},
        "options": [
            {"id": "a", "text": "не ставить", "consequences": "0 площадок; место в вырезе S1 пустое"},
            {"id": "b", "text": "на месте Rev-A целиком (как в Rev-A, без цепей)",
             "consequences": (f"{int(free.sum())} из 156 свободны; на меди Roland {int(cu_hit.sum())}, у площадок деталей "
                              f"{int(part_hit.sum())}, в резерве шин {int(bus.sum())}, в зонах H {int(h_hit.sum())}, "
                              f"разъёмы: {', '.join(conn) or 'нет'}; до края Roland ≥ {d_edge.min():.1f} мм, "
                              f"до меди Roland ≥ {dcu.min():.1f} мм — медь Roland не трогается")},
            {"id": "c", "text": "меньше поле (часть столбцов/рядов)",
             "consequences": "то же место, меньше площадок; смысл — только если место нужно под другое (сейчас не нужно)"},
        ],
        "recommendation": "b" if clean else "a",
    }


def q_connectors(conns):
    hard = [c for c in conns if c["recommendation"] == "5c"]
    easy = [c for c in conns if c["recommendation"] != "5c"]
    return {
        "id": "Q4", "question": "Остальные разъёмы Rev-A в euro (J4, J6–J10, J12–J14): места",
        "context": ("A — место Rev-A (перенесено сдвигом), B — на площадках проводов Roland того же назначения "
                    "(reva-extras.json connector_pins); длины кабелей к плиткам 1U — Task 14b."),
        "proposed": {c["ref"]: {"choice": c["recommendation"], "why": c["why"], "issues": c["issues"]} for c in easy},
        "open": [{"ref": c["ref"], "pads": f"{c['roland_pads'][0]}–{c['roland_pads'][-1]}", "issues": c["issues"],
                  "options": [
                      {"id": "A", "text": "место Rev-A", "consequences": "; ".join(c["issues"]["A"]) +
                       " — медь Roland под выводами разрезать/обвести на месте, к площадкам Roland новые дорожки"},
                      {"id": "B", "text": f"на площадках {c['roland_pads'][0]}–{c['roland_pads'][-1]}",
                       "consequences": "; ".join(c["issues"]["B"] or []) +
                       (" — у зоны H: пластиковая стойка/винт или сдвиг разъёма на 1–2 мм" if any(
                           "зона" in x for x in (c["issues"]["B"] or [])) else "")},
                      {"id": "C", "text": "разъём в свободном месте у края, к площадкам Roland — провода или дорожки",
                       "consequences": "место ищется в Task 13c; длиннее связи"}]} for c in hard],
        "recommendation": {c["ref"]: ("C" if any("шаг площадок" in x for x in (c["issues"]["B"] or [])) else "B")
                           for c in hard},
    }


def q_hidden(ctx):
    rows = [p for p in ctx.pl["parts"] if p["status"] in ("partial", "not_found")]
    return {
        "id": "Q3", "question": (f"{len(rows)} деталей, у которых на рисунке не видно всех отверстий (выводы под знаком "
                                 f"корпуса, буквами или краской): как ставить?"),
        "context": ("Место таких деталей — по найденным выводам и прогнозу из Rev-A с местной поправкой по соседям "
                    f"(ошибка прогноза на отложенных деталях: медиана {ctx.pl['rounds'][2]['loo_median']} мм, "
                    f"p90 {ctx.pl['rounds'][2]['loo_p90']} мм)."),
        "parts": [{"ref": p["ref"], "status": p["status"], "found": f"{p['n_found']}/{p['n_pins']}"} for p in rows],
        "options": [
            {"id": "a", "text": "принять прогноз; медь Roland у этих выводов подогнать на месте (Task 9–11)",
             "consequences": "работы сейчас нет; ошибка места до ≈ 0.4 мм (p90), у отдельных до ≈ 0.7"},
            {"id": "b", "text": "ручная проверка по увеличенным вырезкам скана (центр знака корпуса, кольцо площадки)",
             "consequences": f"{len(rows)} вырезок, правки в data/curation.json с причиной"},
            {"id": "c", "text": "серый скан страницы 8 на 600–1200 dpi (если найдётся бумажный мануал)",
             "consequences": "закрывает и это, и узкие зазоры; зависит от источника"},
        ],
        "recommendation": "a, затем b для деталей у межплатных разъёмов и в тесных местах",
    }


# ------------------------------------------------------------------------------------------------ variants

def build(log=print):
    ctx = Context()
    pl = ctx.pl
    twins = [p["ref"] for p in pl["parts"]]
    nt = pl["no_twin"]
    conns = propose_connectors(ctx)
    wire = sorted(ctx.wp["pads"], key=lambda p: p["roland_no"])
    reva_refs = [p["ref"] for p in ctx.reva["parts"]]
    euro_extra_parts = [r["ref"] for r in nt["other"]] + [r["ref"] for r in nt["jumper"]]
    extra_place = []
    for r in nt["other"] + nt["jumper"]:
        p = next(q for q in ctx.reva["parts"] if q["ref"] == r["ref"])
        pins_r = [ctx.to_roland([q["x"], q["y"]]) for q in p["pads"]]
        extra_place.append({"ref": r["ref"], "value": r["value"], "reason": r["reason"],
                            "proposal": "место Rev-A, перенесённое сдвигом", "pins_roland": pins_r,
                            "check": ctx.check_pins(pins_r, pad_d=1.6)})
    mh = ctx.outline["mounting_holes"]
    orig = {
        "frame": "roland_mm (тождественная рамка)",
        "parts": twins, "n_parts": len(twins),
        "excluded": {"connectors_J": [r["ref"] for r in nt["connectors"]], "holes_H": [r["ref"] for r in nt["holes"]],
                     "breadboard_pads": pl["breadboard"]["count"],
                     "reva_only_parts": euro_extra_parts,
                     "reva_unnamed_pads_other": "96 (питание-провода и 3 NPTH Rev-A) — см. power_variant_notes"},
        "wire_pads": {"footprint": "sh101-rb:P_wire", "symbol": "sh101-rb:P_wire", "lib": "synth/lib/sh101-rb.*",
                      "n": len(wire),
                      "pads": [{"ref": f"P{p['roland_no']}", "id": p["id"], "group": p["group"],
                                "xy_roland": [round(float(v), 4) for v in ctx.wire_xy(p)],
                                "coordinate_status": p.get("coordinate_status"), "d_mm": p.get("d_mm"),
                                "drill_mm": p.get("drill_mm")} for p in wire]},
        "mounting": [{"id": m["id"], "xy_roland": m["xy_mm"], "d_mm": m["d_mm"], "d_status": m["d_status"]} for m in mh],
        "outline": "data/outline_mm.json → edge (статус «оценка»)",
        "counts": {"connectors_J": 0, "holes_H": 0, "breadboard": 0, "parts": len(twins), "wire_pads": len(wire),
                   "mounting_MH": len(mh)},
    }
    euro = {
        "frame": "euro_mm = roland_mm + (dx, dy)", "shift": {"dx": ctx.dx, "dy": ctx.dy},
        "parts": twins + euro_extra_parts, "n_parts": len(twins) + len(euro_extra_parts),
        "reva_only_parts": extra_place,
        "interboard_connectors": interboard(ctx),
        "holes_H": [{"ref": h["ref"], "euro_xy": [h["x"], h["y"]], "roland_xy": ctx.to_roland([h["x"], h["y"]]),
                     "d": h["d"]} for h in ctx.reva["holes"]],
        "other_connectors": conns,
        "bus_reserve": {"layer": "F.Cu", "why": "Task 5a, рекомендация 1: шины к шести межплатным разъёмам по F.Cu "
                        "в полосе ≈ 5–6 мм под верхним краем; туда нельзя ставить другие разъёмы Rev-A и перемычки Roland",
                        "rects": ctx.reserve,
                        "band_euro_y": [round(min(r["rect_euro"][1] for r in ctx.reserve), 3),
                                        round(max(r["rect_euro"][3] for r in ctx.reserve), 3)],
                        "unused_roland_holes_inside": [h for h in pl["unused_holes"]
                                                       if any(r["rect_roland"][0] <= h["xy_mm"][0] <= r["rect_roland"][2]
                                                              and r["rect_roland"][1] <= h["xy_mm"][1] <= r["rect_roland"][3]
                                                              for r in ctx.reserve)]},
        "mounting_roland": "вопрос Q1", "breadboard": "вопрос Q2",
        "wire_pads_roland": "остаются (шлейф можно паять и проводом); у разъёмов из other_connectors с выбором B "
                            "на них стоит разъём",
        "counts": {"interboard_connectors": len(INTERBOARD), "holes_H": len(ctx.reva["holes"]),
                   "other_connectors": len(conns), "parts_with_twin": len(twins),
                   "reva_only_parts": len(euro_extra_parts)},
    }
    power = {
        "status": "ожидает решений остановки 6 (сверка листа 9 со схемой Rev-A); поле зарезервировано",
        "candidates": [
            {"where": "блок питания Roland: T1, TR1, TR2, D1–D3, D5, R1, R8, R9, C5, C6, C14",
             "orig": "по листу 9 (Task 6b)", "euro": "нет в Rev-A (питание Eurorack)",
             "copper": "медь Roland этого блока в euro не нужна или разрывается; отверстия этих деталей — в unused_holes "
                       "placement.json"},
            {"where": "JP1 (R102 — +15V)", "orig": "нет", "euro": "есть (Rev-A)"},
            {"where": "R162", "orig": "нет", "euro": "есть (Rev-A)"},
            {"where": "96 безымянных площадок Rev-A (69 питание, 24 прочие, 3 NPTH)", "orig": "нет",
             "euro": "решение после остановки 6 (reva-extras.json A2)"},
        ],
        "how": "перемычки 0 Ом / DNP или медь варианта — по решению; связность «одна медь» (план, п. 10) записывает "
               "исключения здесь",
    }
    questions = [q_mounting(ctx), q_breadboard(ctx), q_hidden(ctx), q_connectors(conns)]
    out = {
        "frame": "roland_mm", "task": "5b",
        "note": "Расстановка одна (placement.json, roland_mm); euro = roland + сдвиг frame-euro.json.",
        "placement": {"path": rel(PLACEMENT_JSON), "sha256": sha256(PLACEMENT_JSON)},
        "variants": {"orig": orig, "euro": euro},
        "power_variant_notes": power,
        "questions_5c": questions,
        "inputs": {rel(p): sha256(p) for p in (PLACEMENT_JSON, REVA_JSON, EXTRAS_JSON, WIRE_PADS_JSON, OUTLINE_JSON,
                                               FRAME_EURO_JSON, pathlib.Path(__file__))},
    }
    assert all(r in reva_refs for r in euro["parts"])
    VARIANTS_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    log(f"variants: -> {VARIANTS_JSON}")
    return out, ctx


# ------------------------------------------------------------------------------------------------ overlay

def overlay(ctx, var, out_png=OVERLAY_PNG, s=8.0, box=(30.0, 250.0, 545.0, 352.0)):
    """Scan in roland_mm (s px/mm) with the placement (colour = status), wire pads and MH (orig), euro-only items
    (H1–H7 with keep-out, connectors, protoboard, bus reserve) shifted back into roland_mm; numbers in a caption."""
    import cv2
    from .register import load_warp
    gray = geom.load_scan()
    A, t = similarity_matrix(load_warp())
    Ai = np.linalg.inv(A)
    x0, y0, x1, y1 = box
    W, H = int((x1 - x0) * s), int((y1 - y0) * s)
    M = np.zeros((2, 3))
    M[:, :2] = Ai / s
    M[:, 2] = Ai @ (np.array([x0, y0]) - t)
    img = cv2.warpAffine(gray, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=255)
    img = (155 + img.astype(np.float32) * 100 / 255).astype(np.uint8)          # lighten the scan
    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

    def P(q):
        return (int(round((q[0] - x0) * s)), int(round((q[1] - y0) * s)))

    BLUE, CYAN, MAG = (200, 80, 0), (180, 160, 0), (200, 0, 200)
    # bus reserve
    ov = img.copy()
    for r in ctx.reserve:
        a, b, c, d = r["rect_roland"]
        cv2.rectangle(ov, P((a, b)), P((c, d)), (255, 200, 120), -1)
    img = cv2.addWeighted(ov, 0.45, img, 0.55, 0)
    # Roland edge
    edge = np.asarray(ctx.outline["edge"]["polygon_mm"], float)
    cv2.polylines(img, [np.array([P(q) for q in edge], np.int32)], True, (60, 60, 60), 1, cv2.LINE_AA)
    # Rev-A outline (euro) in roland frame
    rx0, ry0, rx1, ry1 = ctx.fe["outline"]["reva_bbox"]
    cv2.rectangle(img, P((rx0 - ctx.dx, ry0 - ctx.dy)), P((rx1 - ctx.dx, ry1 - ctx.dy)), BLUE, 1, cv2.LINE_AA)
    # orig: wire pads, MH
    for p in var["variants"]["orig"]["wire_pads"]["pads"]:
        cv2.circle(img, P(p["xy_roland"]), int(0.9 * s), CYAN, 2, cv2.LINE_AA)
    for m in var["variants"]["orig"]["mounting"]:
        cv2.circle(img, P(m["xy_roland"]), int(1.6 * s), CYAN, 2, cv2.LINE_AA)
        cv2.putText(img, m["id"], P((m["xy_roland"][0] + 1.8, m["xy_roland"][1])), cv2.FONT_HERSHEY_SIMPLEX,
                    0.45, CYAN, 1, cv2.LINE_AA)
    # euro: H with keep-out, connectors, protoboard
    rk = keepout_radius()
    for h in var["variants"]["euro"]["holes_H"]:
        cv2.circle(img, P(h["roland_xy"]), int(1.6 * s), BLUE, 2, cv2.LINE_AA)
        cv2.circle(img, P(h["roland_xy"]), int(rk * s), BLUE, 1, cv2.LINE_AA)
        cv2.putText(img, h["ref"], P((h["roland_xy"][0] + 4, h["roland_xy"][1])), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    BLUE, 1, cv2.LINE_AA)
    for c in var["variants"]["euro"]["interboard_connectors"]:
        for q in c["pins_roland"]:
            a = P((q[0] - 0.85, q[1] - 0.85))
            b = P((q[0] + 0.85, q[1] + 0.85))
            cv2.rectangle(img, a, b, BLUE, 1, cv2.LINE_AA)
        q = c["pins_roland"][0]
        cv2.putText(img, c["ref"], P((q[0], q[1] - 1.6)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, BLUE, 1, cv2.LINE_AA)
    for c in var["variants"]["euro"]["other_connectors"]:
        rec = c["recommendation"]
        pins = c["B_roland_pads"]["pins_roland"] if rec == "B" else c["A_reva_place"]["pins_roland"]
        for q in pins:
            cv2.rectangle(img, P((q[0] - 0.85, q[1] - 0.85)), P((q[0] + 0.85, q[1] + 0.85)), BLUE, 2, cv2.LINE_AA)
        if rec == "B":
            for q in c["A_reva_place"]["pins_roland"]:
                cv2.drawMarker(img, P(q), BLUE, cv2.MARKER_TILTED_CROSS, int(0.8 * s), 1)
        q = pins[0]
        cv2.putText(img, f"{c['ref']}({rec})", P((q[0], q[1] + 2.6)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, BLUE, 1,
                    cv2.LINE_AA)
    for u in ctx.reva["unnamed_pads"]:
        if u["group"] == "protoboard":
            cv2.circle(img, P(ctx.to_roland([u["x"], u["y"]])), int(0.5 * s), BLUE, 1, cv2.LINE_AA)
    # unused Roland holes
    for h in ctx.pl["unused_holes"]:
        cv2.drawMarker(img, P(h["xy_mm"]), (0, 120, 255), cv2.MARKER_CROSS, int(0.7 * s), 1)
    # parts
    draw_parts(img, ctx.pl, P, s)
    # caption
    sm = ctx.pl["summary"]
    st = sm["status"]
    lines = [
        f"Task 5b placement on scan 052H398-2 (roland_mm, {s:.0f} px/mm). Parts with twin {sm['with_twin']} of "
        f"{sm['parts_total']} (no twin {sm['no_twin']}: J1-J15, H1-H7, JP1, R162).",
        f"green = in tolerance {st.get('ok', 0)} | orange = out of tolerance {st.get('out', 0)} | magenta = other pins "
        f"{st.get('other_pins', 0)} | red = pins not seen {st.get('partial', 0)} | dark red = no pin seen "
        f"{st.get('not_found', 0)}. Pin circle green <= {PIN_TOL} mm from a Roland hole.",
        f"centre<=0.15 & rot<=2 deg: {sm['centre_and_rot_in_tol']}/{sm['with_twin']} "
        f"({100 * sm['centre_and_rot_in_tol_frac']:.1f} %); pins <= 0.15: {sm['pins_le_tol']}/{sm['pins_total']}, "
        f"in other-pins list {sm['pins_other_pins_list']}, unexplained {sm['pins_unexplained']}; orange cross = Roland "
        f"hole used by no part ({sm['unused_holes']}).",
        "orig: cyan = Roland wire pads (P#) and mounting MH1-MH7. euro (shifted back by "
        f"dx {-ctx.dx:+.3f}, dy {-ctx.dy:+.3f}): blue = Rev-A outline, H1-H7 (+keep-out r {rk:.2f}), connectors "
        "(J?(A) Rev-A place, J?(B) on Roland pads, x = Rev-A place), protoboard dots; light blue = euro bus reserve F.Cu.",
    ]
    cap = np.full((24 * len(lines) + 12, img.shape[1], 3), 255, np.uint8)
    for k, ln in enumerate(lines):
        cv2.putText(cap, ln, (10, 24 * (k + 1)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    img = np.vstack([img, cap])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_png), img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    return out_png


def run(log=print):
    var, ctx = build(log)
    png = overlay(ctx, var)
    log(f"variants: overlay -> {png}")
    return var


if __name__ == "__main__":
    run()
