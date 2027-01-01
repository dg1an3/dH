# A library of LUNG1 plans: pilot

Date: 2026-12-31

`plan_library.py` makes plans for many LUNG1 cases with one recipe, which is what the notes until
here came to: the KL divergence averaged over setup shifts (4 mm), breathing (5 mm) and drift
(1.5 mm across, 3.5 mm in the other directions), with limits for the tumour, cord and hot
spots. Each plan lists its concerns, such as organs without a contour. This is a test on 20 of the
411 cases, at random.

| In Gy, unless noted | Lowest | Median | Highest |
|---|---|---|---|
| GTV, cm3 | 1 | 25 | 168 |
| Covered, % of shifts | 98 | 100 | 100 |
| GTV D98, 10th percentile | 58.8 | 59.6 | 60.6 |
| cm3 at 57 Gy | 46 | 189 | 571 |
| Maximum | 65.7 | 67.6 | 68.3 |
| Cord, 90th percentile of the maximum | 27 | 33 | 38 |
| Lungs without GTV, mean | 2.6 | 9.2 | 12.6 |
| Seconds | 75 | 90 | 102 |

- **All 20 plans were made, and none has a concern** other than a missing heart contour (14 of
  them).
- **The coverage is for the motion that the plan assumes**, and not a test on another scan as in
  `drift_more_patients.md`.
- **All cases take about 10 hours** on an RTX 3090, and 0.6 GB.
- **Large tumours fit in the memory.** The largest (661 cm3) needs 16 GB and 125 s, and its
  plan has no concerns.
- **Some plans will be poor.** LUNG1-105, with 316 cm3 near the end of the CT, is covered in
  79% and has a hot spot of 82 Gy. Its concerns say so.
- **Organs without contours are not protected.** Of the 411 cases, 127 have the heart, 350 the
  esophagus and 406 the cord.
- The outline of the body has some of the couch: 18 cm3 (median), and more than 100 in one
  case.
