"""
Decides after each scan during the treatment whether to keep the plan or make a new one.

    python -m pybrimstone.replanning measure 4D-LUNG positions.json
    python -m pybrimstone.replanning follow 4D-LUNG/110_HM10395 positions.json MODELS OUT

Each scan updates the belief about the tumour's drift (tumour_drift.py), which predicts how often
a plan will cover the tumour at the next one. By default there is a new plan if that is
predicted to cover it in 10% more of the cases. See notes/replanning.md, which also has
the limits of this: it is for research, and nobody has checked it for patients.

follow goes on where it stopped, so it can be run again after each scan. MODELS are those of
weight_prediction.py. It needs scipy, pydicom and Pillow.
"""

from __future__ import annotations

import argparse
import gc
import json
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import numpy as np
import torch

from .lung_4d import NAMES, SPACING, Scan, _contours, _fill
from .lung_plan import PRESCRIPTION, LungPlan, statistics
from .plan_library import Recipe, moved_statistics
from .torch_dose import _sample
from .torch_opt import default_device
from .tumour_drift import Drift

ENOUGH = 0.95 * PRESCRIPTION  # Gy, for 98% of the tumour
LANDMARK = 12.0  # mm that the carina can be from where it was: more is another vertebra


@dataclass
class Visit:
    """What a scan tells of the tumour. Positions are in mm from the vertebra, x, y, z."""

    name: str
    week: float  # from the first scan
    position: np.ndarray  # [xyz] of its centre, the mean over the breath
    points: torch.Tensor  # [voxel, xyz] of it in one phase
    breath: torch.Tensor  # [phase, xyz], how far its centre is from there in each phase


@dataclass
class PlannedDose:
    name: str  # of the scan that the plan was made on
    gy: torch.Tensor  # [z, y, x]
    origin: np.ndarray  # [xyz] of the first voxel, mm from the vertebra
    spacing: float = SPACING


@dataclass
class Rule:
    """
    When to make a new plan. "gain": if it is predicted to cover the tumour in more than
    threshold % more of the cases at the next scan. "today": if the plan in use covers it in
    less than threshold % on this scan, which needs no belief.
    """

    kind: str = "gain"
    threshold: float = 10.0

    def __post_init__(self):
        if self.kind not in ("gain", "today"):
            raise ValueError(f"the rule is gain or today, not {self.kind}")


@dataclass
class Decision:
    scan: str
    replan: bool
    reason: str
    plan: str  # the scan of the plan to use from now on
    moved: float | None = None  # mm, the tumour from where the plan in use had it
    today: float | None = None  # % covered by the plan in use on this scan
    kept: float | None = None  # % predicted for the next scan with that plan
    new: float | None = None  # % predicted with a new plan, if one was made


def coverage(
    plan: PlannedDose, visit: Visit, setup_sigma: float, mean=(0.0, 0.0, 0.0),
    deviation=(0.0, 0.0, 0.0), count: int = 1200, seed: int = 0,
) -> float:
    """
    The % of setup shifts in which 98% of the tumour gets enough dose over a breath, if it
    also drifts from where the visit has it, by a Gaussian with a mean and standard deviation
    [xyz]. All plans get the same shifts, so that little of their difference is chance. The
    dose moves with the vertebra.
    """
    random = np.random.default_rng(seed)
    setup, drift = random.standard_normal((2, count, 3))
    shifts = torch.as_tensor(setup_sigma * setup + np.asarray(mean) + np.asarray(deviation) * drift,
                             dtype=torch.float32, device=plan.gy.device)
    tissue = (visit.points[None] + visit.breath[:, None]).to(shifts)  # [phase, voxel, xyz]
    tissue = tissue - torch.as_tensor(plan.origin, dtype=torch.float32, device=shifts.device)
    lowest = []
    for part in shifts.split(20):  # a few at a time, for the memory
        index = ((tissue + part[:, None, None]) / plan.spacing).flip(-1)
        dose = _sample(plan.gy[None].float(), index)[0].mean(1)
        lowest.append(torch.quantile(dose, 0.02, dim=1))
    return 100 * float((torch.cat(lowest) >= ENOUGH).float().mean())


@dataclass
class Course:
    """The scans of a patient so far, and the plan in use. drift is that of other patients."""

    drift: Drift
    rule: Rule = field(default_factory=Rule)
    setup_sigma: float = Recipe.setup_sigma
    visits: list[Visit] = field(default_factory=list)
    plan: PlannedDose | None = None

    def add(self, visit: Visit) -> None:
        if self.visits and visit.week <= self.visits[-1].week:
            raise ValueError(f"{visit.name} is not later than {self.visits[-1].name}")
        self.visits.append(visit)

    def predicted(self, plan: PlannedDose, week: float) -> float:
        """The % that plan covers at a later week, by the belief from all visits."""
        positions = np.stack([v.position for v in self.visits])
        belief = self.drift.belief(np.array([v.week for v in self.visits]), positions, week)
        return coverage(plan, self.visits[-1], self.setup_sigma,
                        belief.mean[0] - (positions[-1] - positions[0]),
                        np.sqrt(belief.covariance[:, 0, 0]))

    def observe(self, visit: Visit, week: float, make: Callable[[], PlannedDose]) -> Decision:
        """Adds a visit and decides for the time up to the next one, at week. make() makes a plan
        on this scan, and is only called if the decision needs it."""
        self.add(visit)
        if self.plan is None:
            self.plan = make()
            return Decision(visit.name, True, "the first plan", visit.name,
                            new=self.predicted(self.plan, week))
        before = next(v for v in self.visits if v.name == self.plan.name)
        today = coverage(self.plan, visit, self.setup_sigma)
        kept, new, limit = self.predicted(self.plan, week), None, self.rule.threshold
        if self.rule.kind == "today":
            replan = today < limit
            reason = f"the plan covers {today:.0f}% today, {limit:g}% is asked for"
        elif kept + limit >= 100:
            replan, reason = False, f"{kept:.0f}% is predicted, so no plan can gain {limit:g}"
        else:
            replan = True  # if the new plan is good enough, below
        plan = make() if replan else None
        if plan:
            new = self.predicted(plan, week)
            if self.rule.kind == "gain":
                replan = new - kept > limit
                reason = (f"a new plan is predicted to cover {new:.0f}%, and this one {kept:.0f}%: "
                          f"{'more' if replan else 'not more'} than {limit:g} better")
        if replan:
            self.plan = plan
        return Decision(visit.name, replan, reason, self.plan.name,
                        float(np.linalg.norm(visit.position - before.position)), today, kept, new)


def centre(loops: list[np.ndarray]) -> np.ndarray:
    """[xyz] of the volume inside the loops [point, xyz], which are in equally thick slices."""
    areas, centres = [], []
    for loop in loops:
        x, y = loop[:, 0], loop[:, 1]
        after = np.roll(loop, -1, 0)
        cross = x * after[:, 1] - after[:, 0] * y
        area = cross.sum() / 2
        if abs(area) > 1e-3:
            areas.append(abs(area))
            centres.append([((x + after[:, 0]) * cross).sum() / (6 * area),
                            ((y + after[:, 1]) * cross).sum() / (6 * area), loop[0, 2]])
    return np.average(centres, axis=0, weights=areas)


def measure(folder: Path) -> list[dict]:
    """The scans of a patient: their dates and the centres of the contours in each phase."""
    import pydicom

    out = []
    for scan in sorted(Path(folder).glob("scan*"), key=lambda p: int(p.name[4:])):
        found: dict = {"scan": scan.name, "date": None}
        for contours in sorted(scan.glob("RTSTRUCT_*")):
            if found["date"] is None:
                file = next(contours.glob("*.dcm"))
                study = pydicom.dcmread(file, specific_tags=["StudyDate"]).StudyDate
                found["date"] = f"{study[:4]}-{study[4:6]}-{study[6:]}"
            for name, loops in _contours(contours).items():
                if name in ("Tumor", "Vertebra", "Carina"):
                    found.setdefault(name, {})[contours.name[9:]] = centre(loops).tolist()
        out.append(found)
    return out


def _mean(scan: dict, name: str) -> np.ndarray:
    return np.mean(list(scan[name].values()), 0)


def position(scan: dict) -> np.ndarray:
    return _mean(scan, "Tumor") - _mean(scan, "Vertebra")


def weeks(scans: list[dict]) -> np.ndarray:
    days = np.array([date.fromisoformat(s["date"]).toordinal() for s in scans])
    return (days - days[0]) / 7


def problem(scan: dict, before: list[dict]) -> str | None:
    """Why the scan can not be used, given the ones before that can."""
    missing = [name for name in ("Tumor", "Vertebra") if not scan.get(name)]
    if missing:
        return f"no contour of {' and '.join(missing)}"
    if before and scan["date"] <= before[-1]["date"]:
        return "not later than the scan before"
    marks = [_mean(s, "Carina") - _mean(s, "Vertebra") for s in before if "Carina" in s]
    if marks and "Carina" in scan:
        mark = _mean(scan, "Carina") - _mean(scan, "Vertebra")
        apart = np.linalg.norm(mark - np.median(marks, 0))
        if apart > LANDMARK:
            return f"the carina is {apart:.0f} mm from where it was: is it the same vertebra?"
    return None


def usable(scans: list[dict]) -> list[dict]:
    out: list[dict] = []
    for scan in scans:
        if problem(scan, out) is None:
            out.append(scan)
    return out


def fit_others(positions: dict[str, list[dict]], patient: str) -> Drift:
    """The drift of the other patients, of those with more than one scan."""
    others = [usable(scans) for name, scans in positions.items() if name != patient]
    return Drift.fit([(weeks(s), np.stack([position(v) for v in s])) for s in others if len(s) > 1])


def middle_phase(scan: dict) -> str:
    """The phase with the tumour nearest to its mean position."""
    mean = _mean(scan, "Tumor")
    return min(scan["Tumor"], key=lambda p: np.linalg.norm(np.array(scan["Tumor"][p]) - mean))


def visit(folder: Path, scan: dict, first: dict, device: str = "cpu") -> Visit:
    """From the contours alone: the CT is only for planning."""
    phase = middle_phase(scan)
    loops = _contours(Path(folder) / scan["scan"] / f"RTSTRUCT_{phase}")["Tumor"]
    points = np.concatenate(loops)
    low = points.min(0) - 2 * SPACING
    size = np.ceil((points.max(0) - low) / SPACING).astype(int) + 3
    inside = np.argwhere(_fill(loops, low, SPACING, tuple(size[::-1])))[:, ::-1]
    breath = np.array(list(scan["Tumor"].values())) - np.array(scan["Tumor"][phase])
    return Visit(scan["scan"], float(weeks([first, scan])[1]), position(scan),
                 torch.tensor(inside * SPACING + low - _mean(scan, "Vertebra"),
                              dtype=torch.float32, device=device),
                 torch.tensor(breath, dtype=torch.float32, device=device))


def structures(
    folder: Path, grid: Scan, phase: str, scan: dict, before: list[dict],
) -> tuple[dict[str, torch.Tensor], dict[str, str]]:
    """
    The masks for a plan on one phase, by the names of lung_plan.py, and where those of them are
    from that this phase has no contour of: the nearest phase that has, or else an
    earlier scan, moved with the vertebra.
    """
    masks = {NAMES[name]: each[phase] for name, each in grid.masks.items()
             if name in NAMES and phase in each}
    borrowed = {}

    def apart(path: Path) -> int:
        steps = abs(int(path.name[9:]) - int(phase))
        return min(steps, 100 - steps)

    for other in (scan, *reversed(before)):
        move = _mean(scan, "Vertebra") - _mean(other, "Vertebra")
        for contours in sorted((Path(folder) / other["scan"]).glob("RTSTRUCT_*"), key=apart):
            if all(name in masks for name in NAMES.values()):
                return masks, borrowed
            for name, loops in _contours(contours).items():
                if name in NAMES and NAMES[name] not in masks:
                    # onto slices: halfway, two loops could be rounded to one, and cancel out
                    up = (loops[0][0, 2] + move[2] - grid.origin[2]) / SPACING
                    onto = move + [0, 0, (np.floor(up + 0.5) - up) * SPACING]
                    filled = _fill([loop + onto for loop in loops], np.array(grid.origin), SPACING,
                                   grid.hu.shape[1:])
                    masks[NAMES[name]] = torch.from_numpy(filled).to(grid.hu.device)
                    borrowed[NAMES[name]] = f"{other['scan']} {contours.name[9:]}%"
    return masks, borrowed


class Planner:
    """Makes and keeps the plans on a patient's scans, OUT/<scan>.npz and .json. plan(case) is
    quick_plan with its networks."""

    def __init__(self, folder: Path, out: Path, plan: Callable[..., LungPlan], recipe: Recipe,
                 device: str):
        self.folder, self.out, self.plan, self.recipe = Path(folder), Path(out), plan, recipe
        self.device = device

    def load(self, name: str) -> PlannedDose:
        with np.load(self.out / f"{name}.npz") as saved:
            gy = torch.tensor(saved["dose"].astype(np.float32), device=self.device)
            return PlannedDose(name, gy, saved["origin"])

    def make(self, scan: dict, before: list[dict]) -> PlannedDose:
        name, phase = scan["scan"], middle_phase(scan)
        if (self.out / f"{name}.json").exists():
            return self.load(name)
        if not (self.folder / name / f"CT_{phase}").is_dir():
            raise FileNotFoundError(f"a plan on {name} needs its CT_{phase}")
        grid = Scan.load(self.folder / name, device=self.device, phases=[phase])
        masks, borrowed = structures(self.folder, grid, phase, scan, before)
        plan = self.plan(grid.case(phase, masks))
        dose = plan.dose()
        results = {
            "scan": name, "phase": phase, "contours from": borrowed,
            "no contours": [n for n in NAMES.values() if n not in masks],
            "maximum": float(dose.max()), "structures": statistics(dose, plan.case.masks),
            "moved": moved_statistics(plan, self.recipe), "seconds": plan.seconds,
        }
        np.savez_compressed(
            self.out / f"{name}.npz", dose=dose.cpu().numpy().astype(np.float16),
            origin=np.array(grid.origin) - _mean(scan, "Vertebra"),
            vertebra=_mean(scan, "Vertebra"), weights=plan.weights.cpu().numpy(),
            isocentre=plan.beams[0].isocentre, gantry=[b.gantry for b in plan.beams],
            beam=np.repeat(np.arange(len(plan.beams)), [len(b.beamlets) for b in plan.beams]),
            beamlets=np.concatenate([b.beamlets for b in plan.beams]))
        (self.out / f"{name}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
        del plan, dose, grid, masks
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        return self.load(name)


def follow(
    folder: Path, scans: list[dict], drift: Drift, planner: Planner, rule: Rule,
    setup_sigma: float = Recipe.setup_sigma, next_date: str | None = None,
    tell: Callable[[dict], None] = lambda decision: None,
) -> list[dict]:
    """
    Decides for each of a patient's scans that has no decision in course.json yet. The next scan
    is the next in scans, and after the last one on next_date, by default a week later.
    """
    saved = planner.out / "course.json"
    settings = {"rule": asdict(rule), "setup_sigma": setup_sigma}
    done: list[dict] = []
    if saved.exists():
        course_before = json.loads(saved.read_text(encoding="utf-8"))
        if {k: course_before[k] for k in settings} != settings:
            raise ValueError(f"{saved} was made with {course_before['rule']} and a setup_sigma of "
                             f"{course_before['setup_sigma']}: use another folder")
        done = course_before["decisions"]
    course, good = Course(drift, rule, setup_sigma), []
    decided = {d["scan"]: d for d in done}
    for number, scan in enumerate(scans):
        name, wrong = scan["scan"], problem(scan, good)
        if name in decided:
            if wrong is None:
                course.add(visit(folder, scan, (good or [scan])[0], planner.device))
                course.plan = planner.load(decided[name]["plan"])
                good.append(scan)
            continue
        if wrong:
            result = {"scan": name, "skipped": wrong}
        else:
            later = [s["date"] for s in scans[number + 1:] if (s["date"] or "") > scan["date"]]
            following = later[0] if later else next_date or str(
                date.fromisoformat(scan["date"]) + timedelta(days=7))
            if following <= scan["date"]:
                raise ValueError(f"the next scan, on {following}, is not after {name}'s")
            first = (good or [scan])[0]
            week = float(weeks([first, {"date": following}])[1])
            result = asdict(course.observe(visit(folder, scan, first, planner.device), week,
                                           lambda: planner.make(scan, good)))
            result.update(date=scan["date"], next=following)
            good.append(scan)
        done.append(result)
        saved.write_text(json.dumps({**settings, "decisions": done}, indent=1), encoding="utf-8")
        tell(result)
    return done


def main() -> None:
    from .weight_prediction import load_networks, quick_plan

    parser = argparse.ArgumentParser(description="Decide after each scan whether to plan again.")
    parser.add_argument("--device", default=default_device(), help="cuda, xpu, mps or cpu")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("measure", help="the tumour's position in all patients' scans")
    command.add_argument("patients", type=Path)
    command.add_argument("positions", type=Path)
    command = commands.add_parser("follow", help="decide for each scan of a patient")
    command.add_argument("patient", type=Path)
    command.add_argument("positions", type=Path, help="from measure: for the other patients' drift")
    command.add_argument("models", type=Path)
    command.add_argument("out", type=Path)
    command.add_argument("--rule", choices=("gain", "today"), default="gain")
    command.add_argument("--threshold", type=float,
                         help="%%, by default 10 for gain and 80 for today")
    command.add_argument("--next", help="date of the scan after the last, by default a week later")
    args = parser.parse_args()
    if args.command == "measure":
        found = {p.name: measure(p) for p in sorted(args.patients.iterdir()) if p.is_dir()}
        args.positions.write_text(json.dumps(found, indent=1), encoding="utf-8")
        return
    threshold = args.threshold
    if threshold is None:
        threshold = 10.0 if args.rule == "gain" else 80.0
    args.out.mkdir(parents=True, exist_ok=True)
    drift = fit_others(json.loads(args.positions.read_text(encoding="utf-8")), args.patient.name)
    networks, recipe = load_networks(args.models, 0, args.device), Recipe()
    planner = Planner(args.patient, args.out, lambda case: quick_plan(case, *networks, recipe),
                      recipe, args.device)

    def tell(d: dict) -> None:
        if "skipped" in d:
            print(f"{d['scan']}: skipped, {d['skipped']}", flush=True)
            return
        what = "NEW PLAN" if d["replan"] else f"keep the plan of {d['plan']}"
        print(f"{d['scan']} ({d['date']}): {what} - {d['reason']}", flush=True)
        if d["replan"]:
            plan = json.loads((args.out / f"{d['plan']}.json").read_text(encoding="utf-8"))
            if plan["no contours"]:
                print(f"  not limited, as there is no contour: {', '.join(plan['no contours'])}")

    follow(args.patient, measure(args.patient), drift, planner, Rule(args.rule, threshold),
           recipe.setup_sigma, args.next, tell)


if __name__ == "__main__":
    main()
