# Plans that allow for breathing

Date: 2026-12-31

`lung_plan.py --setup-sigma 4 --breathing 12` averages the KL over random setup shifts and
depths of breathing. Is that better than margins, now that the motion has a direction?

The tumour moves during the treatment, so it gets the average dose over a breath. That is
not uncertain: each scenario first averages the dose over 5 parts of the breath, and then
has a KL. What is uncertain is the setup (4 mm along each axis) and the depth (12 mm on
average, standard deviation 30%).

**The motion is made up.** The lungs and GTV move towards the feet, and 0.3 times as much to
the front, for a short time in each breath. Tissue within 15 mm of them moves less, and the
rest does not. 12 mm is much for a tumour high in the lung, as in LUNG1-003. The CT is taken
to be at the average position.

Three LUNG1 cases, three levels of 200 steps, the goals of `lung_goals.md` and the beamlets
and Ring of the 10 mm margin. "Breathing path" is all of where the GTV goes in a breath of
average depth. Each setting ran once.

## Conclusions

- **Averaging covers the GTV about as often as margins do, for slightly less volume.** It covers 90% of the
  scenarios. The margins around the path cover 85 and 93%, for 1 and 7% more volume at
  57 Gy, so a margin for 90% would treat about 5% more. That is a small gain.
- **The breathing has to be in the plan.** Averaging over the setup only covers 77%, and 90%
  with breathing. A 6 mm margin, enough for the setup alone, covers 72%.
- **It protects the cord.** The maximum that 10% of the scenarios exceed is 31 or 32 Gy. With
  6 mm around the path it is 31 to 41 Gy, and 34 to 41 Gy with the 10 mm margin.
- **LUNG1-006 is the exception for coverage**: 87%, and 95% with 6 mm around the path, which
  treats 10% more volume.
- **The cost is time**: 85 to 98 s to optimize, and 12 to 14 s with a margin.

## Average of the three cases

| Plan | Covered | Sum of cm3 at 57 Gy |
|---|---|---|
| average over setup only | 77% | 620 |
| 6 mm margin | 72% | 653 |
| 10 mm margin | 91% | 741 |
| breathing path and 4 mm | 85% | 665 |
| breathing path and 6 mm | 93% | 705 |
| average over setup and breathing | 90% | 658 |

## Plans

Doses are in Gy. "Covered" is the part of 100 scenarios, the same for all plans and not those
of the optimization, with a GTV D98 of at least 57 Gy. Its uncertainty is about 3. The lung
dose and "cord max" are without motion, and "moving cord" is the maximum that 10% of the
scenarios exceed.

| Case | Plan | Covered | D98, 10th percentile | D98, median | D98, worst | cm3 at 57 Gy | Lung mean | Lung V20 | Cord max | Moving cord | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 003 | average over setup only | 78% | 54.7 | 59.8 | 47.9 | 148 | 6.9 | 11.9% | 32 | 32 | 72 |
| 003 | 6 mm margin | 70% | 52.4 | 58.9 | 44.3 | 153 | 6.9 | 11.5% | 30 | 32 | 13 |
| 003 | 10 mm margin | 92% | 57.6 | 61.5 | 54.1 | 171 | 6.7 | 11.7% | 30 | 34 | 12 |
| 003 | breathing path and 4 mm | 83% | 54.7 | 60.4 | 44.1 | 153 | 7.0 | 11.7% | 30 | 31 | 12 |
| 003 | breathing path and 6 mm | 91% | 57.6 | 61.2 | 48.4 | 163 | 7.0 | 12.0% | 30 | 31 | 12 |
| 003 | average over setup and breathing | 92% | 57.6 | 60.7 | 50.9 | 159 | 7.0 | 12.1% | 30 | 32 | 95 |
| 006 | average over setup only | 73% | 53.8 | 59.2 | 46.9 | 238 | 8.4 | 13.6% | 30 | 30 | 63 |
| 006 | 6 mm margin | 72% | 53.6 | 59.3 | 49.5 | 255 | 8.3 | 13.3% | 31 | 38 | 12 |
| 006 | 10 mm margin | 88% | 56.9 | 61.3 | 53.2 | 292 | 8.8 | 15.1% | 35 | 39 | 12 |
| 006 | breathing path and 4 mm | 84% | 56.2 | 60.1 | 48.9 | 259 | 8.4 | 13.6% | 32 | 39 | 12 |
| 006 | breathing path and 6 mm | 95% | 58.2 | 61.1 | 51.0 | 274 | 8.6 | 14.5% | 34 | 41 | 12 |
| 006 | average over setup and breathing | 87% | 56.3 | 60.2 | 49.6 | 249 | 8.5 | 14.0% | 30 | 31 | 85 |
| 011 | average over setup only | 79% | 55.9 | 59.4 | 48.5 | 234 | 8.0 | 13.0% | 31 | 31 | 76 |
| 011 | 6 mm margin | 75% | 54.4 | 59.0 | 47.4 | 245 | 8.0 | 13.4% | 31 | 35 | 14 |
| 011 | 10 mm margin | 94% | 58.5 | 61.5 | 53.6 | 277 | 8.3 | 13.4% | 33 | 41 | 13 |
| 011 | breathing path and 4 mm | 88% | 55.9 | 60.8 | 47.1 | 253 | 8.3 | 13.6% | 31 | 34 | 14 |
| 011 | breathing path and 6 mm | 93% | 58.6 | 61.3 | 50.7 | 268 | 8.4 | 13.6% | 31 | 37 | 14 |
| 011 | average over setup and breathing | 92% | 57.3 | 60.4 | 51.0 | 250 | 8.2 | 13.4% | 31 | 31 | 98 |

## What this leaves out

- The test has the same motion and distribution as the plan. A patient who breathes in
  another way would do worse, with averaging and with the path.
- The dose is moved and not calculated again (see `setup_shifts.md`), so lung that gets
  denser or lighter, and a tumour that moves out of a beam's way, do not change it.
- One breath is averaged evenly: the interplay with a moving multileaf collimator is not here.
- Real motion, for example from 4D CT, would replace `mobility` and `Breathing.path`.
