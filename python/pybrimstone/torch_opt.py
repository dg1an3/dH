"""
Plan optimization in PyTorch, on a GPU if there is one.

The same objective as RtModel's Prescription / KLDivTerm: the KL divergence
between each structure's Gaussian-blurred dose-volume histogram and its target.
It is cheaper than the C++ version because dose is only calculated for voxels in a
structure that has a prescription, as no others affect the objective.

It works from the arrays that the plan_export tool (src/RtModelSmokeTest) writes:

    plan_export plan.brim out/ --optimize
    python -m pybrimstone.torch_opt out/                # compare with C++
    python -m pybrimstone.torch_opt out/ --benchmark    # larger problems

With an entropy weight w it minimizes the free energy F = KL - w * H, as RtModel does
when BRIMSTONE_ENTROPY_WEIGHT is set. H is the separable form
(BRIMSTONE_ENTROPY_SEPARABLE=1): the sum of each beamlet's binary entropy, which is
highest at half of the maximum weight. H grows with the number of beamlets.

This is a prototype. It takes the same steps as DynamicCovarianceOptimizer::MinimizeAdam,
and the objective matches the C++ one to about 6 digits.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import numpy as np
import torch

EPS = 1e-5  # as in KLDivTerm.cpp
START_WEIGHT = 1e-3  # as in PlanOptimizer::GetInitStateVector
MAX_WEIGHT = 0.2  # as in SigmoidParams.h
BIN_MIN = -0.8  # what CHistogram::SetBinning makes of its default variance
# blur of the histograms at each pyramid level, finest first, as in PlanOptimizer.cpp.
# Dose is in units of 100 Gy
LEVEL_SIGMA = [0.2 / 8.0, 0.2 / 3.2, 0.2 / 1.3, 0.2 / 0.5]

Scenarios = Callable[[torch.Tensor], torch.Tensor]  # see Objective


@dataclass
class Level:
    """One pyramid level of a plan, as written by plan_export."""

    beams: int
    names: list[str]
    term_weights: torch.Tensor  # [term]
    influence: torch.Tensor  # [voxel, beamlet]
    regions: torch.Tensor  # [term, voxel]
    target: torch.Tensor  # [term, bin]
    kernel_min: torch.Tensor
    kernel_max: torch.Tensor
    adaptive_var: torch.Tensor  # [beamlet]
    bin_min: float
    bin_width: float
    var_min: float
    var_max: float
    slope_variance: bool
    input_scale: float
    max_weight: float
    cpp_gradient_ms: float  # what the C++ objective and gradient took
    entropy_weight: float = 0.0
    goals: "list[Goal] | None" = None  # only Wasserstein needs them, as it has no histogram

    @classmethod
    def load(cls, folder: Path, device="cpu", dtype=torch.float32) -> "Level":
        folder = Path(folder)
        meta = json.loads((folder / "level.json").read_text(encoding="utf-8", errors="replace"))

        entropy_weight = meta.get("entropy_weight", 0.0)
        if entropy_weight and not meta["entropy_separable"]:
            raise ValueError("the softmax entropy is not supported: export the plan with "
                             "BRIMSTONE_ENTROPY_SEPARABLE=1")

        def array(name):
            return torch.from_numpy(np.load(folder / f"{name}.npy")).to(device=device, dtype=dtype)

        return cls(
            beams=meta["beams"],
            names=meta["names"],
            term_weights=torch.tensor(meta["weights"], device=device, dtype=dtype),
            **{
                name: array(name)
                for name in (
                    "influence", "regions", "target", "kernel_min", "kernel_max", "adaptive_var",
                )
            },
            **{
                name: meta[name]
                for name in (
                    "bin_min", "bin_width", "var_min", "var_max",
                    "slope_variance", "input_scale", "max_weight", "cpp_gradient_ms",
                )
            },
            entropy_weight=entropy_weight,
        )

    @classmethod
    def build(
        cls, influence: torch.Tensor, regions: torch.Tensor, goals: "list[Goal]", beams: int,
        max_weight: float = MAX_WEIGHT, sigma: float = LEVEL_SIGMA[0], bin_width: float = 0.01,
        slope_variance: bool = True, input_scale: float = 0.5, entropy_weight: float = 0.0,
    ) -> "Level":
        """
        A level from a dose matrix [voxel, beamlet], with the settings that RtModel uses.
        regions [goal, voxel] says how much of each voxel counts for each goal. sigma is
        that of the histogram's blur, in units of dose.
        """
        device, dtype = influence.device, influence.dtype
        var_min, var_max = 0.25 * sigma**2, 1.5 * sigma**2
        kernels = [_gaussian(var, var_max, bin_width) for var in (var_min, var_max)]
        targets = [goal.target(BIN_MIN, bin_width, kernels) for goal in goals]
        size = max(map(len, targets))

        def array(values):
            return torch.as_tensor(values, device=device, dtype=dtype)

        return cls(
            beams=beams,
            names=[goal.name for goal in goals],
            term_weights=array([goal.weight for goal in goals]),
            influence=influence,
            regions=regions.to(device=device, dtype=dtype),
            target=array(np.stack([np.pad(t, (0, size - len(t))) for t in targets])),
            kernel_min=array(kernels[0]),
            kernel_max=array(kernels[1]),
            adaptive_var=torch.full((influence.shape[1],), var_max, device=device, dtype=dtype),
            bin_min=BIN_MIN, bin_width=bin_width, var_min=var_min, var_max=var_max,
            slope_variance=slope_variance, input_scale=input_scale, max_weight=max_weight,
            cpp_gradient_ms=math.nan, entropy_weight=entropy_weight, goals=goals,
        )

    @property
    def beamlets(self) -> int:
        return self.influence.shape[1]


def _gaussian(var: float, var_max: float, bin_width: float) -> np.ndarray:
    """A histogram kernel, as CHistogram::SetGBinVar makes it: var_max sets its length."""
    reach = math.ceil(8 * math.sqrt(var_max) / bin_width)
    x = np.arange(-reach, reach + 1) * bin_width
    return bin_width / math.sqrt(2 * math.pi * var) * np.exp(-(x**2) / (2 * var))


@dataclass
class Goal:
    """
    The dose-volume histogram that a structure should have, as points (dose, part of
    the volume that gets at least that), from (lowest, 1) to (highest, 0).
    """

    name: str
    weight: float
    points: list[tuple[float, float]]
    minimum: bool = False  # less than the lowest dose is wrong as well: for Wasserstein

    def target(self, bin_min: float, bin_width: float, kernels: list[np.ndarray]) -> np.ndarray:
        """The blurred histogram, as in KLDivTerm::GetTargetGBins."""
        doses, volumes = np.array(self.points, dtype=float).T
        if (np.diff(doses) <= 0).any() or (np.diff(volumes) > 0).any():
            raise ValueError(f"{self.name}: doses must increase, and volumes not")
        if volumes[0] != 1 or volumes[-1] != 0:
            raise ValueError(f"{self.name}: volumes must go from 1 to 0")
        at = np.floor((doses - bin_min) / bin_width + 0.5).astype(int)
        bins = np.zeros(at[-1] + 1)
        for n in range(len(at) - 1):
            bins[at[n] : at[n + 1] + 1] = (volumes[n] - volumes[n + 1]) / (doses[n + 1] - doses[n])
        blurred = sum(np.convolve(bins, kernel) for kernel in kernels)
        return blurred / blurred.sum()


@dataclass
class Limit:
    """
    A dose that a structure should not go beyond, in the units of the dose. What counts is
    the part of its voxels that are the most beyond it: 2%, as for D98 and D2. The penalty is
    weight for each unit beyond, squared.
    """

    name: str | None  # one of the level's goals, or None for all voxels
    dose: float
    weight: float
    minimum: bool = False  # the least dose, and not the most
    part: float = 0.02

    def penalty(self, dose: torch.Tensor, region: torch.Tensor) -> torch.Tensor:
        inside = dose[region > 0.5]
        if len(inside) == 0:  # it can fall between coarse voxels
            return dose.new_zeros(())
        beyond = (self.dose - inside if self.minimum else inside - self.dose).clamp(min=0)
        worst = beyond.topk(max(1, math.ceil(self.part * len(inside)))).values
        return self.weight * worst.square().mean()


class Objective:
    """
    The objective of one level, as a function of the optimizer's parameters: the KL
    divergence, less the entropy if that has a weight.

    scenarios turns the dose [part, voxel] into that of each of a number of scenarios
    [scenario, part, voxel], all as likely. The KL divergence is then their average, and
    not that of the average histogram. It can draw others each time.

    worst is the part of the scenarios that counts, 1 for all: for each goal and limit, the
    average is over the ones that are worst for it. limits are added to the KL divergence.
    """

    def __init__(self, level: Level, scenarios: "Scenarios | None" = None, worst: float = 1.0,
                 limits: "list[Limit] | None" = None):
        if not 0 < worst <= 1:
            raise ValueError("worst is a part of the scenarios: more than 0, and at most 1")
        self.level = level
        self.scenarios, self.worst = scenarios, worst
        everywhere = torch.ones_like(level.regions[0])
        self.limits = [
            (limit, everywhere if limit.name is None
             else level.regions[level.names.index(limit.name)])
            for limit in limits or []
        ]
        # enough bins for the highest dose that the beamlets can deliver
        highest = max(float(part.clamp(min=0).sum(1).max())  # not all at once, for the memory
                      for part in level.influence.split(20000)) * level.max_weight
        self.bins = math.ceil((highest - level.bin_min) / level.bin_width) + 2
        full = self.bins + len(level.kernel_max) - 1
        self.target = torch.nn.functional.pad(
            level.target, (0, max(0, full - level.target.shape[1]))
        )
        self.region_sums = level.regions.sum(1)

    def weights(self, x: torch.Tensor) -> torch.Tensor:
        """Beamlet weights, from the unbounded parameters."""
        return self.level.max_weight * torch.sigmoid(self.level.input_scale * x)

    def parameters(self, weights: torch.Tensor) -> torch.Tensor:
        """The inverse of weights()."""
        fraction = (weights / self.level.max_weight).clamp(1e-6, 1 - 1e-6)
        return torch.logit(fraction) / self.level.input_scale

    def _max_var_fraction(self, x: torch.Tensor) -> torch.Tensor:
        # how much of each beamlet's dose is blurred with the larger variance
        level = self.level
        var = level.adaptive_var
        if level.slope_variance:
            q = torch.sigmoid(level.input_scale * x)
            var = var * (4 * q * (1 - q)) ** 2 * (2 * q) ** 2
        var = var.clamp(level.var_min, level.var_max)
        return (var - level.var_min) / (level.var_max - level.var_min)

    def _blur(self, bins: torch.Tensor, kernel: torch.Tensor) -> torch.Tensor:
        # the kernels are symmetric, so correlation is the same as convolution
        blurred = torch.nn.functional.conv1d(
            bins[:, None], kernel[None, None], padding=len(kernel) - 1
        )
        return blurred[:, 0]

    def histograms(self, x: torch.Tensor) -> torch.Tensor:
        """Each term's blurred, normalized dose histogram [term, bin], without scenarios."""
        return self._histograms(self._doses(x))

    def _doses(self, x: torch.Tensor) -> torch.Tensor:
        """Total dose, and the part of it that has the larger variance: [2, voxel]."""
        weights = self.weights(x)
        parts = torch.stack([weights, weights * self._max_var_fraction(x)], 1)
        return (self.level.influence @ parts).T

    def _histograms(self, doses: torch.Tensor) -> torch.Tensor:
        level = self.level
        dose, dose_max = doses
        voxel_max = dose_max / dose.clamp(min=1e-8)

        # share each voxel between the two nearest bins
        position = (dose - level.bin_min) / level.bin_width
        low = position.detach().floor()
        high_part = position - low
        low = low.long().clamp(0, self.bins - 2)

        def fill(voxel_weights):
            shares = level.regions * voxel_weights
            bins = torch.zeros(len(level.names), self.bins, device=dose.device, dtype=dose.dtype)
            bins = bins.index_add(1, low, shares * (1 - high_part))
            return bins.index_add(1, low + 1, shares * high_part)

        blurred = self._blur(fill(voxel_max), level.kernel_max) + self._blur(
            fill(1 - voxel_max), level.kernel_min
        )
        return blurred / self.region_sums.clamp(min=1e-12)[:, None]

    def entropy(self, x: torch.Tensor) -> torch.Tensor:
        """The sum of the beamlets' binary entropies, at most ln 2 each."""
        x = self.level.input_scale * x
        # -ln q and -ln(1 - q), which stay finite where q rounds to 0 or 1
        surprise, other = torch.nn.functional.softplus(-x), torch.nn.functional.softplus(x)
        q = torch.sigmoid(x)
        return (q * surprise + (1 - q) * other).sum()

    def __call__(self, x: torch.Tensor) -> torch.Tensor:
        value = self.kl(x)
        if self.level.entropy_weight:
            value = value - self.level.entropy_weight * self.entropy(x)
        return value

    def kl(self, x: torch.Tensor) -> torch.Tensor:
        """The weighted sum of the goals' KL divergences, and the limits' penalties."""
        doses = self._doses(x)
        if self.scenarios is None:
            return self._terms(doses).sum()
        terms = torch.stack([self._terms(d) for d in self.scenarios(doses)])
        if self.worst < 1:
            terms = terms.topk(max(1, round(self.worst * len(terms))), dim=0).values
        return terms.mean(0).sum()

    def _terms(self, doses: torch.Tensor) -> torch.Tensor:
        """Each goal's weighted KL divergence, and then each limit's penalty."""
        return torch.cat([self._goals(doses), *(limit.penalty(doses[0], region)[None]
                                for limit, region in self.limits)])

    def _goals(self, doses: torch.Tensor) -> torch.Tensor:
        return self._kl(self._histograms(doses))

    def _kl(self, calc: torch.Tensor) -> torch.Tensor:
        target = self.target[:, : calc.shape[1]]
        kl = (calc * torch.log(calc / (target + EPS) + EPS)).sum(1)
        return kl * self.level.term_weights * self.level.bin_width

    def value_and_gradient(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        x = x.detach().requires_grad_(True)
        value = self(x)
        (gradient,) = torch.autograd.grad(value, x)
        return value.detach(), gradient


class Wasserstein(Objective):
    """
    As Objective, with the squared 2-Wasserstein distance to each goal in place of the KL
    divergence, and only for dose on the wrong side. The voxels are put in order of dose, and
    each is compared with the goal's dose for the same part of the volume: what is above it
    counts, by its square. With Goal.minimum the order does not matter, and dose is wrong if
    it is less than the goal's lowest or more than its highest.

    Unlike the KL divergence, it grows with how wrong a dose is, and an organ with less dose
    than its goal costs nothing. There is no blur.
    """

    def __init__(self, level: Level, *args, **options):
        super().__init__(level, *args, **options)
        if level.goals is None:
            raise ValueError("the level has no goals: make it with Level.build")
        self.parts = []
        for region, goal in zip(level.regions, level.goals):
            voxels = region.nonzero()[:, 0]
            # from the highest dose, which no volume gets, to the lowest
            points = torch.tensor(goal.points[::-1], dtype=region.dtype, device=region.device)
            self.parts.append((voxels, region[voxels], *points.T, goal.minimum))

    def _goals(self, doses: torch.Tensor) -> torch.Tensor:
        return self.level.term_weights * torch.stack([
            self._distance(doses[0][voxels], share, goal, volume, minimum)
            for voxels, share, goal, volume, minimum in self.parts
        ])

    @staticmethod
    def _distance(dose, share, goal, volume, minimum) -> torch.Tensor:
        if len(dose) == 0:  # a structure can be between coarse voxels
            return dose.new_zeros(())
        if minimum:
            wrong = (dose - goal[0]).clamp(min=0) + (goal[-1] - dose).clamp(min=0)
        else:
            dose, order = dose.sort(descending=True)
            share = share[order]
            # the part of the volume that gets more than the middle of each voxel
            part = (share.cumsum(0) - share / 2) / share.sum()
            high = torch.searchsorted(volume.contiguous(), part).clamp(1, len(volume) - 1)
            slope = (goal[high] - goal[high - 1]) / (volume[high] - volume[high - 1]).clamp(min=1e-9)
            wrong = (dose - goal[high - 1] - slope * (part - volume[high - 1])).clamp(min=0)
        return (share * wrong.square()).sum() / share.sum()


def to_finer_level(weights: torch.Tensor, beams: int, beamlets: int) -> torch.Tensor:
    """
    Beamlet weights for the next finer level, by linear interpolation.
    Matches PlanPyramid::InvFiltIntensityMap: both have a beamlet at the centre,
    the finer at half the spacing, and weights outside the coarser are zero.
    """
    coarse = torch.nn.functional.pad(weights.reshape(beams, -1), (1, 1))
    coarse_centre = coarse.shape[1] // 2
    count = beamlets // beams
    shift = torch.arange(count, device=weights.device) - count // 2
    low = torch.div(shift, 2, rounding_mode="floor") + coarse_centre
    high = torch.div(shift + 1, 2, rounding_mode="floor") + coarse_centre
    return (0.5 * (coarse[:, low] + coarse[:, high])).reshape(-1)


@dataclass
class Result:
    weights: torch.Tensor  # finest-level beamlet weights
    objective: float
    evaluations: int
    seconds: float


def optimize(
    levels: list[Level], steps: int = 200, rate: float = 0.3,
    start: float | torch.Tensor = START_WEIGHT,
    finer: Callable[[torch.Tensor, int], torch.Tensor] | None = None,
    scenarios: list[Scenarios] | None = None, worst: float = 1.0,
    limits: list[Limit] | None = None, kind: type[Objective] = Objective,
) -> Result:
    """
    Optimizes coarse to fine. levels[0] is the finest. start is each beamlet's weight
    at first, by default as in PlanOptimizer, or those of the coarsest level's beamlets. finer(weights, number) turns the weights of
    the level before levels[number] into its own. By default each beam has a single row of
    beamlets, as in RtModel. scenarios has those of each level, and worst and limits are the
    same for all: see Objective. kind can be Wasserstein.

    Uses Adam because it needs one gradient per step and no line search. The
    histogram's slope jumps as voxels move between bins, which stopped L-BFGS's
    line search early.
    """
    device = levels[-1].influence.device
    synchronize(device)
    began = time.perf_counter()
    evaluations = 0
    first = levels[-1].influence
    if isinstance(start, torch.Tensor):
        if start.shape != (first.shape[1],):
            raise ValueError(f"{len(start)} weights to start from, for {first.shape[1]} beamlets")
        # where the sigmoid is flat, a beamlet would hardly change any more
        weights = start.to(first).clamp(0.01 * MAX_WEIGHT, 0.99 * MAX_WEIGHT)
    else:
        weights = torch.full((first.shape[1],), start, device=device, dtype=first.dtype)

    for number in reversed(range(len(levels))):
        level = levels[number]
        if number < len(levels) - 1:
            if finer is None:
                weights = to_finer_level(weights, level.beams, level.beamlets)
            else:
                weights = finer(weights, number)
        # structures can fall between the voxels of the coarsest level
        if len(level.influence) == 0:
            continue
        objective = kind(level, scenarios and scenarios[number], worst, limits)
        x = objective.parameters(weights)
        optimizer = torch.optim.Adam([x], lr=rate)
        schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps)
        for _ in range(steps):
            _, x.grad = objective.value_and_gradient(x)
            optimizer.step()
            schedule.step()
        evaluations += steps
        weights = objective.weights(x)

    synchronize(device)
    seconds = time.perf_counter() - began
    final = kind(levels[0], scenarios and scenarios[0], worst, limits)
    return Result(weights, float(final(final.parameters(weights))), evaluations, seconds)


def synchronize(device: torch.device) -> None:
    """Waits for the device, so that timings include all of the work."""
    if device.type in ("cuda", "mps", "xpu"):
        getattr(torch, device.type).synchronize()


def enlarge(level: Level, beamlets: int, voxels: int) -> Level:
    """A larger problem of the same kind, by repeating the plan. For timing only."""
    across = math.ceil(beamlets / level.beamlets)
    down = math.ceil(voxels / level.influence.shape[0])
    return replace(
        level,
        influence=level.influence.repeat(down, across) / across,
        regions=level.regions.repeat(1, down),
        adaptive_var=level.adaptive_var.repeat(across),
        beams=level.beams * across,
    )


def time_gradient(level: Level, repeats: int = 10) -> float:
    """Milliseconds for one evaluation of the objective and its gradient."""
    objective = Objective(level)
    x = torch.full((level.beamlets,), -3.0, device=level.influence.device,
                   dtype=level.influence.dtype)
    times = []
    for _ in range(repeats + 2):  # the first ones include start-up costs
        synchronize(x.device)
        start = time.perf_counter()
        objective.value_and_gradient(x)
        synchronize(x.device)
        times.append(time.perf_counter() - start)
    return 1e3 * float(np.median(times[2:]))


def default_device() -> str:
    if torch.cuda.is_available():
        return "cuda"
    if hasattr(torch, "xpu") and torch.xpu.is_available():
        return "xpu"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def main() -> None:
    parser = argparse.ArgumentParser(description="Optimize an exported plan with PyTorch.")
    parser.add_argument("folder", type=Path, help="folder written by plan_export")
    parser.add_argument("--device", default=default_device(), help="cuda, xpu, mps or cpu")
    parser.add_argument("--double", action="store_true", help="use 64 bits (not on mps)")
    parser.add_argument("--steps", type=int, default=200, help="per level")
    parser.add_argument("--benchmark", action="store_true", help="time larger problems instead")
    args = parser.parse_args()

    device = torch.device(args.device)
    dtype = torch.float64 if args.double else torch.float32
    folders = sorted(args.folder.glob("level[0-9]"))
    if not folders:
        parser.error(f"{args.folder} has no level folders: was it written by plan_export?")
    levels = [Level.load(folder, device, dtype) for folder in folders]
    print(f"torch {torch.__version__}, {device}, {dtype}")

    if args.benchmark:
        print("beamlets  voxels  ms per objective + gradient")
        voxels = levels[0].influence.shape[0]
        for beamlets, count in ((1, 1), (1, 20_000), (2_000, 20_000), (10_000, 50_000)):
            level = enlarge(levels[0], beamlets, max(count, voxels))
            print(f"{level.beamlets:8d}  {level.influence.shape[0]:6d}  "
                  f"{time_gradient(level):.2f}", flush=True)
        return

    for folder, level in zip(folders, levels):
        if len(level.influence) == 0:
            print(f"{folder.name}: no voxels in the structures")
            continue
        reference = {k: torch.from_numpy(np.load(folder / f"ref_{k}.npy")).to(device, dtype)
                     for k in ("x", "f", "grad")}
        for x, f, cpp_gradient in zip(*(reference[k] for k in ("x", "f", "grad"))):
            value, gradient = Objective(level).value_and_gradient(x)
            cosine = torch.nn.functional.cosine_similarity(gradient, cpp_gradient, dim=0)
            print(f"{folder.name}: objective {float(value):.6g}, C++ {float(f):.6g}; "
                  f"gradient cosine {float(cosine):.4f}, "
                  f"length ratio {float(gradient.norm() / cpp_gradient.norm()):.4f}")
        print(f"  ms per gradient: {time_gradient(level):.2f}, "
              f"C++ {level.cpp_gradient_ms:.0f}")

    result = optimize(levels, args.steps)
    print(f"PyTorch: {result.seconds:.2f} s, {result.evaluations} evaluations, "
          f"objective {result.objective:.6g}")
    np.save(args.folder / "torch_weights.npy", result.weights.cpu().numpy())

    if (args.folder / "cpp_weights.npy").exists():
        cpp = json.loads((args.folder / "cpp_result.json").read_text())
        weights = torch.from_numpy(np.load(args.folder / "cpp_weights.npy")).to(device, dtype)
        # evaluated here for both, so that the adaptive variance is the same
        objective = Objective(levels[0])
        value = float(objective(objective.parameters(weights)))
        print(f"C++:     {cpp['seconds']:.2f} s, {cpp['iterations']} iterations, "
              f"objective {value:.6g}")
        for name, region in zip(levels[0].names, levels[0].regions):
            means = [float((region * (levels[0].influence @ w)).sum() / region.sum())
                     for w in (result.weights, weights)]
            print(f"  mean dose, {name}: PyTorch {means[0]:.4f}, C++ {means[1]:.4f}")


if __name__ == "__main__":
    main()
