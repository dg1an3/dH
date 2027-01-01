"""
Predicts the dose that the optimizer would reach, from the plans of plan_library.py.

    python -m pybrimstone.dose_prediction prepare CASES LIBRARY data.npz
    python -m pybrimstone.dose_prediction train data.npz MODELS
    python -m pybrimstone.dose_prediction evaluate data.npz MODELS

The network sees the anatomy, which organs have a contour, and about how much dose the open
beams would give. It works on a grid of 6 mm, twice that of the plans. Each fifth of the cases is
predicted by a network that was trained on the others. See notes/dose_prediction.md.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .lung_plan import PRESCRIPTION, Case
from .torch_opt import default_device

ORGANS = ("GTV", "SpinalCord", "Esophagus", "Heart", "Lungs")
CHANNELS = ("density", *ORGANS, "Body", "distance", "open beams")
OPTIONAL = ("SpinalCord", "Esophagus", "Heart")  # the network is told if these have a contour
SPACING = 6.0  # mm
FOLDS = 5


def _halve(values: np.ndarray) -> np.ndarray:
    z, y, x = (n // 2 for n in values.shape)
    return values.astype(np.float32).reshape(z, 2, y, 2, x, 2).mean((1, 3, 5))


def open_beams(
    density: torch.Tensor, isocentre: np.ndarray, gantry: np.ndarray, beam: np.ndarray,
    beamlets: np.ndarray, size: float = 7.5, mu: float = 0.0049, source_distance: float = 1000.0,
) -> torch.Tensor:
    """
    The primary fluence [z, y, x] of all beamlets open, added up over the beams: 1 for a beam at
    the isocentre without tissue before it. density is centred on the origin, with voxels of
    SPACING, and mu is per mm of water.
    """
    extent = density.new_tensor([n * SPACING / 2 for n in reversed(density.shape)])
    axes = [(torch.arange(n, device=density.device) - (n - 1) / 2) * SPACING
            for n in density.shape]
    z, y, x = torch.meshgrid(*axes, indexing="ij")
    points = torch.stack([x, y, z], -1).reshape(-1, 3)
    centre = points.new_tensor(np.asarray(isocentre, dtype=float))
    back = (torch.arange(75, device=density.device) + 0.5) * SPACING
    total = points.new_zeros(len(points))
    for number, angle in enumerate(gantry):
        s, c = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        wuv = points.new_tensor([[-s, c, 0], [c, s, 0], [0, 0, 1]])
        local = (points - centre) @ wuv.T
        plane = local[:, 1:] * (source_distance / (source_distance + local[:, 0]))[:, None]
        index = torch.from_numpy(np.round(beamlets[beam == number] / size)).long().to(points.device)
        low = index.amin(0)
        aperture = torch.zeros(*(index.amax(0) - low + 1).tolist(), dtype=torch.bool,
                               device=points.device)
        aperture[tuple((index - low).T)] = True
        at = (plane / size).round().long() - low
        within = ((at >= 0) & (at < at.new_tensor(aperture.shape))).all(1).nonzero()[:, 0]
        within = within[aperture[tuple(at[within].T)]]
        ray = points[within] - (centre - source_distance * wuv[0])
        distance = ray.norm(dim=1, keepdim=True)
        samples = points[within][:, None] - back[None, :, None] * (ray / distance)[:, None]
        depth = F.grid_sample(density[None, None], (samples / extent)[None, None],
                              align_corners=False)[0, 0, 0].sum(1) * SPACING
        total[within] += torch.exp(-mu * depth) * (source_distance / distance[:, 0]) ** 2
    return total.reshape(density.shape)


def from_centre(case: Case, position) -> np.ndarray:
    """A position (x, y, z), from the middle of the grid: that is where the networks' origin is."""
    shape, volume = np.array(case.density.values.shape[::-1]), case.density
    middle = np.array(volume.origin) + (shape - 1) / 2 * np.array(volume.spacing)
    return np.asarray(position, dtype=float) - middle


def case_inputs(
    case: Case, isocentre: np.ndarray, gantry: np.ndarray, beam: np.ndarray, beamlets: np.ndarray,
) -> tuple[np.ndarray, list[bool]]:
    """
    The network's input [channel, z, y, x], and if each of ORGANS has a contour. The beams
    are as plan_library saves them: beam has the number of each beamlet's.
    """
    from scipy.ndimage import distance_transform_edt

    known = [name in case.masks for name in ORGANS]
    body = case.masks["Body"].cpu().numpy()
    masks = [case.masks[name].cpu().numpy() if has else np.zeros_like(body)
             for name, has in zip(ORGANS, known)]
    spacing = case.density.spacing[0]
    distance = (distance_transform_edt(~masks[0], sampling=spacing)
                - distance_transform_edt(masks[0], sampling=spacing))
    channels = [_halve(values) for values in (
        case.density.values.cpu().numpy(), *masks, body, distance / 50)]
    beams = open_beams(torch.from_numpy(channels[0]).to(case.masks["Body"].device),
                       from_centre(case, isocentre), gantry, beam, beamlets)
    channels.append(beams.cpu().numpy() / 5 * (channels[6] > 0))
    return np.stack(channels).astype(np.float16), known


def prepare_case(case: Path, plan: Path, device: str = "cpu"):
    """case_inputs, with the plan's dose (1 is the prescription) between the two."""
    with np.load(plan) as data:
        inputs, known = case_inputs(Case.load(case, device), *(
            data[name] for name in ("isocentre", "gantry", "beam", "beamlets")))
        return inputs, (_halve(data["dose"]) / PRESCRIPTION).astype(np.float16), known


def prepare(cases: Path, library: Path, out: Path, device: str) -> int:
    """All plans of the library but those with a tumour near the end of the CT."""
    rows = json.loads((library / "library.json").read_text(encoding="utf-8"))
    names = [row["case"] for row in rows
             if "the tumour is near the end of the CT" not in row["concerns"]]
    made = [prepare_case(cases / f"{name}.npz", library / f"{name}.npz", device) for name in names]
    inputs, doses, known = (np.stack(part) for part in zip(*made))
    np.savez(out, inputs=inputs, doses=doses, known=known, cases=names)
    return len(names)


def _block(before: int, after: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv3d(before, after, 3, padding=1, bias=False), nn.GroupNorm(8, after), nn.SiLU(),
        nn.Conv3d(after, after, 3, padding=1, bias=False), nn.GroupNorm(8, after), nn.SiLU())


class DoseNet(nn.Module):
    """A U-Net from [case, channel, z, y, x] to dose [case, z, y, x]."""

    def __init__(self, widths: tuple[int, ...] = (24, 48, 96, 160)):
        super().__init__()
        before = (len(CHANNELS) + len(OPTIONAL), *widths[:-1])
        self.down = nn.ModuleList([_block(a, b) for a, b in zip(before, widths)])
        self.up = nn.ModuleList([_block(widths[i] + widths[i - 1], widths[i - 1])
                                 for i in range(len(widths) - 1, 0, -1)])
        self.out = nn.Conv3d(widths[0], 1, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        kept = []
        for level, block in enumerate(self.down):
            x = block(F.max_pool3d(x, 2) if level else x)
            kept.append(x)
        x = kept.pop()
        for block in self.up:
            finer = kept.pop()
            x = F.interpolate(x, size=finer.shape[2:], mode="trilinear")
            x = block(torch.cat([x, finer], 1))
        return self.out(x)[:, 0]


def network_input(inputs: torch.Tensor, known: torch.Tensor) -> torch.Tensor:
    """inputs [case, CHANNELS, z, y, x] with what is known about the contours [case, ORGANS]."""
    told = known[:, [ORGANS.index(name) for name in OPTIONAL]].float()
    return torch.cat([inputs.float(), told[:, :, None, None, None].expand(
        -1, -1, *inputs.shape[2:])], 1)


@torch.no_grad()
def predict(net: DoseNet, inputs: torch.Tensor, known: torch.Tensor) -> torch.Tensor:
    """Dose in Gy. The beams are symmetrical, so the mean is taken with the mirrored patient."""
    x = network_input(inputs, known)
    with torch.autocast(x.device.type, torch.float16, enabled=x.device.type == "cuda"):
        dose = (net(x).float() + net(x.flip(-1)).float().flip(-1)) / 2
    return PRESCRIPTION * dose.clamp(min=0) * (inputs[:, CHANNELS.index("Body")] > 0.5)


def folds(count: int) -> list[np.ndarray]:
    """The cases that each network is not trained on."""
    order = np.random.default_rng(0).permutation(count)
    return [np.sort(order[fold::FOLDS]) for fold in range(FOLDS)]


def train(
    inputs: torch.Tensor, doses: torch.Tensor, known: torch.Tensor, epochs: int = 50,
    batch: int = 4, **options,
) -> DoseNet:
    """Minimizes the absolute error of the dose in the body, and somewhat more in the tumour."""
    torch.manual_seed(0)
    order, device = np.random.default_rng(1), inputs.device
    net = DoseNet(**options).to(device)
    optimizer = torch.optim.AdamW(net.parameters(), weight_decay=1e-4)
    each = len(inputs) // batch
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 2e-3, total_steps=epochs * each)
    half = device.type == "cuda"
    scaler = torch.amp.GradScaler(enabled=half)
    for _ in range(epochs):
        cases = order.permutation(len(inputs))
        for step in range(each):
            at = torch.from_numpy(cases[batch * step: batch * (step + 1)]).to(device)
            x, y = network_input(inputs[at], known[at]), doses[at].float()
            if order.random() < 0.5:
                x, y = x.flip(-1), y.flip(-1)
            with torch.autocast(device.type, torch.float16, enabled=half):
                dose = net(x)
            error = (dose.float() - y).abs()
            body, tumour = x[:, CHANNELS.index("Body")] > 0.5, x[:, CHANNELS.index("GTV")]
            loss = (error * body).sum() / body.sum() + 0.1 * (error * tumour).sum() / tumour.sum()
            optimizer.zero_grad()
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            schedule.step()
    return net.eval()


def measures(dose: np.ndarray, inputs: np.ndarray, known: np.ndarray) -> dict[str, float]:
    """What a dose [z, y, x] in Gy gives, for the organs with a contour."""
    masks = {name: inputs[CHANNELS.index(name)].astype(np.float32)
             for name, has in zip(ORGANS, known) if has}
    masks["Lungs"] = masks["Lungs"] * (1 - masks["GTV"])
    out = {f"{name} mean": float((dose * masks[name]).sum() / masks[name].sum())
           for name in ("Lungs", "Heart", "Esophagus") if name in masks}
    for name, part in (("SpinalCord", 0.98), ("GTV", 0.02)):
        if name in masks and (masks[name] >= 0.5).any():
            out[f"{name} D{100 - 100 * part:.0f}"] = float(
                np.quantile(dose[masks[name] >= 0.5], part))
    return out


def _load(path: Path, device: str):
    with np.load(path) as data:
        return [torch.from_numpy(data[name]).to(device) for name in ("inputs", "doses", "known")]


def evaluate(path: Path, models: Path, device: str) -> dict[str, float]:
    """The mean error in Gy, over the cases that each network was not trained on."""
    inputs, doses, known = _load(path, device)
    errors: dict[str, list[float]] = {}
    for fold, cases in enumerate(folds(len(inputs))):
        net = DoseNet().to(device)
        net.load_state_dict(torch.load(models / f"fold{fold}.pt", map_location=device))
        net.eval()
        for case in cases:
            dose = predict(net, inputs[case][None], known[case][None])[0]
            true, body = PRESCRIPTION * doses[case].float(), inputs[case, 6] > 0.5
            errors.setdefault("Body, each voxel", []).append(float((dose - true)[body].abs().mean()))
            anatomy, has = inputs[case].cpu().numpy(), known[case].cpu().numpy()
            planned = measures(true.cpu().numpy(), anatomy, has)
            for name, value in measures(dose.cpu().numpy(), anatomy, has).items():
                errors.setdefault(name, []).append(abs(value - planned[name]))
    return {name: float(np.mean(values)) for name, values in errors.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Predict the dose of plans from a library.")
    parser.add_argument("--device", default=default_device(), help="cuda, xpu, mps or cpu")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("prepare")
    command.add_argument("cases", type=Path)
    command.add_argument("library", type=Path)
    command.add_argument("data", type=Path)
    command = commands.add_parser("train")
    command.add_argument("data", type=Path)
    command.add_argument("models", type=Path)
    command.add_argument("--epochs", type=int, default=50)
    command = commands.add_parser("evaluate")
    command.add_argument("data", type=Path)
    command.add_argument("models", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        print(f"{prepare(args.cases, args.library, args.data, args.device)} cases")
    elif args.command == "train":
        args.models.mkdir(parents=True, exist_ok=True)
        data = _load(args.data, args.device)
        for fold, left_out in enumerate(folds(len(data[0]))):
            used = torch.from_numpy(np.setdiff1d(np.arange(len(data[0])), left_out)).to(args.device)
            net = train(*(part[used] for part in data), epochs=args.epochs)
            torch.save(net.state_dict(), args.models / f"fold{fold}.pt")
            print(f"network {fold + 1} of {FOLDS} is trained", flush=True)
    else:
        for name, error in evaluate(args.data, args.models, args.device).items():
            print(f"{name:20s} {error:.2f} Gy")


if __name__ == "__main__":
    main()
