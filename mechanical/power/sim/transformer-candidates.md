# Off-the-shelf multi-winding transformers for the 9-12 V, ~1 W converter

Date of check: 2026-11-08. Stock figures are read from distributor product pages in the browser unless marked otherwise. Search-result snippets are not counted as stock.

## Candidates

| # | MPN | Distributor | Windings | Inductance | DCR | Isat / current rating | Package / size | Price @1 | Stock (product page) | Datasheet |
|---|-----|-------------|----------|-----------|-----|----------------------|----------------|----------|----------------------|-----------|
| 1 | 749196301 (WE-FLEX, W/O air gap) | Mouser #710-749196301 | 6 (triple primary, triple secondary, turns 1:1:1:1:1:1) | 153.8 uH | not read | Description says 0.02 A; spec table lists secondary current 970 mA; Isat not confirmed | SMD, 17.5 x 22.1 x 8.3 mm | $7.82 | 504 (can ship immediately) | https://www.we-online.com/components/products/datasheet/749196301.pdf |
| 2 | 749196508 (WE-FLEX HV) | Mouser #710-749196508 | 6 (triple primary, triple secondary, turns 1:1:1:1:1:1) | 196 uH | not read | Secondary current 1.35 A (spec table); Isat not confirmed | SMD, 29.5 x 21.5 x 12 mm | $13.02 (from search listing; product-page price not read) | 120 (can ship immediately) | https://www.we-online.com/components/products/datasheet/749196508.pdf |
| 3 | 749196201 (WE-FLEX, configurable for DC/DC) | DigiKey 732-749196201TR-ND (product page read at digikey.be) | not stated on page | 140 uH @ 10 kHz | not read | not stated on page | SMD, 16.3 x 12.0 x 7.4 mm | EUR 6.54 (DigiKey .be) | 426 | Linked from DigiKey page; datasheet not opened |
| 4 | 749196108 (WE-FLEX HV) | DigiKey 732-11468-1-ND (product page read at digikey.co.uk) | not stated on page | 224.6 uH @ 100 kHz | not read | not stated on page | SMD, 12.9 x 9.19 x 6.2 mm (footprint 13.0 x 12.9 mm) | GBP 6.95 | 93 | Linked from DigiKey page; datasheet not opened |

## Notes

- Candidates 1 and 2 are the only ones where the product page confirms six windings (1:1:1:1:1:1). That fits the requirement of one primary, one feedback and two secondaries that can be series-connected. Both are SMD only. No through-hole WE-FLEX part was confirmed.
- Candidate 1 has a rating conflict: the description says 0.02 A, but the spec table says 970 mA secondary current. This needs checking in the datasheet before use. The 0.02 A figure looks like a small-signal rating.
- Candidates 3 and 4 are WE-FLEX parts listed on DigiKey. Their winding count is not stated on the page. They must be checked against the datasheet before they can be considered.
- Mouser stock for 749196201 (497) and 749196108 is not part of this table. The Mouser search listing showed 497 for 749196201, but that figure is from a search snippet and was not read on a product page.
- Coilcraft Hexa-Path (HP / HPH): not read. The Mouser search for "Coilcraft HPH" returned only 0402 RF inductors, not Hexa-Path transformers. The DigiKey product page returned a Cloudflare challenge (HTTP 403). No stock figures are given for Coilcraft.
- Wurth 750-series flyback: not found on Mouser in a usable form. The one 1 W multi-output part found (750319282, 3 outputs, 1.5 W) is on RS Components, not one of the three allowed distributors. It was not checked further.
- Bourns SRF and Pulse multi-winding parts: not searched.
- Nothing was added to a cart or ordered. Cookie banners were declined or not present.

## Open items

- Open the datasheets for 749196301, 749196508, 749196201 and 749196108 to confirm the winding count, DCR and Isat.
- Check the Coilcraft Hexa-Path stock on Mouser or DigiKey directly, using a browser that passes the DigiKey bot check.
- Confirm whether any through-hole WE-FLEX or 750-series 1 W multi-output part is in stock at Mouser, DigiKey or LCSC.
