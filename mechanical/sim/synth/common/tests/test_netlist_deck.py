from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from synthsim import Board, Deck
from synthsim.deck import spice_value
from synthsim.netlist import spice_net


def write_board(path, nets):
    refs = sorted({ref for pins in nets.values() for ref, pin in pins})
    parts = "".join(f'<comp ref="{ref}"><value>1k</value></comp>' for ref in refs)
    blocks = []
    for name, pins in nets.items():
        nodes = "".join(f'<node ref="{ref}" pin="{pin}"/>' for ref, pin in pins)
        blocks.append(f'<net name="{name}">{nodes}</net>')
    path.write_text(f"<export><components>{parts}</components><nets>{''.join(blocks)}</nets></export>")
    return path


class NetlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = Board.load()

    def test_live_joins_and_local_names(self):
        self.assertEqual(len(self.board.parts(board="synth")), 483)          # 482 on the board + D207 on the legs of C39
        self.assertEqual(dict(self.board.part("D207", "synth").pins), {"1": "GNDPWR", "2": "-5V"})
        self.assertEqual(len(self.board.parts(board="control")), 143)
        self.assertEqual(len(self.board.pad_joins), 51)
        self.assertEqual(self.board.net_of("P86", 1, "control"), "/ENV_A_WIPER")
        self.assertEqual(self.board.net_of("P86", 1, "synth"), "/ENV_A_WIPER")
        self.assertIn(("control", "RV22", "2"), self.board.pins_on("/ENV_A_WIPER"))
        self.assertEqual(self.board.merged_net("synth", "Net-(J1-Pin_3)"), "Net-_J1-Pin_3_")
        self.assertEqual(self.board.merged_net("control", "Net-(J1-Pin_3)"), "+14V")
        self.assertEqual(self.board.net_of("U18", 2), "control__Net-_U18A--_")
        self.assertEqual(spice_net("Net-(J1-Pin_2)"), "Net-_J1-Pin_2_")
        with self.assertRaisesRegex(KeyError, "ambiguous"):
            self.board.part("P86")

    def test_expect_names_and_complete_raw_pin_map(self):
        self.board.expect({"R10": ("22k", {1: "Net-(U5A--)", 2: "GNDPWR"})}, "synth")
        with self.assertRaises(SystemExit) as error:
            self.board.expect({"R10": ("42k", {1: "bad"})}, "synth")
        for message in ("value expected '42k', found '22k'", "R10.1", "R10.2"):
            self.assertIn(message, str(error.exception))

    def test_transitive_joins_and_local_name_collisions(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            synth = write_board(base / "s.xml", {
                "/sim": [("P1", 1)], "/alias": [("P2", 1), ("P3", 1)],
                "Net-(a)": [("R1", 1)], "net-_a_": [("R1", 2)],
                "+5V": [("R2", 1)],
            })
            control = write_board(base / "c.xml", {
                "/common": [("P1", 1), ("P2", 1)], "/end": [("P3", 1)],
                "Net-(a)": [("R1", 1)], "+5V": [("R1", 2)],
            })
            board = Board.load(synth, control)
        self.assertEqual(len(set(board.pad_joins.values())), 1)
        self.assertEqual(board.merged_net("control", "/end"), "/alias")
        self.assertEqual({pin[0] for pin in board.pins_on("+5V")}, {"synth", "control"})
        nets = {board.net_of("R1", 1, "synth").lower(),
                board.net_of("R1", 2, "synth").lower(),
                board.net_of("R1", 1, "control").lower()}
        self.assertEqual(len(nets), 3)


class DeckTests(unittest.TestCase):
    def test_nominals(self):
        for source, target in {"4n7": "4.7n", "10u 16v": "10u", "4R7": "4.7",
                               "1M5 1% MF": "1.5Meg", "1Meg": "1Meg", "1e-3": "1e-3"}.items():
            self.assertEqual(spice_value(source), target)
        with self.assertRaises(ValueError):
            spice_value("C")

    def test_xml_device_order_and_subcircuit_annotations(self):
        b = Board.load()
        d = Deck(b)
        d.add("D32 Q29 U16 U1 RV22")
        d.add_subckt("U17", "CD4013_BEH", reason="flip-flop model")
        s = d.render()
        for ref, pins in {"D32": (2, 1), "Q29": (2, 3, 1),
                          "XU16": range(1, 9), "ARV22": (1, 2, 3)}.items():
            base = ref if not ref.startswith(("X", "A")) else ref[1:]
            nodes = " ".join(b.net_of(base, i) for i in pins)
            self.assertIn(f"\n{ref} {nodes} ", s)
        self.assertIn(".model __RV22 potentiometer(r=1Meg position=0.5)", s)
        self.assertEqual(len(d.behaviors()), 2)
        self.assertIn("GENERIC_OPAMP_DUAL", d.behaviors()[0])
        self.assertIn("CD4013_BEH", d.behaviors()[1])
        self.assertEqual(s.count("discrete.lib"), 1)
        with self.assertRaisesRegex(ValueError, "duplicate SPICE device"):
            d.add("Q29")

    def test_tl062_selects_vendor_package_in_xml_pin_order(self):
        board = Board.load()
        deck = Deck(board)
        u11 = deck.add_subckt("U11", "TL062_DUAL", "synth")
        self.assertIn("/tl062.lib", deck.render())
        (u9,) = deck.add("U9", "synth")
        (u1,) = deck.add("U1", "synth")
        rendered = deck.render().splitlines()
        for ref, instance, model in (("U9", u9, "TL062_DUAL"), ("U11", u11, "TL062_DUAL"),
                                     ("U1", u1, "GENERIC_OPAMP_DUAL")):
            nodes = " ".join(board.net_of(ref, pin, "synth") for pin in range(1, 9))
            self.assertIn(f"{instance} {nodes} {model}", rendered)
        self.assertEqual(sum("/tl062.lib" in line for line in rendered), 1)
        self.assertTrue(any("/generic_opamp.lib" in line for line in rendered))

    def test_stubs_recorded_in_deck_header(self):
        d = Deck()
        d.stub_v("vs", "a", "0", 1)
        d.stub_r("load", "a", "0", "1k")
        d.stub_pwl("ctrl", "b", "0", [(0, 0), (1e-3, 1)])
        d.stub_switch("channel", "a", "0", "b", reason="test switch")
        self.assertEqual(len(d.stubs()), 4)
        self.assertEqual(d.render().splitlines()[1:5], ["* Stub: " + s for s in d.stubs()])
        with self.assertRaisesRegex(ValueError, "increasing"):
            d.stub_pwl("bad", "b", "0", [(1, 0), (1, 1)])
