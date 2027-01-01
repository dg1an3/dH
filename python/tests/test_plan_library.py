"""Tests of the library of plans in plan_library.py, on the made-up patient of test_lung_plan."""

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

from pybrimstone import plan_library
from pybrimstone.lung_plan import Case
from pybrimstone.plan_library import Recipe, choose, concerns, make, summarize

sys.path.insert(0, str(Path(__file__).parent))
from test_lung_plan import SPACING, path  # noqa: E402, F401, a fixture

QUICK = Recipe(margin=12.0, beams=5, beamlet=12.0, steps=20, levels=2)
COARSE = dict(azimuths=4, reach=60.0)


def test_make(path, tmp_path):  # noqa: F811
    pytest.importorskip("matplotlib")
    made = make(path, tmp_path, QUICK, "cpu", **COARSE)
    saved = json.loads((tmp_path / "LUNG1-000.json").read_text())
    assert saved["case"] == "LUNG1-000" and saved["recipe"]["setup_sigma"] == 4
    assert "no Heart" in saved["concerns"] and "no SpinalCord" not in saved["concerns"]
    assert 0 <= made["moved"]["covered"] <= 100
    plan = np.load(tmp_path / "LUNG1-000.npz")
    assert len(plan["weights"]) == len(plan["beam"]) == len(plan["beamlets"])
    assert plan["dose"].max() == pytest.approx(made["maximum"], rel=1e-3)
    (row,) = summarize(tmp_path)
    assert row["covered"] == made["moved"]["covered"] and "Lungs - GTV mean" in row


def test_choose_adds_to_a_smaller_choice(tmp_path):
    for n in range(30):
        (tmp_path / f"LUNG1-{n:03d}.npz").touch()
    few, more = choose(tmp_path, 5), choose(tmp_path, 12)
    assert more[:5] == few and len(set(more)) == 12
    assert len(choose(tmp_path, None)) == 30
    assert few != sorted(tmp_path.iterdir())[:5]


def test_concerns(path):  # noqa: F811
    case = Case.load(path)
    good = {"moved": {"covered": 100.0, "SpinalCord max, 90th percentile": 30.0}, "maximum": 66.0,
            "structures": {"Lungs - GTV": {"V20": 15.0}}}
    assert concerns(case, good) == ["no Esophagus", "no Heart"]
    bad = {"moved": {"covered": 50.0, "SpinalCord max, 90th percentile": 50.0}, "maximum": 80.0,
           "structures": {"Lungs - GTV": {"V20": 40.0}}}
    assert len(concerns(case, bad)) == 6
    case.masks["GTV"] = torch.roll(case.masks["GTV"], 5, 0)
    assert "the tumour is near the end of the CT" in concerns(case, good)
    assert SPACING * 2 < 30


def test_too_large_for_the_memory(path, tmp_path, monkeypatch):  # noqa: F811
    pytest.importorskip("matplotlib")
    real, tried = plan_library.make_plan, []

    def small_memory(case, **options):
        tried.append(options["beamlet"])
        if len(tried) == 1:
            raise torch.cuda.OutOfMemoryError("full")
        return real(case, **options)
    monkeypatch.setattr(plan_library, "make_plan", small_memory)
    assert make(path, tmp_path, QUICK, "cpu", **COARSE)["beamlet"] == pytest.approx(16)
    assert tried == [12.0, pytest.approx(16)]


def test_command_line_goes_on(path, tmp_path, monkeypatch, capsys):  # noqa: F811
    cases, library = tmp_path / "cases", tmp_path / "library"
    cases.mkdir()
    shutil.copy(path, cases / "LUNG1-000.npz")
    (cases / "LUNG1-001.npz").write_bytes(b"broken")
    done = []

    def fake(case, folder, recipe, device):
        if case.stem == "LUNG1-001":
            raise ValueError("broken")
        done.append(case.stem)
        (folder / f"{case.stem}.json").write_text(json.dumps({
            "case": case.stem, "GTV cm3": 1, "cm3 at 95%": 2, "maximum": 3, "objective": 4,
            "beamlet": 5, "seconds": 6, "concerns": [], "moved": {"covered": 7}, "structures": {}}))
        return json.loads((folder / f"{case.stem}.json").read_text())
    monkeypatch.setattr(plan_library, "make", fake)
    monkeypatch.setattr(sys, "argv", ["plan_library", str(cases), str(library), "--device", "cpu"])
    for _ in range(2):
        plan_library.main()
    assert done == ["LUNG1-000"]
    assert "LUNG1-001 failed" in capsys.readouterr().out
    assert len(json.loads((library / "library.json").read_text())) == 1
