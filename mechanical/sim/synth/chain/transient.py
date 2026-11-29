"""Batch runner for compact binary transients, with a persistent ngspice log."""

import re
import subprocess

import numpy as np

from circuit import WORK, make_deck, trace_nodes
from synthsim.ngrun import HOMEBREW_NGSPICE, NgspiceError, Wave

CURRENTS = {"cv_ua": "i(v.xu13.vcv)", "iabc": "i(v.xu15.vsense)"}
FAILED = re.compile(r"^\s*(error|fatal|panic)\b|timestep too small|simulation\(s\) aborted",
                    re.IGNORECASE | re.MULTILINE)


def read_binary(path):
    fields = {}
    names = []
    with path.open("rb") as raw:
        for line in raw:
            key, _, value = line.decode("ascii").strip().partition(":")
            if key == "Variables":
                break
            fields[key] = value.strip()
        if fields.get("Flags") != "real":
            raise ValueError(f"{path.name}: expected a real ngspice binary plot")
        n_columns = int(fields["No. Variables"])
        n_points = int(fields["No. Points"])
        for index in range(n_columns):
            number, name, *_ = raw.readline().decode("ascii").split()
            if int(number) != index:
                raise ValueError(f"{path.name}: unexpected vector index {number}")
            names.append(name.lower())
        if raw.readline().strip() != b"Binary:" or len(set(names)) != n_columns:
            raise ValueError(f"{path.name}: invalid binary rawfile vector table")
        values = np.fromfile(raw, dtype=np.float64)
    if values.size != n_points * n_columns or not np.isfinite(values).all():
        raise ValueError(f"{path.name}: incomplete or non-finite binary transient")
    return Wave(dict(zip(names, values.reshape(n_points, n_columns).T)))


def run(board, case, *, step, timeout, release_rate=False, model="beh", work=WORK):
    nodes = trace_nodes(board)
    vectors = {key: f"v({node})" for key, node in nodes.items()} | CURRENTS
    names = " ".join(dict.fromkeys(vectors.values()))
    deck = make_deck(board, case, release_rate=release_rate, model=model)
    trtol = 15 if release_rate else 7
    circuit = work / f"{case.name}.cir"
    log = circuit.with_suffix(".log")
    raw = circuit.with_suffix(".raw")
    raw.unlink(missing_ok=True)
    source = deck.render().rsplit(".end", 1)[0]
    circuit.write_text(source + f"""
.save {names}
.control
set filetype=binary
set xtrtol={trtol}
tran {step:.15g} {case.stop:.15g} 0 {step:.15g}
write {raw.name} {names}
quit
.endc
.end
""")
    try:
        with log.open("wb") as file:
            result = subprocess.run([HOMEBREW_NGSPICE, "-n", "-b", circuit.name], cwd=work,
                                    stdout=file, stderr=subprocess.STDOUT, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise NgspiceError(f"{case.name}: timeout {timeout:.0f} s ({log})") from None
    log_text = log.read_text(errors="replace")
    errors = [line for line in log_text.splitlines() if FAILED.search(line)]
    if result.returncode or errors or not raw.is_file():
        raise NgspiceError(f"{case.name}: ngspice {result.returncode}: {' | '.join(errors[-3:])} ({log})")
    data = read_binary(raw)
    t = data.time
    if len(t) < 2 or t[0] != 0 or np.any(np.diff(t) <= 0) or not np.isclose(
            t[-1], case.stop, atol=0, rtol=1e-12):
        raise ValueError(f"{case.name}: invalid transient times, last={t[-1]:.15g}")
    return t, {key: data[vector] for key, vector in vectors.items()}
