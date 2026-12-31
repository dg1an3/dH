# Plans that allow for setup errors

Date: 2026-12-31

`lung_plan.py --setup-sigma 4` averages the KL over random shifts of the patient, and its
target is the GTV instead of the PTV. Is that better than a margin?

F = E_q[KL], with q a Gaussian of 4 mm along each axis, for one shift during the whole
treatment. Each step draws 8 shifts, in opposite pairs. q is given, and the plan has no
distribution, so there is no entropy to add. This is robust planning, and a first step to a
free energy in which images change q.

Three LUNG1 cases, three levels of 200 steps, and the goals of `lung_goals.md`. A margin of
2.5 times 4 mm is a usual recipe, meant to cover the target for 90% of patients. All plans
have the same beamlets and Ring, those of the 10 mm margin. Each setting ran once.

## Conclusions

- **Averaging finds a margin by itself.** The GTV's D98 is at least 57 Gy (95%) for 85 to 93
  of 100 other shifts. Without a margin or shifts that is 36 to 38.
- **A 6 mm margin does about as well**, for 89 to 92 of the shifts. With 100 shifts the
  uncertainty is about 3, so these are the same. Averaging treats 3 to 7% less volume to
  57 Gy, with a similar lung dose, and takes about 5 times longer.
- **The 10 mm margin is more than these shifts need**: 98 or 99 of them, for 15 to 23% more
  volume at 57 Gy than averaging. It does not follow that it is too large. The GTV is all
  that counts here, and the margin is also for tumour that does not show, breathing and
  changes in the anatomy.
- **Averaging protects the cord too.** The maximum that 10% of the shifts exceed is 30 to
  32 Gy, and 31 to 36 Gy with the 6 mm margin.
- **It is not on by default.** The case for it is where a margin of one size does not fit:
  errors that differ by direction or patient, and anatomy that changes its shape.

## Plans

Doses are in Gy. "Covered" is the part of 100 shifts, the same for all plans and not those
of the optimization, with a GTV D98 of at least 57 Gy. The lung dose and "cord max" are
without shifts, and "shifted cord" is the maximum that 10% of the shifts exceed.

| Case | Plan | Covered | D98, 10th percentile | D98, median | D98, worst | cm3 at 57 Gy | Lung mean | Lung V20 | Cord max | Shifted cord | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 003 | no margin | 38% | 40.0 | 55.5 | 25.1 | 127 | 6.9 | 11.6% | 31 | 31 | 12 |
| 003 | 6 mm margin | 89% | 56.9 | 61.3 | 40.7 | 153 | 6.9 | 11.5% | 30 | 31 | 14 |
| 003 | 8 mm margin | 94% | 58.7 | 61.7 | 40.3 | 159 | 6.8 | 11.5% | 30 | 31 | 12 |
| 003 | 10 mm margin | 99% | 60.7 | 61.5 | 48.7 | 171 | 6.7 | 11.7% | 30 | 32 | 14 |
| 003 | average over shifts | 89% | 56.9 | 61.2 | 43.2 | 148 | 6.9 | 11.9% | 32 | 31 | 74 |
| 006 | no margin | 36% | 47.5 | 55.5 | 24.0 | 215 | 8.2 | 13.2% | 30 | 32 | 12 |
| 006 | 6 mm margin | 90% | 57.1 | 60.9 | 36.2 | 255 | 8.3 | 13.3% | 31 | 36 | 14 |
| 006 | 8 mm margin | 94% | 58.7 | 61.2 | 37.2 | 269 | 8.5 | 13.9% | 33 | 37 | 12 |
| 006 | 10 mm margin | 99% | 60.6 | 61.3 | 44.6 | 292 | 8.8 | 15.1% | 35 | 37 | 14 |
| 006 | average over shifts | 85% | 56.3 | 60.5 | 42.5 | 238 | 8.4 | 13.6% | 30 | 30 | 64 |
| 011 | no margin | 37% | 42.7 | 55.3 | 28.4 | 204 | 7.8 | 12.8% | 30 | 38 | 14 |
| 011 | 6 mm margin | 92% | 58.4 | 61.3 | 39.1 | 245 | 8.0 | 13.4% | 31 | 36 | 16 |
| 011 | 8 mm margin | 93% | 59.2 | 61.6 | 37.4 | 256 | 8.1 | 13.0% | 30 | 38 | 13 |
| 011 | 10 mm margin | 98% | 61.1 | 61.5 | 50.5 | 277 | 8.3 | 13.4% | 33 | 42 | 15 |
| 011 | average over shifts | 93% | 57.6 | 60.7 | 42.6 | 234 | 8.0 | 13.0% | 31 | 32 | 76 |

## Is it right to shift the dose?

The dose is calculated once and shifted. What changes in the way of the beams is left out.
Compared with calculating it again for a moved patient, for LUNG1-003:

| Shift, mm (left, back, head) | GTV D98, calculated again | GTV D98, shifted | Lung mean, calculated again | Lung mean, shifted | Difference where > 6 Gy (rms) | The same, if the shift is ignored |
|---|---|---|---|---|---|---|
| 6, 0, 0 | 62.5 | 62.5 | 6.9 | 6.9 | 1.5 | 3.7 |
| 0, -6, 0 | 62.7 | 62.9 | 7.0 | 7.0 | 1.8 | 4.0 |
| -4, 5, 6 | 60.0 | 60.9 | 7.5 | 7.5 | 2.3 | 6.5 |

So it can be about 1 Gy too good for the GTV in a large shift. A better way for those is to
calculate the dose matrix for a few shifts, but each takes as much memory as the first.
