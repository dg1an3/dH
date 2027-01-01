"""
Checks of the 3D dose calculation in torch_dose.py: against RtModel's beamlets,
exact results for energy and attenuation, and a random simulation.

data/phantom_beamlets is the "beamlets" folder of `plan_export --phantom`, with
every sixth beamlet: the first beam of the plan in data/phantom_plan.
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest
import torch

from pybrimstone import torch_dose
from pybrimstone.torch_dose import RTMODEL_MU, Beam, Kernel, Volume, beam_dose, influence_matrix

DATA = Path(__file__).parent / "data" / "phantom_beamlets"


def box(density, spacing=5.0):
    """A volume centred on 0, from densities [z, y, x]."""
    values = torch.as_tensor(density, dtype=torch.float32)
    origin = tuple(-(n - 1) / 2 * spacing for n in reversed(values.shape))
    return Volume(values, (spacing,) * 3, origin)


def field(width, gantry=0.0, isocentre=(0.0, 0.0, 0.0), **options):
    """A beam with a single square beamlet."""
    return Beam(gantry, isocentre, np.zeros((1, 2)), (width, width), **options)


@pytest.mark.parametrize("energy", [2, 6, 15])
def test_kernel(energy):
    kernel = Kernel.load(energy)
    # the angles increase from forward to backward, and energy only accumulates
    assert 0 < kernel.angles[0] < kernel.angles[-1] < math.pi + 1e-3
    assert (np.diff(kernel.angles) > 0).all() and (np.diff(kernel.radii) > 0).all()
    assert (np.diff(kernel.cumulative, axis=1) >= 0).all()
    assert 0.9 < kernel.cumulative[:, -1].sum() < 1


def test_merged_kernel():
    kernel = Kernel.load(6)
    fewer = kernel.merged(5)
    assert len(fewer.angles) == 5 and (np.diff(fewer.angles) > 0).all()
    assert np.allclose(fewer.cumulative.sum(0), kernel.cumulative.sum(0))
    same = kernel.merged(100)
    assert np.allclose(same.angles, kernel.angles) and len(same.angles) == len(kernel.angles)


def test_fewer_directions_give_the_same_field():
    density = np.ones((40, 40, 40))
    density[:, 15:25] = 0.25  # as lung
    volume, kernel = box(density), Kernel.load(6)
    full, fewer = (beam_dose(volume, field(60.0), kernel, **options).dose[0]
                   for options in ({}, dict(azimuths=4, cones=12)))
    # 4.2% in the worst voxel, and much less in nearly all
    assert float((fewer - full).abs().max() / full.max()) < 0.05
    assert float(((fewer - full) ** 2).mean().sqrt() / full.max()) < 0.004


def test_terma_follows_attenuation_and_distance():
    kernel = Kernel.load(6)
    density = torch.ones(9, 41, 9)
    density[:, 10:20] = 0.3
    result = beam_dose(box(density), field(30.0), kernel, azimuths=4, reach=20)
    centre = [round(-result.origin[i] / 5) for i in (1, 2)]
    terma = result.terma[0, :, centre[0], centre[1]]
    w = np.arange(41) * 5.0 - 100
    column = density[0, :, 0].double().numpy()
    depth = (np.cumsum(column) - column / 2) * 0.5
    expected = kernel.mu * np.exp(-kernel.mu * depth) * (1000 / (1000 + w)) ** 2
    assert terma.numpy() == pytest.approx(expected, rel=1e-4)


def test_6mv_depth_dose():
    # a 10 x 10 cm field on water, 100 cm from the source at 10 cm depth. Real beams have
    # their maximum near 1.5 cm, and about 67% of it at 10 cm
    water = box(torch.ones(41, 41, 41))
    result = beam_dose(water, field(100.0), Kernel.load(6), rays_at_once=32)
    c = result.dose.shape[2] // 2
    dose = result.dose[0, :, c, c].numpy()
    depth = np.arange(41) * 0.5 + 0.25
    assert 1 < depth[dose.argmax()] < 2
    assert np.interp(10, depth, dose) / dose.max() == pytest.approx(0.67, abs=0.03)


def test_all_energy_is_deposited():
    # in a volume that is large enough to stop all that travels up to 5 cm
    kernel = Kernel.load(6)
    density = torch.ones(31, 31, 31)
    density[:, 12:16] = 0.25
    result = beam_dose(box(density), field(20.0), kernel, reach=50)
    # ignore what is released near the ends, some of which leaves
    energy = (result.dose[0] * result.density).sum()
    released = (result.terma[0] * result.density).sum(dim=(1, 2))
    within = sum(np.interp(5.0, kernel.radii, cone) for cone in kernel.cumulative)
    assert float(energy) < float(released.sum()) * within
    assert float(energy) > float(released[10:-10].sum()) * within
    assert float(energy) == pytest.approx(float(released.sum()) * within, rel=0.05)


def test_beamlets_add_up_to_the_field():
    kernel = Kernel.load(6)
    water = box(torch.ones(21, 25, 21))
    centres = np.stack(np.meshgrid([-10.0, 0.0, 10.0], [-10.0, 0.0, 10.0]), -1).reshape(-1, 2)
    parts = beam_dose(water, Beam(0, (0, 0, 0), centres, (10, 10)), kernel, azimuths=4)
    whole = beam_dose(water, field(30.0), kernel, azimuths=4)
    assert torch.allclose(parts.dose.sum(0), whole.dose[0], atol=1e-5 * float(whole.dose.max()))


@pytest.mark.parametrize("gantry", [0, 40, 90, 180, 270])
def test_gantry_angles(gantry):
    # a cylinder is the same from every side, and the beam comes from where it should
    x, y = torch.meshgrid(*[torch.arange(41) * 5.0 - 100] * 2, indexing="xy")
    water = box((torch.hypot(x, y) < 80).float().expand(9, -1, -1))
    s, c = math.sin(math.radians(gantry)), math.cos(math.radians(gantry))
    towards_source, left = np.array([s, -c, 0.0]), np.array([c, s, 0.0])
    beam = Beam(gantry, (0, 0, 0), np.array([[0.0, 0.0], [30.0, 0.0]]), (20.0, 20.0))
    points = torch.tensor(np.stack([50 * towards_source, 0 * left, -50 * towards_source,
                                    30 * left, -30 * left]), dtype=torch.float32)
    dose = beam_dose(water, beam, Kernel.load(6), azimuths=4, reach=60).at(points)
    near, centre, far = dose[:3, 0]
    assert near > centre > far > 0.3 * near
    assert dose[3, 1] > 10 * dose[4, 1]
    reference = beam_dose(water, field(20.0), Kernel.load(6), azimuths=4, reach=60)
    expected = reference.at(torch.tensor([[0.0, -50, 0], [0, 0, 0], [0, 50, 0]]))[:, 0]
    assert dose[:3, 0].numpy() == pytest.approx(expected.numpy(), rel=0.02)


def test_covering_reaches_the_target():
    density = box(torch.ones(21, 21, 21))
    z, y, x = torch.meshgrid(*[torch.arange(21) * 5.0 - 50] * 3, indexing="ij")
    target = ((x - 10) / 25) ** 2 + (y / 15) ** 2 + (z / 10) ** 2 < 1
    beam = Beam.covering(target, density, 0, margin=5)
    assert beam.isocentre == pytest.approx((10, 0, 0), abs=1e-4)
    # wider across the patient than along it, and with both margins
    u, v = beam.beamlets.T
    assert 30 <= u.max() <= 35 and u.min() == -u.max()
    assert 10 <= v.max() <= 20 and v.min() == -v.max()
    with pytest.raises(ValueError, match="empty"):
        Beam.covering(target & False, density, 0)


def test_influence_matrix():
    density = box(torch.ones(9, 21, 21))
    beams = [field(10.0), Beam(90, (0, 0, 0), np.array([[0.0, 0.0], [10.0, 0.0]]), (10.0, 10.0))]
    voxels = torch.tensor([4 * 21 * 21 + 10 * 21 + 10, 4 * 21 * 21 + 12 * 21 + 10])
    influence = influence_matrix(density, beams, Kernel.load(6), voxels, azimuths=4, reach=40)
    assert influence.shape == (2, 3)
    assert influence[0, 0] == pytest.approx(float(influence[0, 1]), rel=1e-3)  # the centre
    assert influence[1, 2] > 5 * influence[1, 1]  # 10 mm to the back: u at gantry 90
    parts = influence_matrix(density, beams, Kernel.load(6), voxels, beamlets_at_once=1,
                             azimuths=4, reach=40)
    assert torch.allclose(parts, influence, rtol=1e-3)


def simulate(density, kernel, width, packets, seed=1):
    """
    Dose from random packets of energy, for layers of density across a beam along y.
    It shares only the kernel with beam_dose, and has no grid but for the result.
    """
    rng = np.random.default_rng(seed)
    n, h = len(density), 5.0
    edges = np.arange(n + 1) * h - n * h / 2
    depths = np.concatenate([[0], np.cumsum(density)]) * h / 10
    # where each is released: a point source, with exponential attenuation
    absorbed = 1 - np.exp(-kernel.mu * depths[-1])
    depth = -np.log(1 - rng.random(packets) * absorbed) / kernel.mu
    w = np.interp(depth, depths, edges)
    u, v = (rng.random((2, packets)) - 0.5) * width * (1 + w / 1000)
    # how it travels: a cone, a direction in it, and a distance
    shells = np.diff(kernel.cumulative, axis=1)
    chosen = rng.choice(shells.size, packets, p=shells.ravel() / shells.sum())
    cone, shell = np.divmod(chosen, shells.shape[1])
    middle = (kernel.angles[1:] + kernel.angles[:-1]) / 2
    cosines = np.cos(np.concatenate([[0], middle, [math.pi]]))
    cosine = cosines[cone] + (cosines[cone + 1] - cosines[cone]) * rng.random(packets)
    sine, turn = np.sqrt(1 - cosine**2), 2 * math.pi * rng.random(packets)
    radius = kernel.radii[shell] + np.diff(kernel.radii)[shell] * rng.random(packets)
    # density-weighted distance along the beam tells where it stops
    end = depth + radius * cosine
    stop = np.interp(end, depths, edges)
    local = np.asarray(density)[np.clip(((w - edges[0]) // h).astype(int), 0, n - 1)]
    travelled = np.where(np.abs(cosine) > 1e-3, (stop - w) / np.where(cosine == 0, 1, cosine),
                         radius * 10 / local)
    points = np.stack([stop, u + travelled * sine * np.cos(turn),
                       v + travelled * sine * np.sin(turn)], 1)
    points = points[(end > 0) & (end < depths[-1])]
    counts, _ = np.histogramdd(points, [edges] * 3)
    energy = counts / packets * absorbed * shells.sum() * width**2 * 10 / h**3
    # it is the same on both sides, and in u and v
    energy = (energy + energy[:, ::-1] + energy[:, :, ::-1] + energy[:, ::-1, ::-1]) / 4
    energy = (energy + energy.transpose(0, 2, 1)) / 2
    return energy / np.asarray(density)[:, None, None]


@pytest.mark.parametrize("lung", [False, True])
def test_matches_a_random_simulation(lung):
    kernel = Kernel.load(6)
    layers = np.ones(41)
    if lung:
        layers[12:24] = 0.25
    expected = simulate(layers, kernel, 30.0, 4_000_000)
    density = box(torch.tensor(layers)[None, :, None].expand(41, -1, 41))
    result = beam_dose(density, field(30.0), kernel, margin=60)
    size = result.dose.shape[2]
    edge = (41 - size) // 2
    expected = expected[:, edge : edge + size, edge : edge + size]
    error = (result.dose[0].numpy() - expected) / expected.max()
    print(np.sqrt((error[expected > 0.05 * expected.max()] ** 2).mean()))
    assert np.sqrt((error[expected > 0.05 * expected.max()] ** 2).mean()) < 0.02
    # along the centre, where the average of 9 voxels has less noise
    c = size // 2
    centre = error[:, c - 1 : c + 2, c - 1 : c + 2].mean((1, 2))
    print(centre.round(3))
    assert np.abs(centre).max() < 0.03


def test_dose_reaches_other_slices():
    # what RtModel leaves out. This beamlet is 1.6 voxels wide, as 5 mm is for 3 mm voxels
    kernel = Kernel.load(6)
    result = beam_dose(box(torch.ones(41, 41, 41)), field(8.0), kernel, margin=60)
    c = result.dose.shape[2] // 2
    dose = result.dose[0].numpy()
    assert np.allclose(dose, dose.transpose(0, 2, 1), atol=1e-4 * dose.max())  # u and v alike
    expected = simulate(np.ones(41), kernel, 8.0, 4_000_000)
    # the average from 5 to 15 cm deep, in the beamlet's slice and the ones above
    ours = dose[10:31, c, c : c + 5].mean(0)
    theirs = expected[10:31, 20, 20:25].mean(0)
    print(ours / theirs[0], theirs / theirs[0])
    assert ours / theirs[0] == pytest.approx(theirs / theirs[0], abs=0.03)
    assert ours[2:] == pytest.approx(theirs[2:], rel=0.5) and (ours[2:] > 0).all()


def test_matches_rtmodel(monkeypatch):
    """
    RtModel's beamlets, when restricted as they are: to one slice, two scatter
    directions in it, 4 cm, and spread as in water.

    It also differs in three details, which are repeated here: a ray's energy is
    shared between neighbouring voxels, distances in the kernel are rounded to 1 mm,
    and each cone has the angle of the next one (SetupRadialLUT starts at 1).

    What is left: it blurs the density at the surface, and its dose falls 4% less over
    12 cm, as it stops the rays that reach the outer ones of the phantom's 4 slices.
    """
    geometry = json.loads((DATA / "beamlets.json").read_text())
    h, (x, y) = geometry["spacing"], geometry["isocentre"]
    density = torch.from_numpy(np.load(DATA / "density.npy"))
    expected = np.load(DATA / "dose.npy")  # [beamlet, y, x], x is along the beam

    def shared(centres, low, high, spacing):
        def integral(t):  # of the part that a ray at t gives to a voxel at 0
            t = t.clamp(-1, 1)
            return t - t.abs() * t / 2
        return integral((high - centres) / spacing) - integral((low - centres) / spacing)

    monkeypatch.setattr(torch_dose, "_covered", shared)
    kernel = Kernel.load(6, mu=RTMODEL_MU[6])
    radii = np.arange(0, 12, 0.025)
    nearest = np.floor(radii * 10 + 0.5) / 10
    kernel = Kernel(
        np.append(kernel.angles[1:], 0), radii,
        np.stack([np.interp(nearest, kernel.radii, cone) for cone in kernel.cumulative]),
        kernel.mu,
    )
    # gantry -90 is a beam along x, for which u is -y
    u = -(np.arange(len(expected)) - len(expected) // 2) * 24.0
    beam = Beam(-90, (0, 0, 0), np.stack([u, 0 * u], 1), (4.0, 20.0))
    volume = Volume(density[None], (h,) * 3, (-x * h, -y * h, 0.0))
    result = beam_dose(volume, beam, kernel, azimuths=2, reach=40,
                       density_scaling=False, stagger=False)
    index = torch.cartesian_prod(torch.arange(density.shape[0]), torch.arange(density.shape[1]))
    points = torch.stack([(index[:, 1] - x) * h, (index[:, 0] - y) * h, 0.0 * index[:, 0]], 1)
    dose = result.at(points.float()).T.reshape(expected.shape).numpy()
    # voxels that are not next to the surface
    inside = -torch.nn.functional.max_pool2d(-density[None], 3, 1, 1)[0].numpy() > 0.99
    for ours, theirs in zip(dose, expected):
        ours, theirs = ours[inside], theirs[inside]
        ours = ours * (ours * theirs).sum() / (ours**2).sum()  # theirs has its maximum at 1
        error = ours - theirs
        print(abs(error).max(), np.sqrt((error[theirs > 0.05] ** 2).mean()))
        assert np.sqrt((error[theirs > 0.05] ** 2).mean()) < 0.025
        assert np.abs(error).max() < 0.07  # single voxels at the beamlet's edge
