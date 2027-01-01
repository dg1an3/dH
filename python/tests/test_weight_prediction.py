"""Tests of weight_prediction.py, on the made-up patient of test_lung_plan."""

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import torch

pytest.importorskip("scipy")
from pybrimstone import lung_plan, weight_prediction  # noqa: E402
from pybrimstone.dose_prediction import CHANNELS, SPACING, DoseNet, prepare_case  # noqa: E402
from pybrimstone.lung_plan import GOALS, Case, dose_matrix, optimize_plan  # noqa: E402
from pybrimstone.plan_library import Recipe  # noqa: E402
from pybrimstone.weight_prediction import (  # noqa: E402
    DEPTHS, INPUTS, WIDTH, WeightNet, beams_eye_view, maps, mirror, predict, predicted_weights,
    quick_plan, train)

sys.path.insert(0, str(Path(__file__).parent))
from test_lung_plan import path  # noqa: E402, F401, a fixture

COARSE = dict(azimuths=4, reach=60.0)
RECIPE = Recipe(margin=12.0, beams=5, beamlet=12.0)


def nets():
    torch.manual_seed(0)
    return DoseNet((8, 16)).eval(), WeightNet(16).eval()


def test_beams_eye_view():
    values = torch.zeros(1, 20, 24, 28)
    values[0, 10:, :, :] = 1  # the head's half
    values[0, :, :12] += 2  # the front half
    view = beams_eye_view(values, np.zeros(3), np.array([0.0, 180.0]), 6.0)
    assert view.shape == (2, DEPTHS, WIDTH, WIDTH)
    middle = WIDTH // 2
    # v is to the head, and the beam from the front sees the front first
    assert view[0, DEPTHS // 2 - 1, middle, middle + 4] == pytest.approx(3)
    assert view[0, DEPTHS // 2, middle, middle + 4] == pytest.approx(1)
    assert view[0, DEPTHS // 2, middle, middle - 4] == pytest.approx(0)
    assert view[1, DEPTHS // 2, middle, middle + 4] == pytest.approx(3)


def test_mirror_is_that_of_the_patient():
    generator = torch.Generator().manual_seed(0)
    values = torch.nn.functional.avg_pool3d(
        torch.rand(1, 20, 24, 28, generator=generator), 3, 1, 1)
    gantry = 360 * np.arange(5) / 5
    centre = np.array([12.0, 6.0, 0.0])
    view = beams_eye_view(values, centre, gantry, 6.0)
    other = beams_eye_view(values.flip(-1), centre * [-1, 1, 1], gantry, 6.0)
    # the first row has no counterpart
    assert torch.allclose(mirror(view[None])[0, :, :, 1:], other[:, :, 1:], atol=1e-4)
    assert torch.equal(mirror(mirror(view[None])), view[None])


def test_maps_give_the_beamlets_back():
    beam, beamlets = np.array([0, 0, 1]), np.array([[0.0, 0.0], [7.5, -15.0], [0.0, 7.5]])
    out = maps(beam, beamlets, 7.5, np.array([1.0, 2.0, 3.0]), 2)
    middle = WIDTH // 2
    assert out[0, middle + 1, middle - 2] == 2 and out[1, middle, middle + 1] == 3
    assert out.sum() == 6


def test_train_learns():
    generator = torch.Generator().manual_seed(0)
    inputs = torch.zeros(8, 5, INPUTS, WIDTH, WIDTH)
    inputs[:, :, 0] = torch.rand(8, 5, WIDTH, WIDTH, generator=generator).round()
    there = torch.zeros(8, 5, WIDTH, WIDTH)
    there[..., 15:26, 15:26] = 1
    weights = 0.2 * (0.25 + 0.5 * inputs[:, :, 0])
    net = train(inputs, weights, there, epochs=60, width=16)
    error = (predict(net, inputs[0]) - weights[0]).abs()[there[0] > 0].mean()
    assert float(error) < 0.01  # the same everywhere would be off by 0.05


def test_predicted_weights_see_what_was_prepared(path, tmp_path, monkeypatch):  # noqa: F811
    case = Case.load(path)
    beams, _ = dose_matrix(case, margin=12.0, beams=5, beamlet=12.0, **COARSE)
    np.savez(tmp_path / "plan.npz", dose=np.zeros(case.hu.shape), isocentre=beams[0].isocentre,
             gantry=[b.gantry for b in beams], beamlets=np.concatenate([b.beamlets for b in beams]),
             beam=np.repeat(np.arange(5), [len(b.beamlets) for b in beams]))
    seen = []
    real = weight_prediction.weight_input
    monkeypatch.setattr(weight_prediction, "weight_input",
                        lambda inputs, *rest: seen.append(inputs) or real(inputs, *rest))
    weights = predicted_weights(case, beams, *nets())
    assert np.array_equal(seen[0].numpy(), prepare_case(path, tmp_path / "plan.npz")[0])
    assert len(seen[0]) == len(CHANNELS) and SPACING == 6
    assert weights.shape == (sum(len(b.beamlets) for b in beams),)
    assert 0 <= weights.min() and weights.max() <= 0.2


def test_weights_do_not_depend_on_the_origin(path):  # noqa: F811
    weights = []
    for shift in (0.0, 250.0):  # a CT has the scanner's coordinates
        case = Case.load(path)
        case.density = replace(case.density, origin=tuple(
            o + shift for o in case.density.origin))
        beams, _ = dose_matrix(case, margin=12.0, beams=5, beamlet=12.0, **COARSE)
        weights.append(predicted_weights(case, beams, *nets()))
    assert torch.allclose(*weights, atol=1e-5)


def test_optimizer_starts_from_the_weights(path):  # noqa: F811
    case = Case.load(path)
    options = dict(margin=12.0, beams=5, beamlet=12.0, **COARSE)
    good = optimize_plan(case, [dose_matrix(case, **options)], GOALS, 60)
    again = optimize_plan(case, [dose_matrix(case, **options)], GOALS, 3, start=good.weights,
                          rate=0.01)
    short = optimize_plan(case, [dose_matrix(case, **options)], GOALS, 3)
    assert again.objective < 1.1 * good.objective < short.objective
    with pytest.raises(ValueError, match="weights to start from"):
        optimize_plan(case, [dose_matrix(case, **options)], GOALS, 3, start=good.weights[1:])


def test_quick_plan(path):  # noqa: F811
    plan = quick_plan(Case.load(path), *nets(), RECIPE, steps=2, **COARSE)
    assert set(plan.seconds) == {"dose matrix", "prediction", "optimization"}
    assert len(plan.weights) == sum(len(b.beamlets) for b in plan.beams)
    assert lung_plan.statistics(plan.dose(), plan.case.masks)["GTV"]["mean"] > 0
