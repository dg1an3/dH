"""Tests of the measured breathing in lung_4d.py, on made-up phases."""

import numpy as np
import pytest
import torch

from pybrimstone.lung_4d import (
    SPACING, MeasuredBreathing, Scan, dose_over_breath, register, warp,
)
from pybrimstone.lung_plan import Breathing, mobility

SHAPE = (24, 48, 48)


def positions(shape=SHAPE):
    return torch.stack(torch.meshgrid(*[(torch.arange(n) - (n - 1) / 2) * SPACING for n in shape],
                                      indexing="ij"))


def chest(down=0.0):
    """HU: a body with two lungs that have vessels, and a tumour that is down mm lower."""
    z, y, x = positions()
    hu = torch.full(SHAPE, -1000.0)
    body = (x / 66) ** 2 + (y / 54) ** 2 < 1
    hu[body] = 40.0
    lungs = [((x - s * 28) / 24) ** 2 + (y / 36) ** 2 < 1 for s in (1, -1)]
    moved = z + down
    vessels = 150 * torch.sin(x / 5) * torch.sin(y / 6) * torch.sin(moved / 7)
    for lung in lungs:
        hu[lung] = (-800 + vessels)[lung]
    tumour = (x - 30) ** 2 + y**2 + moved**2 < 14**2
    hu[tumour] = 40.0
    return hu, tumour, body


def test_register_finds_the_motion():
    (fixed, tumour, _), (moving, lower, _) = chest(), chest(down=6.0)
    motion = register(fixed, moving)
    # x and y stay, and the tumour goes to the feet
    assert motion[:, tumour].mean(1).tolist() == pytest.approx([0, 0, -6], abs=0.8)
    before, after = (float((v - fixed)[tumour | lower].abs().mean())
                     for v in (moving, warp(moving, motion)))
    assert after < 0.4 * before


def test_warp():
    z, _, _ = positions()
    motion = torch.zeros(3, *SHAPE)
    motion[2] = 4.5
    out = warp(z, motion)
    assert torch.allclose(out[:-2], z[:-2] + 4.5, atol=1e-3)
    assert torch.allclose(out[-1], z[-1])  # the nearest, beyond the edge


@pytest.mark.parametrize("thin", [False, True])
def test_body_has_the_lungs(thin):
    # the lung must not be left outside where the chest wall is only a voxel
    pytest.importorskip("scipy")
    z, y, x = positions((16, 84, 120))
    body = (x / 165) ** 2 + (y / 105) ** 2 < 1
    lung = ((x.abs() - 75) / 55) ** 2 + (y / 75) ** 2 < 1
    if thin:
        lung |= (x > 75) & (y.abs() < 8) & (x < 160)
    hu = torch.full(body.shape, -1000.0)
    hu[body] = 40.0
    hu[lung] = -800.0
    hu[:, -4:-2, 10:-10] = 200.0  # a couch behind
    found = Scan("", ["00"], hu[None], (0, 0, 0), {}).body("00")
    assert float((found & body).sum()) > 0.97 * float(body.sum())
    assert float((found & ~body).sum()) < 0.05 * float(body.sum())


def test_measured_breathing_is_as_the_same_simple_one():
    _, tumour, body = chest()
    masks = {"GTV": tumour, "Body": body}
    simple = Breathing(12.0, phases=4)
    motion = 12 * simple.path()[:, :, None, None, None] * mobility(masks, SPACING)
    dose = torch.rand(1, int(body.sum()))
    first, second = (b.scenarios(masks, SPACING, 4.0, count=4, seed=3)(dose)
                     for b in (simple, MeasuredBreathing(motion)))
    assert torch.allclose(first, second, atol=1e-5)


def test_dose_over_breath():
    z, _, _ = positions()
    _, _, body = chest()
    inner = (positions()[0].abs() < 20)[body]
    motion = torch.zeros(2, 3, *SHAPE)
    motion[0, 2], motion[1, 2] = 6.0, -3.0
    phases = [(100 + z)[None], (100 + 2 * z)[None]]  # they differ, unlike a moved dose
    out = dose_over_breath(phases, motion, body, torch.tensor([0.0, 0.0, 1.0]))[0]
    expected = ((100 + z + 7) + (100 + 2 * (z - 2))) / 2
    assert torch.allclose(out[inner], expected[body][inner], rtol=1e-4)


def test_load(tmp_path):
    pydicom = pytest.importorskip("pydicom")
    pytest.importorskip("PIL")
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

    def save(data, path):
        data.file_meta = FileMetaDataset()
        data.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        data.file_meta.MediaStorageSOPClassUID = data.SOPClassUID = CTImageStorage
        data.file_meta.MediaStorageSOPInstanceUID = data.SOPInstanceUID = generate_uid()
        path.parent.mkdir(parents=True, exist_ok=True)
        pydicom.dcmwrite(path, data, enforce_file_format=True)

    folder = tmp_path / "P1" / "scan1"
    for phase, low in (("00", -20.0), ("50", -14.0)):
        for n in range(20):
            data = Dataset()
            data.Rows = data.Columns = 64
            data.PixelSpacing, data.ImagePositionPatient = [1.5, 1.5], [-47.25, -47.25, 3.0 * n - 30]
            data.RescaleSlope, data.RescaleIntercept = 1, -1000
            data.SamplesPerPixel, data.PhotometricInterpretation = 1, "MONOCHROME2"
            data.BitsAllocated, data.BitsStored, data.HighBit = 16, 16, 15
            data.PixelRepresentation = 0
            data.PixelData = np.full((64, 64), 100 * n, dtype=np.uint16).tobytes()
            save(data, folder / f"CT_{phase}" / f"{n}.dcm")
        data, roi, name = Dataset(), Dataset(), Dataset()
        name.ROINumber, name.ROIName = 1, {"00": "Tumor_c00", "50": "Tumor__c50"}[phase]  # some have both
        roi.ReferencedROINumber, roi.ContourSequence = 1, []
        for n in range(4):
            loop, z = Dataset(), low + 2 + 3.0 * n - (low + 2) % 3
            loop.ContourData = [-12, -6, z, 12, -6, z, 12, 6, z, -12, 6, z]
            roi.ContourSequence.append(loop)
        data.StructureSetROISequence, data.ROIContourSequence = [name], [roi]
        save(data, folder / f"RTSTRUCT_{phase}" / "1.dcm")

    scan = Scan.load(folder, shape=(12, 24, 24))
    assert scan.name == "P1" and scan.phases == ["00", "50"]
    # each slice has its own HU, so the grid must have kept them in order
    z = scan.origin[2] + SPACING * torch.arange(12)
    assert torch.allclose(scan.hu[0].mean((1, 2)), 100 * (z.float() + 30) / 3 - 1000, atol=0.5)
    first, second = (scan.masks["Tumor"][phase] for phase in scan.phases)
    assert float(first.sum()) * 27 == pytest.approx(24 * 12 * 12, rel=0.3)
    centres = [float(m.nonzero()[:, 0].float().mean()) * SPACING for m in (first, second)]
    assert centres[1] - centres[0] == pytest.approx(6)
    one = Scan.load(folder, shape=(12, 24, 24), phases=["50"])
    assert one.phases == ["50"] and len(one.hu) == 1 and list(one.masks["Tumor"]) == ["50"]
