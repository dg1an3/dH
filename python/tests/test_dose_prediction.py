"""Tests of dose_prediction.py, on made-up patients."""

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

pytest.importorskip("scipy")
from pybrimstone import dose_prediction  # noqa: E402
from pybrimstone.dose_prediction import (  # noqa: E402
    CHANNELS, FOLDS, ORGANS, DoseNet, folds, measures, open_beams, predict, prepare_case, train)

sys.path.insert(0, str(Path(__file__).parent))
from test_lung_plan import path  # noqa: E402, F401, a fixture

SMALL = dict(widths=(8, 16))


def test_open_beams():
    water = torch.ones(12, 20, 20)
    one = np.zeros((1, 2))
    fluence = open_beams(water, np.zeros(3), np.array([0.0]), np.array([0]), one, size=30.0)
    # from the front (-y), with less and less after more water
    line = fluence[6, :, 10]
    assert (line.diff() < 0).all()
    depth = 6.0 * 10.5  # of the voxel just behind the isocentre
    assert float(line[10]) == pytest.approx(math.exp(-0.0049 * depth) * (1000 / 1003) ** 2, rel=0.02)
    assert fluence[6, :, 0].max() == 0 and fluence[0].max() == 0  # outside the beamlet
    both = open_beams(water, np.zeros(3), np.array([0.0, 180.0]), np.array([0, 1]),
                      np.zeros((2, 2)), size=30.0)
    assert torch.allclose(both, both.flip(1), atol=1e-4)
    # 90 comes from the patient's left, which is +x
    left = open_beams(water, np.zeros(3), np.array([90.0]), np.array([0]), one, size=30.0)
    assert left[6, 10, -1] > left[6, 10, 0] > 0


def _plan(file, shape):
    np.savez(file, dose=np.full(shape, 30, np.float16), isocentre=np.zeros(3),
             gantry=np.array([0.0]), beam=np.array([0]), beamlets=np.zeros((1, 2)))


def test_prepare_case(path, tmp_path):  # noqa: F811
    shape = np.load(path)["ct_hu"].shape
    _plan(tmp_path / "plan.npz", shape)
    inputs, dose, known = prepare_case(path, tmp_path / "plan.npz")
    assert inputs.shape == (len(CHANNELS), *(n // 2 for n in shape)) and (dose == 0.5).all()
    assert dict(zip(ORGANS, known)) == {
        "GTV": True, "SpinalCord": True, "Esophagus": False, "Heart": False, "Lungs": True}
    assert inputs[CHANNELS.index("Heart")].max() == 0
    inside = inputs[CHANNELS.index("GTV")] == 1
    assert inside.any() and (inputs[CHANNELS.index("distance")][inside] < 0).all()


def test_prepare_leaves_out_tumours_near_the_end(path, tmp_path):  # noqa: F811
    library, cases = tmp_path / "library", tmp_path / "cases"
    library.mkdir(), cases.mkdir()
    (cases / "LUNG1-000.npz").write_bytes(path.read_bytes())
    _plan(library / "LUNG1-000.npz", np.load(path)["ct_hu"].shape)
    (library / "library.json").write_text(json.dumps([
        {"case": "LUNG1-000", "concerns": ["no Heart"]},
        {"case": "LUNG1-001", "concerns": ["the tumour is near the end of the CT"]}]))
    assert dose_prediction.prepare(cases, library, tmp_path / "data.npz", "cpu") == 1


def test_folds():
    parts = folds(23)
    assert len(parts) == FOLDS and sorted(np.concatenate(parts)) == list(range(23))


def _patients(count=8):
    inputs = torch.zeros(count, len(CHANNELS), 8, 8, 8)
    inputs[:, CHANNELS.index("Body")] = 1
    for n in range(count):
        at = 1 + n % 5
        inputs[n, CHANNELS.index("GTV"), 2:5, 2:5, at:at + 2] = 1
    return inputs, 0.9 * inputs[:, CHANNELS.index("GTV")] + 0.1, torch.ones(count, 5).bool()


def test_train_learns_and_repeats():
    inputs, doses, known = _patients()
    nets = [train(inputs, doses, known, epochs=200, **SMALL) for _ in range(2)]
    first, second = (predict(net, inputs, known) for net in nets)
    assert torch.allclose(first, second)
    # the same dose everywhere would be off by 0.03
    assert float((first / 60 - doses).abs().mean()) < 0.01


def test_predict_is_symmetrical_and_told_about_contours():
    torch.manual_seed(0)
    net = DoseNet(**SMALL).eval()
    inputs, _, known = _patients(2)
    dose = predict(net, inputs, known)
    assert torch.allclose(predict(net, inputs.flip(-1), known), dose.flip(-1), atol=1e-4)
    without = known.clone()
    without[:, ORGANS.index("Heart")] = False
    assert not torch.allclose(predict(net, inputs, without), dose)
    inputs[:, CHANNELS.index("Body"), 0] = 0
    assert predict(net, inputs, known)[:, 0].max() == 0


def test_measures():
    inputs = np.zeros((len(CHANNELS), 4, 4, 4))
    inputs[CHANNELS.index("GTV"), 0] = 1
    inputs[CHANNELS.index("Lungs"), :2] = 1
    dose = np.zeros((4, 4, 4))
    dose[0], dose[1] = 60, 10
    found = measures(dose, inputs, np.array([True, False, False, False, True]))
    assert found == {"Lungs mean": 10, "GTV D98": 60}


def test_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(DoseNet.__init__, "__defaults__", ((8, 16),))
    inputs, doses, known = _patients(10)
    inputs[:, CHANNELS.index("Lungs")] = 1
    known[:, 1:4] = False
    np.savez(tmp_path / "data.npz", inputs=inputs.numpy().astype(np.float16),
             doses=doses.numpy().astype(np.float16), known=known.numpy())
    for command in (["train", "--epochs", "2"], ["evaluate"]):
        monkeypatch.setattr(sys, "argv", ["dose_prediction", "--device", "cpu", command[0],
                                          str(tmp_path / "data.npz"), str(tmp_path / "models"),
                                          *command[1:]])
        dose_prediction.main()
    out = capsys.readouterr().out
    assert "network 5 of 5" in out and "Body, each voxel" in out and "Lungs mean" in out
