"""
Predicts beamlet weights for the optimizer to start from, which then needs few steps.

    python -m pybrimstone.weight_prediction train data.npz LIBRARY MODELS
    python -m pybrimstone.weight_prediction plan CASE MODELS FOLDER

data.npz and MODELS are those of dose_prediction.py. The network sees, for each beamlet, what its
ray goes through: the anatomy, and the dose that dose_prediction.py expects. The weights are
not a plan by themselves: without any steps some miss the tumour. See notes/warm_start.md.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .dose_prediction import (
    CHANNELS, FOLDS, OPTIONAL, ORGANS, SPACING, DoseNet, case_inputs, folds, from_centre)
from .dose_prediction import predict as predict_dose
from .lung_plan import GOALS, PRESCRIPTION, Case, LungPlan, dose_matrix, figure, optimize_plan
from .plan_library import Recipe, moved_statistics
from .torch_dose import Beam
from .torch_opt import MAX_WEIGHT, default_device

WIDTH = 40  # beamlets across a beam's map
DEPTHS = 16  # parts of each ray, of 24 mm, with the isocentre in the middle
INPUTS = (len(CHANNELS) + 1) * DEPTHS + len(OPTIONAL) + 1


def beams_eye_view(
    values: torch.Tensor, isocentre: np.ndarray, gantry: np.ndarray, size: float,
    source_distance: float = 1000.0,
) -> torch.Tensor:
    """values [channel, z, y, x] along each beamlet's ray: [beam, channel * DEPTHS, u, v]."""
    extent = values.new_tensor([n * SPACING / 2 for n in reversed(values.shape[1:])])
    w = (torch.arange(4 * DEPTHS, device=values.device) - 2 * DEPTHS + 0.5) * SPACING
    across = (torch.arange(WIDTH, device=values.device) - WIDTH // 2) * size
    w, u, v = torch.meshgrid(w, across, across, indexing="ij")
    scale = (source_distance + w) / source_distance
    local = torch.stack([w, u * scale, v * scale], -1)
    centre, views = values.new_tensor(np.asarray(isocentre, dtype=float)), []
    for angle in gantry:
        s, c = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        points = local @ values.new_tensor([[-s, c, 0], [c, s, 0], [0, 0, 1]]) + centre
        seen = F.grid_sample(values[None], (points / extent)[None], align_corners=False)[0]
        views.append(seen.unflatten(1, (DEPTHS, 4)).mean(2).flatten(0, 1))
    return torch.stack(views)


def places(beamlets: np.ndarray, size: float) -> np.ndarray:
    """Where beamlets are in a beam's map. Those of very wide beams share the ones at its edge."""
    return (np.round(beamlets / size).astype(int) + WIDTH // 2).clip(0, WIDTH - 1)


def maps(beam: np.ndarray, beamlets: np.ndarray, size: float, values=1.0, beams: int = 7):
    """One value for each beamlet as maps [beam, u, v], 0 where there is none."""
    out = np.zeros((beams, WIDTH, WIDTH), np.float32)
    u, v = places(beamlets, size).T
    out[beam, u, v] = values
    return torch.from_numpy(out)


def weight_input(
    inputs: torch.Tensor, known: torch.Tensor, dose_net: DoseNet, isocentre: np.ndarray,
    gantry: np.ndarray, aperture: torch.Tensor, size: float,
) -> torch.Tensor:
    """What the network sees [beam, INPUTS, u, v], for a case's input to the dose_net."""
    dose = predict_dose(dose_net, inputs[None], known[None]) / PRESCRIPTION
    seen = beams_eye_view(torch.cat([inputs.float(), dose]), isocentre, gantry, size)
    told = known[[ORGANS.index(name) for name in OPTIONAL]].float()
    told = told[None, :, None, None].expand(len(seen), -1, WIDTH, WIDTH)
    return torch.cat([seen, told, aperture[:, None].to(seen)], 1)


def _layer(before: int, after: int, dilation: int = 1) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(before, after, 3, padding=dilation, dilation=dilation),
                         nn.GroupNorm(8, after), nn.SiLU())


class WeightNet(nn.Module):
    """Weights [case, beam, u, v], of 1 at most, from [case, beam, INPUTS, u, v]. Each beam is told
    about the mean of all."""

    def __init__(self, width: int = 96):
        super().__init__()
        self.first = _layer(INPUTS, width)
        self.blocks = nn.ModuleList([
            nn.Sequential(_layer(width, width, dilation), _layer(width, width))
            for dilation in (1, 2, 4, 1)])
        self.mix = nn.ModuleList([nn.Conv2d(2 * width, width, 1) for _ in self.blocks])
        self.out = nn.Conv2d(width, 1, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        shape = x.shape[:2]
        x = self.first(x.flatten(0, 1))
        for block, mix in zip(self.blocks, self.mix):
            mean = x.unflatten(0, shape).mean((1, 3, 4), keepdim=True)
            mean = mean.expand(-1, shape[1], -1, *x.shape[2:]).flatten(0, 1)
            x = x + block(F.silu(mix(torch.cat([x, mean], 1))))
        return self.out(x).unflatten(0, shape)[:, :, 0]


def mirror(maps: torch.Tensor) -> torch.Tensor:
    """The maps [case, beam, ..., u, v] of the patient with left and right swapped."""
    beams = [-n % maps.shape[1] for n in range(maps.shape[1])]
    return maps[:, beams].flip(-2).roll(1, -2)


@torch.no_grad()
def predict(net: WeightNet, x: torch.Tensor) -> torch.Tensor:
    """The optimizer's weights [beam, u, v], from weight_input's."""
    x = x[None]
    return ((net(x) + mirror(net(mirror(x)))) / 2)[0].clamp(0, 1) * MAX_WEIGHT


def train(
    inputs: torch.Tensor, weights: torch.Tensor, aperture: torch.Tensor, epochs: int = 60,
    batch: int = 8, **options,
) -> WeightNet:
    """inputs are weight_input's for each case, and weights and aperture maps [case, beam, u, v]."""
    torch.manual_seed(0)
    order, device = np.random.default_rng(0), inputs.device
    net, each = WeightNet(**options).to(device), len(inputs) // batch
    optimizer = torch.optim.AdamW(net.parameters(), weight_decay=0.02)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 2e-3, total_steps=epochs * each)
    for _ in range(epochs):
        cases = order.permutation(len(inputs))
        for step in range(each):
            at = torch.from_numpy(cases[batch * step: batch * (step + 1)]).to(device)
            x, y, there = inputs[at].float(), weights[at] / MAX_WEIGHT, aperture[at]
            if order.random() < 0.5:
                x, y, there = mirror(x), mirror(y), mirror(there)
            with torch.autocast(device.type, torch.bfloat16, enabled=device.type == "cuda"):
                out = net(x)
            loss = ((out.float() - y).abs() * there).sum() / there.sum()
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            optimizer.step()
            schedule.step()
    return net.eval()


def _dose_net(models: Path, fold: int, device: str) -> DoseNet:
    net = DoseNet().to(device)
    net.load_state_dict(torch.load(models / f"fold{fold}.pt", map_location=device))
    return net.eval()


def load_networks(models: Path, fold: int, device: str) -> tuple[DoseNet, WeightNet]:
    """For quick_plan. They are not trained on that fifth of the cases."""
    net = WeightNet().to(device)
    net.load_state_dict(torch.load(models / f"weights{fold}.pt", map_location=device))
    return _dose_net(models, fold, device), net.eval()


def train_fold(data: Path, library: Path, models: Path, fold: int, device: str, **options):
    """A network that, like the dose's of the same fold, has not seen that fifth of the cases."""
    with np.load(data) as saved:
        anatomy, known = (torch.from_numpy(saved[name]) for name in ("inputs", "known"))
        names = [str(name) for name in saved["cases"]]
    dose_net, parts = _dose_net(models, fold, device), []
    for n in np.setdiff1d(np.arange(len(names)), folds(len(names))[fold]):
        size = json.loads((library / f"{names[n]}.json").read_text(encoding="utf-8"))["beamlet"]
        with np.load(library / f"{names[n]}.npz") as plan:
            beam, beamlets = plan["beam"], plan["beamlets"]
            there = maps(beam, beamlets, size, beams=len(plan["gantry"]))
            x = weight_input(anatomy[n].to(device), known[n].to(device), dose_net,
                             plan["isocentre"], plan["gantry"], there, size)
            parts.append((x.half(), maps(beam, beamlets, size, plan["weights"],
                                         len(plan["gantry"])).to(device), there.to(device)))
    return train(*map(torch.stack, zip(*parts)), **options)


def predicted_weights(
    case: Case, beams: list[Beam], dose_net: DoseNet, weight_net: WeightNet,
) -> torch.Tensor:
    """[beamlet], beam after beam, for optimize_plan to start from."""
    size = beams[0].size[0]
    beam = np.repeat(np.arange(len(beams)), [len(b.beamlets) for b in beams])
    beamlets = np.concatenate([b.beamlets for b in beams])
    gantry, device = np.array([b.gantry for b in beams]), case.masks["Body"].device
    inputs, known = case_inputs(case, beams[0].isocentre, gantry, beam, beamlets)
    x = weight_input(torch.from_numpy(inputs).to(device), torch.tensor(known, device=device),
                     dose_net, from_centre(case, beams[0].isocentre), gantry,
                     maps(beam, beamlets, size, beams=len(beams)), size)
    u, v = places(beamlets, size).T
    return predict(weight_net, x)[beam, u, v]


def quick_plan(
    case: Case, dose_net: DoseNet, weight_net: WeightNet, recipe: Recipe = Recipe(),
    steps: int = 25, **options,
) -> LungPlan:
    """
    A plan from predicted weights and a few steps at the finest level. The networks only know
    the recipe of the library. options are those of dose_matrix.
    """
    began = time.perf_counter()
    beams, influence = dose_matrix(case, **{
        "margin": recipe.margin, "beams": recipe.beams, "beamlet": recipe.beamlet, **options})
    calculated = time.perf_counter()
    start = predicted_weights(case, beams, dose_net, weight_net)
    predicted = time.perf_counter()
    plan = optimize_plan(case, [(beams, influence)], GOALS, steps, start=start, rate=0.1,
                         setup_sigma=recipe.setup_sigma, breathing=recipe.motion(),
                         limits=recipe.limits())
    plan.seconds = {"dose matrix": calculated - began, "prediction": predicted - calculated,
                    **plan.seconds}
    return plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Predict beamlet weights, and plan from them.")
    parser.add_argument("--device", default=default_device(), help="cuda, xpu, mps or cpu")
    parser.add_argument("--fold", type=int, default=0, choices=range(FOLDS),
                        help="the fifth of the cases that the networks are not trained on")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("train")
    command.add_argument("data", type=Path)
    command.add_argument("library", type=Path)
    command.add_argument("models", type=Path)
    command.add_argument("--epochs", type=int, default=60)
    command = commands.add_parser("plan")
    command.add_argument("case", type=Path)
    command.add_argument("models", type=Path)
    command.add_argument("folder", type=Path)
    command.add_argument("--steps", type=int, default=25)
    args = parser.parse_args()
    saved = args.models / f"weights{args.fold}.pt"
    if args.command == "train":
        net = train_fold(args.data, args.library, args.models, args.fold, args.device,
                         epochs=args.epochs)
        torch.save(net.state_dict(), saved)
        print(f"{saved} is trained")
        return
    case, recipe = Case.load(args.case, args.device), Recipe()
    plan = quick_plan(case, *load_networks(args.models, args.fold, args.device), recipe, args.steps)
    print(", ".join(f"{name} {value:.1f} s" for name, value in plan.seconds.items()))
    print(", ".join(f"{name} {value:.1f}" for name, value in moved_statistics(plan, recipe).items()))
    args.folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.folder / f"{case.name}.npz", dose=plan.dose().cpu().numpy(),
                        weights=plan.weights.cpu().numpy())
    figure(plan, args.folder / f"{case.name}.png")


if __name__ == "__main__":
    main()
