# Plans with measured breathing

Date: 2026-12-31

`breathing.md` used made-up motion, and moved the dose instead of calculating it again. This
checks both with 4D CT of two patients from
[4D-Lung](https://doi.org/10.7937/K9/TCIA.2016.ELN8YGLE) (CC BY 3.0).

## Conclusions

- **Tumours move less than was made up.** In the first scan of the 20 patients, the centre of
  the tumour's contour moves 4 mm to the head and feet (median), and 11 mm at most. It was
  12 mm in `breathing.md`. In 3 patients it moves less than 1 mm, and in one of them not at
  all, so that contour may be a copy.
- **Moving the dose is good enough here.** Calculated again on all 10 phases, the dose
  differs by 0.1 to 0.3 Gy (rms, where it is over 6 Gy), and the coverage by 1 point at most.
  Setup shifts were still made by moving the dose, see `setup_shifts.md`.
- **Averaging treats 5% less volume than a 6 mm margin in 114, and 1% less in 101**, for the
  same coverage within the uncertainty of about 4 points. Margins around the path cover
  more, for more volume.
- **It protects the cord**: in 114, the maximum that 10% of the shifts exceed is 36 Gy, and
  43 to 47 Gy with margins.
- **The simple motion of `breathing.md` does as well as the measured one**, when it is as
  deep as the patient's. Leaving out the breathing costs 2 points of coverage in 101 and 10
  in 114, where the tumour moves more.

## How

`lung_4d.py` reads the phases on a 3 mm grid. The plan is on the phase with the tumour
nearest its average position. `register` finds where each voxel is in the other phases, from
the CTs alone. "Average" plans have setup shifts of 4 mm, and a depth of breathing that varies
by 30%, which is a guess. The target is the tumour without the lymph nodes. Margins and
goals are those of `lung_plan.py`, and "path" is the tumour's contours of all phases.

Each plan's dose was calculated on all 10 phases and added up in the tissue, for 100 setup
shifts of 4 mm. The depth of the breath is as measured in all of them.

## Plans

Doses are in Gy. "Covered" is the part of the shifts with a D98 of the tumour of at least
57 Gy, and "moved" the same if the dose is moved and not calculated again. "Cord" is the
maximum that 10% of the shifts exceed, and "difference" is that between the moved dose and
the one calculated again (rms). Each setting ran once.

| Patient | Plan | Covered | Covered, moved | D98, 10th percentile | D98, median | D98, worst | cm3 at 57 Gy | Lung mean | Lung V20 | Cord | Difference | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 101 | average, measured motion | 90% | 90% | 57.1 | 60.8 | 49.1 | 130 | 8.6 | 13.4% | 32 | 0.15 | 77 |
| 101 | average, simple motion | 89% | 89% | 56.8 | 60.7 | 49.5 | 127 | 8.4 | 13.1% | 32 | 0.15 | 58 |
| 101 | average, setup only | 88% | 88% | 56.7 | 60.4 | 49.1 | 123 | 8.4 | 13.0% | 32 | 0.15 | 42 |
| 101 | 6 mm margin | 86% | 86% | 54.9 | 60.7 | 45.1 | 131 | 8.3 | 12.8% | 33 | 0.14 | 7 |
| 101 | 10 mm margin | 98% | 98% | 60.0 | 61.7 | 50.0 | 150 | 8.2 | 13.0% | 34 | 0.15 | 7 |
| 101 | path + 4 mm | 91% | 91% | 57.3 | 61.2 | 47.5 | 138 | 8.3 | 12.7% | 34 | 0.15 | 7 |
| 101 | path + 6 mm | 96% | 97% | 58.9 | 61.5 | 50.1 | 145 | 8.3 | 12.7% | 33 | 0.16 | 7 |
| 114 | average, measured motion | 84% | 85% | 56.0 | 59.9 | 48.4 | 442 | 10.8 | 19.8% | 36 | 0.27 | 76 |
| 114 | average, simple motion | 83% | 83% | 56.1 | 59.8 | 45.8 | 446 | 10.8 | 19.7% | 36 | 0.27 | 59 |
| 114 | average, setup only | 74% | 74% | 55.0 | 59.2 | 43.6 | 431 | 10.7 | 19.5% | 36 | 0.26 | 44 |
| 114 | 6 mm margin | 84% | 84% | 56.4 | 60.3 | 43.2 | 465 | 10.9 | 19.4% | 43 | 0.27 | 11 |
| 114 | 10 mm margin | 96% | 96% | 60.5 | 61.4 | 52.8 | 542 | 12.0 | 22.6% | 47 | 0.28 | 10 |
| 114 | path + 4 mm | 91% | 91% | 57.3 | 60.7 | 51.3 | 482 | 11.1 | 20.1% | 43 | 0.29 | 11 |
| 114 | path + 6 mm | 94% | 94% | 58.5 | 61.2 | 52.9 | 508 | 11.4 | 20.6% | 44 | 0.30 | 11 |

## How good is the motion?

Patient 101 has contours of the organs in all phases, and gold markers in or near the
tumour, that the registration does not use:

- The lungs overlap by 0.98 to 0.99 (Dice) after it, and by 0.96 before.
- The centres of the three markers are 0.7 to 1.9 mm off on average, in the phases at the
  ends of the breath, after moving by 2.4 to 3.2 mm.
- The tumour's centre is 2.2 mm off its contour's. Near the tumour the CTs are more alike
  with the registration's motion than with the contour's, in both patients, so part of
  that is the contours. But the registration is made to be good at that.
- The lungs slide along the ribs, and it smooths over that.

**A single number for the depth is not all of the motion.** The first principal component of
the 10 phases has 66% (101) and 75% (114) of the variance. Made from the other 9, a phase is
1.3 and 1.2 mm off with one component, and 1.0 and 1.1 mm with three, of 1.8 and 1.9 mm.

## Corrections

The first version of these notes said 5 to 6% less volume in both patients. The plans had
been compared at slightly different scales, by up to 0.5%: `optimize_plan` scales the dose
matrix for its PTV, in place, and the matrix was then used for the plans before it as well.
The table is now from a new run, with each plan at its own scale.


The outline of the body first left out the lung in some slices of 114, where the chest wall is
thin. Lung outside the body has no dose, and all plans seemed to cover the tumour in less
than half of the shifts. Those results are not here. 101 was planned with the first outline,
which had all of its lung.
