# The belief about the drift against margins, in six more patients

Date: 2026-12-31

In patient 114 it was not clear whether planning with the belief about the tumour's drift
(`tumour_drift.md`) is better than a margin (`wasserstein.md`). This tests it in six other
patients of [4D-Lung](https://doi.org/10.7937/K9/TCIA.2016.ELN8YGLE) (CC BY 3.0), with all
settings fixed before.

## Conclusions

- **The belief covers the tumour more often than a margin with the same volume**, 94% of the
  shifts on average and 89%. Nearly all of that is from two patients (110 and 111), with 14 to
  16 points. In the other four it is the same, within 2 points.
- **Its worst patient is better:** 86%, and 65% with 10 mm. 15 mm covers 98%, and at least 91%,
  for 19% more volume.
- **That is from averaging over the setup and breathing, and not from the drift**, which makes
  the plans larger: see *Without the drift*.
- **The cord gets less where it is near:** at most 42 Gy, and 57 Gy with 10 mm.
- **The lungs get more**, by 0.5 to 1.0 Gy on average over them than with 10 mm, except in
  109.

## Means of the patients

"Covered" is the part of 100 setup shifts with a D98 of the tumour of at least 57 Gy. Doses are
in Gy. "Cord" is the maximum that 10% of the shifts exceed, without patient 115, who has no
contour of it.

| Plan | Covered | Worst patient | cm3 at 57 Gy | Lung mean | Cord | Cord, worst patient |
|---|---|---|---|---|---|---|
| belief | 94% | 86% | 356 | 11.7 | 35 | 42 |
| 5 mm margin | 47% | 8% | 277 | 10.7 | 40 | 49 |
| 10 mm margin | 88% | 65% | 354 | 11.2 | 43 | 57 |
| 15 mm margin | 98% | 91% | 425 | 12.0 | 42 | 65 |

## Against a margin with the same volume

The coverage of a margin with the belief's volume is between those of 5, 10 and 15 mm, as is
the margin.

| Patient | GTV, cm3 | Drift from scan 2 to 3, mm | Belief | Margin | Which margin |
|---|---|---|---|---|---|
| 107 | 19 | 9 | 97% | 95% | 11 mm |
| 109 | 445 | 5 | 87% | 87% | 9 mm |
| 110 | 39 | 6 | 95% | 79% | 10 mm |
| 111 | 70 | 11 | 86% | 72% | 11 mm |
| 115 | 7 | 2 | 100% | 99% | 14 mm |
| 116 | 34 | 2 | 100% | 100% | 12 mm |

## How

Each plan is made on scan 2 and its dose calculated on scan 3, 1 to 2 weeks later, with the
bones registered. The setup shifts and the breathing of scan 3 are made by moving the dose. All
plans have the KL divergence with the limits of `wasserstein.md`: at least 57 Gy for the
tumour, and at most 40 Gy for the cord and 66 Gy anywhere. The belief is from the patient's
scans 1 and 2, and its walk and noise from the other patients. It has the depth of breathing of
scan 2.

The patients are those with three scans and contours of the organs, without the ones left out in
`tumour_drift.md` and 114. The organs are moved from the first scan by registration. Scan 2 of
109, and scan 3 of 109, 110 and 111, have one contour for all phases. It is used for the phase
where it fits the CT best.

## All plans

| Patient | Plan | Covered | D98, median | D98, 10th percentile | cm3 at 57 Gy | Lung mean | Cord | Hot |
|---|---|---|---|---|---|---|---|---|
| 107 | belief | 97% | 60.9 | 59.2 | 136 | 9.3 | 31 | 68 |
| 107 | 5 mm margin | 79% | 59.2 | 53.7 | 102 | 8.9 | 33 | 63 |
| 107 | 10 mm margin | 94% | 61.3 | 59.3 | 130 | 8.7 | 33 | 63 |
| 107 | 15 mm margin | 99% | 61.3 | 61.0 | 157 | 9.2 | 33 | 65 |
| 109 | belief | 87% | 59.1 | 56.6 | 1044 | 22.6 | 42 | 67 |
| 109 | 5 mm margin | 37% | 56.0 | 49.7 | 843 | 20.3 | 49 | 66 |
| 109 | 10 mm margin | 98% | 59.9 | 58.8 | 1086 | 22.7 | 57 | 66 |
| 109 | 15 mm margin | 100% | 60.4 | 60.2 | 1318 | 25.0 | 65 | 66 |
| 110 | belief | 95% | 60.4 | 58.7 | 246 | 10.1 | 34 | 67 |
| 110 | 5 mm margin | 28% | 54.7 | 42.7 | 194 | 9.2 | 34 | 64 |
| 110 | 10 mm margin | 78% | 60.9 | 52.3 | 244 | 9.3 | 33 | 65 |
| 110 | 15 mm margin | 96% | 60.9 | 60.2 | 289 | 9.8 | 33 | 66 |
| 111 | belief | 86% | 59.8 | 55.7 | 328 | 13.3 | 35 | 68 |
| 111 | 5 mm margin | 8% | 50.3 | 42.4 | 245 | 12.2 | 47 | 64 |
| 111 | 10 mm margin | 65% | 58.6 | 51.1 | 310 | 12.3 | 51 | 66 |
| 111 | 15 mm margin | 91% | 61.6 | 57.8 | 377 | 13.5 | 41 | 66 |
| 115 | belief | 100% | 61.7 | 61.1 | 105 | 6.2 | - | 68 |
| 115 | 5 mm margin | 53% | 57.9 | 41.4 | 74 | 5.6 | - | 63 |
| 115 | 10 mm margin | 90% | 62.0 | 57.0 | 92 | 5.7 | - | 64 |
| 115 | 15 mm margin | 100% | 62.0 | 61.2 | 106 | 5.9 | - | 66 |
| 116 | belief | 100% | 61.6 | 61.1 | 277 | 9.0 | 33 | 68 |
| 116 | 5 mm margin | 78% | 59.6 | 52.0 | 204 | 8.0 | 39 | 66 |
| 116 | 10 mm margin | 100% | 61.7 | 61.3 | 265 | 8.3 | 39 | 64 |
| 116 | 15 mm margin | 100% | 61.7 | 61.4 | 301 | 8.9 | 39 | 66 |

Each patient is one drift, so this is six tests, and not 600.

## Without the drift

The same plans as the belief's, but for a tumour that does not drift, were made later. "Margin"
is the coverage of a margin with the same volume as the plan before it.

| Patient | No drift | cm3 | Margin | Belief | cm3 | Margin |
|---|---|---|---|---|---|---|
| 107 | 92% | 123 | 91% | 97% | 136 | 95% |
| 109 | 77% | 958 | 66% | 87% | 1044 | 87% |
| 110 | 84% | 231 | 65% | 95% | 246 | 79% |
| 111 | 65% | 296 | 52% | 86% | 328 | 72% |
| 115 | 90% | 88 | 82% | 100% | 105 | 99% |
| 116 | 100% | 240 | 91% | 100% | 277 | 100% |

- **The advantage over a margin is from averaging over the setup and breathing.** Without the
  drift, plans cover 10 points more than a margin with the same volume, on average, and with
  it 5. Part of that difference is that the coverage cannot be more than 100%.
- **The drift makes the plan larger**: 94% covered with 356 cm3, and 85% with 323 cm3 without
  it. The worst patient has 86%, and 65%.
- **That is hardly for the patient.** After two scans, the belief's mean is within 1 mm of the
  last position, and its standard deviation depends only on the time to the next scan and the
  noise: 3 to 5 mm in all six.
