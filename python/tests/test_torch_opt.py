"""
Tests of the PyTorch plan optimizer against reference values from the C++ code.

data/phantom_plan holds levels 1 and 2 of `plan_export --phantom`: a water
cylinder with a target, an organ at risk and 5 beams.
"""

import json
import math
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import torch

from pybrimstone.torch_opt import (
    LEVEL_SIGMA, Goal, Level, Limit, Objective, Wasserstein, optimize, to_finer_level,
)

DATA = Path(__file__).parent / "data" / "phantom_plan"


@pytest.fixture(params=[1, 2])
def exported(request):
    folder = DATA / f"level{request.param}"
    reference = {k: torch.from_numpy(np.load(folder / f"ref_{k}.npy")) for k in ("x", "f", "grad")}
    return Level.load(folder, dtype=torch.float64), reference


def test_objective_matches_cpp(exported):
    level, reference = exported
    objective = Objective(level)
    for x, f in zip(reference["x"], reference["f"]):
        assert float(objective(x)) == pytest.approx(float(f), rel=1e-5)


def test_gradient_matches_finite_differences(exported):
    level, reference = exported
    objective = Objective(level)
    eps = 1e-5
    # moved a little, as a beamlet is at x = 0 in the second point: its variance
    # reaches the limit just there, so the slopes on either side differ
    for x in reference["x"] + 0.01:
        _, gradient = objective.value_and_gradient(x)
        steps = eps * torch.eye(len(x), dtype=x.dtype)
        numeric = torch.stack([(objective(x + s) - objective(x - s)) / (2 * eps) for s in steps])
        assert torch.allclose(gradient, numeric, atol=1e-6)


def test_gradient_matches_cpp(exported):
    level, reference = exported
    for x, cpp_gradient in zip(reference["x"], reference["grad"]):
        _, gradient = Objective(level).value_and_gradient(x)
        assert torch.nn.functional.cosine_similarity(gradient, cpp_gradient, dim=0) > 0.998
        assert float(gradient.norm()) == pytest.approx(float(cpp_gradient.norm()), rel=0.03)


@pytest.mark.parametrize("number, expected", [
    # C++ entropy at the two reference points: what F fell by, over the weight, when
    # plan_export ran with BRIMSTONE_ENTROPY_WEIGHT=0.01 and BRIMSTONE_ENTROPY_SEPARABLE=1
    (1, [45.17665688925, 48.71745139780]), (2, [21.36045624160, 23.12123197452]),
])
def test_entropy_matches_cpp(number, expected):
    folder = DATA / f"level{number}"
    level = Level.load(folder, dtype=torch.float64)
    plain, free = Objective(level), Objective(replace(level, entropy_weight=0.01))
    for x, entropy in zip(torch.from_numpy(np.load(folder / "ref_x.npy")), expected):
        assert float(plain.entropy(x)) == pytest.approx(entropy, rel=1e-10)
        assert float(free(x)) == pytest.approx(float(plain(x)) - 0.01 * entropy, rel=1e-10)


def test_entropy_gradient():
    level = Level.load(DATA / "level2", dtype=torch.float32)
    objective = Objective(level)
    # finite even where the weights are 0 or their maximum
    x = torch.linspace(-300, 300, 13, requires_grad=True)
    objective.entropy(x).backward()
    q = torch.sigmoid(level.input_scale * x.detach())
    expected = -level.input_scale**2 * x.detach() * q * (1 - q)
    assert torch.allclose(x.grad, expected, atol=1e-6)
    assert float(objective.entropy(torch.zeros(5))) == pytest.approx(5 * math.log(2))


def test_softmax_entropy_is_refused(tmp_path):
    shutil.copytree(DATA / "level2", tmp_path / "level2")
    file = tmp_path / "level2" / "level.json"
    meta = json.loads(file.read_text())
    file.write_text(json.dumps({**meta, "entropy_weight": 0.01, "entropy_separable": True}))
    assert Level.load(tmp_path / "level2").entropy_weight == 0.01
    file.write_text(json.dumps({**meta, "entropy_weight": 0.01, "entropy_separable": False}))
    with pytest.raises(ValueError, match="softmax"):
        Level.load(tmp_path / "level2")


def test_parameters_inverts_weights(exported):
    objective = Objective(exported[0])
    x = torch.linspace(-10, 10, 21, dtype=torch.float64)
    assert torch.allclose(objective.parameters(objective.weights(x)), x)


def test_to_finer_level_interpolates():
    # two beams with 3 beamlets, to 5 beamlets
    coarse = torch.tensor([1.0, 2.0, 4.0, 0.0, 6.0, 0.0])
    fine = to_finer_level(coarse, beams=2, beamlets=10)
    assert fine.tolist() == [1.0, 1.5, 2.0, 3.0, 4.0, 0.0, 3.0, 6.0, 3.0, 0.0]


def test_to_finer_level_halves_at_the_edges():
    # as InvFiltIntensityMap: 3 beamlets to 7, of which the outer are outside
    fine = to_finer_level(torch.tensor([1.0, 2.0, 4.0]), beams=1, beamlets=7)
    assert fine.tolist() == [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 2.0]


@pytest.mark.parametrize("number", [1, 2])
def test_build_matches_cpp(number):
    # the phantom's goals, which the C++ code turned into these arrays
    cpp = Level.load(DATA / f"level{number}", dtype=torch.float64)
    def interval(low, high):
        return [(low + (high - low) * n / 3, 1 - n / 3) for n in range(4)]
    goals = [Goal("PTV", 2.5, interval(0.6, 0.7)), Goal("OAR", 2.5, interval(0.0, 0.3))]
    ours = Level.build(cpp.influence, cpp.regions, goals, cpp.beams, sigma=LEVEL_SIGMA[number])
    for name in ("target", "kernel_min", "kernel_max", "adaptive_var"):
        a, b = getattr(ours, name), getattr(cpp, name)
        assert a.shape == b.shape and torch.allclose(a, b, atol=1e-7), name
    for name in ("bin_min", "var_min", "var_max", "max_weight", "input_scale"):
        assert getattr(ours, name) == pytest.approx(getattr(cpp, name))


def test_goals_are_checked():
    for points in ([(0, 1), (0, 0)], [(0, 0.9), (1, 0)], [(0, 1), (1, 0.5), (2, 0.6), (3, 0)]):
        with pytest.raises(ValueError):
            Goal("OAR", 1.0, points).target(-0.1, 0.01, [np.ones(1), np.ones(1)])


def test_optimize_meets_the_goals():
    levels = [Level.load(DATA / f"level{n}") for n in (1, 2)]
    result = optimize(levels)

    assert result.objective < 0.001  # 0.15 at the reference point
    assert result.weights.min() >= 0 and result.weights.max() <= levels[0].max_weight
    dose = levels[0].influence @ result.weights
    means = levels[0].regions @ dose / levels[0].regions.sum(1)
    target, organ = means.tolist()
    assert 0.60 < target < 0.70
    assert 0.0 < organ < 0.30


def test_optimize_skips_a_level_without_voxels():
    level = Level.load(DATA / "level2")
    empty = Level.load(DATA / "level2")
    empty.influence = empty.influence[:0]
    empty.regions = empty.regions[:, :0]
    # the same number of beamlets, so only the starting weights are interpolated
    assert optimize([level, empty], steps=20).evaluations == 20


def test_limit_is_on_the_worst_voxels():
    dose, region = torch.arange(100.0), torch.ones(100)
    # the highest 2 are 99 and 98, and the lowest 0 and 1
    assert float(Limit("", 97.0, 0.5).penalty(dose, region)) == pytest.approx(0.5 * (4 + 1) / 2)
    least = Limit("", 2.0, 1.0, minimum=True)
    assert float(least.penalty(dose, region)) == pytest.approx((4 + 1) / 2)
    assert float(Limit("", 99.0, 1.0).penalty(dose, region)) == 0
    assert float(least.penalty(dose, 0 * region)) == 0


def test_worst_scenarios_are_chosen_for_each_goal():
    level = Level.load(DATA / "level2", dtype=torch.float64)
    x = torch.from_numpy(np.load(DATA / "level2" / "ref_x.npy"))[0]
    factors = (0.7, 0.9, 1.1, 1.3)

    def scenarios(doses):
        return torch.stack([f * doses for f in factors])

    each = torch.stack([Objective(level)._terms(f * Objective(level)._doses(x)) for f in factors])
    assert len(each[0]) == len(level.names) > 1
    for worst, count in ((0.25, 1), (0.5, 2), (1.0, 4)):
        expected = each.sort(0, descending=True).values[:count].mean(0).sum()
        assert float(Objective(level, scenarios, worst).kl(x)) == pytest.approx(float(expected))
    with pytest.raises(ValueError):
        Objective(level, scenarios, 0.0)


def test_limit_changes_the_plan():
    levels = [Level.load(DATA / f"level{n}") for n in (1, 2)]
    organ = levels[0].names[1]
    region = levels[0].regions[1] > 0.5

    def highest(limits):
        dose = levels[0].influence @ optimize(levels, limits=limits).weights
        return float(torch.quantile(dose[region], 0.98))

    before = highest(None)
    cap = 0.8 * before
    assert highest([Limit(organ, cap, 100.0)]) < cap + 0.25 * (before - cap)


def one_structure(goal, voxels=1000):
    eye = 5 * torch.eye(voxels, dtype=torch.float64)
    return Wasserstein(Level.build(eye, torch.ones(1, voxels), [goal], 1))


def distance(objective, dose):
    return float(objective._goals(torch.stack([dose, dose]))[0])


def test_wasserstein_of_an_organ():
    objective = one_structure(Goal("organ", 2.0, [(0.0, 1.0), (0.1, 0.5), (0.5, 0.0)]))
    part = (torch.arange(1000, dtype=torch.float64) + 0.5) / 1000
    at_goal = torch.where(part < 0.5, 0.5 - 0.8 * part, 0.2 - 0.2 * part)
    mixed = at_goal[torch.randperm(1000)]
    assert distance(objective, mixed) == pytest.approx(0, abs=1e-12)
    assert distance(objective, 0.3 * mixed) == 0  # less is as good
    # the weight, times the square of how much is too high
    assert distance(objective, mixed + 0.05) == pytest.approx(2 * 0.05**2)


def test_wasserstein_grows_with_the_error():
    objective = one_structure(Goal("target", 1.0, [(0.60, 1.0), (0.64, 0.0)], minimum=True))
    dose = torch.full((1000,), 0.62, dtype=torch.float64)
    assert distance(objective, dose) == 0
    for wrong, error in ((0.5, 0.1), (0.4, 0.2), (0.2, 0.4), (0.84, 0.2)):
        dose[:20] = wrong
        assert distance(objective, dose) == pytest.approx(0.02 * error**2)


def test_wasserstein_counts_parts_of_voxels():
    goal = Goal("organ", 1.0, [(0.0, 1.0), (0.4, 0.0)])
    whole, half = (Wasserstein(Level.build(5 * torch.eye(n, dtype=torch.float64), regions, [goal], 1))
                   for n, regions in ((4, torch.ones(1, 4)), (8, torch.full((1, 8), 0.5))))
    dose = torch.tensor([0.5, 0.3, 0.3, 0.1], dtype=torch.float64)
    # a voxel that is two halves has the same order, and the goal is finer for it
    fine = distance(half, dose.repeat_interleave(2))
    assert fine == pytest.approx(distance(whole, dose), rel=0.25) and fine > 0


def test_wasserstein_plan():
    cpp = Level.load(DATA / "level1")
    goals = [Goal("target", 1.0, [(0.60, 1), (0.70, 0)], minimum=True),
             Goal("organ", 0.2, [(0.0, 1), (0.30, 0)])]
    level = Level.build(cpp.influence, cpp.regions, goals, cpp.beams)
    dose = level.influence @ optimize([level], kind=Wasserstein).weights
    target, organ = (dose[region > 0.5] for region in level.regions)
    assert 0.58 < float(target.quantile(0.1)) and float(target.quantile(0.9)) < 0.72
    assert float(organ.mean()) < 0.2
    with pytest.raises(ValueError, match="no goals"):
        Wasserstein(cpp)


def test_limit_everywhere():
    level = Level.load(DATA / "level2")
    x = torch.zeros(level.beamlets)
    highest = float(Objective(level)._doses(x)[0].max())
    plain, limited = (float(Objective(level, limits=limits).kl(x)) for limits in
                      (None, [Limit(None, highest - 0.1, 1.0, part=1e-9)]))
    assert limited - plain == pytest.approx(0.01, rel=1e-2)
