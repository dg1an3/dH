"""Tests of when to make a new plan, in replanning.py, on a made-up patient."""

import json

import numpy as np
import pytest
import torch

pytest.importorskip("scipy")
from pybrimstone import replanning  # noqa: E402
from pybrimstone.lung_4d import Scan  # noqa: E402
from pybrimstone.lung_plan import make_plan  # noqa: E402
from pybrimstone.plan_library import Recipe  # noqa: E402
from pybrimstone.replanning import (  # noqa: E402
    Course, PlannedDose, Planner, Rule, Visit, centre, coverage, fit_others, follow, measure,
    middle_phase, problem, structures, usable)
from pybrimstone.tumour_drift import Drift  # noqa: E402

DRIFT = Drift(np.full(3, 1.0), np.full(3, 1.0))


def box(name="a", x=0.0, half=15.0):
    """60 Gy within half of x in each direction, and nothing outside."""
    at = (torch.arange(40) - 19.5) * 3
    inside = [(at - c).abs() < half for c in (0, 0, x)]
    gy = 60.0 * (inside[0][:, None, None] & inside[1][None, :, None] & inside[2][None, None])
    return PlannedDose(name, gy, np.full(3, -19.5 * 3))


def seen(name="a", week=0.0, x=0.0, breath=((0.0, 0.0, 0.0),)):
    points = torch.cartesian_prod(*[torch.tensor([-3.0, 0.0, 3.0])] * 3)
    return Visit(name, week, np.array([x, 0, 0]), points + torch.tensor([x, 0, 0]),
                 torch.tensor(breath))


def test_coverage():
    assert coverage(box(), seen(), 0.0) == 100
    assert coverage(box(), seen(x=15.0), 0.0) == 0
    assert coverage(box(x=15.0), seen(x=15.0), 0.0) == 100
    # the drift is from where the visit has the tumour
    assert coverage(box(x=15.0), seen(), 0.0, mean=(15, 0, 0)) == 100
    # the tumour has 9 mm of room, or 1.5 standard deviations to each side
    wide = coverage(box(), seen(), 0.0, deviation=(6.0, 0, 0))
    assert wide == pytest.approx(86.6, abs=5)
    assert coverage(box(), seen(), 6.0) < wide  # in all directions
    # the dose is the mean over the breath, and half of this one is outside
    assert coverage(box(), seen(breath=((0.0, 0, 0), (30.0, 0, 0))), 0.0) == 0


def never():
    raise AssertionError("this does not need a plan")


def test_gain_replans_if_it_helps():
    course = Course(DRIFT, setup_sigma=2.0)
    first = course.observe(seen("a"), 1.0, lambda: box("a"))
    assert first.replan and first.plan == "a" and first.new > 90
    same = course.observe(seen("b", 1.0), 2.0, never)  # nothing to gain
    assert not same.replan and same.plan == "a" and same.new is None and same.moved == 0
    moved = course.observe(seen("c", 2.0, x=18.0), 3.0, lambda: box("c", 18.0))
    assert moved.replan and course.plan.name == "c" and moved.new > moved.kept + 10
    assert moved.today < 1 and moved.moved == pytest.approx(18)
    # the belief is that the tumour is between where it was and is
    assert moved.kept > 0
    # a new plan that is as bad is not taken
    again = course.observe(seen("d", 3.0, x=-15.0), 4.0, lambda: box("d", 18.0))
    assert not again.replan and again.plan == "c" and again.new == again.kept


def test_today_looks_at_this_scan():
    course = Course(DRIFT, Rule("today", 80.0), setup_sigma=2.0)
    course.observe(seen("a"), 1.0, lambda: box("a"))
    assert not course.observe(seen("b", 1.0, x=2.0), 2.0, never).replan
    assert course.observe(seen("c", 2.0, x=18.0), 3.0, lambda: box("c", 18.0)).replan
    with pytest.raises(ValueError, match="later"):
        course.observe(seen("d", 2.0), 3.0, never)
    with pytest.raises(ValueError, match="rule"):
        Rule("other")


def square(x, y, z, half=6.0):
    return np.array([[x - half, y - half, z], [x + half, y - half, z],
                     [x + half, y + half, z], [x - half, y + half, z]])


def test_centre():
    loops = [square(10, 20, 0), square(13, 20, 3)[::-1]]
    assert np.allclose(centre(loops), [11.5, 20, 1.5])
    assert np.allclose(centre([square(0, 0, 0, 6), square(0, 0, 3, 3)]), [0, 0, 0.6])


def scan(name, day, tumour=0.0, carina=0.0, bone=0.0):
    return {"scan": name, "date": f"2000-01-{day:02d}", "Vertebra": {"00": [bone, 0, 0]},
            "Tumor": {"00": [bone + tumour, 0, 0]}, "Carina": {"00": [bone + carina, 0, 0]}}


def test_unusable_scans():
    scans = [scan("scan1", 1), scan("scan2", 8, bone=300.0), scan("scan3", 15, carina=30.0),
             scan("scan4", 8), {"scan": "scan5", "date": "2000-01-20"}, scan("scan6", 22)]
    assert [s["scan"] for s in usable(scans)] == ["scan1", "scan2", "scan6"]
    assert "same vertebra" in problem(scans[2], scans[:2])
    assert "not later" in problem(scans[3], scans[:2])
    assert "Tumor and Vertebra" in problem(scans[4], scans[:2])


def test_others_do_not_include_the_patient(monkeypatch):
    shown = []
    monkeypatch.setattr(Drift, "fit", lambda patients: shown.extend(patients))
    fit_others({"me": [scan("scan1", 1), scan("scan2", 8, 50.0)],
                "other": [scan("scan1", 1), scan("scan2", 15, 4.0)],
                "once": [scan("scan1", 1)]}, "me")
    (week, at), = shown
    assert np.allclose(week, [0, 2]) and np.allclose(at[:, 0], [0, 4])


@pytest.fixture
def patient(tmp_path):
    """Contours of 4 scans, of which the third has another vertebra. The patient is moved in the
    scanner by 100 mm in the second, and the tumour by 21 mm in the last."""
    pydicom = pytest.importorskip("pydicom")
    pytest.importorskip("PIL")
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid

    folder = tmp_path / "P1"
    for number, day, bed, tumour, carina in (
            (1, 1, 0, 0, 0), (2, 8, 100, 0, 0), (3, 15, 0, 0, 40), (4, 22, 0, 21, 0)):
        for phase, up in (("00", -3), ("30", 0), ("50", 3)):
            shapes = {"Tumor": (30 + tumour, 0, up), "Vertebra": (0, 30, 0),
                      "Carina": (carina, 0, 0)}
            if number == 1 and phase == "30":
                shapes["Cord"] = (0, 42, 0)
            data = Dataset()
            data.SOPClassUID = "1.2.840.10008.5.1.4.1.1.481.3"
            data.SOPInstanceUID = generate_uid()
            data.StudyDate = f"200001{day:02d}"
            data.StructureSetROISequence, data.ROIContourSequence = [], []
            for n, (name, (x, y, z)) in enumerate(shapes.items()):
                roi, contours = Dataset(), Dataset()
                roi.ROINumber, roi.ROIName = n, f"{name}_c{phase}"
                contours.ReferencedROINumber, contours.ContourSequence = n, []
                for dz in (-3, 0, 3):
                    loop = Dataset()
                    loop.ContourData = square(x + bed, y, z + dz).flatten().tolist()
                    contours.ContourSequence.append(loop)
                data.StructureSetROISequence.append(roi)
                data.ROIContourSequence.append(contours)
            data.file_meta = FileMetaDataset()
            data.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
            data.file_meta.MediaStorageSOPClassUID = data.SOPClassUID
            data.file_meta.MediaStorageSOPInstanceUID = data.SOPInstanceUID
            path = folder / f"scan{number}" / f"RTSTRUCT_{phase}" / "1.dcm"
            path.parent.mkdir(parents=True)
            pydicom.dcmwrite(path, data, enforce_file_format=True)
    return folder


class Fake(Planner):
    """Plans with a dose on the tumour."""

    def __init__(self, folder, out):
        super().__init__(folder, out, None, Recipe(), "cpu")
        self.made = []

    def make(self, scan, before):
        self.made.append(scan["scan"])
        return self.load(scan["scan"])

    def load(self, name):
        plan = box(name, 51.0 if name == "scan4" else 30.0)
        plan.origin = plan.origin + np.array([0, -30.0, 0])  # the tumour is 30 mm before the bone
        return plan


def test_follow(patient, tmp_path):
    scans, planner, told = measure(patient), Fake(patient, tmp_path), []
    assert [s["date"] for s in scans] == [f"2000-01-{d:02d}" for d in (1, 8, 15, 22)]
    assert middle_phase(scans[0]) == "30"
    options = dict(setup_sigma=2.0, tell=told.append)
    follow(patient, scans[:2], DRIFT, planner, Rule(), **options)
    assert [d["replan"] for d in told] == [True, False] and planner.made == ["scan1"]
    assert told[1]["today"] > 90 and told[1]["next"] == "2000-01-15"
    told.clear()
    done = follow(patient, scans, DRIFT, planner, Rule(), **options)  # two more scans
    assert [d["scan"] for d in told] == ["scan3", "scan4"] and len(done) == 4
    assert "same vertebra" in told[0]["skipped"]
    assert told[1]["replan"] and told[1]["today"] == 0 and planner.made == ["scan1", "scan4"]
    assert told[1]["moved"] == pytest.approx(21)
    assert json.loads((tmp_path / "course.json").read_text())["decisions"] == done
    # all at once is the same, but for the date of the next scan, which is known then
    other = tmp_path / "other"
    other.mkdir()
    again = follow(patient, scans, DRIFT, Fake(patient, other), Rule(), setup_sigma=2.0)
    assert [d.get("plan") for d in again] == ["scan1", "scan1", None, "scan4"]
    with pytest.raises(ValueError, match="another folder"):
        follow(patient, scans, DRIFT, planner, Rule("today", 80.0), **options)


def grid(x):
    """A CT of water around a tumour at x, without the other contours."""
    hu = torch.full((1, 24, 48, 48), -1000.0)
    hu[:, :, 6:42, 4:44] = 0
    origin = (x - 23.5 * 3, 15 - 23.5 * 3, -11.5 * 3)
    gtv = torch.zeros(24, 48, 48, dtype=torch.bool)
    gtv[10:14, 16:21, 22:26] = True
    return Scan("P1", ["30"], hu, origin, {"Tumor": {"30": gtv}})


def test_structures_are_borrowed(patient):
    scans, image = measure(patient), grid(130.0)
    masks, borrowed = structures(patient, image, "30", scans[1], scans[:1])
    assert borrowed == {"SpinalCord": "scan1 30%"}
    assert torch.equal(masks["GTV"], image.masks["Tumor"]["30"])
    z, y, x = (float(v) for v in masks["SpinalCord"].nonzero().float().mean(0))
    assert masks["SpinalCord"].any(2).any(1).sum() == 3  # slices, though they are between the grid's
    # where it is from the vertebra, which the bed has moved by 100 mm
    at = np.array([x, y, z]) * 3 + image.origin
    assert np.allclose(at, [100, 42, 0], atol=2)


def test_planner_makes_and_keeps_plans(patient, tmp_path, monkeypatch):
    scans, asked = measure(patient), []
    with pytest.raises(FileNotFoundError, match="CT_30"):
        Planner(patient, tmp_path, None, Recipe(), "cpu").make(scans[1], scans[:1])
    (patient / "scan2" / "CT_30").mkdir()
    monkeypatch.setattr(replanning.Scan, "load", lambda *args, **options: grid(130.0))

    def plan(case):
        asked.append(case)
        return make_plan(case, steps=2, levels=1, beams=3, beamlet=12.0, margin=6.0, azimuths=4,
                         reach=30.0)

    planner = Planner(patient, tmp_path, plan, Recipe(), "cpu")
    made, kept = (planner.make(scans[1], scans[:1]) for _ in range(2))
    assert len(asked) == 1 and torch.equal(made.gy, kept.gy) and float(made.gy.max()) > 10
    assert np.allclose(made.origin, np.array(grid(130.0).origin) - [100, 30, 0])
    about = json.loads((tmp_path / "scan2.json").read_text())
    assert about["contours from"] == {"SpinalCord": "scan1 30%"} and "Heart" in about["no contours"]
