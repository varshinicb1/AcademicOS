"""The cost model is a labelled estimate: it must stay monotonic, name R-A1 where the architecture needs it,
and agree with the one-school figure the infrastructure plan gives."""
from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

_spec = importlib.util.spec_from_file_location(
    "cost_model", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "cost_model.py")
cm = importlib.util.module_from_spec(_spec)
sys.modules["cost_model"] = cm
_spec.loader.exec_module(cm)


def test_one_school_agrees_with_the_infrastructure_plan():
    assert 90 <= cm.estimate(1)["totalUsd"] <= 130        # infrastructure.md: about 90-110 USD estimated


def test_the_total_grows_with_schools_and_the_per_school_cost_falls():
    sizes = [1, 10, 100, 1000]
    totals = [cm.estimate(n)["totalUsd"] for n in sizes]
    per = [cm.estimate(n)["perSchoolUsd"] for n in sizes]
    assert totals == sorted(totals) and per == sorted(per, reverse=True)


def test_more_than_ten_schools_needs_the_database_move_first():
    assert not cm.estimate(10)["needsRA1"] and cm.estimate(11)["needsRA1"]


def test_every_line_is_named_and_sums_to_the_total_and_zero_schools_is_refused():
    e = cm.estimate(100)
    assert {l["name"] for l in e["lines"]} == {"Cloud SQL", "Cloud Run", "Storage", "Logging and monitoring", "SMS", "AI provider"}
    assert sum(l["usd"] for l in e["lines"]) == pytest.approx(e["totalUsd"], abs=0.1)
    with pytest.raises(ValueError):
        cm.estimate(0)


def test_the_documented_table_is_what_the_script_prints():
    doc = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "plans" / "macro-scheduler" / "scale-and-cost.md").read_text("utf-8")
    assert cm.table() in doc, "re-run scripts/cost_model.py and paste its table into scale-and-cost.md"
