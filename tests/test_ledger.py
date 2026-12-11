"""`ledger.json`: every value of a package has provenance."""
import json

import pytest

from rbr2stj import ledger
from rbr2stj.convert import Options
from rbr2stj.convert.btb import convert_btb
from rbr2stj.convert.classic import convert_classic
from rbr2stj.writers import package


def _written(stage, tmp_path):
    pkg = package.write_package([stage], tmp_path / "out", Options(), validate=False)
    doc = json.loads(pkg.json_path.read_text(encoding="utf-8"))
    return pkg, doc, json.loads((tmp_path / "out" / "ledger.json").read_text(encoding="utf-8"))


def test_classic_package_values_all_have_provenance(classic_stage, tmp_path):
    pkg, doc, led = _written(convert_classic(classic_stage.folder, Options(variant="M")), tmp_path)
    assert pkg.ledger[2] == []
    assert ledger.check(doc, led) == []
    assert {s["id"] for s in led["sources"]} >= {"trk", "dls", "col", "lbs"}
    assert {e["origin"] for e in led["entries"]} == {"extracted", "derived", "assumed", "tool"}


def test_btb_package_values_all_have_provenance(btb_stage, tmp_path):
    pkg, doc, led = _written(convert_btb(btb_stage), tmp_path)
    assert pkg.ledger[2] == []
    assert {s["id"] for s in led["sources"]} >= {"driveline_ini", "track_ini"}


def test_a_value_without_an_entry_is_reported(classic_stage, tmp_path):
    _pkg, doc, led = _written(convert_classic(classic_stage.folder, Options(variant="M")), tmp_path)
    led["entries"] = [e for e in led["entries"] if e["pointer"] != "/timing/start/s"]
    errors = ledger.check(doc, led)
    assert any(e.startswith("no provenance: /timing/start/s") for e in errors)


def test_an_entry_without_its_fields_or_that_matches_nothing_is_reported(classic_stage, tmp_path):
    _pkg, doc, led = _written(convert_classic(classic_stage.folder, Options(variant="M")), tmp_path)
    led["entries"].append({"pointer": "/nothing/here", "origin": "tool", "reason": "x"})
    led["entries"].append({"pointer": "/timing/start/s", "origin": "extracted", "source": "trk"})
    errors = ledger.check(doc, led)
    assert "entry matches nothing: /nothing/here" in errors
    assert any("needs 'locator'" in e for e in errors)


def test_a_changed_source_is_not_hidden(classic_stage, tmp_path):
    _pkg, _doc, led = _written(convert_classic(classic_stage.folder, Options(variant="M")), tmp_path)
    src = next(s for s in led["sources"] if s["id"] == "trk")
    assert src["sha256"] == ledger.sha256_file(__import__("pathlib").Path(src["file"]))
