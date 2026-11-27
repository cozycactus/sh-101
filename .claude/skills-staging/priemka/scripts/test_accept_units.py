import json
from pathlib import Path
import subprocess

import pytest

import accept_table as accept


@pytest.mark.parametrize(("summary", "passed", "failed", "errors", "skipped"), [
    ("1 failed, 1 error", 0, 1, 1, 0),
    ("2 errors", 0, 0, 2, 0),
    ("0 passed, 3 skipped", 0, 0, 0, 3),
])
def test_pytest_counts_and_status(tmp_path, summary, passed, failed, errors, skipped):
    acceptance = accept.Acceptance.__new__(accept.Acceptance)
    acceptance.build = tmp_path / "build"
    acceptance.prev = None
    acceptance.pytest = False
    log = tmp_path / "build-pytest.log"
    log.write_text(f"=== {summary} in 0.42s ===\n", encoding="utf-8")
    assert accept.pytest_counts(log) == {
        "passed": passed, "failed": failed, "errors": errors, "skipped": skipped, "deselected": 0,
    }
    assert acceptance.check_pytest()["status"] == 1


def drc_item(kind, *nets, mm=None, excluded=False, severity="error"):
    return {
        "type": kind,
        "description": kind if mm is None else f"required 0.2000 mm; actual {mm} mm",
        "items": [{"description": f"Track [{net}]", "pos": {"x": 12.34 + i, "y": 56.78}}
                  for i, net in enumerate(nets)],
        "excluded": excluded,
        "severity": severity,
    }


def drc_report(*, errors=(), opens=(), parity=()):
    return {"violations": errors, "unconnected_items": opens, "schematic_parity": parity}


def test_full_drc_open_parity_and_exclusion():
    open_item = drc_item("unconnected_items", "+14V", "+14V")
    excluded = drc_item("unconnected_items", "+5V", "+5V", excluded=True)
    parity_item = drc_item("net_conflict", "Net-(Q7-B)", severity="warning")
    assert accept.classify_full_drc(drc_report(opens=[excluded]))["status"] == 0
    assert accept.classify_full_drc(drc_report(opens=[open_item]))["status"] == 1
    assert accept.classify_full_drc(drc_report(parity=[parity_item]))["status"] == 1
    checked = accept.classify_full_drc(drc_report(opens=[open_item, excluded], parity=[parity_item]))
    assert checked["status"] == 1
    assert checked["by_type"] == {"net_conflict": 1, "unconnected_items": 1}
    assert checked["unconnected_nets"] == ["+14V"]
    assert checked["excluded_unconnected_nets"] == ["+5V"]
    assert [item["nets"] for item in checked["error_details"]] == [["+14V", "+14V"], ["Q7-B"]]
    assert checked["error_details"][1]["first_position"] == {"x": 12.34, "y": 56.78}


def test_full_drc_finds_new_error_by_type_nets_and_rounded_distance():
    previous = drc_report(errors=[drc_item("clearance", "A", "B", mm=0.1361)])
    old = drc_item("clearance", "B", "A", mm=0.1364)
    assert accept.classify_full_drc(drc_report(errors=[old]))["status"] == 2
    retained = accept.classify_full_drc(drc_report(errors=[old]), previous)
    assert retained["status"] == 0
    assert retained["new_errors"] == []

    new = drc_item("clearance", "A", "B", mm=0.137)
    checked = accept.classify_full_drc(drc_report(errors=[old, new]), previous)
    assert checked["status"] == 1
    assert [item["mm"] for item in checked["new_errors"]] == [0.137]
    assert "новая: clearance A × B 0.137 мм x=12.3400, y=56.7800 мм" in checked["note"]


def test_full_drc_finds_new_exclusion():
    excluded = drc_item("unconnected_items", "+5V", excluded=True)
    current = drc_report(opens=[excluded])
    retained = accept.classify_full_drc(current, current)
    assert retained["status"] == 0
    assert retained["new_exclusions"] == []

    previous = drc_report(opens=[drc_item("unconnected_items", "+5V")])
    checked = accept.classify_full_drc(current, previous)
    assert checked["status"] == 1
    assert checked["new_errors"] == []
    assert checked["new_exclusions"][0]["nets"] == ["+5V"]
    assert "новое исключение: unconnected_items +5V" in checked["note"]


def test_execute_records_information_failures_and_continues(tmp_path, monkeypatch):
    acceptance = accept.Acceptance.__new__(accept.Acceptance)
    acceptance.rows = {}
    for method in ("reva", "build_drc", "full_drc", "islands", "spice", "pair", "check_pytest", "fit", "gui"):
        monkeypatch.setattr(acceptance, method, lambda: accept.row(0, "готово"))

    def missing_input():
        raise RuntimeError("тестовый сбой")

    script = tmp_path / "geometry.py"
    script.write_text("raise SystemExit(3)\n", encoding="utf-8")
    monkeypatch.setattr(acceptance, "inputs", missing_input)
    monkeypatch.setattr(acceptance, "geometry", lambda: accept.geometry_details(
        script, tmp_path / "before", tmp_path / "after", tmp_path / "geometry.log"))
    acceptance.execute()
    assert acceptance.rows["inputs"] == {"status": 2, "note": "не удалось проверить: тестовый сбой"}
    assert acceptance.rows["geometry"]["status"] == 2
    assert "кодом 3" in acceptance.rows["geometry"]["note"]
    assert acceptance.rows["gui"]["status"] == 0


def test_integrity_lists_changes_and_fails_on_missing_after_snapshot():
    sources = {"BUILD": Path("build"), "OTHER": Path("other")}
    before = {"BUILD": {"modified.pcb": "aaa"}, "OTHER": {"file": "bbb"}}, {}
    after = {"BUILD": {"modified.pcb": "bbb"}}, {"OTHER": "отказ чтения"}
    checked, per_source = accept.check_integrity(sources, before, after)
    assert checked["status"] == 1
    assert "modified.pcb" in checked["note"]
    assert "снимок после: отказ чтения" in checked["note"]
    assert per_source["BUILD"]["changed"] == ["modified.pcb"]
    assert per_source["OTHER"]["status"] == 1


def run_fit(tmp_path, *docs):
    paths = []
    for i, doc in enumerate(docs):
        path = tmp_path / f"fit{i}.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        paths.append(path)
    return subprocess.run(["bash", Path(__file__).with_name("fit_summary.sh"), *paths],
                          capture_output=True, text=True)


@pytest.mark.parametrize("doc", [
    {"holes": {}},
    {"holes": [{"ref": "R1", "idx": 0, "n_leads": 1, "margin": "0.036"}]},
])
def test_fit_rejects_invalid_input(tmp_path, doc):
    completed = run_fit(tmp_path, doc)
    assert completed.returncode == 2
    assert completed.stderr


def test_new_missing_lead_detected_when_the_count_does_not_change(tmp_path):
    old = {"holes": [{"ref": "R1", "idx": 0, "n_leads": 0}]}
    new = {"holes": [{"ref": "R1", "idx": 1, "n_leads": 0}]}
    completed = run_fit(tmp_path, new, old)
    assert completed.returncode == 1
    assert "новые «вывода нет»: R1.1" in completed.stdout
    assert "исчезли «вывода нет»: R1.0" in completed.stdout
    assert run_fit(tmp_path, new).returncode == 1
