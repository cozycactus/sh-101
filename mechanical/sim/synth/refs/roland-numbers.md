# Roland SH-101: numbers a simulation can be checked against

Read by the 13b session on 28–29 Nov 2026 from the primary sources, page images, not from memory.

## Sources
- **Service Notes, first edition, 1 Nov 1982** — `refs/service-notes-1982/roland-sh101-service-notes-1982.pdf` (10 pages,
  scans without a text layer: read pages as images; do not commit the PDF). Source:
  https://ia600607.us.archive.org/13/items/synthmanual-roland-sh-101-service-notes/rolandsh-101servicenotes_text.pdf
  Page 2 specifications and views; 3 block diagram; 4–5 CPU program; 6 adjustment procedures; 7 bender / jack boards;
  8 board drawings; 9 main circuit diagram; 10 parts list.
- **Owner's manual, 1982** (Roland manual archive, 62 pages, Japanese text first): 
  https://cdn.roland.com/assets/media/pdf/SH-101_OM.pdf — opens in the browser pane, not through WebFetch.
  ENV is on printed pages 10–11 (PDF pages 6–7).
- Roland support page: https://support.roland.com/hc/en-us/articles/201921519-SH-101-Technical-Specifications

## Specifications (Service Notes, page 2)
- Keyboard 32 keys, F scale. VCO: range 16', 8', 4', 2'; pulse width modulation 50 % – 0 % (support page: "50 % – min");
  tune ±50 cent.
- VCF: cutoff 10 Hz – 20 kHz; key follow 0 – 100 %.
- ENV: attack 1.5 ms – 4 s; decay 2 ms – 10 s; sustain 0 – 100 %; release 2 ms – 10 s.
- Modulator: LFO / CLK rate 0.1 Hz – 30 Hz. Portamento 0 – 5 s (bender board). Transpose L / M / H. Sequencer 100 steps.
- Outputs: audio 0 dBm max; phones 8 Ω; gate OFF 0 V, ON 12 V (support page: 10 V at 100 kΩ load);
  CV 1 V / octave, 0.415 V – 5 V.
- Inputs: gate +2.5 V or more; CV 1 V / octave, 0 – 7 V; ext clock +2.5 V or more; DC 9 – 12 V.
- Power: six 1.5 V cells or 9 – 12 V adaptor; consumption 1 W.

## CPU and test mode (pages 4–5)
- CPU 80C49; program steps 3–13 repeat at 1.5 – 3.5 ms intervals.
- Test mode table (KCV / Range / Gate): PLAY 2.75 V / 0 V / off; ARPEGGIO DOWN 2.5 V / 0 V / off;
  ARPEGGIO U&D 4.75 V / 0 V / on; ARPEGGIO UP 0 V / 4.75 V / on; LOAD 0 V / 0 V / off.
- Range data: 16' 1 V, 8' 2 V, 4' 3 V, 2' 4 V. CV after the D/A: transpose L lowest F 0.417 V; M lowest F 1.417 V;
  H lowest F 2.417 V; H highest C 5.0 V.
- Clock: a low-to-high clock edge (LFO or EXT CLK) is inverted by TR11 and read at T1. Clock reset: the CPU resets the
  clock when a key is pressed with the selector at LFO or in arpeggio mode.

## Adjustment procedures (page 6) — targets a simulated trimmer must be able to reach
- D/A tune (VR-2): CV out 0 V ± 1 mV in test mode with LOAD. D/A width (+5 V, VR-1): PLAY → 2.75 V ± 1 mV.
  D/A linearity (VR-3 on the synth board): ARPEGGIO DOWN → 2.5 V ± 1 mV.
- VCO: reference A = 442 Hz (range 8', transpose M, key A4); VCO width (VR-6) so that F3 and F5 both beat zero against
  the reference; VCO tune (VR-7) 442 Hz with TUNE (VR-9) centred; range width (VR-5): UP gives the same pitch as U&D.
  Pulse width: adjust for a 1 : 1 mark / space ratio.
- VCF: with cutoff about 1 kHz (self-oscillating), VCF width (VR-8) so that the F5 cycle is half the F4 cycle
  (1 V / octave tracking).
- LFO MOD offset (bender board, VR-3 there): 0 ± 2 mV. No adjustment exists for the envelope generator.

## Parts (page 10 and the legend of page 9)
- IC1, IC2 M5218L; IC3, 4, 5, 12, 16, 18 IR9022 (the project uses TL022 there); IC6 TMP80C49P-6-7301; IC7 HD14050B;
  IC8 HD14556B; IC9, 11 TL062; IC10 4052B; IC13 CEM3340; IC14 IR3109; IC15 BA662A (offset selected); IC17 4013B.
- TR1 2SD571; TR23 2SC945 (selected for noise); other NPN 2SC1815GR; PNP 2SA1015GR. D1 1S1585; D3 05Z36Y; D4 1SZ46A;
  D5 05Z11X; D8 1SR35-200; other diodes 1S2473; LEDs GL-9PR2.
- Sliders 30 mm: S3018P405-100KA, -100KB, -1MA.

## Already simulated in this repository (method to follow)
- `mechanical/sim/env/` — envelope generator and the GATE+TRIG / LFO positions of S7: README.md, `make_env_sch.py`,
  `run_env.py`, `manual_check.py`, `trig_lfo_check.py`. Results: attack 1.3 ms – 3.64 s, decay 1.9 ms – 10.3 s
  (90 → 10 %), release 3.0 ms – 10.3 s, sustain linear, rest 5.0 V, peak 9.9 V.
- `mechanical/sim/vendor-models/tl022-ti/` — the TI TL022 macromodel.
- `mechanical/roland-copper/synth/tools/compare_control_orig.py` and `work/task-13b/sim/compare_reva_orig.py` — the
  netlist against the copper of the built boards (these show copper = netlist; they do not show that the circuit works).
