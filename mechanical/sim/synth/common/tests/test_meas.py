import unittest

import numpy as np

from synthsim import meas


class TimeMeasurements(unittest.TestCase):
    def test_crossings_edges_and_window(self):
        t, y = [0, 1, 3, 4], [-1, 1, -1, 1]
        np.testing.assert_allclose(meas.crossings(t, y), [.5, 2, 3.5])
        np.testing.assert_allclose(meas.crossings(t, y, .5, edge="rising"), [.75, 3.75])
        np.testing.assert_allclose(meas.crossings(t, y, edge="falling", start=1.5, stop=2.5), [2])
        np.testing.assert_allclose(meas.crossings(t, y, start=1.5, stop=2), [2])

    def test_exact_level_plateau_and_tangent(self):
        np.testing.assert_equal(meas.crossings(range(7), [-1, 0, 0, 1, 0, 1, -1]), [1, 5.5])
        self.assertEqual(len(meas.crossings([0, 1, 2], [0, 0, 0])), 0)

    def test_rise_time(self):
        self.assertAlmostEqual(meas.rise_time([0, 1, 3, 4], [0, 0, 2, 2]), 1.6)
        self.assertEqual(meas.rise_time([0, 1, 2], [0, 1, 0], fractions=(0, 1)), 1)
        self.assertAlmostEqual(meas.rise_time([0, 1, 2, 3], [0, .5, 0, 1]), .8)
        self.assertIsNone(meas.rise_time([0, 1], [1, 0], levels=(0, 1)))
        self.assertIsNone(meas.rise_time([0, 1], [1, 1]))

    def test_time_weighted_stats_and_interpolated_edges(self):
        t, y = [0, 1, 4], [0, 4, 4]
        self.assertEqual(meas.at(t, y, .25), 1)
        np.testing.assert_equal(meas.window(t, y, .25, 2), ([.25, 1, 2], [1, 4, 4]))
        stats = meas.stats(t, y, .25, 2)
        self.assertAlmostEqual(stats.mean, 5.875 / 1.75)
        self.assertEqual((stats.minimum, stats.peak, stats.peak_to_peak), (1, 4, 3))

    def test_zero_crossing_frequency_with_uneven_samples(self):
        time = np.linspace(0, 1, 4097) ** 1.3
        tone = np.sin(2 * np.pi * 80 * time + .1)
        self.assertAlmostEqual(meas.frequency(time, tone, start=.02, stop=.98), 80, places=3)
        self.assertIsNone(meas.frequency([0, 1, 2], [-1, 1, 1]))

    def test_invalid_trace_or_window(self):
        for t, y in [([0, 0], [1, 2]), ([0, 1], [1, np.nan]), ([0, 1], [1])]:
            with self.subTest(t=t, y=y), self.assertRaises(ValueError):
                meas.stats(t, y)
        with self.assertRaises(ValueError):
            meas.window([0, 1], [1, 2], stop=2)
        with self.assertRaises(ValueError):
            meas.at([0, 1], [1, 2], -1)


class SpectralMeasurements(unittest.TestCase):
    def test_fft_gain_dc_and_nyquist(self):
        t = np.arange(4096) / 4096
        y = 3 + 2 * np.sin(2 * np.pi * 70 * t) + .125 * np.cos(np.pi * np.arange(len(t)))
        for window in ("hann", "rect"):
            with self.subTest(window=window):
                sp = meas.spectrum(t, y, window_name=window, remove_dc=False)
                self.assertEqual(sp.frequency[70], 70)
                self.assertAlmostEqual(sp.amplitude[0], 3)
                self.assertAlmostEqual(sp.amplitude[70], 2)
                self.assertAlmostEqual(sp.amplitude[-1], .125)
                self.assertAlmostEqual(sp.db[70], 20 * np.log10(2))

    def test_off_bin_harmonics_and_thd(self):
        t = np.arange(8192) / 8192
        f = 101.375
        phase = 2 * np.pi * f * t
        signal = 2 + np.sin(phase) + .1 * np.sin(2 * phase + .35) + .04 * np.cos(3 * phase)
        sp = meas.spectrum(t, signal, sample_rate=8192)
        h1, h2, h3 = meas.harmonics(sp, f, 3)
        self.assertAlmostEqual(h1.amplitude, 1, places=6)
        self.assertEqual(h2.order, 2)
        self.assertAlmostEqual(h2.db, -20, places=4)
        self.assertAlmostEqual(h2.dbc, -20, places=4)
        self.assertAlmostEqual(h3.frequency, 3 * f)
        self.assertAlmostEqual(meas.thd(sp, f, 5), np.hypot(.1, .04), places=6)

    def test_adaptive_trace_and_rate_limits(self):
        t = np.linspace(0, 1, 12001) ** 1.25
        sp = meas.spectrum(t, np.sin(2 * np.pi * 127 * t), sample_rate=2048)
        self.assertAlmostEqual(sp.frequency[np.argmax(sp.amplitude)], 127, delta=.1)
        self.assertAlmostEqual(meas.harmonics(sp, 127, 1)[0].amplitude, 1, places=3)
        with self.assertRaisesRegex(ValueError, "second harmonic"):
            meas.thd(sp, 700)
        with self.assertRaises(ValueError):
            meas.spectrum(t, t, sample_rate=1)
        with self.assertRaisesRegex(ValueError, "zero"):
            meas.harmonics(meas.spectrum(t, np.zeros_like(t)), 100)
