"""need.csv + снимки наличия -> order.csv, файлы загрузки по магазинам и from-box.csv.

Магазин: основной из утверждённого BOM; если сегодня там 0 — другой магазин, где деталь есть в BOM.
Наличие и цена: сегодняшнее чтение, иначе последний снимок с датой (bom.csv, power-bom.csv, bom.md, 28.11).
"""
import csv
import pathlib
from collections import defaultdict

HERE = pathlib.Path(__file__).resolve().parent
RC = HERE.parents[1] / "mechanical/roland-copper"
rd = lambda p: list(csv.DictReader(open(p)))
need = {r["mpn"]: r for r in rd(HERE / "need.csv")}
for r in need.values():
    r["need"], r["spare"] = int(r["need"]), int(r["spare"])
today = {"DigiKey": {}, "Mouser": {}, "LCSC": {}}
for f, s, day in (("mouser-a.csv", "Mouser", "2026-12-16"), ("mouser-b.csv", "Mouser", "2026-12-16"), ("lcsc.csv", "LCSC", "2026-12-16"),
                  ("../order-check-2026-12-21/lcsc.csv", "LCSC", "2026-12-21"),
                  ("../order-check-2026-12-31/mouser.csv", "Mouser", "2026-12-31"), ("../order-check-2026-12-31/lcsc.csv", "LCSC", "2026-12-31"),
                  ("../order-check-2026-12-31/digikey.csv", "DigiKey", "2026-12-31")):      # позднее чтение заменяет раннее
    if (HERE / f).exists():
        for r in rd(HERE / f):
            if r["stock"].isdigit():
                today[s][r["mpn"]] = {**r, "read": day}
num = lambda s: int(s.replace(" ", "").replace(",", "")) if s and s.replace(" ", "").replace(",", "").isdigit() else None
old = defaultdict(dict)                       # (mpn)[shop] = (stock, date, price, pn)
fix = lambda m: {"RM3X6MM-2701": "RM3X6MM 2701", "RM3X4MM-2701": "RM3X4MM 2701"}.get(m, m)
for r in rd(RC / "bom.csv"):
    old[fix(r["mpn"])][r["distributor"]] = (num(r["stock"]), r["checked"], None, "")
for r in rd(RC / "power-bom.csv"):
    try:
        p = float(r["price"])
    except ValueError:
        p = None
    if int(r["price_qty"] or 1) != 1 and r["mpn"] not in ("AL-04-18-9-C",):
        p = p                                 # LCSC: цена за штуку при минимальном заказе
    old[r["mpn"]][r["distributor"].replace(" Marketplace", "")] = (num(r["stock"]), "2026-11-09", p, r["distributor_pn"])
for m, st, p in (("PPTC051LFBN-RC", 50121, .44), ("PPTC071LFBN-RC", 1470, .56), ("PPTC081LFBN-RC", 79186, .58),
                 ("PPTC091LFBN-RC", 3342, .69), ("PPTC101LFBN-RC", 26108, .64), ("PPTC121LFBN-RC", 18455, .75)):
    old[m]["DigiKey"] = (st, "2026-11-08", p, "")
old["970120321"]["DigiKey"] = (1119, "2026-11-07", .45, "732-10553-ND")
old["OEJL-50-4-6"]["DigiKey"] = (825, "2026-11-07", None, "226-4084-ND")
old["OEJL-50-4-6"]["OEJL-50-4-7"] = (None, "", 11.26, "")    # та же ручка с другим отверстием
old["FC681473"]["DigiKey"] = (199, "2026-11-07", 2.72, "4654-FC681473-ND")
old["RM4X16MM 2701"]["Mouser"] = (52, "2026-11-07", 1.03, "608-RM4X16MM2701")
old["ASPR-8-062"]["Mouser"] = (20400, "2026-11-07", .10, "144-ASPR-8-062")
old["MFW030A"]["Mouser"] = (62083, "2026-11-07", .061, "144-MFW030A")
for m, st, p, pn in (("FG28X7R1H103KNT06", 13709, .23, "810-FG28X7R1H103KNT6"), ("K103K15X7RF5TL2", 48342, .26, "594-K103K15X7RF5TL2")):
    old[m]["Mouser"] = (st, "2026-11-28", p, pn)

# Куплено раньше (DigiKey 97110655, eBay), остаток после synth: mpn BOM -> (что лежит, остаток, сколько отсюда взять)
BOX = {
    "MFR-25FBF52-220R": ("220 Ом 5 %", 10 - 2 - 1), "MFR-25FBF52-270R": ("270 Ом 5 %", 10 - 1 - 1),
    "MFR-25FBF52-1K": ("1 кОм 5 %", 25 - 6), "MFR-25FBF52-3K3": ("3,3 кОм 5 %", 10 - 2),
    "MFR-25FBF52-18K": ("18 кОм 5 %", 25), "MFR-25FBF52-33K": ("33 кОм 5 %", 50 - 17),
    "MFR-25FBF52-47K": ("47 кОм 5 %", 25 - 9), "MFR-25FBF52-68K": ("68 кОм 5 %", 25 - 10),
    "MFR-25FBF52-82K": ("82 кОм 5 %", 10 - 2), "MFR-25FBF52-100K": ("100 кОм 5 %", 50 - 23),
    "MFR-25FBF52-120K": ("120 кОм 5 %", 25 - 2), "MFR-25FBF52-150K": ("150 кОм 5 %", 25 - 3),
    "MFR-25FBF52-200K": ("200 кОм 5 %", 25), "MFR-25FBF52-220K": ("220 кОм 5 %", 25 - 6),
    "MFR-25FBF52-680K": ("680 кОм 5 %", 10 - 1), "MFR-25FBF52-2M2": ("2,2 МОм 5 %", 25),
    "MFR-25FBF52-1M": ("1 МОм 5 %", 25 - 4), "MFR-25FBF52-22K": ("22 кОм 5 %", 25 - 4),
    "2SC1815(RANGE:200-400)": ("2SC1815GR", 50 - 29 - 1), "2SA1015(RANGE:200-400)": ("2SA1015GR", 10 - 5),
    "TL022CP": ("TL022CP", 10 - 5), "CD4013BE": ("MC14013B", 5),
}
# 1 % по BOM в сумматорах ОУ платы I/O (VCO MOD, VCF IN) берём новыми, остальное 5 % из коробки
BUY_ANYWAY = {"MFR-25FBF52-100K": (4, "I/O R_MODFB1,R_MODP1,R_VCFG1,R_VCFIN1"), "MFR-25FBF52-150K": (1, "I/O R_MODIN1"),
              "MFR-25FBF52-47K": (2, "I/O R_VCFFB1,R_VCFREF1 (вместо UNI-ROYAL MFR0W4F4702A50)")}
need["MFR-25FBF52-47K"]["need"] += 4          # R15,R35 и R_VCFFB1,R_VCFREF1 вместо MFR0W4F4702A50
need["MFR-25FBF52-47K"]["where"] += "; I/O R15,R35,R_VCFFB1,R_VCFREF1 (4)"
del need["MFR0W4F4702A50"]
need["WP113IDT"]["where"] = "control D36,D37 (2); плитка D40,D41,D42,D43,D44,D45,D46 (7)"

ORDER_QTY = {"47457-000LF": 110, "1N4148TR": 50, "AL-04-18-9-C": 100}
SHOP = {"B32-1310": "DigiKey", "MFW030A": "Mouser", "C3225X7R1H106KT000E": "LCSC",
        "MFR-25FBF52-100K": "Mouser", "MFR-25FBF52-1K4": "Mouser"}        # 31 декабря на DigiKey 0
# Утверждённые номера заказа вместо номера BOM (пользователь, 31 декабря 2026): первая — та же деталь TDK, остальные — аналоги
SUBST = {"C3225X7R1H106K250AC": "C3225X7R1H106KT000E", "1N5819-TP": "1N5819RLG",
         "MFR-25FBF52-240R": "RNMF14FTC240R", "EEU-FC1V101": "EEU-FR1V101"}
MAKER = {"1N5819RLG": "onsemi", "RNMF14FTC240R": "Stackpole"}
UPLOAD_MPN = {"2SK208-GR": "2SK208-GR(TE85L,F)"}
NEW = {"1N4007RLG", "FG28X7R1H104KNT06", "CD4556BE", "FG18C0G1H270JNT00", "1-2199298-2"}


def backup(m, shop, qty):
    """Другой магазин, где 16, 21 или 31 декабря прочитано достаточное наличие."""
    out = [f"{s} {int(today[s][m]['stock'])} шт., ${today[s][m]['unit_price_usd']} ({today[s][m]['read'][8:]}.12)" for s in today
           if s != shop and m in today[s] and int(today[s][m]["stock"]) >= qty]
    return "; ".join(out)


rows, box = [], []
for m, r in need.items():
    q = r["need"]
    where = r["where"]
    m = SUBST.get(m, m)
    if m in BOX:
        buy, why = BUY_ANYWAY.get(m, (0, ""))
        name, left = BOX[m]
        take = q - buy
        assert left >= take, (m, left, take)
        box.append([m, name, take, left, left - take, r["where"]])
        if not buy:
            continue
        q, where = buy, why
    shop = SHOP.get(m) or ("DigiKey" if m in NEW else r["bom_shop"].replace(" Marketplace", ""))
    qty = ORDER_QTY.get(m, q + (r["spare"] if m not in BOX else 0))
    t = today.get(shop, {}).get(m)
    est = ""
    if t:
        stock, date, price, pn = int(t["stock"]), t["read"], float(t["unit_price_usd"] or 0) or None, t.get("digikey_pn") or t.get("mouser_pn") or t.get("lcsc_pn")
    else:
        stock, date, price, pn = old[m].get(shop, (None, "", None, ""))
        est = ""
        if price is None:                     # цены этого магазина нет: берём сегодняшнюю у другого
            o = next(((s, today[s][m]) for s in today if m in today[s] and today[s][m]["unit_price_usd"]), None)
            if o:
                price, est = float(o[1]["unit_price_usd"]), o[0]
            else:                             # старый снимок другого магазина
                o = next(((s, v[2]) for s, v in old[m].items() if v[2]), None)
                if o:
                    est, price = o
    mn = 1
    if shop == "LCSC" and t and t["min"]:
        mn = int(t["min"])
        qty = max(qty, mn)
    rows.append(dict(shop=shop, mpn=m, maker=MAKER.get(m, r["maker"]), need=q, order=qty, pn=pn, stock=stock, read=date, price=price, price_from=est,
                     total=round(price * qty, 2) if price else None, backup=backup(m, shop, qty), where=where))
rows.sort(key=lambda r: ("DigiKey", "Mouser", "LCSC").index(r["shop"]))
with open(HERE / "order.csv", "w", newline="") as f:
    w = csv.DictWriter(f, rows[0].keys()); w.writeheader(); w.writerows(rows)
with open(HERE / "from-box.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["bom_mpn", "what_is_in_box", "take", "left_after_synth", "left_after_all", "where"]); w.writerows(box)
for s in ("DigiKey", "Mouser", "LCSC"):
    rs = [r for r in rows if r["shop"] == s]
    with open(HERE / f"upload-{s.lower()}.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["Quantity", "Manufacturer Part Number", f"{s} Part Number", "Manufacturer", "Customer Reference"])
        for r in rs:
            if r["mpn"] == "26UL1007STRBLA":
                continue                      # сторонний продавец Marketplace: искать вручную
            w.writerow([r["order"], UPLOAD_MPN.get(r["mpn"], r["mpn"]), r["pn"], r["maker"], r["where"].split("(")[0].strip(" ,;")[:45]])
    priced = [r for r in rs if r["total"]]
    print(s, len(rs), "строк; с ценой", len(priced), "на $%.2f" % sum(r["total"] for r in priced),
          "; без цены:", [r["mpn"] for r in rs if not r["total"]])
    print("   прочитано сегодня:", sum(r["read"] >= "2026-12-16" for r in rs), "; не хватает:",
          [(r["mpn"], r["stock"], r["order"]) for r in rs if r["stock"] is not None and r["stock"] < r["order"]])
print("из коробки", len(box), "строк")
