# Worst scenarios and dose limits

Date: 2026-12-31

In `tumour_drift.md`, averaging the KL divergence over the belief about the tumour's drift
covered the tumour less often than a margin. This tests two additions to the objective:

- `worst`: for each goal, only its worst part of the scenarios counts.
- `Limit`: a penalty on the 2% of a structure's voxels that are the most beyond a dose. It is
  the weight times the mean square of the Gy beyond. It is not a hard limit, and not part of
  the KL divergence or of the belief's free energy.

## Conclusions

- **The limits help most.** With the belief, they raise the mean coverage of the next scan
  from 43 to 70% in patient 114. The worst quarter alone raises it to 49%, and both to 75%.
- **The belief then adds something:** with the same limits, plans without the drift cover 57%.
- **Against a margin with the limits**, the belief and limits cover 70% and 10 mm 59%, for the
  same volume at 57 Gy (577 and 573 cm3). 15 mm covers 87%, with 699 cm3.
- **The cord gets less:** 34 to 43 Gy with the belief, and 44 to 64 Gy with margins, where the
  limit is only for the planned position.
- **Later:** `wasserstein.md` limits the hot spots, and finds a 10 mm margin that does as well
  as the belief for the tumour.
- **The hot spots are not acceptable:** 84 to 101 Gy with the belief and limits, 68 to 85 Gy
  with margins. Nothing but the KL divergence is against them, and it hardly changes with
  the dose there. They need a limit as well.

## Why the KL divergence needs help

With the blur of the finest level, for a tumour that is at 60 to 64 Gy but for a part of it
(made-up doses). "Swapped" is KL(goal || plan), which is no better:

| Part | KL(plan, goal), as used | Swapped |
|---|---|---|
| none | 0.0004 | 0.0004 |
| 2% at 50 Gy | 0.0009 | 0.0006 |
| 2% at 40 Gy | 0.0012 | 0.0006 |
| 2% at 20 Gy | 0.0012 | 0.0006 |

It counts how much volume is outside the goal, and hardly how far. It is also worse for
organs that get less than their goal: lungs at 40% of it have 0.0017, and 0.0002 at it.

## Patient 114

As in `tumour_drift.md`: each plan is made on one scan and its dose calculated on the next, for
60 setup shifts of 4 mm with breathing. The limits are 57 Gy at least for the tumour (the
PTV for margins) and 40 Gy at most for the cord, with a weight of 0.001 per Gy squared. That
weight was chosen on patient 101, where it raised the coverage from 89 to 99%, with a cord
limit of 25 Gy. "Hot" is the maximum of the plan.

| Plan on scan | Tested on | Plan | Covered | D98, median | D98, 10th percentile | cm3 at 57 Gy | Lung mean | Cord | Hot |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2 | belief, average | 30% | 53.3 | 42.3 | 545 | 12.5 | 38 | 69 |
| 1 | 2 | belief, worst quarter | 35% | 55.0 | 45.3 | 558 | 12.8 | 38 | 71 |
| 1 | 2 | belief, limits | 70% | 59.1 | 52.1 | 653 | 14.4 | 42 | 101 |
| 1 | 2 | belief, worst and limits | 73% | 59.3 | 52.0 | 682 | 15.1 | 43 | 101 |
| 1 | 2 | no belief, limits | 42% | 55.5 | 48.3 | 588 | 13.4 | 40 | 83 |
| 1 | 2 | 10 mm margin, limits | 40% | 54.9 | 43.9 | 633 | 14.0 | 57 | 72 |
| 1 | 2 | 15 mm margin, limits | 75% | 60.5 | 51.6 | 767 | 15.3 | 62 | 76 |
| 2 | 3 | belief, average | 55% | 57.3 | 49.8 | 479 | 12.3 | 38 | 71 |
| 2 | 3 | belief, worst quarter | 60% | 58.3 | 51.3 | 487 | 12.5 | 37 | 72 |
| 2 | 3 | belief, limits | 85% | 59.7 | 55.1 | 555 | 13.8 | 38 | 88 |
| 2 | 3 | belief, worst and limits | 90% | 59.8 | 57.4 | 583 | 14.4 | 37 | 96 |
| 2 | 3 | no belief, limits | 68% | 58.3 | 50.4 | 530 | 13.5 | 35 | 81 |
| 2 | 3 | 10 mm margin, limits | 78% | 60.2 | 53.4 | 563 | 13.2 | 55 | 85 |
| 2 | 3 | 15 mm margin, limits | 95% | 61.4 | 59.8 | 695 | 15.0 | 64 | 76 |
| 3 | 4 | belief, average | 70% | 58.8 | 51.7 | 493 | 12.1 | 36 | 74 |
| 3 | 4 | belief, worst quarter | 77% | 59.5 | 53.3 | 497 | 12.3 | 34 | 72 |
| 3 | 4 | belief, limits | 90% | 59.9 | 58.2 | 565 | 13.5 | 34 | 84 |
| 3 | 4 | belief, worst and limits | 93% | 59.6 | 58.3 | 589 | 14.1 | 34 | 85 |
| 3 | 4 | no belief, limits | 88% | 60.4 | 56.9 | 533 | 13.1 | 32 | 85 |
| 3 | 4 | 10 mm margin, limits | 83% | 61.0 | 55.0 | 569 | 13.1 | 57 | 68 |
| 3 | 4 | 15 mm margin, limits | 100% | 61.0 | 60.8 | 691 | 14.6 | 53 | 73 |
| 4 | 5 | belief, average | 17% | 48.1 | 34.2 | 466 | 12.3 | 36 | 71 |
| 4 | 5 | belief, worst quarter | 23% | 49.6 | 35.0 | 476 | 12.6 | 36 | 75 |
| 4 | 5 | belief, limits | 35% | 53.8 | 42.9 | 536 | 14.0 | 38 | 85 |
| 4 | 5 | belief, worst and limits | 45% | 55.8 | 42.1 | 564 | 14.9 | 36 | 88 |
| 4 | 5 | no belief, limits | 28% | 51.3 | 40.4 | 503 | 13.5 | 34 | 83 |
| 4 | 5 | 10 mm margin, limits | 33% | 52.2 | 38.1 | 528 | 13.6 | 44 | 70 |
| 4 | 5 | 15 mm margin, limits | 77% | 60.8 | 50.3 | 643 | 15.1 | 48 | 76 |

This is one patient with a large drift and four pairs of scans, so differences of a few points
mean little.
