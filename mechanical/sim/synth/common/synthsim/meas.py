"""Time-domain measurements and windowed spectra of transient traces."""

from dataclasses import dataclass

import numpy as np


def _trace(time, values):
    t, y = np.asarray(time, dtype=float), np.asarray(values, dtype=float)
    if t.ndim != 1 or y.shape != t.shape or len(t) < 2:
        raise ValueError("time and values must be one-dimensional arrays of equal length ≥ 2")
    if not np.isfinite(t).all() or not np.isfinite(y).all() or np.any(t[1:] <= t[:-1]):
        raise ValueError("samples must be finite, with time strictly increasing")
    return t, y


def at(time, values, when):
    """Linearly interpolate a sample inside the trace."""
    t, y = _trace(time, values)
    if not t[0] <= when <= t[-1]:
        raise ValueError(f"sample time {when} outside trace [{t[0]}, {t[-1]}]")
    return float(np.interp(when, t, y))


def window(time, values, start=None, stop=None):
    """Return a closed time window, interpolating its first and last samples."""
    t, y = _trace(time, values)
    start = t[0] if start is None else float(start)
    stop = t[-1] if stop is None else float(stop)
    if not t[0] <= start < stop <= t[-1]:
        raise ValueError(f"window [{start}, {stop}] must be nonempty and inside the trace")
    if start == t[0] and stop == t[-1]:
        return t, y
    lo = np.searchsorted(t, start, side="right")
    hi = np.searchsorted(t, stop, side="left")
    left, right = np.interp([start, stop], t, y)
    return np.r_[start, t[lo:hi], stop], np.r_[left, y[lo:hi], right]


def crossings(time, values, level=0.0, *, edge="both", start=None, stop=None):
    """Find interpolated level crossings; a tangent touch is not a crossing."""
    if edge not in ("both", "rising", "falling"):
        raise ValueError("edge must be 'both', 'rising', or 'falling'")
    if not np.isfinite(level):
        raise ValueError("level must be finite")
    t, y = window(time, values, start, stop)
    y = y - level
    nonzero = np.flatnonzero(y)
    if not len(nonzero):
        return np.empty(0)
    left, right = nonzero[:-1], nonzero[1:]
    rising = (y[left] < 0) & (y[right] > 0)
    falling = (y[left] > 0) & (y[right] < 0)
    hits = rising if edge == "rising" else falling if edge == "falling" else rising | falling
    left, right = left[hits], right[hits]
    # At a plateau, take its first sample. Otherwise interpolate the edge.
    adjacent = right == left + 1
    times = t[left + 1].copy()
    a, b = left[adjacent], right[adjacent]
    times[adjacent] = t[a] - y[a] * (t[b] - t[a]) / (y[b] - y[a])
    last = nonzero[-1]
    if last + 1 < len(t) and (edge == "both" or (y[last] < 0) == (edge == "rising")):
        times = np.r_[times, t[last + 1]]
    return times


def rise_time(time, values, *, start=None, stop=None, levels=None, fractions=(0.1, 0.9)):
    """Measure the first ordered rising pair of fractional crossings, or return None."""
    t, y = window(time, values, start, stop)
    low, high = (float(y.min()), float(y.max())) if levels is None else levels
    first_fraction, last_fraction = fractions
    if not 0 <= first_fraction < last_fraction <= 1 or not np.isfinite([low, high]).all() or high < low:
        raise ValueError("expected ordered rise levels and 0 ≤ first fraction < last fraction ≤ 1")
    if high == low:
        return None
    def arrivals(fraction):
        threshold = low + fraction * (high - low)
        if fraction == 0:
            i = np.flatnonzero((y[:-1] <= threshold) & (y[1:] > threshold))
        else:
            i = np.flatnonzero((y[:-1] < threshold) & (y[1:] >= threshold))
        return t[i] + (threshold - y[i]) * (t[i + 1] - t[i]) / (y[i + 1] - y[i])

    first, last = arrivals(first_fraction), arrivals(last_fraction)
    if not len(first):
        return None
    later = last[last >= first[0]]
    if not len(later):
        return None
    right = later[0]
    left = first[np.searchsorted(first, right, side="right") - 1]
    return float(right - left)


@dataclass(frozen=True)
class WindowStats:
    mean: float
    minimum: float
    peak: float
    peak_to_peak: float


def stats(time, values, start=None, stop=None):
    """Return time-weighted mean, minimum, maximum and peak-to-peak amplitude."""
    t, y = window(time, values, start, stop)
    minimum, peak = float(y.min()), float(y.max())
    mean = np.dot(np.diff(t), 0.5 * (y[:-1] + y[1:])) / (t[-1] - t[0])
    return WindowStats(float(mean), minimum, peak, peak - minimum)


def frequency(time, values, *, level=0.0, start=None, stop=None):
    """Estimate Hz from the span of rising crossings, or return None."""
    times = crossings(time, values, level, edge="rising", start=start, stop=stop)
    return (len(times) - 1) / float(times[-1] - times[0]) if len(times) >= 2 else None


def _db(amplitude):
    with np.errstate(divide="ignore"):
        return 20 * np.log10(amplitude)


@dataclass(frozen=True)
class Spectrum:
    frequency: np.ndarray
    amplitude: np.ndarray
    db: np.ndarray
    sample_rate: float
    _weighted_samples: np.ndarray
    _gain: float


def spectrum(time, values, *, start=None, stop=None, sample_rate=None, window_name="hann",
             remove_dc=True):
    """Uniformly resample the trace and return a one-sided, amplitude-corrected FFT."""
    t, y = window(time, values, start, stop)
    span = t[-1] - t[0]
    if sample_rate is None:
        sample_rate = (len(t) - 1) / span
        grid = np.linspace(t[0], t[-1], len(t))
    else:
        sample_rate = float(sample_rate)
        if not np.isfinite(sample_rate) or sample_rate <= 0:
            raise ValueError("sample rate must be finite and positive")
        count = int(np.floor(np.nextafter(span * sample_rate, np.inf))) + 1
        grid = t[0] + np.arange(count) / sample_rate
    if len(grid) < 4:
        raise ValueError("need at least four uniformly spaced samples for the FFT")
    y = np.interp(grid, t, y)
    if remove_dc:
        y -= y.mean()
    if window_name == "hann":
        weights = np.hanning(len(y) + 1)[:-1]
    elif window_name == "rect":
        weights = np.ones_like(y)
    else:
        raise ValueError("window_name must be 'hann' or 'rect'")
    gain = float(weights.sum())
    weighted = y * weights
    amplitude = 2 * np.abs(np.fft.rfft(weighted)) / gain
    amplitude[0] *= 0.5
    if len(y) % 2 == 0:
        amplitude[-1] *= 0.5
    hz = np.fft.rfftfreq(len(y), d=1 / sample_rate)
    return Spectrum(hz, amplitude, _db(amplitude), sample_rate, weighted, gain)


@dataclass(frozen=True)
class Harmonic:
    order: int
    frequency: float
    amplitude: float
    db: float
    dbc: float


def harmonics(spec, fundamental, count=10):
    """Measure harmonics at their true frequencies, including off-bin frequencies."""
    nyquist = spec.sample_rate / 2
    if not 0 < fundamental <= nyquist or not isinstance(count, int) or count < 1:
        raise ValueError("fundamental must be within (0, Nyquist] and count a positive integer")
    times = np.arange(len(spec._weighted_samples)) / spec.sample_rate
    results = []
    for order in range(1, count + 1):
        hz = order * fundamental
        if hz > nyquist:
            break
        phasor = np.exp(-2j * np.pi * hz * times)
        scale = 1 if hz == nyquist else 2
        amp = float(scale * abs(np.dot(spec._weighted_samples, phasor)) / spec._gain)
        results.append((order, hz, amp))
    reference = results[0][2]
    if reference == 0:
        raise ValueError("fundamental amplitude is zero")
    return tuple(Harmonic(order, hz, amp, float(_db(amp)), float(_db(amp / reference)))
                 for order, hz, amp in results)


def thd(spec, fundamental, count=10):
    """Return RSS of harmonic amplitudes above the first, divided by the first."""
    levels = harmonics(spec, fundamental, count)
    if len(levels) < 2:
        raise ValueError("THD requires at least the second harmonic below or at Nyquist")
    return float(np.linalg.norm([h.amplitude for h in levels[1:]]) / levels[0].amplitude)
