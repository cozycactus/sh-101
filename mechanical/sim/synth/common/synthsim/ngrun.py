"""Run isolated ngspice batch transients and read complete real ASCII traces."""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Mapping

import numpy as np

from .deck import _number, _position


HOMEBREW_NGSPICE = Path("/opt/homebrew/opt/ngspice/bin/ngspice")
_FAILURE = re.compile(r"^\s*(?:error\b|fatal\b|panic\b)|timestep too small|simulation(?:s)? aborted",
                      re.IGNORECASE | re.MULTILINE)
_VECTOR = re.compile(r"[a-zA-Z0-9_.@#()[\]/~+-]+")


class NgspiceError(RuntimeError):
    """The simulator failed or produced incomplete data."""


@dataclass(frozen=True)
class Wave:
    columns: Mapping[str, np.ndarray]

    @property
    def time(self):
        return self["time"]

    def __getitem__(self, vector):
        key = vector.lower()
        if key.startswith("@") and key not in self.columns:
            for prefix in ("i", "v"):
                if f"{prefix}({key})" in self.columns:
                    return self.columns[f"{prefix}({key})"]
        return self.columns[key]

    def v(self, node):
        return self[f"v({node})"]


def read_raw(path) -> Wave:
    """Read one real ngspice ASCII rawfile plot, including its scale vector."""
    with Path(path).open(encoding="utf-8") as raw:
        fields = {}
        for line in raw:
            key, _, value = line.strip().partition(":")
            if key == "Variables":
                break
            fields[key] = value.strip()
        else:
            raise ValueError("ASCII rawfile is missing its Variables section")
        if "real" not in fields.get("Flags", "").split():
            raise ValueError("expected a real ASCII rawfile")
        n_vars, n_rows = int(fields["No. Variables"]), int(fields["No. Points"])
        if n_vars < 1 or n_rows < 1:
            raise ValueError("ASCII rawfile has an empty data table")

        names = []
        for index in range(n_vars):
            record = raw.readline().split()
            if len(record) < 3 or int(record[0]) != index:
                raise ValueError(f"bad variable {index} in ASCII rawfile")
            names.append(record[1].lower())
        if len(set(names)) != n_vars or raw.readline().strip() != "Values:":
            raise ValueError("ASCII rawfile has duplicate variables or no Values section")

        # ngspice writes one value per line, with the row index on the first line.
        records = (line.split() for line in raw if line.strip())

        def samples():
            for index in range(n_rows):
                first = next(records, [])
                if len(first) != 2 or int(first[0]) != index:
                    raise ValueError(f"missing or invalid sample {index} in ASCII rawfile")
                yield float(first[1])
                for _ in range(n_vars - 1):
                    field = next(records, [])
                    if len(field) != 1:
                        raise ValueError(f"incomplete sample {index} in ASCII rawfile")
                    yield float(field[0])

        values = np.fromiter(samples(), dtype=float, count=n_rows * n_vars)
        if next(records, None) is not None or not np.isfinite(values).all():
            raise ValueError("ASCII rawfile contains extra data or a non-finite sample")
    return Wave(dict(zip(names, values.reshape(n_rows, n_vars).T)))


def _tran_args(tran):
    if len(tran) not in (2, 3):
        raise ValueError("tran must be (step, stop[, max_step]) in seconds")
    step, stop = map(float, tran[:2])
    max_step = float(tran[2]) if len(tran) == 3 else step
    if any(not isfinite(value) or value <= 0 for value in (step, stop, max_step)):
        raise ValueError("transient times must be finite and positive")
    return stop, " ".join(_number(value) for value in (step, stop, 0, max_step))


def _instance_commands(positions):
    for instance, position in positions.items():
        if re.fullmatch(r"[aA][a-zA-Z0-9_]+", instance) is None:
            raise ValueError(f"expected an XSPICE instance name such as ARV22, got {instance!r}")
        yield f"altermod @{instance}[position]={_number(_position(position))}"


def _log_tail(log):
    if not log.exists():
        return ""
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    failures = [line for line in lines[:-24] if _FAILURE.search(line)]
    return "\n".join([*failures[-4:], *lines[-24:]])


def run(deck_path, *, tran, vectors=None, positions=None, timeout=60, ngspice=None,
        work_dir=None) -> Wave:
    """Run a transient, optionally setting XSPICE potentiometer positions."""
    deck_path = Path(deck_path).resolve(strict=True)
    stop, args = _tran_args(tran)
    vectors = (vectors,) if isinstance(vectors, str) else tuple(vectors or ())
    if any(_VECTOR.fullmatch(vector) is None for vector in vectors):
        raise ValueError("vectors must be SPICE names, e.g. v(out), i(V1), or @r1[i]")
    executable = ngspice
    if executable is None:
        executable = HOMEBREW_NGSPICE if HOMEBREW_NGSPICE.is_file() else shutil.which("ngspice")
    if executable is None:
        raise NgspiceError("ngspice not found; install ngspice with XSPICE or pass ngspice=")
    circuit = deck_path.read_text(encoding="utf-8").splitlines()
    if len(circuit) < 2:
        raise ValueError(f"{deck_path}: deck needs a title and circuit body")
    if any(re.match(r"\s*\.control\b", line, re.I) for line in circuit[1:]):
        raise ValueError(f"{deck_path}: remove .control; run() generates the batch commands")
    body = [line for line in circuit[1:] if not re.fullmatch(r"\s*\.end\s*", line, re.I)]

    with TemporaryDirectory(prefix="synthsim-", dir=work_dir) as temp:
        scratch = Path(temp).resolve()
        source, log, raw = (scratch / name for name in ("batch.cir", "ngspice.log", "trace.raw"))
        control = [".control", "set filetype=ascii", "set numdgt=15",
                   *_instance_commands(positions or {}), f"tran {args}",
                   f'cd "{scratch}"', " ".join(("write trace.raw", *vectors)),
                   "quit", ".endc", ".end"]
        source.write_text("\n".join([circuit[0], *body, *control, ""]), encoding="utf-8")

        def fail(message):
            return NgspiceError(f"{deck_path}: {message}\nngspice log tail:\n{_log_tail(log)}")

        try:
            with log.open("wb") as output:
                result = subprocess.run([executable, "-n", "-b", source],
                                        cwd=deck_path.parent, stdout=output,
                                        stderr=subprocess.STDOUT, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise fail(f"ngspice timed out after {timeout} s") from None
        except OSError as error:
            raise fail(f"could not launch ngspice: {error}") from error
        if result.returncode or _FAILURE.search(_log_tail(log)) or not raw.is_file():
            raise fail(f"ngspice failed (exit {result.returncode})")
        try:
            wave = read_raw(raw)
            t = wave.time
            for vector in vectors:
                try:
                    wave[vector]
                except KeyError:
                    raise ValueError(f"missing vector {vector}")
            if (len(t) < 2 or t[0] != 0 or np.any(t[1:] <= t[:-1])
                    or not np.isclose(t[-1], stop, atol=0, rtol=1e-12)):
                raise ValueError(f"incomplete transient: got {len(t)} samples, "
                                 f"last time {t[-1]:.15g} s, expected {stop:.15g} s")
        except (OSError, ValueError, KeyError) as error:
            raise fail(str(error)) from error
    return wave


def sweep(deck_path, cases, **kwargs) -> dict[str, Wave]:
    """Run named {instance: position} cases independently, preserving case order."""
    return {name: run(deck_path, positions=positions, **kwargs)
            for name, positions in cases.items()}
