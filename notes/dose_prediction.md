# Predicting the optimizer's dose from the anatomy

Date: 2027-01-01

A 3D U-Net (`dose_prediction.py`) learns from the library (`plan_library.md`) which dose the
optimizer reaches for an anatomy. It is for 398 cases, without the 13 with a tumour near the end of the
CT, on a grid of 6 mm. Each case is predicted by a network that was trained on other cases (5 networks,
7 minutes each on an RTX 3090).

It is compared with two rules, fitted to the same cases as the networks: the mean dose at the
same distance from the tumour, and at the same distance and fluence of the open beams. "The same for
all" is the median of all cases.

| Mean error, Gy | The same for all | Distance and open beams | Network |
|---|---|---|---|
| Body, each voxel | | 1.82 | 1.07 |
| Lungs, mean dose | 2.72 | 0.46 | 0.30 |
| Heart, mean dose | 3.30 | 1.24 | 0.66 |
| Esophagus, mean dose | 3.75 | 2.31 | 1.13 |
| Cord, D2 | 1.18 | 9.33 | 4.18 |
| GTV, D98 | 0.24 | 0.62 | 0.48 |

- **The network is better than the rule** in each of the 398 cases, for the dose in the body. By
  distance alone the error is 4.0 Gy.
- **It is not good for the cord's highest dose or the tumour's lowest.** The cord's is predicted
  4 Gy too low. The optimizer holds both near their limits, so they are nearly the same in all
  patients, and the same value for all is the better prediction. The absolute error that the
  network is trained with blurs such extremes.
- **It hardly needs the open beams**: without them the error is 1.08 Gy instead of 1.03, for the
  first fifth of the cases.
- It takes 0.04 s, and 1 to 2 s with reading and preparing the case.

## Can it tell which plans could be better?

12 cases near the heart were also planned as if the heart had no contour (`plan_library.md`), which
in 4 of them gave it 3 to 11 Gy more than needed. The networks had not seen those plans, or
the 12 cases when they predict them.

| Mean dose of the heart, Gy | Planned with the contour | Predicted | Planned without | Predicted without |
|---|---|---|---|---|
| LUNG1-030 | 14.3 | 18.7 | 25.7 | 26.3 |
| LUNG1-043 | 11.5 | 10.6 | 20.3 | 21.9 |
| LUNG1-046 | 11.0 | 12.9 | 17.7 | 20.4 |
| LUNG1-006 | 8.0 | 8.8 | 10.6 | 11.8 |

- The plans without the contour are 5 to 10 Gy above the prediction for the first three, and 2 Gy for
  LUNG1-006, where the 8 others are at most 2 Gy above. So large excesses can be seen, and those of
  about 2 Gy cannot: 90% of the heart's errors are below 1.8 Gy.
- Told that the heart has no contour, the network predicts the higher dose as well. It has learned
  what the contour does, and the cases without one do not spoil it.
- **This needs a contour of the heart**, which the 284 cases do not have. For those it
  would have to be drawn or segmented first.
- It is a test on 12 cases.

What it predicts is a dose, and not a plan: it has no beamlet weights, and may not be exactly
deliverable.
