# The cord's goal and the limit on the weights in the 3D plans

Date: 2026-12-31

With three levels, LUNG1-006 got a cord maximum of 45 Gy and a hot spot of 72 Gy outside the
PTV. Which goals prevent that?

Four LUNG1 cases, 7 beams, 6 MV, three levels of 200 steps. Doses are in Gy. "Limit" is how
much stronger than equal weights a beamlet can get: the sigmoid's maximum, relative to the
weight that gives the PTV 62 Gy. "Beyond the ring" is more than 20 mm from the PTV. Each
setting ran once.

## Conclusions

- **The cord's goal now ends at 30 Gy, and was 40.** Its maximum goes from 40-45 to 30-35 Gy,
  for almost the same dose to the PTV and the other organs.
- **The limit is now 3, and was 4.** The hot spot was 60 mm from the PTV, where a beam
  enters, and from beamlets at 80 to 97% of the maximum weight.
- **Goals for the tissue beyond the ring did not prevent it**, even with 5 times the body's
  weight: 5 cm3 is too small a part of the volume. A region of 60 mm around the PTV did, but
  with a higher lung V20 than the limit.
- **It is the limit and not the start.** With a limit of 4, but from the same point on the
  sigmoid as for 2.5, the hot spot stays at 75.5 Gy.
- **A lower limit costs a little** lung and heart dose. At 2.5 LUNG1-005 has a lung V20 of
  15%, and at 3 14%, so it is 3. But LUNG1-006 still gets 63 Gy beyond the ring at 3, and 54 Gy
  at 2.5.
- **The ring's goal is as it was.** With twice the weight, D95 falls below the prescription.

## Four cases

| Case | Cord goal | Limit | KL | D95 | Conformity | Lung mean | Lung V20 | Heart mean | Cord max | Hottest outside | Beyond the ring |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 002 | 40 | 4 | 0.0028 | 60.0 | 0.89 | 12.1 | 20.5% | 6.3 | 40 | 67 | 67 |
| 002 | 30 | 3 | 0.0029 | 59.9 | 0.89 | 12.2 | 20.6% | 6.7 | 34 | 66 | 61 |
| 002 | 30 | 2.5 | 0.0029 | 59.8 | 0.89 | 12.2 | 20.9% | 7.0 | 34 | 65 | 61 |
| 003 | 40 | 4 | 0.0039 | 60.5 | 0.83 | 6.7 | 11.4% | 0.3 | 41 | 63 | 59 |
| 003 | 30 | 3 | 0.0039 | 60.5 | 0.83 | 6.7 | 11.7% | 0.3 | 30 | 63 | 57 |
| 003 | 30 | 2.5 | 0.0040 | 60.5 | 0.84 | 6.8 | 11.7% | 0.3 | 30 | 63 | 56 |
| 005 | 40 | 4 | 0.0032 | 60.0 | 0.83 | 8.2 | 13.0% | 0.6 | 40 | 66 | 66 |
| 005 | 30 | 3 | 0.0033 | 60.0 | 0.85 | 8.5 | 13.8% | 0.6 | 31 | 63 | 59 |
| 005 | 30 | 2.5 | 0.0034 | 59.9 | 0.86 | 8.8 | 15.1% | 0.6 | 32 | 63 | 59 |
| 006 | 40 | 4 | 0.0035 | 59.8 | 0.81 | 8.6 | 13.6% | 4.3 | 45 | 72 | 72 |
| 006 | 30 | 3 | 0.0035 | 59.7 | 0.85 | 8.8 | 15.1% | 4.8 | 35 | 65 | 63 |
| 006 | 30 | 2.5 | 0.0036 | 59.6 | 0.86 | 8.9 | 15.3% | 5.2 | 35 | 63 | 54 |

The KL is of each setting's own goals, so those with another cord goal are not quite
comparable.

## Other goals, LUNG1-006

| Goals | Limit | D95 | Conformity | Lung V20 | Cord max | Hottest outside |
|---|---|---|---|---|---|---|
| cord 30 | 4 | 59.8 | 0.79 | 14.0% | 35 | 76 |
| cord 30, twice the weight | 4 | 59.7 | 0.79 | 14.2% | 35 | 76 |
| cord 30, from 0.4 of the maximum weight | 4 | 59.8 | 0.82 | 14.4% | 35 | 76 |
| body, 5 times the weight | 4 | 59.8 | 0.81 | 13.8% | 44 | 74 |
| beyond the ring to 45 Gy, weight 0.5 | 4 | 59.8 | 0.81 | 13.7% | 45 | 73 |
| beyond the ring to 45 Gy, weight 2.5 | 4 | 59.9 | 0.82 | 13.9% | 44 | 74 |
| cord 30, 20 to 60 mm from the PTV to 45 Gy, weight 2.5 | 4 | 59.7 | 0.85 | 15.8% | 35 | 65 |
| cord 30, ring with twice the weight | 2.5 | 59.1 | 0.86 | 15.0% | 35 | 62 |
