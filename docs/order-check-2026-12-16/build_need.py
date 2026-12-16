"""Сводная потребность Eurorack + недостающие детали synth: одна строка на MPN, количества по всем платам.

Источники (только чтение): mechanical/roland-copper/bom.csv, power-bom.csv, разделы bom.md без CSV, mechanical/case/bom.md,
docs/assembly-synth-rev-a-2026-12-16.md. Итог: need.csv рядом с этим файлом.
"""
import csv
import pathlib
from collections import OrderedDict

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RC = ROOT / "mechanical/roland-copper"
need = OrderedDict()


def add(mpn, maker, qty, where, shop, spare=0):
    mpn = {"RM3X6MM-2701": "RM3X6MM 2701", "RM3X4MM-2701": "RM3X4MM 2701"}.get(mpn, mpn)
    r = need.setdefault(mpn, dict(mpn=mpn, maker=maker, need=0, spare=0, where=[], bom_shop=shop))
    r["need"] += qty
    r["spare"] += spare
    r["where"].append(f"{where} ({qty})")


OWN_QTY = {"47457-000LF": (32, 4)}                 # bom.md, раздел 7: 32 контакта + 4 запасных
SKIP = {"3801/08"}                                  # плоский провод: заменён катушкой 26 AWG (см. список)
for x in csv.DictReader(open(RC / "bom.csv")):
    if x["rank"] != "main" or x["mpn"] in SKIP:
        continue
    q, s = OWN_QTY.get(x["mpn"], (len(x["refs"].split()), 0))
    add(x["mpn"], x["maker"], q, ("плитка " if x["group"] == "TILE" else "control ") + x["refs"].replace(" ", ","),
        x["distributor"], s)

for x in csv.DictReader(open(RC / "power-bom.csv")):
    if "любой магазин" in x["distributor"] or x["distributor"] == "не выбран":
        continue
    b = {"sh101-power": "питание", "sh101-io-1u": "I/O"}.get(x["board"], x["board"])
    q = 100 if x["mpn"] == "AL-04-18-9-C" else int(x["qty"])
    add(x["mpn"], x["maker"], q, f"{b} {x['refs']}", x["distributor"])

# разделы bom.md, которых нет в CSV
for ref, n in (("J2", "051"), ("J11", "071"), ("J4", "081"), ("J5", "091"), ("J6", "101"), ("J1", "121")):
    add(f"PPTC{n}LFBN-RC", "Sullins", 1, f"control {ref}", "DigiKey")
add("970120321", "Würth Elektronik", 7, "стойки synth–control H1–H7", "DigiKey")
add("RM3X6MM 2701", "APM Hexseal", 22, "винты H1–H7, SO1–SO8", "Mouser", 3)
add("MFW030A", "Essentra", 14, "шайбы H1–H7", "Mouser", 6)
# ручки панели 3U: есть в panels/knobs.md, но не в bom.md и не в bom.csv
add("OEJL-50-4-6", "Kilo International", 2, "панель 3U, ручки S2,S3", "DigiKey")
add("OEJL-50-4-7", "Kilo International", 1, "панель 3U, ручка RV9", "DigiKey")
# корпус
add("FC681473", "CLIFF", 1, "корпус, гнездо адаптера", "DigiKey")
add("RM4X16MM 2701", "APM Hexseal", 6, "корпус, концы шин", "Mouser", 2)
add("ASPR-8-062", "Essentra", 4, "корпус, ножки", "Mouser")
# synth Rev-A, чего нет в прежних заказах
add("1N4148TR", "onsemi", 28, "synth D6,D7,D9–D34", "DigiKey")
add("1N4007RLG", "onsemi", 1, "synth D8", "—")
add("1N5819-TP", "MCC", 1, "synth, на ножках C39: защита CEM3340", "DigiKey")     # решение 16.12.2026
add("FG28X7R1H103KNT06", "TDK", 8, "synth C2,C3,C15,C37,C38,C42–C44", "Mouser")
add("K103K15X7RF5TL2", "Vishay", 1, "synth C31", "Mouser")
add("FG28X7R1H104KNT06", "TDK", 2, "synth C9 и развязка CPU", "—")
add("CD4556BE", "Texas Instruments", 1, "synth U8 (HD14556B)", "—")
add("FG18C0G1H270JNT00", "TDK", 2, "synth C19,C1919", "—")
add("1-2199298-2", "TE Connectivity", 7, "synth панельки DIP-8 (по желанию)", "—")

with open(HERE / "need.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["mpn", "maker", "need", "spare", "bom_shop", "where"])
    for r in need.values():
        w.writerow([r["mpn"], r["maker"], r["need"], r["spare"], r["bom_shop"], "; ".join(r["where"])])
print(len(need), "MPN")
