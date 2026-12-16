# SH-101 case: shopping list (BOM), Task 1

Prices read on the product pages in the browser on **2026-11-07**. Nothing added to a cart, nothing ordered. Machine-readable data: `mechanical/case/parts.json`.

**Not included in any total:** shipping to Israel, import VAT and duty, distributor tariffs. None of these was visible on the pages read.

**FX (assumed, not read from a page):** 1 USD = 3.30 ILS, 1 GBP = 1.27 USD (so 1 GBP = 4.19 ILS). Replace with the day's rate before ordering.

## Table

| # | What | Qty | Unit price | Line total | Source (vendor, stock) | Date |
|---|---|---|---|---|---|---|
| 1 | Birch plywood 12 mm, 1.22 x 2.44 m (Shults) | 1 sheet | 187 ILS | 187 ILS | Shults, Ra'anana. Cut-to-size offered, fee not shown on page | 2026-11-07 |
| 2 | DC jack 5.5/2.1 mm, panel mount, CLIFF FC681473 (supplied with nut) | 1 | 2.72 USD | 2.72 USD | DigiKey 4654-FC681473-ND, 199 in stock | 2026-11-07 |
| 3 | M4 x 16 stainless pan head seal screw, APM RM4X16MM 2701 (bar end, all bars; 6 + 2 spare) | 8 | 1.03 USD | 8.24 USD | Mouser 608-RM4X16MM2701, 52 in stock | 2026-11-07 |
| 4 | M3 x 6 black ISO 7380-1 button head hex socket screw (panel to bars, both panels; 3U panel: 10 used + 2 spare) | 12 | **не проверено** | **не проверено** | Any fastener shop: user decision of 8 Nov 2026, outside Mouser/DigiKey/LCSC. Not browsed. The 1U row needs 14 more of the same screw (tile panel 4, I/O panel 6, blank panel 4): see the note below. Replaces the stainless APM RM3X6MM 2701 | 2026-11-08 |
| 5 | Torx wood screw 4 x 35 mm (Shults), pack of 200 | 1 pack | 31 ILS | 31 ILS | Shults, Ra'anana. Head type "star", countersunk not stated | 2026-11-07 |
| 6 | Wood glue Elmer's, 473 ml (PVA type, not confirmed on page) | 1 | **не проверено** | **не проверено** | Shults. Range seen 20-48 ILS, 473 ml price not confirmed | 2026-11-07 |
| 7 | Texsrol teak oil, 1 L (exterior oil, see note) | 1 | 136 ILS | 136 ILS | Shults | 2026-11-07 |
| 8 | Rubber bumper, round black, 12.7 mm, adhesive, Essentra ASPR-8-062 | 4 | 0.10 USD | 0.40 USD | Mouser 144-ASPR-8-062, 20,400 in stock | 2026-11-07 |
| 9 | Aluminium flat bar, 6063 or 6061, cut to 528.3 mm, workshop-machined: 1 x 20 x 8 mm + 2 x 12 x 8 mm (M3 tapped on the 3U axes only; M4 thread 4 mm, drill 5 mm, at both ends) | 3 bars | **не проверено** | **не проверено** | No readable price for either size. Tapping is a workshop quote. See Concerns | 2026-11-07 |
| 10 | M4 flat washer, stainless A2, ISO 7089 (DIN 125-A): ID 4.3, OD 9, 0.8 mm (user decision 29 Nov 2026), for the bar-end screws | 8 | **не проверено** | **не проверено** | Any fastener shop (exception, user decision 29 Nov 2026): no such washer in stock at Mouser or LCSC, DigiKey not readable (lookup 29 Nov 2026) | 2026-11-29 |

Rows 2, 3, 8 and 10 are DigiKey or Mouser parts. Row 5 is an Israeli shop: no Mouser/DigiKey/LCSC source was found for these screws. Row 4 is outside Mouser/DigiKey/LCSC by the user's decision (any fastener shop).

## Totals

| Currency | Subtotal | Notes |
|---|---|---|
| ILS | 354 | rows 1, 5, 7 |
| USD | 11.36 | rows 2, 3, 8 |
| GBP | 0 | none (rails row removed) |
| **Total, USD** | **118.63** | 354 ILS / 3.30 + 11.36 |
| **Total, ILS** | **391.49** | 354 + 11.36 x 3.30 |

Excludes row 4 (black M3 screws, price not read), row 6 (glue, not read), row 9 (bars, no readable price; workshop tapping is a quote) and row 10 (washers, price not read), plus shipping, VAT and duty. The earlier total of 124.31 USD / 410.23 ILS included the stainless APM M3 screws at 5.68 USD.

## Alternatives and concerns

- **Bars (row 9), no price read.** The bar price is a workshop quote, not a catalogue price. Neither 20 x 8 nor 12 x 8 bar had a readable price: Arad Metals lists 20 x 8 (profile 122008) with no price, and has no 12 x 8. Colour: black anodising or paint is preferred, because about 2.4 mm of the outer bars and the 4.8 mm gap show.
- **Tiptop Z-Rail dropped** (out of stock at Analogue Haven, 13 mm overhang, per spec Amendment 2). The three bars replace it.
- **DC jack, datasheet gaps.** The CLIFF datasheet gives no max panel thickness and no nut across-flats. Hole diameter is taken from the M12.7 thread, and flange diameter from the largest circle in the front view (Ø16.00). The jack is rated **1 A at 12 V**, so check it against the power board load. Alternative not chosen: Switchcraft 721A at Mouser (3,608 in stock, $5.06, 2.1/5.5 mm, 5 A), but its datasheet drawing could not be read at a legible size, so its numbers are unverified.
- **Screws.** The M4 items (row 3) are APM seal screws with an O-ring under the head, not plain screws. The M3 panel screws (row 4) are black ISO 7380 button heads (user decision, 8 Nov 2026), no O-ring; 4.4 mm of the 6 mm length goes into the thread after the 1.6 mm panel. The M4 screws go in dia 5.5 clearance holes in the cheeks with NO countersink, with a flat washer (ruling M15); assemble the panel to the bars first, then tighten the M4s. The M4 length (16 mm) is 12 mm plywood plus 4 mm of thread in the bar end (ruling M16); 6 are needed (3 bars x 2 ends) plus 2 spare.
- **Wood screws.** The Shults page says "star head". It does not say countersunk, and the spec calls for countersunk.
- **Oil.** Texsrol teak oil is described as an exterior oil. A clear interior oil or varnish may suit better.
- **Plywood.** The 3.0 mm kerf is an assumption (not stated on the shop page). The cut-to-size fee is not on the page.
- **Glue.** The brief asks for PVA. The Shults page does not say PVA. Elmer's wood glue is PVA-type, but confirm on the label.

## Not yet in the BOM

- M3 screws for the 1U row, all black ISO 7380 M3 x 6: tile panel 4 (in the 1U panel BOM), I/O panel 6 (in the power BOM), blank 21HP panel 4 (added 16 Dec 2026, counted only here and in `docs/order-list-2026-12-16.md`). Buy them together with row 4; the total for all panels is in section 7 of that list.
- Power-board standoffs and screws (power spec; the floor has 4 pilot holes dia 2.5).
- Foot height (the Essentra ASPR-8-062 datasheet was not read).
- Glue price (the 473 ml price was not read from the page).
- DC jack rating is only 1 A at 12 V: check it against the power board load.

## Sources checked directly (all read 2026-11-07)

- Shults plywood: https://shults.co.il/shop/%D7%A2%D7%A5/%D7%9C%D7%91%D7%99%D7%93%D7%99%D7%9D%D7%93%D7%99%D7%A7%D7%98%D7%99%D7%9D/%D7%93%D7%99%D7%A7%D7%98-%D7%91%D7%99%D7%A8%D7%A5-%D7%9C%D7%91%D7%A0%D7%94-12-%D7%9E%D7%9E/
- DigiKey FC681473: https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681473/20532443 (datasheet local copy: `mechanical/case/downloads/cliff/FC681473-74.pdf`)
- Mouser RM4X16MM 2701: https://www.mouser.com/ProductDetail/APM-HEXSEAL/RM4X16MM-2701 (data from the Task 1 read, 52 in stock)
- Mouser RM3X6MM 2701 (superseded by the black ISO 7380 screws of row 4, 8 Nov 2026): https://www.mouser.com/ProductDetail/APM-HEXSEAL/RM3X6MM-2701
- Shults Torx 4x35: https://shults.co.il/shop/%d7%91%d7%a8%d7%92%d7%99%d7%9d/%d7%91%d7%a8%d7%92%d7%99-%d7%98%d7%95%d7%a8%d7%a7%d7%a1/%d7%91%d7%a8%d7%92%d7%99-%d7%98%d7%95%d7%a8%d7%a7%d7%a1-4-35-200-%d7%99%d7%97/
- Shults Elmer's glue: https://shults.co.il/shop/%d7%a6%d7%91%d7%a2/%d7%a0%d7%9c%d7%95%d7%95%d7%99%d7%9d-%d7%9c%d7%a6%d7%91%d7%a2/%d7%93%d7%91%d7%a7-%d7%a2%d7%a5-elmers/
- Shults Texsrol: https://shults.co.il/shop/%d7%a6%d7%91%d7%a2/%d7%a6%d7%91%d7%a2-%d7%9c%d7%a2%d7%a5-%d7%a7%d7%a9%d7%94-flood-hardwood/%d7%a9%d7%9e%d7%9f-%d7%98%d7%99%d7%a7-%d7%98%d7%a7%d7%a1%d7%98%d7%a8%d7%95%d7%9c-1-%d7%9c%d7%99%d7%98%d7%a8/
- Mouser ASPR-8-062: https://www.mouser.com/ProductDetail/Essentra/ASPR-8-062
- Bar prices, all read 2026-11-07, none with a usable price: Arad Metals (20 x 8 listed, no price): https://aradmetals.co.il/%D7%A9%D7%98%D7%95%D7%97 ; Metals Delivered (imperial only): https://metalsdelivered.com/collections/aluminum-flat-bar-6063 ; OnlineMetals (403, security check): https://www.onlinemetals.com/en/buy/aluminum-rectangle-bar-6063 ; Industrial Metal Supply (403): https://www.industrialmetalsupply.com/products/aluminum/6063-rectangle-bar ; Misumi (page did not render): https://my.misumi-ec.com/vona2/detail/110300467110/
