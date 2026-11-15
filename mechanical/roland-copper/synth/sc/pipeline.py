"""Steps with input hashes: a step is rebuilt when the hash of any input (or of its own code) changes.

step(name, inputs, fn) -> output
    inputs  dict {argument name: value}; fn is called as fn(**inputs).  Values are hashed by content:
            pathlib.Path -> file bytes (directories: every file, sorted), numpy arrays -> dtype, shape and bytes,
            dict / list / tuple -> recursively, anything else -> repr.  The output of one step passed as an input
            of the next is hashed by content as well, so a changed upstream rebuilds everything downstream.
    code    the source of fn (and of every module in code_deps) is part of the key, so editing the step or the
            modules it calls rebuilds it.
    cache   <cache_dir>/<name>/{meta.json, out.pkl}; cache_dir defaults to $SC_CACHE or synth/work/cache.

is_fresh(name, inputs, fn) -> bool: the cached result exists and was built from exactly these inputs and code.
A result read from a stale cache is never returned: step() rebuilds instead.
"""
import hashlib
import inspect
import json
import os
import pathlib
import pickle
import time

import numpy as np

DEFAULT_CACHE = pathlib.Path(__file__).resolve().parents[1] / "work" / "cache"


def _cache_dir(cache_dir):
    return pathlib.Path(cache_dir or os.environ.get("SC_CACHE") or DEFAULT_CACHE)


def _feed(h, v):
    if isinstance(v, pathlib.PurePath):
        p = pathlib.Path(v)
        h.update(b"P")
        if p.is_dir():
            for f in sorted(q for q in p.rglob("*") if q.is_file()):
                h.update(str(f.relative_to(p)).encode())
                h.update(hashlib.sha256(f.read_bytes()).digest())
        elif p.exists():
            h.update(hashlib.sha256(p.read_bytes()).digest())
        else:
            h.update(b"<missing>" + str(p).encode())
    elif isinstance(v, np.ndarray):
        h.update(b"A" + str(v.dtype).encode() + str(v.shape).encode())
        h.update(np.ascontiguousarray(v).tobytes())
    elif isinstance(v, dict):
        h.update(b"D")
        for k in sorted(v, key=str):
            h.update(str(k).encode() + b"=")
            _feed(h, v[k])
            h.update(b";")
    elif isinstance(v, (list, tuple)):
        h.update(b"L%d" % len(v))
        for x in v:
            _feed(h, x)
            h.update(b",")
    elif isinstance(v, (np.generic,)):
        h.update(b"S" + repr(v.item()).encode())
    else:
        h.update(b"V" + repr(v).encode())


def content_hash(v):
    h = hashlib.sha256()
    _feed(h, v)
    return h.hexdigest()


def code_hash(fn):
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        src = getattr(fn, "__qualname__", repr(fn))
    return hashlib.sha256(src.encode()).hexdigest()


def key(inputs, fn, code_deps=()):
    code = hashlib.sha256(code_hash(fn).encode())
    for m in code_deps:
        code.update(code_hash(m).encode())
    return {"inputs": {k: content_hash(v) for k, v in sorted(inputs.items())}, "code": code.hexdigest()}


def is_fresh(name, inputs, fn, cache_dir=None, code_deps=()):
    d = _cache_dir(cache_dir) / name
    try:
        meta = json.loads((d / "meta.json").read_text())
    except (OSError, ValueError):
        return False
    return meta.get("key") == key(inputs, fn, code_deps) and (d / "out.pkl").exists()


def step(name, inputs, fn, cache_dir=None, log=None, code_deps=()):
    d = _cache_dir(cache_dir) / name
    k = key(inputs, fn, code_deps)
    meta_p, out_p = d / "meta.json", d / "out.pkl"
    try:
        meta = json.loads(meta_p.read_text())
    except (OSError, ValueError):
        meta = None
    if meta and meta.get("key") == k and out_p.exists():
        with open(out_p, "rb") as f:
            out = pickle.load(f)
        if log:
            log(f"{name}: cached")
        return out
    t0 = time.time()
    out = fn(**inputs)
    d.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(out_p)
    changed = sorted(n for n, h in k["inputs"].items() if not meta or meta["key"]["inputs"].get(n) != h)
    if meta and meta["key"].get("code") != k["code"]:
        changed.append("<code>")
    meta_p.write_text(json.dumps({"name": name, "key": k, "built": time.strftime("%Y-%m-%d %H:%M:%S"),
                                  "seconds": round(time.time() - t0, 3), "output_hash": content_hash(out),
                                  "rebuilt_because": changed}, indent=1))
    if log:
        log(f"{name}: built ({', '.join(changed) or 'new'})")
    return out
