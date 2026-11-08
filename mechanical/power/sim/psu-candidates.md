# Power board candidates: stock check (read 2026-11-08)

Source: DigiKey product pages read in the browser. Mouser product pages did not render (blank), so Mouser is "not read" for all parts. Datasheets were not opened, so ripple, load regulation, switching frequency, minimum load and stacking/+ grounded rules are "not read" unless the product page states them.

## A. Isolated DC-DC 12 V in / 12 V out, 1 W, SIP

| MPN | Distributor | Price qty 1 | Stock | Isolation | Output accuracy / load reg. | Ripple / noise | Fsw | Min. load | Stack / +GND | Package, pitch | Datasheet |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **B1212S-1WR3** (Mornsun) | DigiKey 2725-B1212S-1WR3-ND | not read (page shows only 43-pc tube price $1.648) | 2,463 | 1.5 kV | not read | not read | not read | not read | not read | 4-SIP, 11.6 x 6.0 x 10.2 mm | not captured |
| **MEE1S1212SC** (Murata) | DigiKey 811-2761-ND | $5.63 | 568 | 1 kV | not read | not read | not read | not read | not read | 4-SIP, 11.5 x 6.0 x 10.0 mm | not captured |
| **IE1212S** (XP Power) | DigiKey (category listing) | $5.67 (listing price) | not read | not read | not read | not read | not read | not read | not read | not read | not read |
| **TBA 1212** (Traco) | not read (DigiKey search gave no matching product) | not read | not read | not read | not read | not read | not read | not read | not read | not read | not read |

Not found / not read: RECOM R1SE-1212 and ROE-1212S (DigiKey search returned no product page; only substitutes). Mouser pages for B1212S-1WR3 and MEE1S1212SC did not load.

Notes:
- B1212S-1WR3 is marked **"Not For New Designs"** on DigiKey, with a "not recommended for new design" banner. Stock is in hand, but it is a poor choice for a new board.
- MEE1S1212SC is **Active**, with a 19-week manufacturer lead time, 85% efficiency, -40 to +85 C, and 568 in stock at DigiKey.
- CRE1S1212SC (Murata, DigiKey 811-3199-ND, $3.42, 26,834 in stock) appeared as a substitute on the Mornsun page. Not read in detail; a possible cheaper alternative to check.

Recommendation for A: MEE1S1212SC, 2 units, DigiKey. Confirm ripple, minimum load and stacking in the datasheet before ordering.

## B. External 12 V adapter, 1.5 A or more, universal input, IEC inlet

| MPN | Distributor | Price qty 1 | Stock | Plug | Polarity | Inlet | Ripple | Datasheet |
|---|---|---|---|---|---|---|---|---|
| **GST18A12-P1J** (Mean Well) | DigiKey 1866-2052-ND | $14.10 | 3,857 | 2.1 x 5.5 x 11.0 mm barrel | Positive centre | IEC 320-C14 on the adapter, **cord sold separately** (cord YP12_YC12, NEMA 5-15P to C13, $7.11, 7,092 in stock; not suitable for 230 V use) | not read | Mean Well GST18A series datasheet (link not captured) |

Notes:
- Input 85-264 VAC, 12 V, 1.5 A, 18 W, Class I, medical-grade series (GST/GSM, the product page says "industrial and medical-grade"). No-load power 75 mW max. Approvals include CE, cULus, GS, KC, RCM.
- Stock is good, but the page says **17-week manufacturer standard lead time**.
- GSM18A12: DigiKey search gave no product. Not read.
- GST25A12: not searched.
- For 230 V / Israel: the C14 inlet is good, but a 230 V cord with a Schuko or Israeli plug (SI 32) must be bought separately. Not checked.

## Not done
- Mouser prices and stock: not read.
- Datasheets: not opened, so no ripple, regulation, Fsw or stacking figures are confirmed.
- Nothing added to cart or ordered.
