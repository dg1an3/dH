# A belief about the tumour's drift, and planning with it

Date: 2026-12-31

Some patients of [4D-Lung](https://doi.org/10.7937/K9/TCIA.2016.ELN8YGLE) (CC BY 3.0) were
scanned again during the treatment. `tumour_drift.py` infers from the contours how the tumour
drifts, with a variational free energy. This tests the belief on 13 patients, and plans that
use it on one.

## Conclusions

- **Tumours drift more between scans than they move in a breath.** The centre is 8 mm from
  where it was planned (median of 57 scans), and 32 mm at most. At least 98% of the tumour
  is within 10 mm of the planned one in 68% of the scans.
- **The belief is calibrated.** For the next scan, with that patient left out of the fit, 88%
  of the positions are inside its 90% ranges. Its error is 5.7 mm (rms), 12.7 mm for the
  planned position and 5.8 mm for that of the last scan: it is not more accurate than that.
- **Planning again helps most.** In patient 114 the first plan with a 10 mm margin covers the
  tumour in 2 to 5% of the setup shifts on scans 3 to 5, and a new one on the scan before in
  35 to 78%.
- **Averaging over the belief is not enough.** The new plans with it cover 47% on average, 45%
  without the drift, 63% with a 10 mm margin and 87% with 15 mm. The average lets a rare miss
  of the tumour be paid for by the organs. It treats less volume, and the cord gets 35 to 38
  Gy, not 47 to 59.

## The belief

The position is that of the centre of the tumour's contour from that of a vertebra. It is a
random walk with noise, for each axis. The belief q is a Gaussian, and the one with the
least F = E_q[-log p(positions | drift)] + KL(q || p(drift)) is known exactly. There is no
weight to choose, unlike for the entropy in `entropy_weight_sweep.md`. The walk and noise
make the sum of F the least over the other patients. The objective of the plans is still the
KL of the histograms, averaged over the belief: it is not part of F.

Left out: 3 scans where another vertebra seems to have been contoured (the carina is more
than 12 mm from its median position in the patient), and patient 103, with the same contours
in both scans. Some scans have one contour for all phases. A tumour that shrinks on one side
also has another centre, and that is part of the drift here.

## A drift rate for each patient

The walk is the same for all patients, so that a tumour that has moved a lot gets no more room
than one that has not. An experiment, not in the code: the variance of each patient's walk has
a scale of its own, log-normal around that of all, and the belief is about it as well. With
one more unknown, the belief is a sum over 21 values of it, which is as good as exact.

It is no better for the next scan. For the same 44 predictions, with the patient left out:

| Walk | -log p of the next position | Inside the 90% range | Error, rms |
|---|---|---|---|
| the same for all | 7.94 | 88% | 5.7 mm |
| one for each patient | 7.93 | 88% | 5.7 mm |

The difference is -0.01, from -0.16 to 0.11 (95%, patients drawn again). Patients may differ: in
the fit to all, the scales are 0.7 to 1.8 times the walk. But even with
all of a patient's scans it is only known to a factor of 1.2 to 1.4 (one standard deviation),
and the gain in some patients (114, 108) is lost in
others (111, 107).

## Plans for patient 114

Each plan was made on one scan, and its dose calculated on the CT of a later one, with the
bones registered. The next scan is 0.9 to 2.6 weeks later. Then 60 setup shifts of 4 mm and
the breathing measured on that scan were made by moving the dose. The belief is from the
scans until the plan's, and the fit from the 12 other patients. All plans have the same
beams, wide enough for 15 mm, with beamlets of 7.5 mm.

Doses are in Gy, as if all of the treatment were given on the tested scan. "Covered" is the
part of the shifts with a D98 of the tumour of at least 57 Gy. "Cord" is the maximum that
10% of the shifts exceed.

| Plan on scan | Tested on | Plan | Covered | D98, median | D98, 10th percentile | Tumour at 57 Gy | cm3 at 57 Gy | Lung mean | Cord |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2 | 10 mm margin | 32% | 52.1 | 38.4 | 97.1% | 633 | 13.0 | 57 |
| 1 | 2 | average, setup and breathing | 25% | 50.9 | 39.0 | 96.0% | 523 | 12.4 | 38 |
| 1 | 2 | average, belief too | 30% | 53.3 | 42.3 | 96.7% | 545 | 12.5 | 38 |
| 1 | 2 | 15 mm margin | 67% | 60.0 | 49.4 | 98.4% | 751 | 14.5 | 59 |
| 1 | 3 | 10 mm margin | 5% | 41.2 | 33.0 | 92.9% | 633 | 13.0 | 54 |
| 1 | 3 | average, setup and breathing | 0% | 39.9 | 32.3 | 90.0% | 523 | 12.4 | 39 |
| 1 | 3 | average, belief too | 2% | 41.7 | 32.8 | 91.5% | 545 | 12.5 | 38 |
| 1 | 3 | 15 mm margin | 32% | 50.4 | 40.8 | 96.1% | 751 | 14.5 | 57 |
| 1 | 4 | 10 mm margin | 2% | 41.5 | 29.6 | 93.4% | 633 | 13.0 | 52 |
| 1 | 4 | average, setup and breathing | 0% | 38.6 | 24.6 | 91.1% | 523 | 12.4 | 37 |
| 1 | 4 | average, belief too | 0% | 41.9 | 28.4 | 92.5% | 545 | 12.5 | 38 |
| 1 | 4 | 15 mm margin | 25% | 48.9 | 34.6 | 96.0% | 751 | 14.5 | 56 |
| 1 | 5 | 10 mm margin | 2% | 38.5 | 30.7 | 88.4% | 633 | 13.0 | 54 |
| 1 | 5 | average, setup and breathing | 0% | 38.4 | 30.7 | 84.3% | 523 | 12.4 | 37 |
| 1 | 5 | average, belief too | 2% | 39.0 | 30.1 | 86.3% | 545 | 12.5 | 37 |
| 1 | 5 | 15 mm margin | 10% | 45.1 | 37.0 | 93.3% | 751 | 14.5 | 57 |
| 2 | 3 | 10 mm margin | 77% | 59.9 | 50.9 | 98.4% | 564 | 12.8 | 51 |
| 2 | 3 | average, setup and breathing | 43% | 55.7 | 48.1 | 96.6% | 474 | 12.3 | 37 |
| 2 | 3 | average, belief too | 55% | 57.3 | 49.8 | 97.0% | 479 | 12.3 | 38 |
| 2 | 3 | 15 mm margin | 92% | 61.4 | 59.3 | 99.6% | 677 | 14.2 | 58 |
| 3 | 4 | 10 mm margin | 78% | 60.9 | 54.2 | 99.0% | 566 | 12.5 | 55 |
| 3 | 4 | average, setup and breathing | 72% | 58.7 | 50.4 | 98.0% | 476 | 12.1 | 36 |
| 3 | 4 | average, belief too | 70% | 58.8 | 51.7 | 98.1% | 493 | 12.1 | 36 |
| 3 | 4 | 15 mm margin | 100% | 61.1 | 60.9 | 99.7% | 670 | 13.5 | 51 |
| 4 | 5 | 10 mm margin | 35% | 53.2 | 37.5 | 96.3% | 528 | 12.6 | 47 |
| 4 | 5 | average, setup and breathing | 20% | 49.0 | 35.3 | 94.2% | 443 | 12.1 | 35 |
| 4 | 5 | average, belief too | 17% | 48.1 | 34.3 | 93.7% | 466 | 12.3 | 36 |
| 4 | 5 | 15 mm margin | 68% | 60.7 | 47.7 | 98.3% | 638 | 13.9 | 49 |

This is one patient, the one with the largest drift of the 13, so the numbers are not what to
expect in others. A tumour contour that differs between scans counts as drift. The organs
on scans 2 to 5 were moved there from the first by registration.

## From the CTs alone

An experiment, not in the code: F was minimized for patient 114 with the CTs instead of the
contours as what is observed. A first model, with all near the tumour moving with it, was 14
to 22 mm off. A second, with each voxel in the lung or tumour one or the other, was 9 to 14
mm off, but gave itself 1 to 2 mm (standard deviation). It was chosen on the same patient.
