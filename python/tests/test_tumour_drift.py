"""Tests of the belief about the tumour's drift in tumour_drift.py."""

import numpy as np
import pytest
import torch

from pybrimstone.lung_plan import Breathing, SetupAndBreathing, mobility
from pybrimstone.tumour_drift import Belief, Drift, DriftAndBreathing

DRIFT = Drift(np.array([1.0, 3.0, 2.0]), np.array([2.0, 1.0, 1.5]))
WEEKS = np.array([0.0, 2.0, 3.0, 4.5])


def patient(random, drift=DRIFT, weeks=WEEKS):
    steps = random.normal(size=(len(weeks) - 1, 3)) * np.sqrt(np.diff(weeks))[:, None]
    path = np.concatenate([np.zeros((1, 3)), np.cumsum(steps * drift.walk, 0)])
    return path + drift.noise * random.normal(size=path.shape)


def test_belief_has_the_least_free_energy():
    random = np.random.default_rng(1)
    at = patient(random)
    q = DRIFT.belief(WEEKS, at, WEEKS[1:])
    least = DRIFT.free_energy(WEEKS, at, q)
    # it is then what the scans are given all drifts, which no other belief reaches
    assert least == pytest.approx(sum(DRIFT._evidence(WEEKS, at, axis) for axis in range(3)))
    for _ in range(20):
        other = Belief(q.mean + 0.3 * random.normal(size=q.mean.shape), q.covariance)
        assert DRIFT.free_energy(WEEKS, at, other) > least
    for scale in (0.7, 1.4):
        assert DRIFT.free_energy(WEEKS, at, Belief(q.mean, scale * q.covariance)) > least


def test_belief_later_is_the_same_but_less_certain():
    at = patient(np.random.default_rng(2))
    q = DRIFT.belief(WEEKS, at, [4.5, 6.5])
    assert np.allclose(q.mean[0], q.mean[1])
    grown = q.covariance[:, 1, 1] - q.covariance[:, 0, 0]
    assert np.allclose(grown, 2 * DRIFT.walk**2)


def test_belief_before_other_scans_is_the_prior():
    q = DRIFT.belief(np.array([0.0]), np.zeros((1, 3)), 4.0)
    assert np.allclose(q.mean, 0)
    assert np.allclose(q.covariance[:, 0, 0], 4 * DRIFT.walk**2 + DRIFT.noise**2)


def test_belief_is_calibrated():
    random = np.random.default_rng(3)
    inside = []
    for _ in range(500):
        # the last one is not shown, and has its own noise
        at = patient(random)
        q = DRIFT.belief(WEEKS[:3], at[:3], WEEKS[3])
        sd = np.sqrt(q.covariance[:, 0, 0] + DRIFT.noise**2)
        inside.append(np.abs(at[3] - at[0] - q.mean[0]) < 1.645 * sd)
    assert np.mean(inside) == pytest.approx(0.9, abs=0.03)


def test_fit():
    random = np.random.default_rng(4)
    found = Drift.fit([(WEEKS, patient(random)) for _ in range(150)])
    assert np.allclose(found.walk, DRIFT.walk, rtol=0.25)
    assert np.allclose(found.noise, DRIFT.noise, rtol=0.25)


def scene():
    z, y, x = torch.meshgrid(*[torch.arange(n) - (n - 1) / 2 for n in (16, 24, 24)], indexing="ij")
    gtv = x**2 + y**2 + z**2 < 9
    return {"GTV": gtv, "Body": torch.ones_like(gtv)}, x


def test_scenarios_move_the_tumour_and_not_the_rest():
    masks, x = scene()
    dose = (50 + x.float()).flatten()[None]
    certain = DriftAndBreathing(np.array([6.0, 0, 0]), np.zeros(3))
    out = certain.scenarios(masks, 3.0, 0.0, count=2)(dose)[:, 0]
    gtv, far = masks["GTV"].flatten(), (mobility(masks, 3.0) == 0).flatten()
    assert torch.allclose(out[:, gtv], dose[:, gtv] + 2, atol=1e-3)  # 6 mm are 2 voxels
    assert torch.allclose(out[:, far], dose[:, far], atol=1e-3)


def test_scenarios_spread_as_the_belief():
    masks, x = scene()
    dose = (50 + x.float()).flatten()[None]
    belief = DriftAndBreathing(np.array([3.0, 0, 0]), np.array([4.0, 0, 0]))
    centre = belief.scenarios(masks, 3.0, 0.0, count=400)(dose)[:, 0][:, masks["GTV"].flatten()]
    shift = 3 * (centre.mean(1) - 50)
    assert float(shift.mean()) == pytest.approx(3, abs=0.1)
    assert float(shift.std()) == pytest.approx(4, abs=0.5)


def test_scenarios_without_drift_are_those_of_breathing():
    masks, _ = scene()
    dose = torch.rand(1, masks["Body"].numel())
    simple = Breathing(12.0, variation=0.0, phases=3)
    still = DriftAndBreathing(np.zeros(3), np.zeros(3), simple).scenarios(masks, 3.0, 0.0, count=2)
    expected = simple.scenarios(masks, 3.0, 0.0, count=2)
    assert isinstance(expected, SetupAndBreathing)
    assert torch.allclose(still(dose), expected(dose), atol=1e-4)
