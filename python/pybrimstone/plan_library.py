"""
Plans for many LUNG1 cases with the same recipe, as a library to learn from.

    python -m pybrimstone.plan_library CASES LIBRARY --count 20

makes LIBRARY/<case>.npz, .json and .png for each case, and then LIBRARY/library.json with
what the plans reach. It goes on where it stopped: cases that have a .json are left out.

The recipe is from the notes: the KL divergence is averaged over setup shifts, breathing and
drift, with limits for the tumour, the cord and hot spots. The cases have one CT, so how
much they breathe and drift is that of other patients.
"""

from __future__ import annotations

import argparse
import gc
import json
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import torch

from .lung_plan import GOALS, PRESCRIPTION, Breathing, Case, LungPlan, figure, make_plan, statistics
from .torch_opt import Limit, default_device
from .tumour_drift import DriftAndBreathing


@dataclass
class Recipe:
    margin: float = 15.0  # mm, of the beams around the tumour
    beams: int = 7
    beamlet: float = 7.5  # mm
    steps: int = 200
    levels: int = 3
    setup_sigma: float = 4.0  # mm
    breathing: float = 5.0  # mm, from breath out to breath in
    drift: tuple[float, float, float] = (1.5, 3.5, 3.5)  # mm, standard deviation of x, y and z
    tumour_least: float = 57.0  # Gy
    cord_most: float = 40.0
    most: float = 66.0
    weight: float = 0.001  # of the limits, per Gy squared. 3 times that for the hot spots

    def motion(self) -> DriftAndBreathing:
        return DriftAndBreathing(np.zeros(3), np.array(self.drift),
                                 Breathing(self.breathing, phases=3))

    def limits(self) -> list[Limit]:
        return [Limit("PTV", self.tumour_least, self.weight, minimum=True),
                Limit("SpinalCord", self.cord_most, self.weight),
                Limit(None, self.most, 3 * self.weight, part=0.0005)]

    def plan(self, case: Case, **options) -> LungPlan:
        return make_plan(
            case, steps=self.steps, levels=self.levels, setup_sigma=self.setup_sigma,
            breathing=self.motion(), limits=self.limits(), margin=self.margin, beams=self.beams,
            **{"beamlet": self.beamlet, **options},
        )


def moved_statistics(plan: LungPlan, recipe: Recipe, count: int = 100) -> dict[str, float]:
    """For other shifts, breaths and drifts than the plan was made with: Gy, and % of them."""
    masks, body = plan.case.masks, plan.case.masks["Body"]
    scenarios = recipe.motion().scenarios(masks, plan.case.density.spacing[0], recipe.setup_sigma,
                                          count=2, seed=12345)
    dose, lowest, cord = plan.dose()[body][None], [], []
    for _ in range(count // 2):  # a few at a time, for the memory
        doses = scenarios(dose)[:, 0]
        lowest.append(torch.quantile(doses[:, masks["GTV"][body]], 0.02, dim=1))
        if "SpinalCord" in masks:
            cord.append(doses[:, masks["SpinalCord"][body]].amax(1))
    d98 = torch.cat(lowest)
    out = {"GTV D98, median": float(d98.median()),
           "GTV D98, 10th percentile": float(torch.quantile(d98, 0.1)),
           "covered": 100 * float((d98 >= 0.95 * PRESCRIPTION).float().mean())}
    if cord:
        out["SpinalCord max, 90th percentile"] = float(torch.quantile(torch.cat(cord), 0.9))
    return out


def concerns(case: Case, results: dict) -> list[str]:
    """What to look at before the plan is used."""
    found = [f"no {name}" for name in ("SpinalCord", "Esophagus", "Heart", "Lungs")
             if name not in case.masks]
    slices = case.masks["GTV"].any(2).any(1).nonzero()[:, 0]
    ends = min(int(slices[0]), len(case.masks["GTV"]) - 1 - int(slices[-1]))
    if ends * case.density.spacing[2] < 15:  # not to learn from: some of it may be missing
        found.append("the tumour is near the end of the CT")
    moved = results["moved"]
    if moved["covered"] < 90:
        found.append(f"covered in {moved['covered']:.0f}%")
    if moved.get("SpinalCord max, 90th percentile", 0) > 45:
        found.append(f"cord {moved['SpinalCord max, 90th percentile']:.0f} Gy")
    if results["maximum"] > 1.17 * PRESCRIPTION:
        found.append(f"hot spot {results['maximum']:.0f} Gy")
    if results["structures"].get("Lungs - GTV", {}).get("V20", 0) > 35:
        found.append(f"lung V20 {results['structures']['Lungs - GTV']['V20']:.0f}%")
    return found


def make(path: Path, folder: Path, recipe: Recipe, device: str, **options) -> dict:
    """Makes and writes the plan of one case. The .json is last, so it means all is there."""
    began = time.perf_counter()
    case = Case.load(path, device)
    beamlet = options.pop("beamlet", recipe.beamlet)
    try:
        plan = recipe.plan(case, beamlet=beamlet, **options)
    except torch.cuda.OutOfMemoryError:
        plan = None  # not here, where the error still has the matrices
    if plan is None:
        gc.collect()
        torch.cuda.empty_cache()
        beamlet *= 4 / 3
        plan = recipe.plan(case, beamlet=beamlet, **options)
    dose, cm3 = plan.dose(), np.prod(case.density.spacing) / 1e3
    results = {
        "case": case.name, "recipe": asdict(recipe), "beamlet": beamlet, "goals": GOALS,
        "GTV cm3": float(case.masks["GTV"].sum()) * cm3,
        "cm3 at 95%": float((dose >= 0.95 * PRESCRIPTION).sum()) * cm3,
        "maximum": float(dose.max()), "objective": plan.objective,
        "structures": statistics(dose, case.masks), "moved": moved_statistics(plan, recipe),
    }
    results["concerns"] = concerns(case, results)
    np.savez_compressed(
        folder / f"{case.name}.npz", dose=dose.cpu().numpy().astype(np.float16),
        weights=plan.weights.cpu().numpy(), isocentre=plan.beams[0].isocentre,
        beam=np.repeat(np.arange(len(plan.beams)), [len(b.beamlets) for b in plan.beams]),
        beamlets=np.concatenate([b.beamlets for b in plan.beams]),
        gantry=[b.gantry for b in plan.beams],
    )
    figure(plan, folder / f"{case.name}.png")
    results["seconds"] = time.perf_counter() - began
    (folder / f"{case.name}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return results


def choose(cases: Path, count: int | None, seed: int = 0) -> list[Path]:
    """All cases, or count of them at random: a larger count adds to those of a smaller."""
    paths = sorted(cases.glob("LUNG1-*.npz"))
    if count is not None:
        random.Random(seed).shuffle(paths)
        paths = paths[:count]
    return paths


def summarize(folder: Path) -> list[dict]:
    """Writes library.json, from the plans that are there."""
    rows = []
    for path in sorted(folder.glob("LUNG1-*.json")):
        plan = json.loads(path.read_text(encoding="utf-8"))
        structures = plan["structures"]
        rows.append({
            **{key: plan[key] for key in ("case", "GTV cm3", "cm3 at 95%", "maximum", "objective",
                                          "beamlet", "seconds", "concerns")},
            **plan["moved"],
            **{f"{name} mean": structures[name]["mean"]
               for name in ("Lungs - GTV", "Heart", "Esophagus") if name in structures},
        })
    (folder / "library.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Make plans for many LUNG1 cases.")
    parser.add_argument("cases", type=Path, help="folder of LUNG1-*.npz, as prepared by Morphome")
    parser.add_argument("library", type=Path, help="where to write the plans")
    parser.add_argument("--count", type=int, help="only so many, at random. By default all")
    parser.add_argument("--device", default=default_device(), help="cuda, xpu, mps or cpu")
    args = parser.parse_args()
    args.library.mkdir(parents=True, exist_ok=True)
    if args.device.startswith("cuda"):
        # Windows would otherwise use the computer's memory, which is very slow
        torch.cuda.set_per_process_memory_fraction(0.92)

    failed = []
    for path in choose(args.cases, args.count):
        if (args.library / f"{path.stem}.json").exists():
            continue
        try:
            made = make(path, args.library, Recipe(), args.device)
            print(f"{made['case']}: covered {made['moved']['covered']:.0f}%, "
                  f"{made['seconds']:.0f} s. {', '.join(made['concerns'])}", flush=True)
        except Exception as error:  # the others can still be made
            failed.append(path.stem)
            print(f"{path.stem} failed: {error!r}", flush=True)
        gc.collect()
        if args.device.startswith("cuda"):
            torch.cuda.empty_cache()
    print(f"{len(summarize(args.library))} plans in the library, {len(failed)} failed now")


if __name__ == "__main__":
    main()
