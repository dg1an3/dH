"""
A 3D plan for a LUNG1 (NSCLC-Radiomics) case, on one resolution.

    python -m pybrimstone.lung_plan LUNG1-003.npz out/

It reads the cases that Morphome prepares: a CT and structures on a 3 mm grid of
224 x 160 x 96 voxels. The PTV is the tumour (GTV) and a margin, the beams are evenly
spaced around the patient, the dose is torch_dose's and the objective torch_opt's.
It writes the plan (plan.npz), its dose statistics (plan.json) and a figure (plan.png).

It is for research: the goals are typical of 60 Gy in 30 fractions, but nobody has
checked them, and the dose is not a clinical calculation. See torch_dose.py. The CT has
no couch, and is cut off at the ends of the grid.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from .torch_dose import Beam, Kernel, Volume, influence_matrix
from .torch_opt import MAX_WEIGHT, Goal, Level, Objective, default_device, optimize

LABELS = ["Esophagus", "Heart", "Lung_L", "Lung_R", "Lungs", "SpinalCord", "GTV"]  # by bit
GY = 0.01  # the objective's unit of dose is 100 Gy, as in RtModel
PRESCRIPTION = 60.0  # Gy, the least that the PTV should get
EQUAL_WEIGHT = MAX_WEIGHT / 4  # the start: beamlets can get 4 times stronger
RING = 20.0  # mm around the PTV

# The goals (dose in Gy, part of the volume that gets it). The objective pulls the
# histogram towards these from both sides: an organ that gets less than its goal adds to
# it as well, so they start steeply, for most of the volume to get little. Without the
# Ring, a hot spot next to the PTV would be too small a part of the body to matter.
GOALS = {
    "PTV": (2.5, [(60, 1), (64, 0)]),
    "SpinalCord": (0.5, [(0, 1), (5, 0.5), (40, 0)]),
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


def objective_regions(masks: dict[str, torch.Tensor], names: list[str]) -> torch.Tensor:
    """
    The voxels that count for each goal: [goal, voxel], of the body's voxels. Where
    another structure overlaps the PTV, only the PTV's goal counts.
    """
    ptv = masks["PTV"]
    return torch.stack([
        (masks[name] if name == "PTV" else masks[name] & ~ptv)[masks["Body"]] for name in names
    ])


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
    **options,
) -> tuple[list[Beam], torch.Tensor]:
    """
    Adds the PTV and Ring to the case's masks. Returns the beams, and the dose of each
    beamlet in the body's voxels [voxel, beamlet], not yet scaled. margin is the PTV's,
    around the GTV, in mm. options are those of beam_dose.
    """
    if "GTV" not in case.masks:
        raise ValueError(f"{case.name} has no GTV")
    volume, masks = case.density, case.masks
    h, body = volume.spacing[0], masks["Body"]
    masks["PTV"] = expand(masks["GTV"], margin, h) & body
    masks["Ring"] = expand(masks["PTV"], RING, h) & body & ~masks["PTV"]
    fields = [
        Beam.covering(masks["PTV"], volume, 360 * n / beams, (beamlet, beamlet))
        for n in range(beams)
    ]
    voxels = body.flatten().nonzero()[:, 0]
    return fields, influence_matrix(volume, fields, Kernel.load(energy), voxels, **options)


def optimize_plan(
    case: Case, beams: list[Beam], influence: torch.Tensor, goals: dict = GOALS, steps: int = 200,
    slope_variance: bool = False, entropy_weight: float = 0.0,
) -> LungPlan:
    """
    Scales influence, in place, for equal weights to give the middle of the PTV's goal.

    slope_variance changes the histograms' blur with the weights, as RtModel does on all
    but its coarsest level. Here that gives a worse PTV: the objective can then fall
    through the blur and not the dose. For LUNG1-003, D95 is 59.0 Gy with it and 60.4
    without, and D2 is 66.1 and 63.8, with similar doses to the organs.
    """
    names = [name for name in goals if name in case.masks]
    regions = objective_regions(case.masks, names)
    points = goals["PTV"][1]
    middle = (points[0][0] + points[-1][0]) / 2 * GY
    in_ptv = influence.sum(1)[regions[names.index("PTV")]].mean()
    influence *= middle / EQUAL_WEIGHT / float(in_ptv)
    level = Level.build(
        influence, regions,
        [Goal(n, goals[n][0], [(dose * GY, part) for dose, part in goals[n][1]]) for n in names],
        len(beams), slope_variance=slope_variance, entropy_weight=entropy_weight,
    )
    result = optimize([level], steps, start=EQUAL_WEIGHT)
    return LungPlan(
        case, beams, level, result.weights, result.objective, {"optimization": result.seconds}
    )


def make_plan(
    case: Case, goals: dict = GOALS, steps: int = 200, entropy_weight: float = 0.0, **options
) -> LungPlan:
    """options are those of dose_matrix."""
    start = time.perf_counter()
    beams, influence = dose_matrix(case, **options)
    seconds = time.perf_counter() - start
    plan = optimize_plan(case, beams, influence, goals, steps, entropy_weight=entropy_weight)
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
    parser.add_argument("--steps", type=int, default=200)
    parser.add_argument("--entropy", type=float, default=0.0, metavar="WEIGHT",
                        help="minimize KL - WEIGHT * entropy. See notes/entropy_weight_sweep.md")
    args = parser.parse_args()

    case = Case.load(args.case, args.device)
    plan = make_plan(case, margin=args.margin, beams=args.beams, steps=args.steps,
                     entropy_weight=args.entropy)
    print(f"{case.name}: PTV {float(case.masks['PTV'].sum()) * math.prod(case.density.spacing) / 1e3:.0f}"
          f" cm3, {len(plan.weights)} beamlets, {len(plan.level.influence)} voxels")
    print(", ".join(f"{name} {value:.1f} s" for name, value in plan.seconds.items()))
    objective, dose = Objective(plan.level), plan.dose()
    before = objective(objective.parameters(plan.equal_weights()))
    print(f"objective {float(before):.4g} with equal weights, {plan.objective:.4g} optimized")
    results = {"optimized": statistics(dose, case.masks),
               "equal weights": statistics(plan.dose(plan.equal_weights()), case.masks)}
    for name, values in results["optimized"].items():
        others = results["equal weights"][name]
        print(f"  {name:12s} " + ", ".join(
            f"{key} {value:.4g} ({others[key]:.4g})" for key, value in values.items()))
    print("  in Gy and %, with equal weights in brackets")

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
