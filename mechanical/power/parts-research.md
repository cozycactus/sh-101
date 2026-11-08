# Power board parts research (read 2026-11-08, partial)

Source rule: values only from pages read in the browser or datasheets. Anything else is "not read". Only DigiKey pages were reached; Mouser and LCSC were not read in this pass. No cart, order or login.

## Kind dcdc (isolated 12 V to 12 V)

| MPN | Distributor | Price qty 1 | Stock | Datasheet URL | min_load_ma | ripple_mv | fsw_khz | isolated_v | Stacking / +Vout to 0 V |
|---|---|---|---|---|---|---|---|---|---|
| MEE1S1212SC (Murata) | DigiKey 811-2761-ND | $5.63 | 568 | not read | not read | not read | not read | 1 kV (page) | not read |

Page facts: Active, 19-week manufacturer lead time, 1 W, 12 V out, Current out max 83 mA, input 10.8-13.2 V, 85% efficiency, -40 to +85 C, 4-SIP 11.5 x 6.0 x 10.0 mm.
Not on page: minimum load, ripple, Fsw, stacking. These need the datasheet, which I did not reach.

## Kind reg, TPS7A3001 or LM337

| MPN | Distributor | Price | Stock | Datasheet | vp / dropout at 15 mA | Notes |
|---|---|---|---|---|---|---|
| TPS7A3001 | DigiKey search | not read | not read | not read | not read | Search returned the LDO category (6 items), exact part not opened |
| LM337 | not read | not read | not read | not read | not read | not searched |

Step 3 fallback: NOT decided. TPS7A3001 was not confirmed as available, and LM337 was not checked, so neither the fallback nor the original choice is confirmed.

## Kind opamp, TL074 (DIP-14)

| MPN | Distributor | Price qty 1 | Stock | Notes |
|---|---|---|---|---|
| TL074CN (TI) | DigiKey, Amplifiers category | $0.84000 | not read | Page lists 14-PDIP. The STMicro TL074CN is $0.16328 on the same listing. Stock not read; datasheet not read |

## Kind tvs, SMAJ18A

| MPN | Distributor | Price qty 1 | Stock | Notes |
|---|---|---|---|---|
| SMAJ18A (Littelfuse) | DigiKey, TVS category | $0.48000 | not read | Listing: 18 VWM, 29.2 V VC, DO-214AC (SMA). Vbr and Vc at low current: not read. SMAJ13A: not read |

## Kind jfet, 2SK30A-GR

Not found on DigiKey (search returned no product; one substitute). Vp, Idss: not read. Not checked on Mouser, LCSC.

## Not read (this pass)

- Datasheets for all parts: not opened. Ripple, minimum load, Fsw, stacking, Vp, Idss, TVS breakdown voltage, Schottky, 78L15, transistors TR7/TR8 and D3-D5.
- Pots PTV09 100k A and 2M A, C&K L-series switches, Mini-PV jacks (1/2, 3, 4, 7, 10 pins), 3.5 mm TS jacks, PTC 0.5 A / 100 mA / 50 mA, housings, contacts, adapters: not read.
- Mouser and LCSC: not read.
- Stock and price for TL074 and SMAJ18A: not read.

## Step 4: JACK BOARD A (manual p.7 crop, scratchpad jackA_zoom.png)

Result: NOT CONFIRMED. The brief says to stop and ask on any mismatch.

- Manual pin numbering: the left pins run 40-49 for the jack wiring and 50-55 for DC IN and ground. Jacks J3 GATE OUT, J4 CV OUT, J5 GATE IN, J6 CV IN, J7 HOLD, J8 EXT CLK IN, J9 DC IN.
- The image shows the wire from pin 49 going to the J7 HOLD contact, and a node dot at the J7/J8 lower contacts that goes down to ground. The wire from pin 48 goes to J8 (EXT CLK IN).
- At this resolution I cannot tell whether the switch contacts go to CLK (pin 48) and to GND as the brief says. The HOLD contact appears to be wired to pin 49, which is not the GND the brief expects. This is a mismatch to confirm with the user, not a pass.

## Step 5 (cord)

Not done. The user has to decide on C13 cord with SI-32 plug.

## Update 2026-11-09 (task 1, completed pass)

Superseded by `mechanical/power/parts.json`, where every entry carries its `source`. Highlights: MEE1S1212SC datasheet read (min load 8.3 mA = 10 % of 83 mA, ripple 10 typ / 35 max mVp-p, Fsw 70 kHz, pins 1 -Vin, 2 +Vin, 3 -Vo, 4 +Vo); TPS7A3001DGNR in stock at LCSC (5,691), so no LM337 fallback; no 2 Mohm PTV09 exists (1 Mohm A + C10 0.68 uF); JFET replacement MMBFJ202; jack ACJM-MV35-2S (mounting face 24 mm above the PCB, see concern in its entry). Step 4 (JACK BOARD A) was confirmed by the controller, the "NOT CONFIRMED" note above is outdated. Step 5 (cord) stays open.
