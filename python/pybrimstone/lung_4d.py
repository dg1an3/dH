"""
Breathing as measured by 4D CT, for the plans of lung_plan.py.

It reads one scan of the 4D-Lung collection (https://doi.org/10.7937/K9/TCIA.2016.ELN8YGLE):
a folder with CT_00 to CT_90 and RTSTRUCT_00 to RTSTRUCT_90, one for each tenth of the
breath. register finds where the tissue of one phase is in another, from the CTs alone,
so that the contours of the other phases can tell how good it is.

It needs pydicom, scipy and Pillow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from .lung_plan import Case, LungPlan, SetupAndBreathing, coarsen
from .torch_dose import Kernel, Volume, _sample, influence_matrix

SPACING = 3.0  # mm, of the grid
NAMES = {"Tumor": "GTV", "RLung": "Lung_R", "LLung": "Lung_L", "Cord": "SpinalCord",
         "Heart": "Heart", "Esophagus": "Esophagus"}


@dataclass
class Scan:
    """The phases of a 4D CT on one grid, [phase, z, y, x]. Not all have all contours."""

    name: str
    phases: list[str]
    hu: torch.Tensor
    origin: tuple[float, float, float]
    masks: dict[str, dict[str, torch.Tensor]]  # by structure and phase, as in the files

    @classmethod
    def load(cls, folder: Path, shape=(96, 168, 168), device="cpu",
             phases: list[str] | None = None) -> "Scan":
        """The grid is around the tumour, and its slices are the CT's. By default all phases."""
        import pydicom

        folder = Path(folder)
        phases = phases or sorted(d.name[3:] for d in folder.glob("CT_*"))
        contours = {phase: _contours(folder / f"RTSTRUCT_{phase}") for phase in phases}
        tumour = np.concatenate([
            loop for phase in phases for loop in contours[phase]["Tumor"]
        ])
        middle = (tumour.min(0) + tumour.max(0)) / 2
        volumes, masks, origin = [], {}, None
        for phase in phases:
            files = [pydicom.dcmread(f) for f in (folder / f"CT_{phase}").glob("*.dcm")]
            files.sort(key=lambda f: float(f.ImagePositionPatient[2]))
            z = np.array([float(f.ImagePositionPatient[2]) for f in files])
            if not np.allclose(np.diff(z), SPACING, atol=0.01):
                raise ValueError(f"{folder}: slices that are not {SPACING:g} mm apart")
            pixel = float(files[0].PixelSpacing[0])
            corner = np.array([*map(float, files[0].ImagePositionPatient[:2]), z[0]])
            if origin is None:
                count = min(shape[0], len(z) // 4 * 4)
                first = round((middle[2] - z[0]) / SPACING - (count - 1) / 2)
                first = min(max(first, 0), len(z) - count)
                size = (count, *shape[1:])
                centre = corner[:2] + (files[0].Rows - 1) / 2 * pixel
                origin = (*(centre - (np.array(size[:0:-1]) - 1) / 2 * SPACING), z[first])

            def to_grid(volume, outside):
                values = torch.as_tensor(volume, dtype=torch.float32, device=device)
                # the average over about a voxel of the grid
                values = torch.nn.functional.avg_pool2d(
                    values[:, None], 3, stride=1, padding=1, count_include_pad=False)[:, 0]
                axes = [torch.arange(n, device=device) * SPACING + o - c
                        for n, o, c in zip(size[::-1], origin, corner)]
                index = torch.meshgrid(axes[2] / SPACING, axes[1] / pixel, axes[0] / pixel,
                                       indexing="ij")
                return _sample(values[None] - outside, torch.stack(index, -1))[0] + outside

            hu = np.stack([f.pixel_array * float(f.RescaleSlope) + float(f.RescaleIntercept)
                           for f in files])
            volumes.append(to_grid(hu, -1000))
            for name, loops in contours[phase].items():
                filled = _fill(loops, corner, pixel, hu.shape)
                masks.setdefault(name, {})[phase] = to_grid(filled, 0) > 0.5
        return cls(folder.parent.name, phases, torch.stack(volumes), origin, masks)

    def body(self, phase: str) -> torch.Tensor:
        """The patient without the couch: the largest part denser than lung, filled."""
        from scipy import ndimage

        dense = (self.hu[self.phases.index(phase)] > -400).cpu().numpy()
        opened = ndimage.binary_opening(dense, iterations=2)
        parts, _ = ndimage.label(opened)
        largest = parts == 1 + np.bincount(parts.flatten())[1:].argmax()
        largest = ndimage.binary_dilation(largest, iterations=2) & dense
        # the chest wall can be too thin to stay closed: without this, the lung is outside
        filled = np.stack([
            ndimage.binary_fill_holes(
                ndimage.binary_closing(np.pad(s, 8), iterations=5))[8:-8, 8:-8] | s
            for s in largest
        ])
        return torch.from_numpy(filled).to(self.hu.device)

    def case(self, phase: str, masks: dict[str, torch.Tensor]) -> Case:
        """One phase, to plan on. masks are its structures, by the names of lung_plan.py."""
        hu, body = self.hu[self.phases.index(phase)], self.body(phase)
        masks = {name: mask & body for name, mask in masks.items()}
        if "Lung_L" in masks and "Lung_R" in masks:
            masks["Lungs"] = masks["Lung_L"] | masks["Lung_R"]
        density = ((hu + 1024) / 1024).clamp(0, 1) * body  # as Case.load
        return Case(f"{self.name} {phase}%", hu.cpu().numpy(),
                    Volume(density, (SPACING,) * 3, self.origin), {**masks, "Body": body})


def _contours(folder: Path) -> dict[str, list[np.ndarray]]:
    """The loops [point, xyz] of each structure, without the phase in its name."""
    import pydicom

    data = pydicom.dcmread(next(folder.glob("*.dcm")))
    names = {roi.ROINumber: roi.ROIName for roi in data.StructureSetROISequence}
    out = {}
    for roi in data.ROIContourSequence:
        loops = [np.array(c.ContourData, dtype=float).reshape(-1, 3)
                 for c in getattr(roi, "ContourSequence", []) if len(c.ContourData) >= 9]
        if loops:
            out[re.sub(r"[_ ]?c?\d\d$", "", names[roi.ReferencedROINumber]).rstrip("_ ")] = loops
    return out


def _fill(loops: list[np.ndarray], corner: np.ndarray, pixel: float, shape) -> np.ndarray:
    """What is inside an odd number of the loops, on the CT's voxels."""
    from PIL import Image, ImageDraw

    out = np.zeros(shape, dtype=bool)
    for loop in loops:
        z = round((loop[0, 2] - corner[2]) / SPACING)
        if 0 <= z < shape[0]:
            image = Image.new("1", shape[:0:-1])
            points = (loop[:, :2] - corner[:2]) / pixel
            ImageDraw.Draw(image).polygon([tuple(p) for p in points], fill=1)
            out[z] ^= np.array(image)
    return out


def _grid(shape, device) -> torch.Tensor:
    """Indices [z, y, x, zyx]"""
    axes = [torch.arange(n, device=device, dtype=torch.float32) for n in shape]
    return torch.stack(torch.meshgrid(*axes, indexing="ij"), -1)


def warp(volume: torch.Tensor, motion: torch.Tensor, spacing: float = SPACING) -> torch.Tensor:
    """What volume [z, y, x] has where the tissue of each voxel went, by motion [xyz, z, y, x]."""
    index = _grid(volume.shape, volume.device) + motion.flip(0).movedim(0, -1) / spacing
    # the nearest beyond the edges
    index = torch.minimum(index.clamp(min=0), index.new_tensor([n - 1 for n in volume.shape]))
    return _sample(volume.float()[None], index)[0]


def register(
    fixed: torch.Tensor, moving: torch.Tensor, smooth: float = 0.3, steps: int = 80,
) -> torch.Tensor:
    """
    Where the tissue of fixed is in moving, as mm to add to its position [xyz, z, y, x].

    It makes the CTs (HU) correlate around each voxel, with a penalty (smooth) on motion that
    differs between neighbours. From 12 to 6 and 3 mm, with a displacement for each 2 voxels.
    The lungs slide along the ribs, which it smooths over.
    """
    def average(values, width=5):
        return torch.nn.functional.avg_pool3d(values, width, stride=1, padding=width // 2)

    images = [((v.clamp(-1000, 300) + 1000) / 1300)[None, None] for v in (fixed, moving)]
    full = fixed.shape
    motion = None
    for level in (2, 1, 0):
        a, b = (torch.nn.functional.avg_pool3d(v, 2**level) for v in images)
        size, spacing = a.shape[2:], SPACING * 2**level
        knots = [max(n // 2, 2) for n in size]
        if motion is None:
            motion = torch.zeros(1, 3, *knots, device=fixed.device)
        else:
            motion = torch.nn.functional.interpolate(
                motion, size=knots, mode="trilinear", align_corners=False)
        motion = motion.detach().requires_grad_(True)
        optimizer = torch.optim.Adam([motion], lr=0.15 * spacing)
        grid = _grid(size, fixed.device)
        limit = grid.new_tensor([n - 1 for n in size])
        mean_a = average(a)
        spread_a = average(a * a) - mean_a**2
        for _ in range(steps):
            dense = torch.nn.functional.interpolate(
                motion, size=size, mode="trilinear", align_corners=False)
            index = grid + dense[0].flip(0).movedim(0, -1) / spacing
            c = _sample(b[0], torch.minimum(index.clamp(min=0), limit))[None]
            mean_c = average(c)
            shared = average(a * c) - mean_a * mean_c
            likeness = shared / torch.sqrt((spread_a + 1e-4) * (average(c * c) - mean_c**2 + 1e-4))
            rough = sum((motion.diff(dim=d) / (2 * spacing)).square().mean() for d in (2, 3, 4))
            loss = -likeness.mean() + smooth * rough
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
    return torch.nn.functional.interpolate(
        motion.detach(), size=full, mode="trilinear", align_corners=False)[0]


@dataclass
class MeasuredBreathing:
    """
    The breathing of one patient, for optimize_plan. motion is register's for each phase,
    from the one that the plan is on [phase, xyz, z, y, x]. The phases take equally long.
    """

    motion: torch.Tensor
    variation: float = 0.3  # of the depth, between treatments: not measured

    def scenarios(self, masks: dict[str, torch.Tensor], spacing: float, sigma: float,
                  level: int = 0, **options) -> SetupAndBreathing:
        body = coarsen(masks["Body"], level) > 0
        motion = torch.stack([
            torch.stack([coarsen(axis, level)[body] for axis in phase]) for phase in self.motion
        ])
        return SetupAndBreathing(body, spacing * 2**level, sigma, motion, self.variation, **options)


def dose_in_phase(
    plan: LungPlan, weights: torch.Tensor, scan: Scan, phase: str, energy: int = 6, **options,
) -> torch.Tensor:
    """
    Gy [plan, z, y, x], calculated on the CT of another phase, for the weights
    [beamlet, plan] of plans with the same beams and scale as plan.
    """
    volume = scan.case(phase, {}).density
    body = volume.values > 0
    voxels = body.flatten().nonzero()[:, 0]
    out = torch.zeros(weights.shape[1], *body.shape, device=weights.device)
    out[:, body] = (influence_matrix(volume, plan.beams, Kernel.load(energy), voxels, **options)
                    @ weights).T
    return out


def dose_over_breath(
    phases: list[torch.Tensor], motion: torch.Tensor, body: torch.Tensor,
    shift: torch.Tensor | None = None,
) -> torch.Tensor:
    """
    What the body's voxels of the planning CT get in all of a breath [plan, voxel], from
    the dose in each phase [plan, z, y, x]. The patient can be shifted (x, y, z) mm as well.
    """
    index = body.nonzero()
    total = 0
    for dose, moved in zip(phases, motion):
        at = moved[:, body].T + (0 if shift is None else shift)
        total = total + _sample(dose, index + at.flip(-1) / SPACING)
    return total / len(phases)
