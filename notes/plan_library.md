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

## All cases

Date: 2027-01-01

All 411 cases have a plan, in 90 s each (median), without failures. 388 are covered in at least 90% of
the shifts. Of the 23 others:

- **12 have a tumour less than 15 mm from the end of the CT**, and in 10 of them the CT cuts
  through it. Of all cases, 13 are that near, and only one of them has good coverage. They are
  not to learn from. The concern was for 30 mm, which had 34 cases, most with good plans: it is now
  for 15 mm, and 398 cases are left.
- **10 have a tumour within 13 mm of the cord**, where the cord's limit works against the
  coverage. These are to keep.
- **1 is just below 90%** without a clear reason (LUNG1-075).

## Without the heart's contour

284 cases have no contour of the heart. To see what that does, 12 cases that have one, with the
tumour within 20 mm of it and no other concerns, were planned as if they had none:

| Mean dose of the heart, Gy | With the contour | Without |
|---|---|---|
| LUNG1-030 | 14.3 | 25.7 |
| LUNG1-043 | 11.5 | 20.3 |
| LUNG1-046 | 11.0 | 17.7 |
| LUNG1-006 | 8.0 | 10.6 |
| the 8 others, mean | 5.0 | 5.2 |

So it matters a lot for some tumours near the heart, and little for the others. In 34 of the
127 cases with a contour the tumour is that near. If the 284 are alike, which is not known, about 75
have a tumour near the heart, and about 25 of these plans give it several Gy more than they need to.
