# When to replan

Date: 2027-01-01

A tumour drifts between scans, so a plan gets worse with time. With a new plan in about 20 s
(`weight_prediction.py`), the question is when one is needed. This is a test of rules for it on the
13 patients of 4D-Lung with 4 to 8 scans (`tumour_drift.md`), in 44 decisions. The rules are now in
`replanning.py`, see the end.

- **Plans** are made on each scan but the last with `weight_prediction.py`, on the phase with the tumour nearest to
  its mean position. In 3 cases they have the same coverage (100%) as with 600 steps.
- **At each scan from the second**, a rule keeps the plan in use or takes the one made on this scan. It is then
  judged on the next scan, which the rule does not see: the share of setup shifts (4 mm) in which the
  GTV's D98 is at least 57 Gy, averaged over the 10 phases.
- **The belief** about the tumour's position at the next scan is that of `tumour_drift.py`, fitted to the
  other patients. It predicts the coverage of a plan at the next scan, for the tumour as it is today.

| Replan if | New plans | Coverage, mean | At least 90% | Lowest |
|---|---|---|---|---|
| never | 0 | 75.4% | 45% | 0% |
| always | 44 | 90.3% | 77% | 11% |
| the tumour is more than 10 mm from where it was planned | 6 | 84.8% | 61% | 0% |
| ... 8 mm | 10 | 86.2% | 70% | 0% |
| ... 6 mm | 16 | 89.3% | 77% | 0% |
| the plan covers less than 70% today | 9 | 88.3% | 66% | 24% |
| ... 80% | 14 | 90.0% | 73% | 24% |
| the plan is predicted to cover less than 70% | 9 | 89.9% | 70% | 24% |
| ... 80% | 16 | 91.4% | 77% | 24% |
| a new plan is predicted to cover 20 points more | 8 | 91.4% | 73% | 24% |
| ... 10 points | 12 | 91.8% | 77% | 24% |
| ... 5 points | 18 | 91.2% | 77% | 24% |
| (the better of the two, known afterwards) | 19 | 93.5% | 82% | 24% |

- **Replanning matters**: always is 15 points better than never (95% interval 3 to 30, patients
  drawn again).
- **About a quarter of the replans are enough.** With the predicted gain, 8 to 12 new plans are as good as 44
  (+1 point, -3 to 5, for 8). Replans that are chosen at random need about 40 for 90%.
- **The predicted gain is the best rule for a number of plans**: 91.4% with 8, where today's coverage gives
  88.3% with 9 (+3 points, 0.5 to 6.5). Any of 2 to 20 points works.
- **The predictions are right on average.** Where 90% or more is predicted, it is 96% both predicted and
  at the next scan. For 75 to 90% it is 83 and 83%, for 50 to 75%, 65 and 73%, and below that, 20 and 34%. The mean
  error for one plan and scan is 10 points.
- **More plans are not always better.** Where the plan in use is good, a new one can only follow the noise
  in the tumour's position: in patients 115, 118 and 119, always is 2 to 4 points worse than never. In
  patient 113, whose tumour moves back and forth, it is 16 points worse.

The rule is that of active inference in its simplest form: observe (the scan), update the belief, and take
the action with the better expected outcome, with a price for replanning (the 5 to 20 points).

## With the dose calculated again

Above, the dose moves with the vertebra. Here it is calculated again on the CT of the next scan, for the 31 of
the 44 decisions where there is one (all but each patient's last). The plans, the predictions and the rules are the same, and the
rule of 10 points was chosen before.

| Replan if | New plans | Coverage, mean | At least 90% | Dose moved, mean |
|---|---|---|---|---|
| never | 0 | 77.0% | 45% | 74.6% |
| always | 31 | 89.4% | 74% | 90.4% |
| the tumour is more than 8 mm from where it was planned | 6 | 86.8% | 71% | 85.9% |
| the plan covers less than 80% today | 10 | 89.1% | 71% | 90.4% |
| the plan is predicted to cover less than 80% | 11 | 89.4% | 74% | 90.9% |
| **a new plan is predicted to cover 10 points more** | 10 | 89.8% | 74% | 91.1% |
| ... 20 points | 8 | 90.3% | 74% | 91.0% |

- **The result holds.** The rule is as good as always (+0.4 points, 95% interval -2 to 2) with a third of the plans, and
  13 points better than never (1 to 28).
- **Moving the dose is a good shortcut.** In 108 pairs of a plan and a later scan, the coverage has the same mean (83.7%) and
  differs by 2.3 points on average, by 5 or less in 86%. The largest differences are where the D98 is close to
  57 Gy: 24 points in patient 113, and about 20 in patient 109, which has the largest tumour.
- **Looking ahead is not clearly better than today's coverage**: +0.7 points (0 to 2) for 10 points against
  80% today, with as many plans.
- **No rule helps patient 113**: 46 to 57%. Its tumour jumps 10 to 13 mm before the fourth
  scan, and no plan from before covers it there in more than 24% of the shifts.

## Limits

- The setup is taken to be aligned to the vertebra. Only the tumour is judged, not the dose to the organs on the next scan.
- The thresholds were not fixed before, and the rules were compared on the same 44 decisions, from 13 patients. The
  differences between good rules are small, and some can be chance.
- Most repeat scans only have the tumour's contour. The organs are copied from an earlier scan, in the
  vertebra's position. In 5 patients (113, 115, 117, 118 and 119) the cord has no contour, so its dose was not limited.
- The price of a new plan is only a number of points here. Its checks and the time of the staff are not in it.
- The first plan is only judged after the second scan. Until then it covers between 5 and 100%, and no rule can change that.

## In the code

`replanning.py` follows a patient from scan to scan, and can be run again after each new one:

    python -m pybrimstone.replanning measure 4D-LUNG positions.json
    python -m pybrimstone.replanning follow 4D-LUNG/110_HM10395 positions.json MODELS OUT

- **The rule** is the gain of 10 points, or with `--rule today` the coverage on the scan, with 80%.
- **It only makes a new plan if that can matter**: when the plan in use is predicted to cover 90% or more, none can
  gain 10 points. Patient 110 needs 3 plans for 5 scans, in about a minute on the GPU.
- **It skips scans that it can not trust**: without a contour of the tumour or vertebra, or with the carina more than 12 mm from
  where it was, as then another vertebra was contoured. Those are the 3 scans that were left out by hand.
  Scans on the same day as the one before are skipped too.
- **It says which organs have no contour**, as their dose is then not limited.

With the plans from above, it makes the same decision in 84 of 86 cases (both rules). The other two are within a few
points of the threshold. It uses 1200 shifts and not 300, so that chance matters less.
