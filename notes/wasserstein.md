# A one-sided Wasserstein distance in place of the KL divergence

Date: 2026-12-31

The KL divergence hardly notices how far a dose is from its goal, and is against organs with
less dose than their goal (`worst_case.md`). `Wasserstein` compares each voxel with the goal's
dose for the same part of the volume, and counts the square of the Gy on the wrong side.
This compares it with the KL divergence and limits, which now include one for hot spots.

## Conclusions

- **A limit of 66 Gy for the hottest 0.05% of the body solves the hot spots.** The maximum is
  69 to 70 Gy in patient 114, and was 84 to 101 Gy, with the same coverage (70%) and volume.
- **The Wasserstein distance is not better in patient 114**, though it was in 101, where its
  weight was chosen. It covers less for less volume, 62% with 538 cm3. It does not need
  limits to keep the maximum at 74 Gy, and its weight for the tumour matters as much as those of
  limits do.
- **The belief is no better than a margin here, but for the cord.** With the Wasserstein distance,
  10 mm covers 61% with 527 cm3, and 15 mm 86% with 699 cm3. All plans with the belief are
  close to the line between these, also those with the KL divergence. That 10 mm covered less
  than the belief in `worst_case.md` was in part its objective.
- **The cord gets 33 to 44 Gy** with the belief, the KL divergence and limits, 37 to 55 Gy with
  the belief and the Wasserstein distance (x100), and 41 to 61 Gy with margins.

## Patient 101, for the settings

Averages over setup shifts of 4 mm and breathing, without drift. The weights of the KL
divergence are from `lung_plan.py`, and "x10" is 10 times that of the tumour. "D98" is the 10th
percentile over the shifts.

| Objective | Covered | D98 | cm3 at 57 Gy | Lung mean | Maximum |
|---|---|---|---|---|---|
| KL, limits | 100% | 58.7 | 146 | 9.2 | 73 |
| KL, limits, hot limit, weight 0.0003 | 100% | 58.7 | 146 | 9.2 | 70 |
| KL, limits, hot limit, weight 0.003 | 100% | 58.7 | 145 | 9.1 | 69 |
| Wasserstein x1 | 86% | 55.9 | 118 | 7.8 | 69 |
| Wasserstein x10 | 97% | 58.3 | 132 | 8.2 | 72 |
| Wasserstein x10, worst quarter | 99% | 59.2 | 139 | 8.4 | 73 |
| Wasserstein x100 | 99% | 59.9 | 145 | 8.8 | 72 |

## Patient 114

As in `worst_case.md`: each plan is made on one scan and tested on the next. All but the last
three have the belief about the drift. The hot limit has a weight of 0.003 per Gy squared with the KL
divergence, and 0.03 with the Wasserstein distance.

| Plan on scan | Tested on | Plan | Covered | D98, median | D98, 10th percentile | cm3 at 57 Gy | Lung mean | Cord | Hot |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2 | KL, limits and hot limit | 67% | 58.8 | 51.9 | 656 | 14.5 | 44 | 70 |
| 1 | 2 | Wasserstein x10 | 40% | 53.3 | 45.1 | 545 | 12.0 | 46 | 72 |
| 1 | 2 | Wasserstein x10, worst | 43% | 54.3 | 45.8 | 579 | 12.5 | 48 | 74 |
| 1 | 2 | Wasserstein x100 | 50% | 57.0 | 47.8 | 624 | 13.7 | 55 | 74 |
| 1 | 2 | Wasserstein x100, hot limit | 48% | 56.8 | 48.8 | 622 | 13.8 | 54 | 68 |
| 1 | 2 | no belief, Wasserstein x100 | 32% | 52.4 | 42.2 | 538 | 12.7 | 50 | 69 |
| 1 | 2 | 10 mm margin, Wasserstein x100 | 45% | 55.8 | 44.4 | 585 | 13.5 | 56 | 66 |
| 1 | 2 | 15 mm margin, Wasserstein x100 | 78% | 60.2 | 55.7 | 772 | 15.3 | 61 | 67 |
| 2 | 3 | KL, limits and hot limit | 83% | 59.9 | 55.3 | 558 | 14.2 | 39 | 69 |
| 2 | 3 | Wasserstein x10 | 57% | 58.1 | 49.3 | 455 | 11.6 | 43 | 71 |
| 2 | 3 | Wasserstein x10, worst | 65% | 59.0 | 51.5 | 489 | 12.0 | 43 | 73 |
| 2 | 3 | Wasserstein x100 | 75% | 60.1 | 54.0 | 522 | 13.1 | 46 | 71 |
| 2 | 3 | Wasserstein x100, hot limit | 75% | 60.1 | 54.1 | 513 | 13.2 | 46 | 69 |
| 2 | 3 | no belief, Wasserstein x100 | 68% | 58.6 | 48.7 | 488 | 12.7 | 42 | 69 |
| 2 | 3 | 10 mm margin, Wasserstein x100 | 73% | 59.5 | 50.3 | 515 | 12.8 | 47 | 68 |
| 2 | 3 | 15 mm margin, Wasserstein x100 | 95% | 60.3 | 59.7 | 694 | 14.9 | 61 | 68 |
| 3 | 4 | KL, limits and hot limit | 90% | 60.5 | 57.6 | 563 | 13.9 | 33 | 70 |
| 3 | 4 | Wasserstein x10 | 78% | 59.4 | 53.6 | 466 | 11.3 | 41 | 71 |
| 3 | 4 | Wasserstein x10, worst | 83% | 59.4 | 55.1 | 509 | 11.8 | 40 | 73 |
| 3 | 4 | Wasserstein x100 | 88% | 59.8 | 56.9 | 518 | 12.4 | 45 | 72 |
| 3 | 4 | Wasserstein x100, hot limit | 88% | 59.9 | 56.2 | 514 | 12.5 | 47 | 68 |
| 3 | 4 | no belief, Wasserstein x100 | 78% | 60.1 | 56.0 | 480 | 12.0 | 46 | 71 |
| 3 | 4 | 10 mm margin, Wasserstein x100 | 87% | 59.9 | 56.5 | 526 | 12.4 | 56 | 67 |
| 3 | 4 | 15 mm margin, Wasserstein x100 | 100% | 59.9 | 59.7 | 686 | 14.4 | 55 | 67 |
| 4 | 5 | KL, limits and hot limit | 38% | 54.8 | 43.9 | 539 | 14.2 | 34 | 69 |
| 4 | 5 | Wasserstein x10 | 18% | 46.4 | 29.9 | 433 | 11.7 | 42 | 71 |
| 4 | 5 | Wasserstein x10, worst | 20% | 48.9 | 32.0 | 473 | 12.2 | 41 | 71 |
| 4 | 5 | Wasserstein x100 | 33% | 52.9 | 37.3 | 489 | 13.1 | 37 | 70 |
| 4 | 5 | Wasserstein x100, hot limit | 33% | 53.6 | 38.7 | 481 | 13.2 | 37 | 68 |
| 4 | 5 | no belief, Wasserstein x100 | 30% | 50.7 | 36.1 | 448 | 12.5 | 38 | 69 |
| 4 | 5 | 10 mm margin, Wasserstein x100 | 40% | 54.5 | 40.8 | 479 | 13.0 | 41 | 66 |
| 4 | 5 | 15 mm margin, Wasserstein x100 | 72% | 59.8 | 50.3 | 642 | 14.9 | 48 | 67 |

This is one patient with a large drift and four pairs of scans. Whether the belief is better
than a margin needs more patients.
