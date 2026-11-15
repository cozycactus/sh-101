"""Task 1: steps rebuild when an input hash changes, and only then."""
import numpy as np

from sc import pipeline


def test_same_input_is_cached_new_input_rebuilds(tmp_path):
    calls = []

    def double(x):
        calls.append(x)
        return 2 * x

    assert pipeline.step("double", {"x": 2}, double, cache_dir=tmp_path) == 4
    assert pipeline.step("double", {"x": 2}, double, cache_dir=tmp_path) == 4
    assert calls == [2]
    assert pipeline.step("double", {"x": 3}, double, cache_dir=tmp_path) == 6
    assert calls == [2, 3]


def test_file_input_change_rebuilds(tmp_path):
    f = tmp_path / "curation.json"
    f.write_text('{"a": 1}')
    calls = []

    def read(path):
        calls.append(1)
        return path.read_text()

    cache = tmp_path / "cache"
    assert pipeline.step("read", {"path": f}, read, cache_dir=cache) == '{"a": 1}'
    assert pipeline.step("read", {"path": f}, read, cache_dir=cache) == '{"a": 1}'
    f.write_text('{"a": 2}')
    assert pipeline.is_fresh("read", {"path": f}, read, cache_dir=cache) is False
    assert pipeline.step("read", {"path": f}, read, cache_dir=cache) == '{"a": 2}'
    assert len(calls) == 2
    assert pipeline.is_fresh("read", {"path": f}, read, cache_dir=cache) is True


def test_downstream_step_rebuilds_with_upstream(tmp_path):
    calls = []

    def mask(level):
        calls.append("mask")
        return np.arange(10) > level

    def count(m):
        calls.append("count")
        return int(m.sum())

    def run(level):
        m = pipeline.step("mask", {"level": level}, mask, cache_dir=tmp_path)
        return pipeline.step("count", {"m": m}, count, cache_dir=tmp_path)

    assert run(4) == 5
    assert run(4) == 5
    assert calls == ["mask", "count"]
    assert run(6) == 3
    assert calls == ["mask", "count", "mask", "count"]


def test_code_change_rebuilds(tmp_path):
    def f(x):
        return x + 1

    def g(x):
        return x + 2

    assert pipeline.step("s", {"x": 1}, f, cache_dir=tmp_path) == 2
    assert pipeline.step("s", {"x": 1}, g, cache_dir=tmp_path) == 3
