"""
A belief about how a tumour drifts during the treatment, from its position in each scan.

The position is that of the centre of its contour from the bones. It is a random walk from
the first scan, and each scan has noise. The belief is a Gaussian: the one that makes the
variational free energy the least,

    F = E_q[-log p(positions | drift)] + KL(q(drift) || p(drift)),

which can be solved for here, and then F is -log p(positions). Drift.fit makes the sum of
that the least over other patients, for the size of the walk and the noise.

Its scenarios are for optimize_plan, for a plan on the last scan. It needs scipy.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import torch

from .lung_plan import Breathing, SetupShifts, coarsen, mobility, shifted


@dataclass
class Belief:
    """A Gaussian for the drift at some scans or later, from the first scan's position, mm."""

    mean: np.ndarray  # [scan, xyz]
    covariance: np.ndarray  # [xyz, scan, scan]: the axes do not depend on each other


@dataclass
class Drift:
    walk: np.ndarray  # mm per square root of a week, for x, y and z
    noise: np.ndarray  # mm, of the position in one scan

    @classmethod
    def fit(cls, patients: list[tuple[np.ndarray, np.ndarray]]) -> "Drift":
        """patients have the weeks of their scans [scan], from 0, and positions [scan, xyz]."""
        from scipy.optimize import minimize

        found = []
        for axis in range(3):
            def cost(logs):
                drift = cls(*(np.full(3, np.exp(v)) for v in logs))
                return sum(drift._evidence(weeks, at, axis) for weeks, at in patients)

            tries = [minimize(cost, start, method="Nelder-Mead", options={"maxiter": 500})
                     for start in ([0.0, 0.0], [1.0, 1.0])]
            found.append(np.exp(min(tries, key=lambda t: t.fun).x))
        return cls(*np.array(found).T)

    def _prior(self, weeks: np.ndarray, axis: int) -> np.ndarray:
        # the first scan's noise is in all, as the positions are from there
        return self.walk[axis]**2 * np.minimum.outer(weeks, weeks) + self.noise[axis]**2

    def _evidence(self, weeks, positions, axis) -> float:
        """-log p(positions from the first scan's)"""
        x = (positions[1:] - positions[0])[:, axis]
        total = self._prior(weeks[1:], axis) + self.noise[axis]**2 * np.eye(len(x))
        return 0.5 * (x @ np.linalg.solve(total, x) + np.linalg.slogdet(2 * np.pi * total)[1])

    def belief(self, weeks: np.ndarray, positions: np.ndarray, at: np.ndarray) -> Belief:
        """What the scans tell of the drift at some weeks, which can be later than them."""
        seen, at = np.asarray(weeks, float)[1:], np.atleast_1d(np.asarray(at, float))
        means, covariances = [], []
        for axis in range(3):
            prior = self._prior(np.concatenate([seen, at]), axis)
            n = len(seen)
            gain = np.linalg.solve(prior[:n, :n] + self.noise[axis]**2 * np.eye(n), prior[:n, n:]).T
            means.append(gain @ (positions[1:] - positions[0])[:, axis])
            covariances.append(prior[n:, n:] - gain @ prior[:n, n:])
        return Belief(np.stack(means, 1), np.stack(covariances))

    def free_energy(self, weeks: np.ndarray, positions: np.ndarray, q: Belief) -> float:
        """F of any q for the scans after the first. belief(weeks, positions, weeks[1:]) has the least."""
        total = 0.0
        for axis in range(3):
            x, mean, cov = (positions[1:] - positions[0])[:, axis], q.mean[:, axis], q.covariance[axis]
            prior, noise, n = self._prior(weeks[1:], axis), self.noise[axis]**2, len(x)
            surprise = 0.5 * (n * np.log(2 * np.pi * noise)
                              + (np.sum((x - mean)**2) + np.trace(cov)) / noise)
            kl = 0.5 * (np.trace(np.linalg.solve(prior, cov)) + mean @ np.linalg.solve(prior, mean)
                        - n + np.linalg.slogdet(prior)[1] - np.linalg.slogdet(cov)[1])
            total += surprise + kl
        return float(total)


@dataclass
class DriftAndBreathing:
    """
    For optimize_plan's breathing: the tumour and lungs also drift, by a Gaussian with a mean
    [xyz] and standard deviation [xyz] in mm, from where the planning CT has them. The bones
    do not. breathing can be None.
    """

    mean: np.ndarray
    deviation: np.ndarray
    breathing: Breathing | None = None

    @classmethod
    def after(cls, drift: Drift, weeks: np.ndarray, positions: np.ndarray, at: float,
              breathing: Breathing | None = None) -> "DriftAndBreathing":
        """The belief for week at, for a plan on the last of the scans."""
        q = drift.belief(weeks, positions, at)
        here = positions[-1] - positions[0]
        return cls(q.mean[0] - here, np.sqrt(q.covariance[:, 0, 0]), breathing)

    def scenarios(self, masks: dict[str, torch.Tensor], spacing: float, sigma: float,
                  level: int = 0, **options) -> "DriftShifts":
        body = coarsen(masks["Body"], level) > 0
        moves = coarsen(mobility(masks, spacing), level)[body][:, None]
        if self.breathing is None:
            path = torch.zeros(1, 3)
        else:
            path = self.breathing.depth * self.breathing.path()
        return DriftShifts(body, spacing * 2**level, sigma, moves, self, path, **options)


class DriftShifts(SetupShifts):
    """As SetupShifts, and the tumour drifts and breathes by path [phase, xyz]."""

    def __init__(self, body: torch.Tensor, spacing: float, sigma: float, moves: torch.Tensor,
                 belief: DriftAndBreathing, path: torch.Tensor, count: int = 8, seed: int = 0):
        super().__init__(body, spacing, sigma, count, seed)
        self.moves, self.path = moves, path.to(body.device)
        self.mean, self.deviation = (torch.as_tensor(v, dtype=torch.float32, device=body.device)
                                     for v in (belief.mean, belief.deviation))
        self.variation = belief.breathing.variation if belief.breathing else 0.0

    def __call__(self, doses: torch.Tensor) -> torch.Tensor:
        drifts = self.mean + self.deviation * self._pairs(3)
        depths = (1 + self.variation * self._pairs(1)).clamp(min=0)
        return torch.stack([
            sum(shifted(doses, self.body, self.spacing, shift + self.moves * (drift + depth * at))
                for at in self.path) / len(self.path)
            for shift, drift, depth in zip(self.draw(), drifts, depths)
        ])
