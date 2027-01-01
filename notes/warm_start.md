# Starting the optimizer from predicted weights

Date: 2027-01-01

This is in `weight_prediction.py` (`quick_plan`): a network predicts each beamlet's weight from what its ray goes
through, with the dose that `dose_prediction.py` predicts as one of its inputs. It is a 2D network
for each beam, which also sees the mean of the other beams. It is trained on the weights of 318 plans of the library in
2 minutes, and is off by 0.015, where the same weight for all beamlets is off by 0.033 (the most is 0.2).

With the faster dose of `faster_dose.md`, `weight_prediction.py plan` made three of these plans in 18 to 20 s:
4 to 8 s for the dose, 1 s for the prediction, and 10 to 15 s for 25 steps. Other programs
used about a third of the GPU then: the steps took 5 to 9 s for the same cases in the test above.

The optimizer then starts from these weights, at the finest level only. It is compared with the usual
start, coarse to fine with fewer steps, and with weights that are fitted to the
predicted dose. This is for 19 of the 80 cases that neither network was trained on: 14 at random, and the
5 that are covered in less than 95%, most of them near the cord. The score is the objective minus that of the
library's plan, which has 200 steps at each of 3 levels (about 66 s). All are measured with other
shifts than they were optimized with.

| Start | Steps | s | Score, mean | Covered, 14 random | Least | Covered, 5 hard |
|---|---|---|---|---|---|---|
| usual (the library) | 3 x 200 | 66 | 0 | 100.0% | 100% | 68% |
| usual | 3 x 25 | 8 | 0.007 | 97.2% | 95% | 61% |
| usual | 3 x 10 | 3.5 | 0.012 | 89.3% | 64% | 49% |
| fitted to the predicted dose | 10 | 2.2 | 0.010 | 93.6% | 82% | 44% |
| predicted weights | 0 | 0.04 | 0.024 | 77.3% | 3% | 59% |
| predicted weights | 10 | 2.2 | 0.004 | 97.4% | 93% | 64% |
| predicted weights | 25 | 5.6 | 0.003 | 99.2% | 97% | 64% |

- **The predicted weights are not a plan by themselves**: in one case they cover the tumour in 3% of
  the shifts. They need some steps.
- **With 10 steps they are about as good as the usual start with 75**, in a quarter of the time. With
  25 they are nearly as good as the library, 12 times faster. On average the cord
  gets 3 Gy less than in the library's plans in the random cases, and 1 Gy more in the hard ones.
- **Weights from the predicted dose are worse** than the predicted weights.
- **The time is now that of the beamlets' dose**: 24 s (median) for the finest level, and 6 s for the
  two others, which the predicted weights do not need. So a plan takes about 30 s and not 95.
- A small difference in the score can be a large one in the coverage, so the score alone is not
  enough to compare.
