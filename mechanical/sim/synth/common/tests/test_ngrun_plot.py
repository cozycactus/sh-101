from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np

from synthsim import Board, Deck, meas, ngrun, plot


class RunnerTests(unittest.TestCase):
    def test_incomplete_data_and_timeout_show_log(self):
        with TemporaryDirectory(prefix="run test ") as directory:
            path = Deck().write(Path(directory) / "input.cir")

            def short_run(args, *, stdout, **kwargs):
                stdout.write(b"diagnostic line from ngspice\n")
                out = Path(args[-1]).parent / "trace.raw"
                out.write_text("Flags: real\nNo. Variables: 1\nNo. Points: 2\n"
                               "Variables:\n0 time time\nValues:\n0 0\n1 0.001\n")
                return subprocess.CompletedProcess(args, 0)

            with patch.object(ngrun.subprocess, "run", side_effect=short_run):
                with self.assertRaisesRegex(ngrun.NgspiceError, "incomplete transient") as error:
                    ngrun.run(path, tran=(1e-3, .01), ngspice="ngspice", work_dir=directory)
                self.assertIn("diagnostic line", str(error.exception))
            with patch.object(ngrun.subprocess, "run", side_effect=subprocess.TimeoutExpired([], .1)):
                with self.assertRaisesRegex(ngrun.NgspiceError, "timed out after 0.1 s"):
                    ngrun.run(path, tran=(1e-3, .01), timeout=.1, ngspice="ngspice")

    def test_rawfile_rejects_truncated_samples(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trace.raw"
            path.write_text("Flags: real\nNo. Variables: 2\nNo. Points: 2\n"
                            "Variables:\n0 time time\n1 v(a) voltage\nValues:\n0 0\n1\n1 0.001\n")
            with self.assertRaisesRegex(ValueError, "incomplete sample 1"):
                ngrun.read_raw(path)

    @unittest.skipUnless(ngrun.HOMEBREW_NGSPICE.is_file() or shutil.which("ngspice"),
                         "ngspice is not installed")
    def test_pot_sweep_and_relative_include_in_space_path(self):
        b = Board.load()
        deck = Deck(b)
        pot, = deck.add("RV24")
        high, out, low = (b.net_of("RV24", i) for i in (1, 2, 3))
        deck.stub_v("high", high, "0", 10)
        deck.stub_v("low", low, "0", 0)
        with TemporaryDirectory(prefix="sweep test ") as directory:
            path = deck.write(Path(directory) / "pot.cir")
            library = path.parent / "test library.lib"
            library.write_text(f"Rtest {out} 0 1e12\n")
            path.write_text(path.read_text().replace(".end\n", f'.include "{library.name}"\n.end\n'))
            cases = {str(p): {pot: p} for p in (0, .2, .75, 1)}
            traces = ngrun.sweep(path, cases, tran=(.001, .01), vectors=f"v({out})", work_dir=directory)
            with self.assertRaisesRegex(ngrun.NgspiceError, "nothing_here") as error:
                ngrun.run(path, tran=(.001, .01), vectors="v(nothing_here)")
            self.assertIn("ngspice log tail", str(error.exception))
        for p in (0, .2, .75, 1):
            wave = traces[str(p)]
            self.assertEqual(wave.time[-1], .01)
            self.assertAlmostEqual(wave.v(out)[-1], 10 * (1 - p), places=6)


class PlotTests(unittest.TestCase):
    def test_svg_curves_log_scales_and_russian_text(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "traces.svg"
            curves = {"выход & вход": ([0, 1, 10, 100], [0, 1, 100, 1000]),
                      "вторая кривая": ([1, 10, 100], [1, 10, 100])}
            plot.chart(path, curves, title="Логарифмические оси", xlabel="Частота, Гц",
                       ylabel="Уровень, В", xscale="log", yscale="log", png=False)
            svg = ET.parse(path)
            ns = {"svg": "http://www.w3.org/2000/svg"}
            self.assertEqual(len(svg.findall(".//svg:path", namespaces=ns)), 2)
            labels = {node.text for node in svg.findall(".//svg:text", namespaces=ns)}
            self.assertTrue({"выход & вход", "Частота, Гц"} <= labels)

    @unittest.skipUnless(shutil.which("rsvg-convert"), "rsvg-convert is not installed")
    def test_spectrum_renders_png(self):
        t = np.arange(1024) / 1024
        data = meas.spectrum(t, np.sin(2 * np.pi * 5 * t))
        with TemporaryDirectory() as directory:
            svg = plot.spectrum(Path(directory) / "spectrum.svg", {"основной тон": data})
            self.assertEqual(svg.with_suffix(".png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
