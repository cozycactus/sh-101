#!/usr/bin/env python3
"""Minimal XML-driven divider: R19 from P7 to output, R10 from output to ground."""

from pathlib import Path

from synthsim import Board, Deck, meas, ngrun


def main():
    board = Board.load()
    board.expect({
        "R10": ("22k", {1: "Net-(U5A--)", 2: "GNDPWR"}),
        "R19": ("100k", {1: "Net-(J15-Pin_7)", 2: "Net-(U5A--)"}),
    }, board="synth")
    vin = board.pad_joins["P7"]
    out = board.net_of("R10", 1, board="synth")
    deck = Deck(board, "SH-101 divider R19–R10")
    deck.add("R19 R10", board="synth")
    deck.stub_v("gnd", "GNDPWR", "0", 0, reason="привязка к нулю SPICE")
    deck.stub_v("input", vin, "GNDPWR", 12, reason="идеальный вход делителя")
    path = deck.write(Path(__file__).resolve().parent / "work/divider.cir")
    wave = ngrun.run(path, tran=(1e-3, .02), vectors=[f"v({out})"])
    mean = meas.stats(wave.time, wave.v(out), .005, .020).mean
    print(f"Делитель R19–R10: {mean:.6f} В")
    return int(abs(mean - 12 * 22 / 122) > 1e-6)


if __name__ == "__main__":
    raise SystemExit(main())
