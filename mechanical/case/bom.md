# SH-101 case: shopping list (BOM), Task 1

Prices read on the product pages in the browser on **2026-11-07**. Nothing added to a cart, nothing ordered. Machine-readable data: `mechanical/case/parts.json`.

**Not included in any total:** shipping to Israel, import VAT and duty, distributor tariffs. None of these was visible on the pages read.

**FX (assumed, not read from a page):** 1 USD = 3.30 ILS, 1 GBP = 1.27 USD (so 1 GBP = 4.19 ILS). Replace with the day's rate before ordering.

## Table

| # | What | Qty | Unit price | Line total | Source (vendor, stock) | Date |
|---|---|---|---|---|---|---|
| 1 | Birch plywood 12 mm, 1.22 x 2.44 m (Shults) | 1 sheet | 187 ILS | 187 ILS | Shults, Ra'anana. Cut-to-size offered, fee not shown on page | 2026-11-07 |
| 2 | DC jack 5.5/2.1 mm, panel mount, CLIFF FC681473 (supplied with nut) | 1 | 2.72 USD | 2.72 USD | DigiKey 4654-FC681473-ND, 199 in stock | 2026-11-07 |
| 3 | M4 x 16 stainless pan head seal screw, APM RM4X16MM 2701 (rail end) | 8 | 1.03 USD | 8.24 USD | Mouser 608-RM4X16MM2701, 52 in stock | 2026-11-07 |
| 4 | M3 x 6 stainless pan head seal screw, APM RM3X6MM 2701 (panel) | 12 | 0.473 USD (tier 10+) | 5.68 USD | Mouser 608-RM3X6MM2701, 19,951 in stock | 2026-11-07 |
| 5 | Torx wood screw 4 x 35 mm (Shults), pack of 200 | 1 pack | 31 ILS | 31 ILS | Shults, Ra'anana. Head type "star", countersunk not stated | 2026-11-07 |
| 6 | Wood glue Elmer's, 473 ml (PVA type, not confirmed on page) | 1 | **не проверено** | **не проверено** | Shults. Range seen 20-48 ILS, 473 ml price not confirmed | 2026-11-07 |
| 7 | Texsrol teak oil, 1 L (exterior oil, see note) | 1 | 136 ILS | 136 ILS | Shults | 2026-11-07 |
| 8 | Rubber bumper, round black, 12.7 mm, adhesive, Essentra ASPR-8-062 | 4 | 0.10 USD | 0.40 USD | Mouser 144-ASPR-8-062, 20,400 in stock | 2026-11-07 |
| 9 | Eurorack rails 104HP, no fixings, SynthRacks (2 pairs) | 2 pairs | 28 GBP per pair | 56 GBP | SynthRacks, add-to-basket active, stock count not shown. See Concerns | 2026-11-07 |

Rows 2 to 4 and 8 are DigiKey or Mouser parts. Row 5 is an Israeli shop: no Mouser/DigiKey/LCSC source was found for these screws.

## Totals

| Currency | Subtotal | Notes |
|---|---|---|
| ILS | 354 | rows 1, 5, 7 |
| USD | 17.04 | rows 2, 3, 4, 8 |
| GBP | 56 (= 71.12 USD) | row 9 |
| **Total, USD** | **195.43** | 354 ILS / 3.30 + 17.04 + 71.12 |
| **Total, ILS** | **644.93** | 354 + (17.04 + 71.12) x 3.30 |

Excludes row 6 (glue, not read), shipping, VAT and duty.

## Alternatives and concerns

- **Rails (row 9), the brief's first choice is out of stock.** Analogue Haven's Tiptop Z-Rails 104HP silver is listed at $48 per set (2 rails) and marked "out of stock" on 2026-11-07. Black is also out of stock. Thomann US sells the silver pair at $55, "in stock within 7-9 weeks", shipping calculated at checkout.
- **SynthRacks rails are not the Tiptop profile.** The case plan's rail dimensions and axis offsets come from the Tiptop Z-Rail data sheet. SynthRacks publishes no dimensioned drawing. The rails also come with M5 x 35 mm end screws, not the M4 the spec uses. Decide before cutting the cheek holes.
- **DC jack, datasheet gaps.** The CLIFF datasheet gives no max panel thickness and no nut across-flats. Hole diameter is taken from the M12.7 thread, and flange diameter from the largest circle in the front view (Ø16.00). The jack is rated **1 A at 12 V**, so check it against the power board load. Alternative not chosen: Switchcraft 721A at Mouser (3,608 in stock, $5.06, 2.1/5.5 mm, 5 A), but its datasheet drawing could not be read at a legible size, so its numbers are unverified.
- **Screws.** The M4 and M3 items are APM seal screws with an O-ring under the head, not plain screws. Check the O-ring does not stop the head seating in the cheek countersink. The M4 length (16 mm) is an assumption.
- **Wood screws.** The Shults page says "star head". It does not say countersunk, and the spec calls for countersunk.
- **Oil.** Texsrol teak oil is described as an exterior oil. A clear interior oil or varnish may suit better.
- **Plywood.** The 3.0 mm kerf is an assumption (not stated on the shop page). The cut-to-size fee is not on the page.
- **Glue.** The brief asks for PVA. The Shults page does not say PVA. Elmer's wood glue is PVA-type, but confirm on the label.

## Sources checked directly (all read 2026-11-07)

- Shults plywood: https://shults.co.il/shop/%D7%A2%D7%A5/%D7%9C%D7%91%D7%99%D7%93%D7%99%D7%9D%D7%93%D7%99%D7%A7%D7%98%D7%99%D7%9D/%D7%93%D7%99%D7%A7%D7%98-%D7%91%D7%99%D7%A8%D7%A5-%D7%9C%D7%91%D7%A0%D7%94-12-%D7%9E%D7%9E/
- DigiKey FC681473: https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681473/20532443 (datasheet local copy: `mechanical/case/downloads/cliff/FC681473-74.pdf`)
- Mouser RM4X16MM 2701: https://www.mouser.com/ProductDetail/APM-HEXSEAL/RM4X16MM-2701
- Mouser RM3X6MM 2701: https://www.mouser.com/ProductDetail/APM-HEXSEAL/RM3X6MM-2701
- Shults Torx 4x35: https://shults.co.il/shop/%d7%91%d7%a8%d7%92%d7%99%d7%9d/%d7%91%d7%a8%d7%92%d7%99-%d7%98%d7%95%d7%a8%d7%a7%d7%a1/%d7%91%d7%a8%d7%92%d7%99-%d7%98%d7%95%d7%a8%d7%a7%d7%a1-4-35-200-%d7%99%d7%97/
- Shults Elmer's glue: https://shults.co.il/shop/%d7%a6%d7%91%d7%a2/%d7%a0%d7%9c%d7%95%d7%95%d7%99%d7%9d-%d7%9c%d7%a6%d7%91%d7%a2/%d7%93%d7%91%d7%a7-%d7%a2%d7%a5-elmers/
- Shults Texsrol: https://shults.co.il/shop/%d7%a6%d7%91%d7%a2/%d7%a6%d7%91%d7%a2-%d7%9c%d7%a2%d7%a5-%d7%a7%d7%a9%d7%94-flood-hardwood/%d7%a9%d7%9e%d7%9f-%d7%98%d7%99%d7%a7-%d7%98%d7%a7%d7%a1%d7%98%d7%a8%d7%95%d7%9c-1-%d7%9c%d7%99%d7%98%d7%a8/
- Mouser ASPR-8-062: https://www.mouser.com/ProductDetail/Essentra/ASPR-8-062
- SynthRacks rails: https://synthracks.com/shop/eurorack-rails
- Analogue Haven Z-Rails: https://analoguehaven.com/tiptop-audio/z-rails
- Thomann Z-Rails 104HP silver: https://www.thomannmusic.com/tiptop_audio_z_rails_104hp_silver.htm
