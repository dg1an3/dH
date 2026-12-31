# Coarse to fine in the 3D plans

Date: 2026-12-31

`lung_plan.py` can optimize at a single resolution (3 mm voxels and 5 mm beamlets), or
first at 12 and 6 mm with beamlets of 20 and 10 mm. Each level has RtModel's histogram
blur for it, and starts from the weights of the one before. Is that better?

Four LUNG1 cases, 7 beams, 6 MV, no entropy. Doses are in Gy, and D95 and D2 are the
PTV's. Each setting ran once. The goals and the limit on the weights have changed since:
see `lung_goals.md`.

## Conclusions

- **Three levels are the default.** For about the same time they give a lower KL in all
  four cases, and a lower mean lung dose. The PTV's D95 is about the same.
- **The start no longer matters.** From near zero, as RtModel starts, a single resolution
  leaves part of the PTV without dose. With levels it ends about as well as from equal
  weights.
- **Part of the gain is only that there are more steps.** 200 steps at a single resolution
  had not converged. With 600, LUNG1-003 gets as good a plan as with levels, in 2.5 times
  the time. LUNG1-005 does not get all the way: its mean lung dose is 9.6 Gy, and 8.4 Gy
  with levels and as many steps at each.
- **It is not better in every way.** LUNG1-006 has a lower conformity with levels, and a
  higher cord dose and hot spot outside the PTV. The KL allows for that: the goals decide
  what is traded.
- **Slope variance still gives a worse PTV**, and it is not on at the coarsest level here,
  as in RtModel. Levels make the difference smaller.
- **The wider blur at the coarse levels helps** the KL, more so for LUNG1-005. With the
  finest blur at all levels, the coarse grids alone already remove the need for a good start.

## Start, slope variance and blur

200 steps at each level. "Finest blur" uses the 3 mm level's at all of them. The KL is
without slope variance for all, to compare.

| Case | Start | Slope variance | Levels | KL, fixed blur | D95 | D2 | Conformity | Lung mean | Lung V20 | Cord max | Hottest outside |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 003 | equal | off | 1 | 0.0046 | 60.4 | 63.8 | 0.82 | 7.1 | 12% | 42 | 62 |
| 003 | equal | off | 3 | 0.0039 | 60.5 | 63.3 | 0.83 | 6.7 | 11% | 41 | 63 |
| 003 | equal | off | 3, finest blur | 0.0041 | 60.5 | 63.6 | 0.83 | 6.8 | 11% | 39 | 62 |
| 003 | equal | on | 1 | 0.0053 | 59.0 | 66.1 | 0.81 | 6.8 | 11% | 42 | 64 |
| 003 | equal | on | 3 | 0.0049 | 59.2 | 65.1 | 0.82 | 6.8 | 12% | 41 | 64 |
| 003 | equal | on | 3, finest blur | 0.0056 | 58.8 | 66.2 | 0.81 | 6.7 | 11% | 41 | 65 |
| 003 | near 0 | off | 1 | 0.0162 | 33.8 | 66.6 | 0.71 | 7.1 | 12% | 41 | 70 |
| 003 | near 0 | off | 3 | 0.0039 | 60.5 | 63.4 | 0.83 | 6.7 | 11% | 41 | 63 |
| 003 | near 0 | off | 3, finest blur | 0.0041 | 60.5 | 63.7 | 0.83 | 6.8 | 11% | 41 | 62 |
| 003 | near 0 | on | 1 | 0.0340 | 10.4 | 69.1 | 0.59 | 7.0 | 12% | 44 | 86 |
| 003 | near 0 | on | 3 | 0.0051 | 59.0 | 65.7 | 0.80 | 6.8 | 12% | 42 | 70 |
| 003 | near 0 | on | 3, finest blur | 0.0054 | 58.8 | 65.8 | 0.82 | 6.9 | 12% | 44 | 64 |
| 005 | equal | off | 1 | 0.0040 | 59.8 | 63.9 | 0.84 | 10.3 | 19% | 43 | 63 |
| 005 | equal | off | 3 | 0.0032 | 60.0 | 63.8 | 0.83 | 8.2 | 13% | 40 | 65 |
| 005 | equal | off | 3, finest blur | 0.0037 | 59.9 | 63.7 | 0.86 | 9.8 | 17% | 41 | 65 |
| 005 | equal | on | 1 | 0.0058 | 58.2 | 66.6 | 0.82 | 10.3 | 19% | 45 | 71 |
| 005 | equal | on | 3 | 0.0039 | 59.3 | 64.8 | 0.84 | 8.4 | 14% | 42 | 65 |
| 005 | equal | on | 3, finest blur | 0.0049 | 58.7 | 65.9 | 0.83 | 9.9 | 18% | 43 | 65 |
| 005 | near 0 | off | 1 | 0.0222 | 9.5 | 65.6 | 0.70 | 10.7 | 20% | 56 | 85 |
| 005 | near 0 | off | 3 | 0.0032 | 60.0 | 63.7 | 0.84 | 8.4 | 13% | 40 | 67 |
| 005 | near 0 | off | 3, finest blur | 0.0036 | 59.8 | 64.0 | 0.83 | 8.8 | 14% | 41 | 67 |
| 005 | near 0 | on | 1 | 0.0335 | 6.4 | 69.8 | 0.63 | 10.8 | 21% | 52 | 109 |
| 005 | near 0 | on | 3 | 0.0041 | 59.1 | 64.9 | 0.85 | 8.6 | 14% | 42 | 65 |
| 005 | near 0 | on | 3, finest blur | 0.0045 | 59.0 | 65.3 | 0.82 | 9.0 | 15% | 43 | 67 |

## More steps, and more cases

From equal weights, without slope variance.

| Case | Levels | Steps at each | KL | D95 | D2 | Conformity | Lung mean | Lung V20 | Heart mean | Cord max | Hottest outside | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 003 | 1 | 600 | 0.0039 | 60.5 | 63.5 | 0.83 | 6.8 | 11% | 0.3 | 40 | 62 | 25 |
| 003 | 3 | 600 | 0.0036 | 60.8 | 63.1 | 0.81 | 6.8 | 11% | 0.3 | 41 | 73 | 27 |
| 005 | 1 | 600 | 0.0033 | 60.0 | 63.8 | 0.85 | 9.6 | 16% | 0.6 | 42 | 66 | 24 |
| 005 | 3 | 600 | 0.0030 | 60.2 | 63.8 | 0.82 | 8.4 | 13% | 0.7 | 43 | 70 | 28 |
| 006 | 1 | 200 | 0.0045 | 59.9 | 63.7 | 0.85 | 9.0 | 15% | 8.3 | 41 | 63 | 8 |
| 006 | 3 | 200 | 0.0035 | 59.8 | 63.8 | 0.81 | 8.6 | 14% | 4.3 | 45 | 72 | 10 |
| 002 | 1 | 200 | 0.0046 | 60.0 | 63.4 | 0.90 | 12.4 | 22% | 12.9 | 42 | 67 | 8 |
| 002 | 3 | 200 | 0.0028 | 60.0 | 63.6 | 0.89 | 12.1 | 20% | 6.3 | 40 | 67 | 9 |

The dose matrices of the coarser levels take about 5 s together.
