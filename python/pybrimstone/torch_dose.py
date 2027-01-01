"""
3D photon beamlet doses in PyTorch, on a GPU if there is one.

Fills in what RtModel's BeamDoseCalc / EnergyDepKernel leave out: they calculate
the isocentre slice and copy it to the others, with scatter only in that slice.
Here beamlets form a 2D grid across each beam, and energy spreads in 3D through
the actual density.

    kernel = Kernel.load(6)
    beams = [Beam.covering(target, density, gantry) for gantry in range(0, 360, 51)]
    influence = influence_matrix(density, beams, kernel, voxels)  # [voxel, beamlet]

Two steps, in a grid aligned with the beam:
1. TERMA, the energy released per unit mass: the beamlet's fluence, from a point
   source, attenuated along the density-weighted path from it.
2. Collapsed cone superposition: the energy from each voxel travels along the
   kernel's cones, each split into a few azimuths. How far it goes depends on the
   density on the way, and what it leaves in a voxel is divided by the voxel's mass.

Dose is per unit of fluence at the isocentre, with a common scale for all
beamlets: they are not each scaled to their own maximum, as in RtModel.

It is not a clinical dose calculation. The beam has one attenuation coefficient and
no spectrum, head scatter, electron contamination or penumbra from the source size,
and the kernel is not tilted to follow the beam's divergence.

Beamlets should be at least 1.5 times as wide as the density's voxels, and beam_dose's
grid is best left at its default. In water, 5 mm beamlets on a 3 mm grid are within 1%
of a random simulation (root mean square, of the maximum), and 5% in the worst voxel.
One that is exactly a voxel wide is 19% too high at its centre.

The attenuation coefficient for 6 MV is not RtModel's, which is that of photons that all
have 6 MeV: a real beam is softer. For a 10 x 10 cm field on water, RtModel's 0.0277 cm2/g
gives 80% of the maximum dose at 10 cm depth, and 0.049 gives 68%: real beams have about
67%. Use Kernel.load(6, mu=RTMODEL_MU[6]) to compare with RtModel. For 2 and 15 MV they are
RtModel's, and 15 MV has the same problem: 91% at 10 cm, where real beams have about 77%.

Arrays are indexed [z, y, x], and positions are (x, y, z) in mm, in the patient
coordinates of DICOM: x to the patient's left, y to the back, z to the head.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import torch

KERNELS = Path(__file__).resolve().parents[2] / "src" / "Brimstone"
RTMODEL_MU = {2: 4.942e-2, 6: 2.770e-2, 15: 1.941e-2}  # cm2/g, as in EnergyDepKernel.cpp
MU = {**RTMODEL_MU, 6: 4.9e-2}  # chosen to match the depth dose of real 6 MV beams
MIN_DENSITY = 0.01  # g/cm3: energy passes through anything lighter


@dataclass
class Kernel:
    """Where the energy that a photon releases at a point goes, in water."""

    angles: np.ndarray  # [cone], from the photon's direction, radians
    radii: np.ndarray  # [shell + 1], boundaries in cm, from 0
    cumulative: np.ndarray  # [cone, shell + 1], fraction of energy within each radius
    mu: float  # attenuation coefficient, cm2/g

    @classmethod
    def load(cls, energy: int, folder: Path = KERNELS, mu: float | None = None) -> "Kernel":
        """energy is 2, 6 or 15 (MV)."""
        values = []
        for line in (Path(folder) / f"{energy}MV_kernel.dat").read_text().splitlines():
            try:
                values += [float(word) for word in line.split()]
            except ValueError:
                pass  # a heading
        cones, shells = int(values[0]), int(values[1])
        if len(values) != 2 + cones * shells + cones + shells:
            raise ValueError(f"unexpected size of the {energy} MV kernel")
        fractions, angles, radii = np.split(
            np.array(values[2:]), [cones * shells, cones * shells + cones]
        )
        cumulative = np.cumsum(fractions.reshape(cones, shells), axis=1)
        return cls(
            angles,
            np.concatenate([[0.0], radii]),
            np.pad(cumulative, ((0, 0), (1, 0))),
            MU[energy] if mu is None else mu,
        )

    def merged(self, cones: int) -> "Kernel":
        """With only so many cones: neighbours are joined, at the mean angle of their energy."""
        groups = np.array_split(np.arange(len(self.angles)), min(cones, len(self.angles)))
        energy = self.cumulative[:, -1]
        return replace(
            self, angles=np.array([np.average(self.angles[g], weights=energy[g]) for g in groups]),
            cumulative=np.stack([self.cumulative[g].sum(0) for g in groups]),
        )


@dataclass
class Volume:
    """A density in g/cm3 on a regular grid."""

    values: torch.Tensor  # [z, y, x]
    spacing: tuple[float, float, float]  # x, y, z in mm
    origin: tuple[float, float, float]  # centre of voxel [0, 0, 0]

    def positions(self, voxels: torch.Tensor) -> torch.Tensor:
        """Centres of voxels, given as flat indices [voxel] -> [voxel, xyz]."""
        nz, ny, nx = self.values.shape
        voxels = voxels.to(self.values.device)
        index = torch.stack([voxels % nx, voxels // nx % ny, voxels // (nx * ny)], 1)
        return index * index.new_tensor(self.spacing, dtype=torch.float32) + index.new_tensor(
            self.origin, dtype=torch.float32
        )


def _sample(values: torch.Tensor, index: torch.Tensor) -> torch.Tensor:
    """
    Linear interpolation of values [channel, a, b, c] at fractional indices
    [..., 3] ordered (a, b, c). Fades to zero over the voxel outside the grid.
    """
    size = index.new_tensor(values.shape[1:])
    grid = ((2 * index + 1) / size - 1).flip(-1)  # grid_sample wants c, b, a
    out = torch.nn.functional.grid_sample(
        values[None], grid.reshape(1, 1, 1, -1, 3), align_corners=False, padding_mode="zeros"
    )
    return out.reshape(len(values), *index.shape[:-1])


@dataclass
class Beam:
    """
    A beam from a point source, divided into beamlets.

    The gantry angle is IEC's, for a patient on their back: 0 comes from the front,
    90 from the patient's left. Beamlet positions (u, v) are in the plane through the
    isocentre: u is across the patient (their left at gantry 0), v is to the head.
    """

    gantry: float  # degrees
    isocentre: tuple[float, float, float]  # x, y, z in mm
    beamlets: np.ndarray  # [beamlet, uv], centres in mm
    size: tuple[float, float] = (5.0, 5.0)  # of a beamlet, in mm
    source_distance: float = 1000.0  # mm

    def axes(self) -> np.ndarray:
        """Unit vectors [wuv, xyz]: w is the beam's direction."""
        s, c = math.sin(math.radians(self.gantry)), math.cos(math.radians(self.gantry))
        return np.array([[-s, c, 0.0], [c, s, 0.0], [0.0, 0.0, 1.0]])

    @classmethod
    def covering(
        cls, target: torch.Tensor, density: Volume, gantry: float,
        size: tuple[float, float] = (5.0, 5.0), margin: float = 5.0,
        source_distance: float = 1000.0,
    ) -> "Beam":
        """The beamlets that reach within margin mm of a target mask [z, y, x]."""
        points = density.positions(target.flatten().nonzero()[:, 0]).cpu().double().numpy()
        if len(points) == 0:
            raise ValueError("the target is empty")
        isocentre = points.mean(0)
        beam = cls(gantry, tuple(isocentre), np.zeros((0, 2)), size, source_distance)
        w, u, v = beam.axes() @ (points - isocentre).T
        # where the target's voxels are in the isocentre's plane, seen from the source
        plane = np.stack([u, v], 1) * (source_distance / (source_distance + w))[:, None]
        plane = np.unique(plane.round(1), axis=0)
        # a voxel's half width: only its centre is in points
        reach = margin + np.array([max(density.spacing[:2]), density.spacing[2]]) / 2
        # a beamlet is always centred on the isocentre, as in RtModel
        low, high = (f(plane, axis=0) for f in (np.min, np.max))
        steps = [np.arange(math.floor((low[i] - reach[i]) / size[i]),
                           math.ceil((high[i] + reach[i]) / size[i]) + 1) * size[i] for i in (0, 1)]
        centres = np.stack(np.meshgrid(*steps, indexing="ij"), -1).reshape(-1, 2)
        # on the GPU if it has doubles: these are many pairs
        device = target.device if target.device.type == "cuda" else "cpu"
        points, limit, edge = (torch.from_numpy(a).to(device)
                               for a in (plane, reach, np.array(size) / 2))
        near = []
        for some in torch.from_numpy(centres).to(device).split(64):
            gap = ((some[:, None] - points).abs() - edge).clamp(min=0)
            near.append((((gap / limit) ** 2).sum(-1) < 1).any(1))
        beam.beamlets = centres[torch.cat(near).cpu().numpy()]
        return beam


def _rays(kernel: Kernel, azimuths: int, spacing: float, reach: float, stagger: bool):
    """
    The voxels that each direction passes through: offsets [ray, step, wuv] from the
    voxel it starts in, and the length of each step in cm, 0 past the end [ray, step].

    With stagger, each cone starts at a different depth in the voxel, which matters
    where the density changes. Across the beam all start at the voxel's centre: when
    they are spread that way too, the dose is worse for a beamlet about as wide as a
    voxel, as part of the voxel has no fluence.
    """
    offsets, lengths = [], []
    for cone, angle in enumerate(kernel.angles):
        # evenly spread for any number of cones, by the golden ratio
        start = np.array([(cone * 0.6180339887 + 0.5) % 1 - 0.5 if stagger else 0.0, 0.0, 0.0])
        for k in range(azimuths):
            turn = 2 * math.pi * (k + (0.5 if stagger and cone % 2 else 0)) / azimuths
            direction = np.array([
                math.cos(angle), math.sin(angle) * math.cos(turn), math.sin(angle) * math.sin(turn)
            ])
            direction[np.abs(direction) < 1e-6] = 0
            crossings = [np.zeros(1), np.full(1, reach)]
            for part, at in zip(direction, start):
                if part:
                    edges = np.arange(0.5 - at * np.sign(part), reach * abs(part) / spacing)
                    crossings.append(edges * spacing / abs(part))
            crossings = np.unique(np.concatenate(crossings).clip(max=reach))
            middle = (crossings[1:] + crossings[:-1]) / 2
            offsets.append(np.rint(start + middle[:, None] * direction / spacing).astype(np.int64))
            lengths.append(np.diff(crossings) / 10)
    steps = max(map(len, lengths))
    return (
        np.stack([np.pad(o, ((0, steps - len(o)), (0, 0))) for o in offsets]),
        np.stack([np.pad(length, (0, steps - len(length))) for length in lengths]),
    )


@dataclass
class BeamDose:
    """The dose of each beamlet of a beam, in the grid aligned with the beam."""

    beam: Beam
    dose: torch.Tensor  # [beamlet, w, u, v]
    terma: torch.Tensor  # the same, energy released per unit mass
    density: torch.Tensor  # [w, u, v]
    origin: np.ndarray  # wuv of voxel [0, 0, 0], in mm from the isocentre
    spacing: float

    def at(self, positions: torch.Tensor) -> torch.Tensor:
        """Dose at (x, y, z) positions [point, xyz] -> [point, beamlet]."""
        axes = positions.new_tensor(self.beam.axes())
        local = (positions - positions.new_tensor(self.beam.isocentre)) @ axes.T
        index = (local - local.new_tensor(self.origin)) / self.spacing
        return _sample(self.dose, index).T


def _covered(centres: torch.Tensor, low: torch.Tensor, high: torch.Tensor, spacing: float):
    """The part of each voxel, along one axis, that is between low and high."""
    return (
        torch.minimum(centres + spacing / 2, high) - torch.maximum(centres - spacing / 2, low)
    ).clamp(min=0) / spacing


def beam_dose(
    density: Volume, beam: Beam, kernel: Kernel, *, spacing: float | None = None,
    azimuths: int = 8, cones: int | None = None, reach: float = 200.0, margin: float = 100.0,
    density_scaling: bool = True, stagger: bool = True, rays_at_once: int = 64,
) -> BeamDose:
    """
    The dose of each of a beam's beamlets.

    spacing: of the beam's grid, in mm. By default the density's smallest.
    azimuths: directions around each of the kernel's cones.
    cones: how many to join the kernel's into, None for all. With 12, and 4 azimuths, a
        plan's dose is as good and takes a quarter of the time, but not the faint dose
        far from a single beam: see notes/faster_dose.md.
    reach: how far energy is followed, in mm.
    margin: how far outside the beam dose is calculated, in mm.
    density_scaling: False spreads energy as in water, as RtModel does.
    stagger: turn every other cone by half a step, and start them at different depths.
    """
    if cones is not None:
        kernel = kernel.merged(cones)
    device, dtype = density.values.device, torch.float32
    h = float(min(density.spacing) if spacing is None else spacing)
    axes = beam.axes()
    distance = beam.source_distance
    if len(beam.beamlets) == 0:
        raise ValueError("the beam has no beamlets")

    # the grid: along the beam, all of the volume; across it, the beam and a margin
    shape = np.array(density.values.shape[::-1])
    corners = np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) * (shape - 1)
    corners = corners * np.array(density.spacing) + np.array(density.origin)
    local = (corners - np.array(beam.isocentre)) @ axes.T
    low, high = local.min(0), local.max(0)
    if low[0] <= -distance:
        raise ValueError("the source is inside the volume")
    widest = (distance + max(high[0], 0)) / distance
    half = np.array(beam.size) / 2
    low[1:] = np.maximum(low[1:], (beam.beamlets.min(0) - half) * widest - margin)
    high[1:] = np.minimum(high[1:], (beam.beamlets.max(0) + half) * widest + margin)
    first, last = np.floor(low / h + 1e-6), np.ceil(high / h - 1e-6)  # on multiples of h
    if (last < first).any():
        raise ValueError("the beam misses the volume")
    count, origin = (last - first + 1).astype(int), first * h
    w, u, v = (
        torch.arange(n, device=device, dtype=dtype) * h + o for n, o in zip(count, origin)
    )

    # density in this grid
    def density_at(w, u, v):
        to_xyz = torch.tensor(axes, device=device, dtype=dtype)
        xyz = torch.stack(torch.broadcast_tensors(w, u, v), -1) @ to_xyz
        index = (xyz + xyz.new_tensor(beam.isocentre) - xyz.new_tensor(density.origin))
        index = index / xyz.new_tensor(density.spacing)
        return _sample(density.values.to(dtype)[None], index.flip(-1))[0]

    rho = density_at(w[:, None, None], u[:, None], v)

    # density-weighted depth (g/cm2) along lines from the source, each at the same
    # (u, v) in the isocentre's plane, and then at the grid's own points
    scale = (distance + w) / distance
    along = density_at(w[:, None, None], u[:, None] * scale[:, None, None], v * scale[:, None, None])
    slant = torch.sqrt(1 + (u[:, None] ** 2 + v**2) / distance**2)
    depth = (torch.cumsum(along, 0) - along / 2) * slant * h / 10
    index = torch.stack(torch.broadcast_tensors(
        torch.arange(len(w), device=device, dtype=dtype)[:, None, None],
        ((u / scale[:, None] - u[0]) / h)[:, :, None],
        ((v / scale[:, None] - v[0]) / h)[:, None, :],
    ), -1)
    # stay inside: lines beyond the edge are not in the beam
    index = torch.minimum(index.clamp(min=0), index.new_tensor([n - 1 for n in rho.shape]))
    depth = _sample(depth[None], index)[0]

    # TERMA of each beamlet: the part of each voxel that it covers
    centres = torch.as_tensor(beam.beamlets, device=device, dtype=dtype)
    covered = [
        _covered(x, *((centres[:, i, None, None] + sign * half[i]) * scale[:, None]
                      for sign in (-1, 1)), h)
        for i, x in enumerate((u, v))
    ]  # [beamlet, w, u or v]
    attenuated = kernel.mu * torch.exp(-kernel.mu * depth) / scale[:, None, None] ** 2
    terma = covered[0][:, :, :, None] * covered[1][:, :, None, :] * attenuated
    terma = terma * (rho > MIN_DENSITY)

    # Superposition. Follow the energy from each voxel that releases any, once for all
    # of the beamlets that cover it.
    beamlet, start = terma.flatten(1).nonzero(as_tuple=True)
    released = (terma.flatten(1)[beamlet, start] * rho.flatten()[start])  # per unit volume
    sources, which = torch.unique(start, return_inverse=True)
    nw, nu, nv = rho.shape
    at = torch.stack([sources // (nu * nv), sources // nv % nu, sources % nv], 1)
    offsets, lengths = _rays(kernel, azimuths, h, reach, stagger)

    # the kernel's cumulative energy, every 0.25 mm
    step = 0.025
    # denser material shortens the distances, so the table goes further
    radii = np.arange(0, reach / 10 * 3 + 2 * step, step)
    table = torch.as_tensor(
        np.stack([np.interp(radii, kernel.radii, cone) for cone in kernel.cumulative]) / azimuths,
        device=device, dtype=dtype,
    )

    def energy_within(cone, radius):
        position = (radius / step).clamp(max=table.shape[1] - 1.001)
        low = position.long()
        base = cone * table.shape[1] + low
        flat = table.flatten()
        return torch.lerp(flat[base], flat[base + 1], position - low)

    dose = torch.zeros(len(centres) * rho.numel(), device=device, dtype=dtype)
    base = beamlet * rho.numel()
    flat_rho = rho.flatten()
    sizes, flat_at = np.array(rho.shape), sources
    lowest, highest = at.amin(0).cpu().numpy(), at.amax(0).cpu().numpy()
    for chunk in range(0, len(offsets), rays_at_once):
        rays = torch.arange(chunk, min(chunk + rays_at_once, len(offsets)), device=device)
        cone = (rays // azimuths)[:, None]
        steps = offsets[chunk : chunk + rays_at_once]
        # from the bounds of all sources, so that the GPU does not have to be waited for
        ended = ((highest + steps < 0) | (lowest + steps >= sizes)).any(2).all(0)
        leaves = (lowest + steps.min(0) < 0) | (highest + steps.max(0) >= sizes)
        offset = torch.as_tensor(steps, device=device)
        flat_offset = (offset[..., 0] * nu + offset[..., 1]) * nv + offset[..., 2]
        length = torch.as_tensor(lengths[chunk : chunk + rays_at_once], device=device, dtype=dtype)
        radius = torch.zeros(len(rays), len(sources), device=device, dtype=dtype)
        before = torch.zeros_like(radius)
        for n in range(offset.shape[1]):
            if ended[n]:
                break
            end = flat_at + flat_offset[:, n, None]  # [ray, source]
            # only look for voxels that are outside where there can be any
            inside = None
            for axis in range(3):
                if leaves[n, axis]:
                    there = at[:, axis] + offset[:, n, axis, None]
                    within = (there >= 0) & (there < int(sizes[axis]))
                    inside = within if inside is None else inside & within
            if inside is None:
                here = flat_rho[end]
            else:
                end = torch.where(inside, end, 0)
                here = flat_rho[end] * inside
            radius = radius + length[:, n, None] * (here if density_scaling else 1.0)
            after = energy_within(cone, radius)
            # energy left in the voxel, over its mass
            left = torch.where(here > MIN_DENSITY, (after - before) / here.clamp(min=MIN_DENSITY), 0)
            before = after
            dose.index_add_(
                0, (base + end[:, which]).flatten(), (left[:, which] * released).flatten()
            )
    return BeamDose(beam, dose.reshape(terma.shape), terma, rho, origin, h)


def influence_matrix(
    density: Volume, beams: list[Beam], kernel: Kernel, voxels: torch.Tensor,
    beamlets_at_once: int = 64, **options,
) -> torch.Tensor:
    """
    The dose of every beamlet, beam after beam, in some of the density's voxels,
    given as flat indices: [voxel, beamlet]. options are beam_dose's. beamlets_at_once
    limits the memory that a wide beam needs.
    """
    positions = density.positions(voxels)
    # filled in place: joining the beams afterwards would need twice the memory
    out = torch.empty(len(positions), sum(len(b.beamlets) for b in beams), device=positions.device)
    first = 0
    for beam in beams:
        for start in range(0, len(beam.beamlets), beamlets_at_once):
            part = replace(beam, beamlets=beam.beamlets[start : start + beamlets_at_once])
            last = first + len(part.beamlets)
            out[:, first:last] = beam_dose(density, part, kernel, **options).at(positions)
            first = last
    return out
