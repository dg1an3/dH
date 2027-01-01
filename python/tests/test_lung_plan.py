"""
Tests of 3D planning in lung_plan.py, on a small made-up patient in the format of the
LUNG1 cases: a water cylinder with two lungs, a cord and a tumour in the left lung.
"""

import json
import sys
from dataclasses import replace

import numpy as np
import pytest
import torch

from pybrimstone import lung_plan
from pybrimstone.lung_plan import (
    LABELS, Breathing, Case, SetupShifts, coarsen, dose_matrix, expand, finer_weights, make_plan,
    mobility, objective_regions, scenarios_for, setup_statistics, shifted, statistics,
)
from pybrimstone.torch_dose import Beam, Kernel, influence_matrix
from pybrimstone.torch_opt import Limit, Objective

SPACING = 8.0
QUICK = dict(margin=8.0, beams=5, beamlet=12.0, azimuths=4, reach=60.0)


@pytest.fixture
def path(tmp_path):
    z, y, x = np.meshgrid(*[(np.arange(n) - (n - 1) / 2) * SPACING for n in (14, 26, 34)],
                          indexing="ij")
    body = (x / 125) ** 2 + (y / 90) ** 2 < 1
    left, right = (((x - side * 60) / 40) ** 2 + (y / 55) ** 2 < 1 for side in (1, -1))
    tumour = (x - 60) ** 2 + y**2 + z**2 < 17**2
    masks = {"Lung_L": left, "Lung_R": right, "Lungs": left | right, "GTV": tumour,
             "SpinalCord": x**2 + (y - 60) ** 2 < 9**2}
    hu = np.where(body, 40, -1000)
    hu[(left | right) & ~tumour] = -750
    labels = sum((masks.get(name, 0 * body).astype(np.uint16) << bit)
                 for bit, name in enumerate(LABELS))
    out = tmp_path / "LUNG1-000.npz"
    np.savez(out, ct_hu=hu.astype(np.int16), labels_packed=labels.astype(np.uint16),
             body=np.packbits(body), presence=np.array([n in masks for n in LABELS]),
             grid_spacing=np.float32(SPACING), case="LUNG1-000")
    return out


@pytest.fixture
def plan(path):
    return make_plan(Case.load(path), steps=100, levels=1, **QUICK)


def test_load(path):
    case = Case.load(path)
    assert set(case.masks) == {"Lung_L", "Lung_R", "Lungs", "GTV", "SpinalCord", "Body"}
    # x is to the left and y to the back
    x, y, z = case.density.positions(case.masks["Lung_L"].flatten().nonzero()[:, 0]).mean(0)
    assert float(x) == pytest.approx(60, abs=2) and abs(float(y)) < 2 and abs(float(z)) < 2
    x, y, z = case.density.positions(case.masks["SpinalCord"].flatten().nonzero()[:, 0]).mean(0)
    assert float(y) == pytest.approx(60, abs=4)
    values = case.density.values
    assert (values[~case.masks["Body"]] == 0).all() and (values[case.masks["GTV"]] == 1).all()
    lung = values[case.masks["Lung_R"]]
    assert lung.numpy() == pytest.approx(274 / 1024)


def test_expand():
    mask = torch.zeros(15, 15, 15, dtype=torch.bool)
    mask[7, 7, 7] = True
    axis = (torch.arange(15) - 7) * 3.0
    z, y, x = torch.meshgrid(axis, axis, axis, indexing="ij")
    assert torch.equal(expand(mask, 10, 3.0), z**2 + y**2 + x**2 <= 100)
    assert torch.equal(expand(mask, 2, 3.0), mask)


def test_regions(plan):
    names = plan.level.names
    regions = objective_regions(plan.case.masks, names)
    ptv = regions[names.index("PTV")]
    assert int(ptv.sum()) == int(plan.case.masks["PTV"].sum())
    for name, region in zip(names, regions):
        assert region.any()
        assert name == "PTV" or not (region * ptv).any()
    assert "Heart" not in names  # the case has none


def test_plan(plan):
    masks = plan.case.masks
    equal, dose = plan.dose(plan.equal_weights()), plan.dose()
    # the start gives the PTV the middle of its goal
    assert float(equal[masks["PTV"]].mean()) == pytest.approx(62, rel=1e-3)
    assert (dose[~masks["Body"]] == 0).all()
    assert float(plan.weights.max()) <= 3.001 * float(plan.equal_weights()[0])
    before, after = statistics(equal, masks), statistics(dose, masks)
    assert after["PTV"]["D95"] > 54 and after["PTV"]["D2"] < 70
    assert after["PTV"]["conformity"] > before["PTV"]["conformity"]
    assert after["Lungs - GTV"]["mean"] < before["Lungs - GTV"]["mean"]
    assert after["Body - PTV"]["max"] < 75


def test_coarser_regions(plan):
    masks, names = plan.case.masks, plan.level.names
    fine, coarse = (objective_regions(masks, names, level) for level in (0, 1))
    assert coarse.shape[1] < fine.shape[1] / 4
    # the same volume of each, in voxels that are 8 times larger
    assert (8 * coarse.sum(1)).tolist() == pytest.approx(fine.sum(1).tolist())
    with pytest.raises(ValueError, match="no level 2"):
        coarsen(masks["Body"], 2)


def test_coarser_dose_agrees(plan):
    # the same open fields, on both grids
    case = plan.case
    doses = []
    for level in (0, 1):
        beams, influence = dose_matrix(case, level=level, **QUICK)
        assert {beam.size for beam in beams} == {(12.0 * 2**level,) * 2}
        ptv = objective_regions(case.masks, ["PTV"], level)[0]
        doses.append(float(influence.sum(1) @ ptv / ptv.sum()))
    assert doses[1] == pytest.approx(doses[0], rel=0.05)


def test_finer_weights():
    def beam(size, reach):
        at = np.arange(-reach, reach + 1) * size
        return Beam(0, (0, 0, 0), np.stack(np.meshgrid(at, at), -1).reshape(-1, 2), (size, size))
    coarse, fine = beam(10.0, 2), beam(5.0, 5)
    # a slope is kept, except beyond the outer beamlets' centres
    u, v = torch.from_numpy(coarse.beamlets).T
    out = finer_weights(torch.cat([3 + 0.1 * u + 0.05 * v, 0 * u + 2]), [coarse] * 2, [fine] * 2)
    u, v = torch.from_numpy(fine.beamlets).T.clamp(-20, 20)
    assert torch.allclose(out[: len(u)], 3 + 0.1 * u + 0.05 * v)
    assert torch.allclose(out[len(u) :], torch.full_like(u, 2))


def test_levels(path):
    plan = make_plan(Case.load(path), steps=60, levels=2, **QUICK)
    result = statistics(plan.dose(), plan.case.masks)
    assert result["PTV"]["D95"] > 54 and result["PTV"]["D2"] < 70


def test_shifted_dose():
    # a dose that is a slope in each direction, in a block of the grid
    body = torch.zeros(8, 9, 10, dtype=torch.bool)
    body[1:7, 1:8, 1:9] = True
    z, y, x = (3.0 * i.float() for i in body.nonzero().T)
    dose = x + 10 * y + 100 * z
    inner = (x > 3) & (x < 21) & (y > 3) & (y < 18) & (z > 3) & (z < 15)
    # a patient that moves to the left gets the dose from further left
    out = shifted(torch.stack([dose, 2 * dose]), body, 3.0, torch.tensor([1.5, -3.0, 0.6]))
    assert torch.allclose(out[0][inner], (dose + 1.5 - 30 + 60)[inner], rtol=1e-5)
    assert torch.allclose(out[1], 2 * out[0])


def test_shifted_dose_agrees_with_moving_the_beams(plan):
    case, body = plan.case, plan.case.masks["Body"]
    voxels, shift = body.flatten().nonzero()[:, 0], np.array([5.0, -4.0, 6.0])
    # the patient moves by shift: from there, the beams move the other way
    beams = [replace(b, isocentre=tuple(np.array(b.isocentre) - shift)) for b in plan.beams]
    planned, moved = (
        influence_matrix(case.density, fields, Kernel.load(6), voxels, azimuths=4, reach=60.0)
        @ plan.weights for fields in (plan.beams, beams)
    )
    tensor = torch.tensor(shift, dtype=torch.float32)
    right, wrong = (shifted(planned[None], body, SPACING, sign * tensor)[0] for sign in (1, -1))
    high = moved > 0.1 * moved.max()

    def error(dose):
        return float((dose - moved)[high].square().mean().sqrt() / moved.max())
    # 4%, 10% and 18%, in voxels of 8 mm
    assert 2 * error(right) < error(planned) < error(wrong)


def test_setup_shifts():
    body = torch.ones(4, 4, 4, dtype=torch.bool)
    draw = torch.cat([SetupShifts(body, 3.0, 4.0, count=2000).draw() for _ in range(2)])
    assert draw.mean(0).abs().max() < 1e-4  # in opposite pairs
    assert draw.std(0).tolist() == pytest.approx([4, 4, 4], rel=0.08)
    shifts = SetupShifts(body, 3.0, 4.0)
    assert not torch.equal(shifts.draw(), shifts.draw())
    with pytest.raises(ValueError, match="even"):
        SetupShifts(body, 3.0, 4.0, count=3)


def test_objective_averages_the_scenarios(plan):
    level = plan.level
    x = Objective(level).parameters(plan.weights)
    nominal = float(Objective(level).kl(x))
    same = Objective(level, lambda doses: torch.stack([doses, doses]))
    assert float(same.kl(x)) == pytest.approx(nominal, rel=1e-6)
    half = float(Objective(level, lambda doses: doses[None] / 2).kl(x))
    both = Objective(level, lambda doses: torch.stack([doses, doses / 2]))
    assert float(both.kl(x)) == pytest.approx((nominal + half) / 2, rel=1e-5)


def test_plan_with_shifts(path):
    # it keeps the tumour's dose where a plan without margin or shifts does not
    case = Case.load(path)
    sigma, results = 6.0, []
    for setup_sigma in (0.0, sigma):
        plan = make_plan(case, steps=60, levels=2, setup_sigma=setup_sigma,
                         **{**QUICK, "margin": 0.0 if not setup_sigma else 12.0})
        results.append(setup_statistics(plan, sigma, count=40)["GTV D98, median"])
    assert plan.level.names[0] == "GTV" and "PTV" not in plan.level.names
    assert results[1] > results[0] + 3


def test_limits_with_shifts(path):
    # the PTV's limit is for the GTV when there are shifts, and in Gy
    case = Case.load(path)
    lowest = []
    for limits in (None, [Limit("PTV", 57.0, 0.1, minimum=True), Limit("Heart", 40.0, 0.1)]):
        plan = make_plan(case, steps=60, levels=2, setup_sigma=6.0, limits=limits, worst=0.5,
                         **{**QUICK, "margin": 12.0})
        lowest.append(setup_statistics(plan, 6.0, count=40)["GTV D98, 10th percentile"])
    assert lowest[1] > lowest[0]


def test_breathing_path():
    path = Breathing(10, forward=0.3, phases=200).path()
    assert path.mean(0).abs().max() < 1e-6  # around the average
    x, y, z = path.T
    assert (x == 0).all() and torch.allclose(y, 0.3 * z)
    assert float(z.max() - z.min()) == pytest.approx(1, abs=0.01)
    # the breath in is towards the feet and front, and short
    assert float(z.min()) == pytest.approx(-0.625, abs=0.01)
    assert (z > 0).float().mean() > 0.55


def test_mobility(path):
    masks = Case.load(path).masks
    moves = mobility(masks, SPACING)
    assert (moves[masks["Lungs"] | masks["GTV"]] == 1).all()
    assert (moves[~expand(masks["Lungs"] | masks["GTV"], 12, SPACING)] == 0).all()
    assert float(moves[masks["SpinalCord"]].mean()) < 0.5


def test_dose_while_breathing(path):
    masks = Case.load(path).masks
    body = masks["Body"]
    z = 100 + SPACING * body.nonzero()[:, 0].float()
    options = dict(count=4, seed=1)
    still, moving = (scenarios_for(masks, SPACING, 0.0, breathing, **options)(z[None])[:, 0]
                     for breathing in (None, Breathing(10)))
    inner = masks["GTV"][body]
    assert torch.allclose(still[0][inner], z[inner])
    # it is the average over a breath, which a slope does not change, and a peak does
    assert torch.allclose(moving[:, inner], z[inner].expand(4, -1), rtol=1e-4)
    middle = z[inner].mean()
    peak = 50 - (z - middle) ** 2 / 50
    moving = scenarios_for(masks, SPACING, 0.0, Breathing(10, variation=0.0), **options)(peak[None])
    path_z = 10 * Breathing(10).path()[:, 2]
    lower = moving[0, 0][inner].mean() - peak[inner].mean()
    # interpolation between voxels lowers it too, by less than for half a voxel
    assert -float((path_z**2).mean()) / 50 - SPACING**2 / 8 * 2 / 50 < float(lower) < -0.1


def test_statistics():
    masks = {name: torch.zeros(10, 10, 10, dtype=torch.bool) for name in ("GTV", "PTV", "Lungs")}
    masks["Body"] = torch.ones(10, 10, 10, dtype=torch.bool)
    masks["GTV"][0, :5], masks["PTV"][0], masks["Lungs"][0:2] = True, True, True
    dose = torch.zeros(10, 10, 10)
    dose[0] = torch.arange(1.0, 101).reshape(10, 10)
    dose[1, :3] = 60.0
    result = statistics(dose, masks)
    assert result["PTV"]["D95"] == pytest.approx(5.95) and result["PTV"]["D2"] == pytest.approx(98.02)
    assert result["PTV"]["V95%"] == pytest.approx(44)  # 57 to 100
    assert result["PTV"]["conformity"] == pytest.approx(44**2 / (74 * 100))
    # 50 voxels with 51 to 100 Gy, 30 with 60 and 70 with none
    assert result["Lungs - GTV"]["V20"] == pytest.approx(100 * 80 / 150)


def test_case_without_a_tumour(path):
    case = Case.load(path)
    del case.masks["GTV"]
    with pytest.raises(ValueError, match="no GTV"):
        make_plan(case, **QUICK)


def test_command_line(path, tmp_path, monkeypatch, capsys):
    pytest.importorskip("matplotlib")
    make = lung_plan.make_plan
    monkeypatch.setattr(lung_plan, "make_plan", lambda case, **o: make(case, **{**o, **QUICK}))
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["lung_plan", str(path), str(out), "--device", "cpu",
                                      "--steps", "5", "--levels", "1", "--setup-sigma", "4",
                                      "--breathing", "10"])
    lung_plan.main()
    assert "PTV" in capsys.readouterr().out
    results = json.loads((out / "plan.json").read_text())
    assert set(results) == {"optimized", "equal weights", "setup shifts"}
    saved = np.load(out / "plan.npz")
    assert len(saved["weights"]) == len(saved["beam"]) == len(saved["beamlets"])
    assert saved["dose"].shape == saved["ptv"].shape == (14, 26, 34)
    assert (out / "plan.png").stat().st_size > 10_000
