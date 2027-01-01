"""
A 3D plan for a LUNG1 (NSCLC-Radiomics) case.

    python -m pybrimstone.lung_plan LUNG1-003.npz out/

It reads the cases that Morphome prepares: a CT and structures on a 3 mm grid of
224 x 160 x 96 voxels, and optimizes at 12, 6 and then 3 mm. The PTV is the tumour (GTV) and a margin, the beams are evenly
spaced around the patient, the dose is torch_dose's and the objective torch_opt's.
It writes the plan (plan.npz), its dose statistics (plan.json) and a figure (plan.png).

It is for research: the goals are typical of 60 Gy in 30 fractions, but nobody has
checked them, and the dose is not a clinical calculation. See torch_dose.py. The CT is cut
off at the ends of the grid, and the body in some cases has pieces of the couch.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import torch

from .torch_dose import Beam, Kernel, Volume, _sample, influence_matrix
from .torch_opt import (
    LEVEL_SIGMA, MAX_WEIGHT, Goal, Level, Limit, Objective, Wasserstein, default_device, optimize,
)

LABELS = ["Esophagus", "Heart", "Lung_L", "Lung_R", "Lungs", "SpinalCord", "GTV"]  # by bit
GY = 0.01  # the objective's unit of dose is 100 Gy, as in RtModel
PRESCRIPTION = 60.0  # Gy, the least that the PTV should get
# The start, and what the prescription is scaled to. Beamlets can get 3 times stronger: with
# more, a few strong ones make a hot spot where they enter the body, which is too small a
# part of any region for the goals to prevent. See notes/lung_goals.md.
EQUAL_WEIGHT = MAX_WEIGHT / 3
RING = 20.0  # mm around the PTV

# The goals (dose in Gy, part of the volume that gets it). The objective pulls the
# histogram towards these from both sides: an organ that gets less than its goal adds to
# it as well, so they start steeply, for most of the volume to get little. Without the
# Ring, a hot spot next to the PTV would be too small a part of the body to matter. The
# highest dose can end a few Gy above a goal's: the SpinalCord's 30 gives a maximum up to 35.
GOALS = {
    "PTV": (2.5, [(60, 1), (64, 0)]),
    "SpinalCord": (0.5, [(0, 1), (5, 0.5), (30, 0)]),
    "Esophagus": (0.25, [(0, 1), (5, 0.5), (20, 0.25), (55, 0)]),
    "Heart": (0.25, [(0, 1), (3, 0.3), (15, 0.1), (45, 0)]),
    "Lungs": (0.5, [(0, 1), (3, 0.5), (10, 0.25), (20, 0.15), (60, 0)]),
    "Ring": (2.5, [(0, 1), (15, 0.8), (40, 0.3), (60, 0)]),
    "Body": (0.5, [(0, 1), (3, 0.3), (10, 0.15), (20, 0.07), (40, 0.01), (60, 0)]),
}


@dataclass
class Case:
    name: str
    hu: np.ndarray  # [z, y, x]
    density: Volume
    masks: dict[str, torch.Tensor]  # [z, y, x], of those that the case has

    @classmethod
    def load(cls, path: Path, device="cpu") -> "Case":
        """The grid's axes are the patient's left, back and head, as torch_dose expects."""
        with np.load(path) as data:
            hu, labels = data["ct_hu"].astype(np.float32), data["labels_packed"]
            body = np.unpackbits(data["body"])[: hu.size].reshape(hu.shape).astype(bool)
            present, h = data["presence"], float(data["grid_spacing"])
            name = str(data["case"])
        if labels.shape != hu.shape or len(present) != len(LABELS):
            raise ValueError(f"{path} is not a LUNG1 case")
        masks = {
            label: torch.from_numpy((labels >> bit & 1).astype(bool)).to(device)
            for bit, label in enumerate(LABELS) if present[bit]
        }
        masks["Body"] = torch.from_numpy(body).to(device)
        # as CPlan::GetMassDensity: air to water, and all that is denser is water
        density = np.clip((hu + 1024) / 1024, 0, 1) * body
        origin = tuple(-(n - 1) / 2 * h for n in reversed(hu.shape))
        return cls(name, hu, Volume(torch.from_numpy(density).to(device), (h,) * 3, origin), masks)


def expand(mask: torch.Tensor, margin: float, spacing: float) -> torch.Tensor:
    """The voxels whose centres are within margin mm of one in the mask."""
    reach = int(margin / spacing + 1e-6)
    if reach == 0:
        return mask
    steps = torch.arange(-reach, reach + 1, device=mask.device) * spacing
    z, y, x = torch.meshgrid(steps, steps, steps, indexing="ij")
    ball = (z**2 + y**2 + x**2 <= margin**2 + 1e-3).float()
    near = torch.nn.functional.conv3d(mask.float()[None, None], ball[None, None], padding=reach)
    return near[0, 0] > 0.5


def coarsen(values: torch.Tensor, level: int) -> torch.Tensor:
    """The average in blocks of 2^level voxels along each axis."""
    if level == 0:
        return values.float()
    if any(n % 2**level for n in values.shape):
        raise ValueError(f"a grid of {tuple(values.shape)} voxels has no level {level}")
    return torch.nn.functional.avg_pool3d(values.float()[None, None], 2**level)[0, 0]


def finer_weights(weights: torch.Tensor, coarse: list[Beam], fine: list[Beam]) -> torch.Tensor:
    """
    The fine beams' weights, interpolated between the coarse beamlets around each. At the
    edge, only those that exist count: RtModel takes the others to be 0.
    """
    out, first = [], 0
    for before, after in zip(coarse, fine):
        part = weights[first : first + len(before.beamlets)]
        first += len(before.beamlets)
        apart = np.abs(after.beamlets[:, None] - before.beamlets) / np.array(before.size)
        share = np.maximum(1 - apart, 0).prod(-1)
        alone = share.sum(1) < 1e-6  # beyond all of them: take the nearest
        share[alone, (apart[alone] ** 2).sum(-1).argmin(1)] = 1
        share /= share.sum(1, keepdims=True)
        out.append(torch.as_tensor(share, device=weights.device, dtype=weights.dtype) @ part)
    return torch.cat(out)


def objective_regions(
    masks: dict[str, torch.Tensor], names: list[str], level: int = 0, target: str = "PTV"
) -> torch.Tensor:
    """
    The voxels that count for each goal: [goal, voxel], of the body's voxels. Where
    another structure overlaps the target, only the target's goal counts. At a coarser
    level it is the part of each voxel.
    """
    inside, body = masks[target], coarsen(masks["Body"], level) > 0
    return torch.stack([
        coarsen(masks[name] if name == target else masks[name] & ~inside, level)[body]
        for name in names
    ])


def shifted(doses: torch.Tensor, body: torch.Tensor, spacing: float, shift: torch.Tensor):
    """
    The dose [part, voxel] in the body's voxels when the patient is shift (x, y, z) mm
    from where the plan has them, or each voxel is by its own [voxel, xyz]. The dose stays where it is in the room: what changes in
    the way of the beams is left out, and there is none beyond the body.
    """
    volume = doses.new_zeros(len(doses), *body.shape)
    volume[:, body] = doses
    return _sample(volume, body.nonzero() + shift.flip(-1) / spacing)


class SetupShifts:
    """
    Scenarios for Objective: the patient is shifted for the whole treatment, by sigma mm
    (standard deviation) along each axis. Each call draws count others, in opposite pairs.
    """

    def __init__(self, body: torch.Tensor, spacing: float, sigma: float, count: int = 8,
                 seed: int = 0):
        if count < 2 or count % 2:
            raise ValueError("the shifts are in pairs: count must be even")
        self.body, self.spacing, self.sigma, self.count = body, spacing, sigma, count
        self.random = torch.Generator().manual_seed(seed)

    def _pairs(self, axes: int) -> torch.Tensor:
        half = torch.randn(self.count // 2, axes, generator=self.random)
        return torch.cat([half, -half]).to(self.body.device)

    def draw(self) -> torch.Tensor:
        """[scenario, xyz] in mm"""
        return self.sigma * self._pairs(3)

    def __call__(self, doses: torch.Tensor) -> torch.Tensor:
        return torch.stack([shifted(doses, self.body, self.spacing, s) for s in self.draw()])


@dataclass
class Breathing:
    """
    How the lungs and tumour move, towards the feet and front when breathing in. The motion
    is around its average over time, where the CT is taken to be. How deep the breaths are
    varies between patients, as a normal distribution that is cut off at 0.
    """

    depth: float  # mm from the end of one breath out to the breath in, on average
    variation: float = 0.3  # standard deviation of the depth, as a part of it
    forward: float = 0.3  # motion to the front, as a part of that to the feet
    phases: int = 5

    def path(self) -> torch.Tensor:
        """
        Where the tumour is for equal parts of the time [phase, xyz], for a depth of 1. It is
        near the end of the breath out for longest: the breath in is the 4th power of a
        cosine.
        """
        # from the end of the breath in to that of the breath out: the other half is the same
        time = (torch.arange(self.phases) + 0.5) / self.phases
        breath_in = torch.cos(math.pi / 2 * time) ** 4
        up = breath_in.mean() - breath_in
        return torch.stack([torch.zeros_like(up), self.forward * up, up], 1)

    def scenarios(self, masks: dict[str, torch.Tensor], spacing: float, sigma: float,
                  level: int = 0, **options) -> "SetupAndBreathing":
        moves = coarsen(mobility(masks, spacing), level)[coarsen(masks["Body"], level) > 0]
        motion = self.depth * self.path().to(moves.device)[:, :, None] * moves
        return SetupAndBreathing(coarsen(masks["Body"], level) > 0, spacing * 2**level, sigma,
                                 motion, self.variation, **options)


def mobility(masks: dict[str, torch.Tensor], spacing: float) -> torch.Tensor:
    """
    The part of the tumour's motion that each voxel has [z, y, x]: all of it in the lungs
    and GTV, and less further from them, to none at 15 mm.
    """
    moving = masks["GTV"] | masks["Lungs"] if "Lungs" in masks else masks["GTV"]
    steps = [expand(moving, reach, spacing) for reach in (3.0, 6.0, 9.0, 12.0)]
    return (moving.float() + sum(s.float() for s in steps)) / (1 + len(steps))


class SetupAndBreathing(SetupShifts):
    """
    As SetupShifts, and the dose is the average over a breath. motion is where each of the
    body's voxels is in equal parts of it, in mm [phase, xyz, voxel]. All of it is deeper or
    less deep in each scenario, by a standard deviation of variation.
    """

    def __init__(self, body: torch.Tensor, spacing: float, sigma: float, motion: torch.Tensor,
                 variation: float, count: int = 8, seed: int = 0):
        super().__init__(body, spacing, sigma, count, seed)
        self.motion, self.variation = motion.mT, variation

    def __call__(self, doses: torch.Tensor) -> torch.Tensor:
        depths = (1 + self.variation * self._pairs(1)).clamp(min=0)
        return torch.stack([
            sum(shifted(doses, self.body, self.spacing, shift + depth * at)
                for at in self.motion) / len(self.motion)
            for shift, depth in zip(self.draw(), depths)
        ])


def scenarios_for(
    masks: dict[str, torch.Tensor], spacing: float, sigma: float, breathing: Breathing | None,
    level: int = 0, **options,
) -> SetupShifts:
    """
    The setup shifts, with or without breathing: Breathing, or lung_4d's
    MeasuredBreathing. options are those of SetupShifts.
    """
    if breathing is None:
        return SetupShifts(coarsen(masks["Body"], level) > 0, spacing * 2**level, sigma, **options)
    return breathing.scenarios(masks, spacing, sigma, level, **options)


@dataclass
class LungPlan:
    case: Case  # its masks include the PTV and Ring
    beams: list[Beam]
    level: Level  # what was optimized. Its voxels are the body's
    weights: torch.Tensor  # [beamlet], beam after beam
    objective: float
    seconds: dict[str, float]

    def dose(self, weights: torch.Tensor | None = None) -> torch.Tensor:
        """Gy [z, y, x], 0 outside the body. By default for the optimized weights."""
        body = self.case.masks["Body"]
        dose = torch.zeros(body.shape, device=body.device)
        dose[body] = self.level.influence @ (self.weights if weights is None else weights) / GY
        return dose

    def equal_weights(self) -> torch.Tensor:
        """What the optimization starts with: they give the PTV the middle of its goal."""
        return torch.full_like(self.weights, EQUAL_WEIGHT)


def dose_matrix(
    case: Case, *, margin: float = 10.0, beams: int = 7, beamlet: float = 5.0, energy: int = 6,
    level: int = 0, **options,
) -> tuple[list[Beam], torch.Tensor]:
    """
    Adds the PTV and Ring to the case's masks. Returns the beams, and the dose of each
    beamlet in the body's voxels [voxel, beamlet], not yet scaled. margin is the PTV's,
    around the GTV, in mm. Each level doubles the size of the voxels and beamlets.
    options are those of beam_dose, here with fewer directions than its own defaults.
    """
    options = {"azimuths": 4, "cones": 12, **options}
    if "GTV" not in case.masks:
        raise ValueError(f"{case.name} has no GTV")
    volume, masks = case.density, case.masks
    h, body = volume.spacing[0], masks["Body"]
    masks["PTV"] = expand(masks["GTV"], margin, h) & body
    masks["Ring"] = expand(masks["PTV"], RING, h) & body & ~masks["PTV"]
    size = beamlet * 2**level
    fields = [
        Beam.covering(masks["PTV"], volume, 360 * n / beams, (size, size))
        for n in range(beams)
    ]
    if level:
        shift = (2**level - 1) / 2 * h
        volume = Volume(coarsen(volume.values, level), (h * 2**level,) * 3,
                        tuple(o + shift for o in volume.origin))
    voxels = (coarsen(body, level) > 0).flatten().nonzero()[:, 0]
    return fields, influence_matrix(volume, fields, Kernel.load(energy), voxels, **options)


def optimize_plan(
    case: Case, matrices: list[tuple[list[Beam], torch.Tensor]], goals: dict = GOALS,
    steps: int = 200, slope_variance: bool = False, entropy_weight: float = 0.0,
    start: float | torch.Tensor = EQUAL_WEIGHT, rate: float = 0.3, setup_sigma: float = 0.0,
    breathing: Breathing | None = None, worst: float = 1.0,
    limits: list[Limit] | None = None, wasserstein: bool = False,
) -> LungPlan:
    """
    matrices are what dose_matrix returns for level 0, 1 and so on. The optimization goes
    from the last to the first, for steps at each, with RtModel's blur for the level.
    It scales them, in place, for equal weights to give the middle of the PTV's goal.
    start can be predicted weights for the last of them: see weight_prediction.py.

    With setup_sigma, in mm, the PTV's goal is for the GTV, and the KL is averaged over
    random SetupShifts of the patient instead of adding a margin. With breathing, the dose
    in each is the average over that. The PTV still sets the beams, the Ring and the scale.

    With worst, only that part of the shifts counts, the worst for each goal. limits are in
    Gy, and one for the PTV is for what its goal is for. wasserstein uses that distance to
    the goals in place of the KL divergence.

    slope_variance (never on the coarsest of several levels) changes the histograms' blur with the weights, as RtModel does. Here that gives a worse PTV: the objective can then fall
    through the blur and not the dose. For LUNG1-003 at one resolution, D95 was 59.0 Gy with it and 60.4
    without, and D2 66.1 and 63.8, with similar doses to the organs.
    """
    points = goals["PTV"][1]
    uncertain = bool(setup_sigma or breathing)
    target = "GTV" if uncertain else "PTV"
    goals = {target if name == "PTV" else name: goal for name, goal in goals.items()}
    names = [name for name in goals if name in case.masks]
    limits = [
        replace(limit, name=target if limit.name == "PTV" else limit.name,
                dose=limit.dose * GY, weight=limit.weight / GY**2)
        for limit in limits or [] if limit.name in ("PTV", None) or limit.name in names
    ]
    middle = (points[0][0] + points[-1][0]) / 2 * GY
    levels, scenarios = [], []
    for number, (beams, influence) in enumerate(matrices):
        regions = objective_regions(case.masks, names, number, target)
        ptv = objective_regions(case.masks, ["PTV"], number)[0]
        if uncertain:
            scenarios.append(scenarios_for(case.masks, case.density.spacing[0], setup_sigma,
                                           breathing, number, seed=number))
        in_ptv = float(influence.sum(1) @ ptv / ptv.sum())
        influence *= middle / EQUAL_WEIGHT / in_ptv
        coarsest = number > 0 and number == len(matrices) - 1
        levels.append(Level.build(
            influence, regions,
            [Goal(n, goals[n][0], [(dose * GY, part) for dose, part in goals[n][1]], n == target)
             for n in names],
            len(beams), sigma=LEVEL_SIGMA[number], entropy_weight=entropy_weight,
            slope_variance=slope_variance and not coarsest,
        ))

    def finer(weights, number):
        return finer_weights(weights, matrices[number + 1][0], matrices[number][0])

    result = optimize(levels, steps, rate=rate, start=start, finer=finer,
                      scenarios=scenarios or None, worst=worst, limits=limits,
                      kind=Wasserstein if wasserstein else Objective)
    return LungPlan(
        case, matrices[0][0], levels[0], result.weights, result.objective,
        {"optimization": result.seconds},
    )


def make_plan(
    case: Case, goals: dict = GOALS, steps: int = 200, entropy_weight: float = 0.0,
    levels: int = 3, setup_sigma: float = 0.0,
    breathing: Breathing | None = None, worst: float = 1.0,
    limits: list[Limit] | None = None, wasserstein: bool = False, **options,
) -> LungPlan:
    """options are those of dose_matrix."""
    start = time.perf_counter()
    matrices = [dose_matrix(case, level=level, **options) for level in range(levels)]
    seconds = time.perf_counter() - start
    plan = optimize_plan(case, matrices, goals, steps, entropy_weight=entropy_weight,
                         setup_sigma=setup_sigma, breathing=breathing, worst=worst, limits=limits,
                         wasserstein=wasserstein)
    plan.seconds = {"dose matrix": seconds, **plan.seconds}
    return plan


def statistics(dose: torch.Tensor, masks: dict[str, torch.Tensor]) -> dict[str, dict[str, float]]:
    """
    Usual measures of a plan, in Gy and %. D95 is the least dose in the 95% of the
    volume that gets most, V20 the part that gets 20 Gy or more.
    """
    def highest(values, percent):
        return float(torch.quantile(values, 1 - percent / 100))

    def above(values, limit):
        return 100 * float((values >= limit).float().mean())

    out = {}
    ptv = masks["PTV"]
    for name in ("GTV", "PTV"):
        values = dose[masks[name]]
        out[name] = {"mean": float(values.mean()), "D98": highest(values, 98),
                     "D95": highest(values, 95), "D2": highest(values, 2),
                     "V95%": above(values, 0.95 * PRESCRIPTION)}
    covered = dose >= 0.95 * PRESCRIPTION
    out["PTV"]["conformity"] = float((covered & ptv).sum() ** 2 / (covered.sum() * ptv.sum()))
    if "Lungs" in masks:
        lung = dose[masks["Lungs"] & ~masks["GTV"]]
        out["Lungs - GTV"] = {"mean": float(lung.mean()), "V20": above(lung, 20),
                              "V5": above(lung, 5)}
    for name in ("Heart", "Esophagus", "SpinalCord"):
        if name in masks:
            values = dose[masks[name]]
            out[name] = {"mean": float(values.mean()), "max": float(values.max())}
    if "Heart" in out:
        out["Heart"]["V30"] = above(dose[masks["Heart"]], 30)
    outside = dose[masks["Body"] & ~ptv]
    out["Body - PTV"] = {"mean": float(outside.mean()), "max": float(outside.max())}
    return out


def setup_statistics(
    plan: LungPlan, sigma: float, breathing: Breathing | None = None, count: int = 100,
) -> dict[str, float]:
    """
    What the GTV gets when the patient is shifted, by sigma mm along each axis, and
    breathes: Gy, and % of the shifts. These are not the shifts that the plan was optimized with.
    """
    body, gtv = plan.case.masks["Body"], plan.case.masks["GTV"]
    scenarios = scenarios_for(plan.case.masks, plan.case.density.spacing[0], sigma, breathing,
                              count=count, seed=12345)
    doses = scenarios(plan.dose()[body][None])[:, 0, gtv[body]]
    d98 = torch.quantile(doses, 0.02, dim=1)
    return {"GTV D98, median": float(d98.median()),
            "GTV D98, 10th percentile": float(torch.quantile(d98, 0.1)),
            "GTV D98 above 95%": 100 * float((d98 >= 0.95 * PRESCRIPTION).float().mean())}


def figure(plan: LungPlan, path: Path) -> None:
    """The dose in three planes through the PTV's centre, and the dose-volume histograms."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    surface, ink, faint, grid = "#191919", "#efefef", "#9c9c9c", "#303030"
    colours = {"PTV": "#338ced", "Heart": "#e76624", "SpinalCord": "#00a888",
               "Esophagus": "#d28e05", "Lungs": "#e24d8b"}
    case, h = plan.case, plan.case.density.spacing[0]
    optimized, equal = plan.dose(), plan.dose(plan.equal_weights())
    dose = optimized.cpu().numpy()
    masks = {name: case.masks[name].cpu().numpy() for name in colours if name in case.masks}
    centre = [int(round(c.mean())) for c in np.nonzero(masks["PTV"])]
    style = {"figure.facecolor": surface, "axes.facecolor": surface, "savefig.facecolor": surface,
             "text.color": ink, "axes.labelcolor": faint, "xtick.color": faint,
             "ytick.color": faint, "axes.edgecolor": "#474747", "font.size": 10}
    with plt.rc_context(style):
        fig, axes = plt.subplots(2, 2, figsize=(13, 9.5), layout="constrained")
        views = [("Axial, from the feet", 0, False), ("Coronal, from the front", 1, True),
                 ("Sagittal, from the left", 2, True)]
        for ax, (title, axis, upright) in zip(axes.flat, views):
            def cut(volume):
                return np.take(volume, centre[axis], axis)
            origin = "lower" if upright else "upper"
            ax.imshow(cut(case.hu), cmap="gray", vmin=-1000, vmax=400, origin=origin)
            shown = cut(dose)
            image = ax.imshow(np.ma.masked_less(shown, 5), cmap="jet", vmin=0,
                              vmax=1.1 * PRESCRIPTION, alpha=0.45, origin=origin)
            for name, mask in masks.items():
                if cut(mask).any():
                    ax.contour(cut(mask), [0.5], colors=colours[name], linewidths=1.6)
            ax.contour(shown, [0.95 * PRESCRIPTION], colors="white", linewidths=1.2,
                       linestyles="dashed")
            ax.set_title(title, loc="left", color=ink)
            ax.set_xticks([])
            ax.set_yticks([])
        bar = fig.colorbar(image, ax=axes[0, 1], label="Dose (Gy), shown from 5", shrink=0.8)
        bar.solids.set_alpha(1)
        ax = axes[1, 1]
        at = np.linspace(0, 1.2 * PRESCRIPTION, 300)
        for name, mask in masks.items():
            for values, line in ((optimized, "-"), (equal, ":")):
                values = np.sort(values[case.masks[name]].cpu().numpy())
                part = 100 * (1 - np.searchsorted(values, at) / len(values))
                ax.plot(at, part, line, color=colours[name], linewidth=2 if line == "-" else 1.2)
        handles = [Line2D([], [], color=colours[name], linewidth=2, label=name) for name in masks]
        handles += [Line2D([], [], color=faint, linestyle=line, label=label)
                    for line, label in (("-", "optimized"), (":", "all beamlets equal"))]
        handles.append(Line2D([], [], color="white", linestyle="--",
                              label=f"{0.95 * PRESCRIPTION:.0f} Gy, in the planes"))
        ax.legend(handles=handles, frameon=False, labelcolor=ink, loc="upper right",
                  bbox_to_anchor=(0.86, 1))
        ax.set(xlabel="Dose (Gy)", ylabel="Volume that gets at least this dose (%)",
               xlim=(0, at[-1]), ylim=(0, 101))
        ax.set_title("Dose-volume histograms", loc="left", color=ink)
        ax.grid(color=grid, linewidth=0.7)
        ax.spines[["top", "right"]].set_visible(False)
        fig.suptitle(f"{case.name}: {len(plan.beams)} beams, {len(plan.weights):,} beamlets",
                     x=0.01, ha="left", color=ink, fontsize=14)
        fig.savefig(path, dpi=110)
        plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a 3D plan for a LUNG1 case.")
    parser.add_argument("case", type=Path, help="LUNG1-*.npz, as prepared by Morphome")
    parser.add_argument("folder", type=Path, help="where to write the plan")
    parser.add_argument("--device", default=default_device(), help="cuda, xpu, mps or cpu")
    parser.add_argument("--margin", type=float, default=10.0, help="from GTV to PTV, mm")
    parser.add_argument("--beams", type=int, default=7)
    parser.add_argument("--steps", type=int, default=200, help="at each level")
    parser.add_argument("--levels", type=int, default=3,
                        help="resolutions to optimize in turn, down to 3 mm voxels")
    parser.add_argument("--entropy", type=float, default=0.0, metavar="WEIGHT",
                        help="minimize KL - WEIGHT * entropy. See notes/entropy_weight_sweep.md")
    parser.add_argument("--setup-sigma", type=float, default=0.0, metavar="MM",
                        help="allow for setup errors of this standard deviation along each axis, "
                             "instead of for the PTV's margin")
    parser.add_argument("--breathing", type=float, default=0.0, metavar="MM",
                        help="allow for motion of the lungs and tumour by this much on average, "
                             "from breath out to breath in")
    args = parser.parse_args()
    breathing = Breathing(args.breathing) if args.breathing else None

    case = Case.load(args.case, args.device)
    plan = make_plan(case, margin=args.margin, beams=args.beams, steps=args.steps,
                     entropy_weight=args.entropy, levels=args.levels,
                     setup_sigma=args.setup_sigma, breathing=breathing)
    print(f"{case.name}: PTV {float(case.masks['PTV'].sum()) * math.prod(case.density.spacing) / 1e3:.0f}"
          f" cm3, {len(plan.weights)} beamlets, {len(plan.level.influence)} voxels")
    print(", ".join(f"{name} {value:.1f} s" for name, value in plan.seconds.items()))
    objective, dose = Objective(plan.level), plan.dose()
    before, after = (float(objective(objective.parameters(weights)))
                     for weights in (plan.equal_weights(), plan.weights))
    print(f"objective without shifts {before:.4g} with equal weights, {after:.4g} optimized")
    results = {"optimized": statistics(dose, case.masks),
               "equal weights": statistics(plan.dose(plan.equal_weights()), case.masks)}
    for name, values in results["optimized"].items():
        others = results["equal weights"][name]
        print(f"  {name:12s} " + ", ".join(
            f"{key} {value:.4g} ({others[key]:.4g})" for key, value in values.items()))
    print("  in Gy and %, with equal weights in brackets")
    if args.setup_sigma or breathing:
        results["setup shifts"] = setup_statistics(plan, args.setup_sigma, breathing)
        print(f"  shifted by {args.setup_sigma:g} mm, breathing {args.breathing:g} mm: " + ", ".join(
            f"{key} {value:.4g}" for key, value in results["setup shifts"].items()))

    args.folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.folder / "plan.npz", dose=dose.cpu().numpy().astype(np.float32),
        ptv=case.masks["PTV"].cpu().numpy(), weights=plan.weights.cpu().numpy(),
        beam=np.repeat(np.arange(len(plan.beams)), [len(b.beamlets) for b in plan.beams]),
        beamlets=np.concatenate([b.beamlets for b in plan.beams]),
        gantry=[b.gantry for b in plan.beams], isocentre=plan.beams[0].isocentre,
    )
    (args.folder / "plan.json").write_text(json.dumps(results, indent=2))
    figure(plan, args.folder / "plan.png")


if __name__ == "__main__":
    main()
