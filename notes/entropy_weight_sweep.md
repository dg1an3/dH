# Entropy regularizer weight (W) sweep

Date: 2026-07-20, rerun 2026-12-28, 3D plans 2026-12-31

Sweep of `BRIMSTONE_ENTROPY_WEIGHT` (referred to as *W*) over the separable
entropy regularizer, plus a beam-count comparison. Written up because the
previous determination of W left no record, and re-deriving it cost a session.

## 3D lung plans in PyTorch (2026-12-31)

Separable entropy in `lung_plan.py`: 7 beams, 6 MV, 3 mm, 200 Adam steps at a single
resolution. LUNG1-003 has 1,663 beamlets (`H_max` 1,153) and LUNG1-005 has 2,535. Doses
are in Gy, for the PTV unless they say otherwise. "KL" is what was optimized. With slope
variance its blur differs from plan to plan, so "KL, fixed blur" is there to compare.

LUNG1-003, starting with all beamlets at a quarter of the maximum:

| W | slope variance | KL | KL, fixed blur | H/H_max | D95 | D2 | conformity | lung mean | hottest outside |
|---|---|---|---|---|---|---|---|---|---|
| 0 | off | 0.0046 | 0.0046 | 66% | 60.4 | 63.8 | 0.82 | 7.1 | 62 |
| 0 | on | 0.0030 | 0.0053 | 57% | 58.9 | 66.1 | 0.81 | 6.8 | 64 |
| 1e-06 | off | 0.0046 | 0.0046 | 66% | 60.4 | 63.8 | 0.82 | 7.1 | 62 |
| 1e-06 | on | 0.0030 | 0.0053 | 58% | 59.0 | 66.1 | 0.81 | 6.9 | 65 |
| 3e-06 | off | 0.0047 | 0.0047 | 67% | 60.4 | 63.7 | 0.82 | 7.2 | 62 |
| 3e-06 | on | 0.0030 | 0.0054 | 60% | 59.0 | 66.1 | 0.81 | 6.9 | 65 |
| 1e-05 | off | 0.0049 | 0.0049 | 69% | 60.4 | 63.6 | 0.81 | 7.3 | 62 |
| 1e-05 | on | 0.0033 | 0.0057 | 65% | 58.9 | 66.0 | 0.79 | 7.3 | 64 |
| 3e-05 | off | 0.0060 | 0.0060 | 74% | 60.4 | 63.4 | 0.78 | 7.8 | 62 |
| 3e-05 | on | 0.0046 | 0.0068 | 72% | 58.7 | 65.9 | 0.75 | 8.0 | 64 |
| 0.0001 | off | 0.0099 | 0.0099 | 80% | 60.6 | 63.0 | 0.67 | 8.7 | 62 |
| 0.0001 | on | 0.0095 | 0.0116 | 80% | 58.5 | 66.7 | 0.65 | 8.9 | 67 |

LUNG1-005, the same:

| W | slope variance | KL | KL, fixed blur | H/H_max | D95 | D2 | conformity | lung mean | hottest outside |
|---|---|---|---|---|---|---|---|---|---|
| 0 | off | 0.0040 | 0.0040 | 61% | 59.8 | 63.9 | 0.84 | 10.3 | 63 |
| 0 | on | 0.0029 | 0.0058 | 60% | 58.2 | 66.6 | 0.82 | 10.3 | 71 |
| 1e-05 | off | 0.0048 | 0.0048 | 66% | 59.9 | 63.7 | 0.83 | 10.9 | 63 |
| 1e-05 | on | 0.0036 | 0.0064 | 65% | 58.1 | 66.9 | 0.80 | 10.8 | 69 |

- **Entropy does not improve these plans.** KL only rises with W, and the PTV's
  coverage hardly changes. What changes is that more dose goes elsewhere:
  conformity falls and the lung dose rises. Below 1e-5 there is next to no effect.
- **The dip in KL at a small W, seen at 7 beams above, is not here.** These runs use Adam
  and one patient geometry each, and those used CG, so the cause is not known.
- **Slope variance lowers the KL that is optimized, but gives worse plans**, at every W
  and in both cases: D95 is lower, D2 higher. With a fixed blur its KL is higher too, so
  part of the gain is in the blur and not in the dose.
- **The start matters much more than W.** From RtModel's start, near zero (1e-3), the
  optimizer ends in a poor minimum, with or without entropy. LUNG1-003:

| W | slope variance | KL | KL, fixed blur | H/H_max | D95 | D2 | conformity | lung mean | hottest outside |
|---|---|---|---|---|---|---|---|---|---|
| 0 | off | 0.0162 | 0.0162 | 60% | 33.8 | 66.6 | 0.71 | 7.1 | 70 |
| 0 | on | 0.0315 | 0.0339 | 52% | 10.4 | 69.1 | 0.59 | 7.0 | 86 |
| 5e-06 | off | 0.0170 | 0.0170 | 62% | 31.7 | 66.9 | 0.70 | 7.2 | 72 |
| 5e-06 | on | 0.0289 | 0.0313 | 55% | 11.4 | 68.4 | 0.60 | 7.1 | 81 |

  RtModel goes through coarser levels first, which this does not test.

Each setting ran once.

### Three levels and the goals of `lung_goals.md`

The same with today's defaults: 12, 6 and 3 mm, 200 steps at each, the cord's goal to 30 Gy
and beamlets up to 3 times stronger than equal. Slope variance is not on at the coarsest
level.

| Case | slope variance | W | KL, fixed blur | H/H_max | D95 | D2 | conformity | lung mean | heart mean | cord max | hottest outside |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 003 | off | 0 | 0.0039 | 60% | 60.5 | 63.4 | 0.83 | 6.7 | 0.3 | 30 | 63 |
| 003 | off | 1e-05 | 0.0045 | 75% | 60.4 | 63.5 | 0.81 | 7.2 | 0.3 | 31 | 62 |
| 003 | off | 3e-05 | 0.0060 | 83% | 60.3 | 63.3 | 0.78 | 7.8 | 0.3 | 32 | 62 |
| 003 | off | 0.0001 | 0.0098 | 90% | 60.5 | 63.0 | 0.68 | 8.5 | 0.3 | 35 | 62 |
| 003 | on | 0 | 0.0046 | 60% | 59.7 | 64.7 | 0.83 | 6.8 | 0.3 | 32 | 66 |
| 003 | on | 1e-05 | 0.0052 | 74% | 59.3 | 64.8 | 0.80 | 7.2 | 0.3 | 31 | 63 |
| 003 | on | 3e-05 | 0.0067 | 82% | 59.1 | 65.1 | 0.76 | 7.7 | 0.3 | 32 | 65 |
| 003 | on | 0.0001 | 0.0110 | 90% | 58.9 | 65.7 | 0.66 | 8.6 | 0.3 | 36 | 66 |
| 006 | off | 0 | 0.0035 | 53% | 59.7 | 63.7 | 0.85 | 8.8 | 4.8 | 35 | 65 |
| 006 | off | 1e-05 | 0.0046 | 71% | 59.8 | 63.5 | 0.84 | 9.5 | 6.1 | 32 | 62 |
| 006 | off | 3e-05 | 0.0076 | 84% | 59.8 | 63.4 | 0.80 | 10.2 | 9.2 | 30 | 62 |
| 006 | off | 0.0001 | 0.0127 | 91% | 60.0 | 63.3 | 0.71 | 11.1 | 12.0 | 28 | 62 |
| 006 | on | 0 | 0.0041 | 53% | 59.0 | 64.8 | 0.82 | 8.7 | 4.9 | 36 | 65 |
| 006 | on | 1e-05 | 0.0052 | 70% | 59.0 | 64.7 | 0.83 | 9.4 | 5.9 | 33 | 63 |
| 006 | on | 3e-05 | 0.0082 | 83% | 58.7 | 65.1 | 0.78 | 10.2 | 8.8 | 30 | 65 |
| 006 | on | 0.0001 | 0.0139 | 91% | 58.5 | 65.9 | 0.70 | 11.1 | 12.1 | 29 | 67 |

- **The conclusions above hold.** Entropy raises the KL, and the dose to the lungs and
  heart. It draws every beamlet towards half of the maximum weight, so the beams even out:
  LUNG1-006 loses the oblique beam that mostly misses the heart, whose mean dose goes from
  4.8 to 12 Gy. It does lower that case's cord maximum and hot spot.
- **Slope variance gives a lower D95 and higher D2 at every W**, by 0.7 to 1.6 Gy and
  1.1 to 2.7 Gy. The organs get about the same. At a large W the entropy decides the
  beams, and the plans with and without slope variance look alike outside the PTV.

### Is this a variational free energy?

It has the form of one, but it is a regularizer. In F = E_q[energy] - H[q], q is a
distribution of something uncertain, and here:

- each beamlet has one weight. The separable entropy takes its part of the maximum as if it
  were the probability that the beamlet is on, which nothing else in the plan means.
- the KL is of one dose, and not an average over q.
- the KL is a weighted sum over regions and not a log-likelihood, so W is a free parameter.

Slope variance is closer: it is a fixed Gaussian spread of each sigmoid's input, that
reaches the histograms as blur. But its entropy would be the sum of log p(1 - p), and the
KL of an averaged histogram is at most the average KL, as KL is convex. That may be why the
optimizer can lower it through the blur. The weights are also chosen and not uncertain:
what is uncertain is the setup and the anatomy.

## Rerun with the corrected gradient (2026-12-28)

**This section replaces the W results below.** The July sweeps ran with a KL
gradient of the wrong sign (fixed in PR #66). The entropy gradient's sign was
right, so the two terms were combined with opposite signs and CG did not follow
the gradient of F.

Same DICOM series, isocenter, prescriptions and environment as in
"Configuration" below, except that External really was at 10-50 Gy here (see the
correction there). `H_max` is 135.2 at 5 beams and 189.2 at 7. Rows with
n > 1 show means; the third 1e-12 run at 5 beams is the pilot.

### 5 beams

| W | n | F | KL | H | H/H_max |
|---|---|---|---|---|---|
| 1e-12 | 3 | 0.00358 | 0.00358 | 52.3 | 39% |
| 1e-6 | 1 | 0.00332 | 0.00337 | 53.0 | 39% |
| 3e-6 | 1 | 0.00298 | 0.00314 | 53.8 | 40% |
| 1e-5 | 1 | 0.00228 | 0.00281 | 52.9 | 39% |
| 3e-5 | 1 | 0.00127 | 0.00317 | 63.2 | 47% |
| 1e-4 | 1 | -0.00473 | 0.00316 | 78.9 | 58% |
| 1.5e-4 | 2 | -0.00934 | 0.00351 | 85.7 | 63% |
| 2e-4 | 2 | -0.01427 | 0.00385 | 90.6 | 67% |
| 2.5e-4 | 2 | -0.01997 | 0.00439 | 97.4 | 72% |
| 3e-4 | 1 | -0.02529 | 0.00439 | 98.9 | 73% |
| 1e-3 | 1 | -0.10474 | 0.01123 | 116.0 | 86% |
| 3e-3 | 1 | -0.34661 | 0.02451 | 123.7 | 92% |

### 7 beams

Includes eight runs added later the same day.

| W | n | F | KL | KL range | H | H/H_max |
|---|---|---|---|---|---|---|
| 1e-12 | 3 | 0.00329 | 0.00329 | 0.0026-0.0040 | 57.7 | 30% |
| 5e-5 | 2 | -0.00292 | 0.00157 | 0.0016-0.0016 | 89.9 | 47% |
| 1e-4 | 2 | -0.00846 | 0.00235 | 0.0023-0.0024 | 108.0 | 57% |
| 2e-4 | 3 | -0.02083 | 0.00323 | 0.0032-0.0033 | 120.3 | 64% |
| 3e-4 | 1 | -0.03443 | 0.00504 | -- | 131.6 | 70% |

### What changed

- **There is no step at 2e-4.** `H` sits at its inert level (52-54) up to 1e-5,
  reaches 63 at 3e-5 and 79 at 1e-4, then keeps rising smoothly. The July jump
  between 1.5e-4 and 2e-4 does not appear with the correct gradient.
- **KL cannot separate the weights up to 2e-4 at 5 beams.** Repeats at one W
  agree to 1-6%, but KL also wanders from 0.0028 to 0.0037 across weights where
  `H` does not move (1e-12 to 1e-5). KL at 1e-4 and 1.5e-4 is inside that range
  and 2e-4 is just above it. From 2.5e-4 up the cost is clear: 0.0044 at
  2.5e-4, 0.011 at 1e-3, 0.025 at 3e-3.
- **At 7 beams, KL is lowest at 5e-5**, at about half its value with entropy off,
  and rises from there. At 2e-4 it is about level with entropy off. At 3e-4 it is
  higher than in any other 7-beam run, but that is a single run. The July finding
  that 3e-4 is more efficient at 7 beams than at 5 does not hold here.

  Correction: this note first said that KL at 7 beams was 23% higher at 2e-4 and
  94% higher at 3e-4 than with entropy off. That relied on one entropy-off run
  (KL 0.0026). Two more gave 0.0033 and 0.0040, so the baseline is too noisy to
  support those figures.

### Which W to use

If the separable term is used at all, **1e-4 is the better starting point at 5
beams**: `H` rises about 50% with no detectable KL cost. 2e-4 raises it about
73%, with a possible small cost. 1e-4 has one run at 5 beams. At
7 beams, 5e-5 gives the lowest KL.

This says nothing about whether higher `H` gives a better plan. DVHs were not
compared at 5 beams. The argument below against the term itself, that it pulls
every beamlet toward q = 0.5, does not depend on the gradient bug.

### Old gradient against fixed gradient

Two builds of the same day's code, differing only in `RtModel/Histogram.cpp` and
`RtModel/KLDivTerm.cpp`:

| beams | W | F old | F fixed | KL old | KL fixed | H old | H fixed |
|---|---|---|---|---|---|---|---|
| 5 | 1e-12 | 0.0037 | 0.0036 | 0.00371 | 0.00358 | 51.2 | 52.3 |
| 5 | 2e-4 | -0.0084 | -0.0143 | 0.00454 | 0.00385 | 64.8 | 90.6 |
| 5 | 3e-4 | -0.0169 | -0.0253 | 0.00434 | 0.00439 | 70.8 | 98.9 |
| 5 | 1e-3 | -0.0820 | -0.1047 | 0.01176 | 0.01123 | 93.8 | 116.0 |
| 7 | 1e-12 | 0.0031 | 0.0033 | 0.00306 | 0.00329 | 59.8 | 57.7 |
| 7 | 3e-4 | -0.0225 | -0.0344 | 0.00305 | 0.00504 | 85.3 | 131.6 |

The fixed gradient reaches a lower F in all four pairs with entropy on. With it
off (W=1e-12) the runs of the two builds overlap. At 7 beams and W=3e-4 it
reaches the lower F with a *higher* KL: it now trades dose fit for entropy as F asks, which
the old one did not manage to do.

Even the old-gradient build gives lower KL than July (0.0037 against 0.0056 at 5
beams, W=1e-12). External's interval is a likely cause: it was 0-30 Gy in July and
10-50 Gy here. Do not compare these numbers with the July ones.

### Not rerun

- The sigmoid height sweep. It ran at W=1e-12, where the sign matters less, but
  it is still old-gradient data.
- The softmax form.

### Method

`Brimstone_src.sln`, Release x64, VS 18, at `a2abea5` (the same
C++ sources as the merged PR #66); 8 runs in parallel. The
July driver needs the real mouse and keyboard, so these runs used one that sends
window messages only. It takes its prescriptions from
`automate_brimstone_ui.py`, and the values were read back from the toolbar in
every run but the pilot. `BRIMSTONE_LEGACY_PLANAR=1` was set to skip the web planar view.
The driver is not committed. The added 7-beam runs used a later build of `main`
(`ad8da57`) with a temporary, uncommitted DVH dump.

```
fixed 5 beams  W=1e-12   free_energy=0.003473148395  kl=0.003473148448  entropy=52.39129025
fixed 5 beams  W=1e-12   free_energy=0.003671752081  kl=0.003671752133  entropy=52.16389479
fixed 5 beams  W=1e-12   free_energy=0.00358213215  kl=0.003582132202  entropy=52.20990971
fixed 5 beams  W=1e-6    free_energy=0.003315541977  kl=0.003368583081  entropy=53.04110441
fixed 5 beams  W=3e-6    free_energy=0.002976010375  kl=0.003137476673  entropy=53.82209927
fixed 5 beams  W=1e-5    free_energy=0.002284591328  kl=0.002813922862  entropy=52.93315348
fixed 5 beams  W=3e-5    free_energy=0.00127259873  kl=0.003170012753  entropy=63.24713411
fixed 5 beams  W=1e-4    free_energy=-0.004731112152  kl=0.003158271308  entropy=78.8938346
fixed 5 beams  W=1.5e-4  free_energy=-0.009335914826  kl=0.003543269858  entropy=85.86123122
fixed 5 beams  W=1.5e-4  free_energy=-0.009347340238  kl=0.003477730083  entropy=85.5004688
fixed 5 beams  W=2e-4    free_energy=-0.01432356394  kl=0.003824847299  entropy=90.74205618
fixed 5 beams  W=2e-4    free_energy=-0.01422456627  kl=0.003873375805  entropy=90.48971036
fixed 5 beams  W=2.5e-4  free_energy=-0.02010127523  kl=0.004316155028  entropy=97.66972102
fixed 5 beams  W=2.5e-4  free_energy=-0.01983018974  kl=0.004471156025  entropy=97.20538306
fixed 5 beams  W=3e-4    free_energy=-0.02528770389  kl=0.004388745994  entropy=98.92149962
fixed 5 beams  W=1e-3    free_energy=-0.1047428907  kl=0.01122848357  entropy=115.9713743
fixed 5 beams  W=3e-3    free_energy=-0.3466103549  kl=0.02451392909  entropy=123.7080947
fixed 7 beams  W=1e-12   free_energy=0.002604511341  kl=0.002604511402  entropy=60.51389097
fixed 7 beams  W=2e-4    free_energy=-0.02081663718  kl=0.00321334009  entropy=120.1498863
fixed 7 beams  W=3e-4    free_energy=-0.03442900098  kl=0.005042914524  entropy=131.5730517
old   5 beams  W=1e-12   free_energy=0.003817211083  kl=0.003817211134  entropy=50.45942878
old   5 beams  W=1e-12   free_energy=0.00361187783  kl=0.003611877882  entropy=51.9378444
old   5 beams  W=2e-4    free_energy=-0.008423800952  kl=0.004538746556  entropy=64.81273754
old   5 beams  W=3e-4    free_energy=-0.01690417946  kl=0.004343994495  entropy=70.82724652
old   5 beams  W=1e-3    free_energy=-0.08203816773  kl=0.01175742425  entropy=93.79559198
old   7 beams  W=1e-12   free_energy=0.003055296128  kl=0.003055296188  entropy=59.81881771
old   7 beams  W=3e-4    free_energy=-0.02253077909  kl=0.003048354587  entropy=85.26377893

# added later the same day, 7 beams
fixed 7 beams  W=1e-12   free_energy=0.00399347869  kl=0.003993478746  entropy=56.25036853
fixed 7 beams  W=1e-12   free_energy=0.003281374159  kl=0.003281374216  entropy=56.32004885
fixed 7 beams  W=5e-5    free_energy=-0.002936662904  kl=0.001552684066  entropy=89.78693941
fixed 7 beams  W=5e-5    free_energy=-0.002906804305  kl=0.001589356797  entropy=89.92322204
fixed 7 beams  W=1e-4    free_energy=-0.008413093846  kl=0.0023081529  entropy=107.2124675
fixed 7 beams  W=1e-4    free_energy=-0.008498006928  kl=0.002385265443  entropy=108.8327237
fixed 7 beams  W=2e-4    free_energy=-0.02080328343  kl=0.003182917103  entropy=119.9310027
fixed 7 beams  W=2e-4    free_energy=-0.02088343445  kl=0.003286846402  entropy=120.8514043
```

---

# July 2026 sweeps (old gradient)

Everything from here on was measured with the wrong-signed KL gradient. It is
kept as a record. Do not pick a W from it.

## Objective under test

`Prescription::operator()` (`RtModel/Prescription.cpp:388-467`) computes

```
F = KL - w * H
```

Two forms of `H`, selected by `BRIMSTONE_ENTROPY_SEPARABLE`:

- **softmax** (default, `w != 0`): `p = softmax(vInput)`, `H = -sum p_i log p_i`.
  Bounded by `log(nDim)`. Globally coupled -> dense Hessian; the code notes CG
  stalls at w=0.01.
- **separable** (`BRIMSTONE_ENTROPY_SEPARABLE=1`): `q_i = Sigmoid(x_i)`,
  `H = sum_i [-q_i ln q_i - (1-q_i) ln(1-q_i)]`. Bounded by `nDim * ln2`.
  Diagonal Hessian. Pushes each beamlet toward q=0.5.

**W does not transfer between the two forms.** Their `H` differ by ~10 orders of
magnitude on the same plan, so a W tuned for one is meaningless in the other.

## Configuration

| | |
|---|---|
| exe | `x64/Release/Brimstone.exe` (built 2026-07-17) |
| DICOM | `C:\Users\Derek\Downloads\hnum_dicom_micro\dicom_micro` |
| beams | 5 (and 7 where noted); 39 beamlets/beam |
| isocenter | (218.0, 218.0, -172.0) mm |
| driver | `python/automate_brimstone_ui.py` |
| env | `BRIMSTONE_ENTROPY_SEPARABLE=1`, `BRIMSTONE_DETERMINISTIC=1` |

Prescriptions:

| structure | type | interval | weight | precedent |
|---|---|---|---|---|
| PTV | Target | 60-70 Gy | 2.5 | 1 |
| Spinal Cord | OAR | 0-30 Gy | 2.5 | 1 |
| Parotid(L) | OAR | 0-30 Gy | 0.15 | 1 |
| Parotid(R) | OAR | 0-30 Gy | 0.15 | 1 |
| External | OAR | 0-30 Gy (10-50 intended) | 0.15 | 2 |

**Correction (2026-12-30):** this table first gave 10-50 Gy for External. The driver
never applied the intervals it set: it changed the "Edit Interval" checkbox without
the click that Brimstone acts on. Every structure kept the default for its type,
60-70 Gy for a target and 0-30 Gy for an organ. Only External was meant to differ.
This is fixed in `automate_brimstone_ui.py`, which now also reads the intervals back.

The December rerun used a different driver, which is not available to check. Its
results match 10-50 Gy: repeating the 7-beam plan gave KL 0.0029 and 0.0040 with
entropy off and 0.0016 at W=5e-5, against 0.0046, and 0.0036 and 0.0045, at 0-30 Gy.

Beamlet count is hardcoded in two independent places, both `nBeamletCount = 19`
(`Brimstone/PlanSetupDlg.cpp:71`, `RtModel/PlanPyramid.cpp:113`), giving
`-19..+19` = 39 beamlets per beam. Changing it requires editing both and
rebuilding; the halving in PlanPyramid reaches 0 for small values, which is
untested.

`BRIMSTONE_DETERMINISTIC=1` removes the message-timing dependence of the
iteration count (`Brimstone/OptThread.cpp:101-118`), so runs are comparable
point to point.

## Prerequisite: dose-unit bug in the driver (fixed)

> Correction (2026-12-30): the driver did write these values into the boxes, but
> they were never applied (see "Configuration"). So the plans were not prescribed
> 100x too high, and this fix did not change them.

Before this sweep, `automate_brimstone_ui.py` wrote `int(dose_Gy * 100)` into the
dose edit boxes. The boxes hold **Gy as a plain integer** --
`OnBnClickedBtnSetinterval` (`Brimstone/PrescriptionToolbar.cpp:373`) divides by
100 to get the internal value (Gy/100). So every prescription was set 100x too
high: PTV 6000-7000 Gy, OARs 0-3000 Gy.

The `*100` at `PrescriptionToolbar.cpp:150` is the *display* half of that
round-trip (`GetMinDose()` is already Gy/100), not an extra scaling to
reproduce. Fixed in this branch.

All results below use corrected doses. Any earlier W determination predates the
fix and should be considered void.

## Results, 5 beams

> Old gradient. Superseded by the 2026-12-28 rerun at the top.

Baseline is W=1e-12: small enough to be inert (`w*H ~ 4e-11`) but non-zero, so
the entropy block still runs and reports `H`. At exactly W=0 the block is
skipped (`Prescription.cpp:406`) and `H` reads 0.

`H_max = 195 * ln2 = 135.2`

| W | KL | dKL | H | H/H_max | dH | w*H / KL | dH%/dKL% |
|---|---|---|---|---|---|---|---|
| 1e-12 | 0.005598 | -- | 43.33 | 32.1% | -- | ~0 | -- |
| 1e-6 | 0.005867 | +4.8% | 43.47 | 32.2% | +0.3% | 0.7% | 0.1 |
| 3e-6 | 0.005746 | +2.6% | 45.81 | 33.9% | +5.7% | 2.4% | 2.2 |
| 1e-5 | 0.005769 | +3.0% | 42.64 | 31.5% | -1.6% | 7.4% | -- |
| 3e-5 | 0.005881 | +5.1% | 43.62 | 32.3% | +0.7% | 22% | 0.1 |
| 1e-4 | 0.006087 | +8.7% | 43.74 | 32.4% | +0.9% | 72% | 0.1 |
| **3e-4** | **0.006815** | **+21.7%** | **67.12** | **49.7%** | **+54.9%** | -- | **2.5** |
| 1e-3 | 0.015058 | +169% | 92.70 | 68.6% | +114% | -- | 0.7 |
| 3e-3 | 0.039080 | +598% | 109.41 | 80.9% | +152% | -- | 0.3 |

**The knee is at W = 3e-4.** Below it the regularizer is inert in the sense that
matters: `H` stays near ~43 across a 100x range of W, non-monotone, dipping
*below* baseline at 1e-5, while KL slowly degrades. Above it the exchange rate
collapses toward the q=0.5 collapse.

That sub-3e-4 band was originally described here as "noise". That is not
supported: the only same-binary repeat measured (7 beams, W=3e-4) reproduced to
0.014% on KL and 0.025% on H, whereas the band spans ~7% in H -- two to three
orders of magnitude larger. So small W does perturb the solution; it just does
not perturb it in the direction of raising entropy. Caveat on the caveat: that
repeat is at W=3e-4, and scatter could well be larger in the dead zone where the
entropy gradient is weak and CG has less to anchor it. A repeat at W=1e-5 would
settle it. Either way the knee conclusion is untouched -- +21.7% KL and +54.9% H
at 3e-4 dwarf both readings.

The knee is not pinned precisely; 1e-4 to 3e-4 is unexplored and the true
optimum may be nearer 2e-4.

### Filling the 1e-4 -> 3e-4 gap (2026-07-23): knee is at ~2e-4

> Old gradient. Superseded by the 2026-12-28 rerun at the top.

Fresh `x64/Release/Brimstone.exe` (rebuilt 2026-07-23 17:05 from this branch),
5 beams, `BRIMSTONE_ENTROPY_SEPARABLE=1`, `BRIMSTONE_DETERMINISTIC=1`. The 1e-4
and 3e-4 anchors were re-run on this binary and reproduce the table above to
<0.2% (1e-4: H 43.80 vs 43.74; 3e-4: H 67.12 vs 67.12), so the new interior
points are directly comparable. Interior points are n=2; `H` mean shown.

| W | KL (mean) | H (mean) | H/H_max | n |
|---|---|---|---|---|
| 1e-12 | 0.005728 | 43.54 | 32.2% | 2 |
| 1e-4 | 0.006098 | 43.80 | 32.4% | 1 |
| 1.5e-4 | 0.006293 | 45.84 | 33.9% | 2 |
| **2e-4** | **0.006064** | **64.00** | **47.3%** | **2** |
| 2.5e-4 | 0.006571 | 59.73 | 44.2% | 2 |
| 3e-4 | 0.006813 | 67.12 | 49.6% | 1 |

**The entropy term does nothing until ~2e-4, then engages abruptly.** `H` sits
at the inert baseline (~43-46) through 1.5e-4, then jumps to ~64 at 2e-4 -- a
step, not a ramp. The 2e-4 jump reproduces to 0.02% on H across the two passes,
so it is a real feature of the objective, not CG scatter. The note's earlier
guess ("nearer 2e-4") is confirmed and sharpened: the onset sits between 1.5e-4
and 2e-4. So the operative "knee" -- where the regularizer starts to bite -- is
~2e-4, below the 3e-4 identified from the coarse grid (3e-4 is simply the first
coarse point past the onset).

**KL is not a usable discriminant in this band; only H is.** This settles the
dead-zone-scatter caveat left open above. Measured *same-binary* run-to-run
scatter at W=1e-12 (deepest dead zone, entropy gradient ~0):

```
1e-12  kl=0.00592661  H=43.58
1e-12  kl=0.00552984  H=43.49
```

`H` reproduces to 0.2%, but **KL spans 7.2%** -- two deterministic runs of the
same binary, same inputs, landing in CG basins that differ by 7% in KL. (Runs
are not bit-identical even under `BRIMSTONE_DETERMINISTIC`; residual thread-order
FP reduction in the beamlet calc remains.) That is the same ~7% the note called
out at 3e-4, now pinned to the *dead zone* specifically -- exactly where the note
predicted scatter would be largest. Consequence: the few-percent KL "degradation"
across the sub-2e-4 points is within this basin noise and must not be read as
regularizer effect. In particular the tempting reading that 2e-4 is a low-KL
sweet spot (its KL, 0.00606, sits below its neighbors) is **not supported** --
that KL gap is smaller than the 7% baseline scatter. What survives is the `H`
signal, whose scatter is <1.3% throughout.

**Best W, stated carefully.** If the separable term is used at all, ~2e-4 is the
operating point: it is the smallest W that fully engages the regularizer
(`H` 43->64), and everything above it (2.5e-4, 3e-4, and the decade beyond)
only adds KL cost -- clearly above the noise floor by 2.5e-4 -- while `H` climbs
toward the q=0.5 collapse. But this does not revise the closing verdict below:
even at its best operating point the term buys entropy the parameterization does
not want. Use the parameterization, not the prior.

### Scaling W by value ratio is wrong

The first bracket for this sweep was chosen so that `w*H / KL` landed in the
1-25% range. That heuristic failed: at W=1e-4, `w*H` is 72% of the objective and
`H` still moves only 0.9%.

What steers CG is the gradient, not the value. `H` sums ~195 per-beamlet terms of
O(0.7), so its value is large (~43) while its per-element gradient
`log(qc/q) * dSigmoid(x)` is O(0.1) -- `dSigmoid` caps at `s/4 = 0.125` for
`s = 0.5`. KL is the reverse: small in value, concentrated in gradient. An
objective that looks entropy-dominated by value can still be entirely KL-driven.

**Scale W by gradient magnitude, not by `w*H / KL`.**

## Results, 7 beams

> Old gradient. Superseded by the 2026-12-28 rerun at the top.

KL is not comparable across beam counts, so this is a self-contained pair.

`H_max = 273 * ln2 = 189.2`

| W | KL | H | H/H_max | dKL | dH | dH%/dKL% |
|---|---|---|---|---|---|---|
| 1e-12 | 0.004960 | 52.50 | 27.7% | -- | -- | -- |
| 3e-4 | 0.005558 | 80.66 | 42.6% | +12.1% | +53.6% | **4.4** |

**W=3e-4 is about twice as efficient at 7 beams** -- nearly the same entropy gain
for roughly half the KL cost (exchange 4.4 vs 2.5). More beams means more degrees
of freedom to absorb the entropy pressure.

Two side observations:

- The 7-beam regularized plan (KL 0.005558) ties the 5-beam *unregularized* one
  (0.005598). Going 5->7 beams pays for the regularizer outright.
- Baseline entropy fraction is *lower* at 7 beams (27.7%) than 5 (32.1%) -- more
  beamlets sharing the same dose sit nearer their rails, not further.

## Open questions

1. **Is raising H desirable at all?** Not established, and every W that does
   anything makes KL worse. Whether the entropy bought is worth it is a DVH
   question, not an objective-value one -- compare the 7-beam 3e-4 plan against
   its baseline in the viewer before adopting 3e-4. (Superseded in practice by
   the height sweep below, which shows H maximized at the KL optimum.)

   NOTE: an earlier version of this section read "~28-32% of max entropy, i.e.
   not saturated". That inference was wrong. Binary entropy is flat near q=0.5
   and steep near the rails, so 28% of max corresponds to a typical `q ~ 0.048`
   -- strongly bimodal, sitting near a rail. The plans *are* saturated in that
   sense. Sparse beamlet solutions are expected and fine in IMRT; the concern is
   gradient suppression, and at q~0.048 with s=0.5, `dSigmoid = s*q*(1-q) ~
   0.023` against a peak of `s/4 = 0.125` -- about 18% of peak. Suppressed, not
   frozen.
2. **Saturation diagnosis is unresolved.** Under the 100x doses the *softmax* H
   read 1.35e-09 (near-total collapse). Post-fix the *separable* H reads healthy.
   Those are different functions of the parameters, so the improvement cannot be
   cleanly attributed to the dose fix rather than the change of measure. A
   softmax-form run under corrected doses would settle it.
3. **Sigmoid parameterization** (`SIGMOID_SCALE` height = 0.2 at
   `Prescription.cpp:14`; `InputScale` steepness = 0.5, registry-backed) is
   untouched here. Height is compile-time but cancels exactly out of the
   adaptive-variance path (`Prescription.cpp:543-554`), so sweeping it moves only
   the beamlet ceiling -- a clean sweep. Steepness does *not* cancel
   (`varSlope = dSigmoid(x,s)/dSigmoid(0,s)`), so sweeping it confounds the
   parameterization with the variance normalization.

## Sigmoid height sweep (supersedes the W thread)

> Old gradient, and not rerun. Treat the optimum at 0.2 as unconfirmed.

7 beams, W=1e-12 (regularizer off), separable, **new binary** (see caveat below).
Height is `BRIMSTONE_SIGMOID_SCALE`, the transform amplitude
`weight = height * Sigmoid(x, s)` -- i.e. the per-beamlet weight ceiling.

Typical `q` is recovered by inverting the mean per-beamlet binary entropy
`H/nDim`. **Binary entropy is symmetric under `q <-> 1-q`, so it cannot
distinguish the top rail from the bottom rail.** Both branches are listed; the
choice between them below is physical reasoning, not measurement.

| height | KL | x vs 0.2 | H | H/nDim | typical q |
|---|---|---|---|---|---|
| 0.05 | 0.048597 | 9.8x | 3.57 | 0.013 | ~0.998 or 0.002 |
| 0.1 | 0.017802 | 3.6x | 14.04 | 0.051 | ~0.991 or 0.009 |
| **0.2** | **0.004967** | **1.00** | **52.87** | **0.194** | ~0.049 or 0.951 |
| 0.4 | 0.023231 | 4.7x | 16.29 | 0.060 | ~0.012 or 0.988 |

**0.2 is a sharp optimum; the existing value is validated.** A factor of two in
either direction costs 3.6-4.7x in KL. The two ends fail for opposite reasons:

- **ceiling too low** (0.05, 0.1): beamlets cannot deliver 60-70 Gy at any
  weight, so they max out. KL blows up from unreachability, not conditioning.
- **ceiling too high** (0.4): beamlets need less weight, `q` falls to ~0.012,
  deep into the sigmoid's flat region. `dSigmoid = s*q*(1-q) ~ 0.0057`, **4.5%
  of peak**, versus 18% at height 0.2. Gradient suppression.

So 0.2 sits between an unreachability wall and a vanishing-gradient wall.

### This closes out the entropy-regularizer thread

`H` is *maximized* at exactly the height that minimizes KL. At the
parameterization's natural optimum the plan is already as de-saturated as this
axis permits, so the separable regularizer has nothing to add -- and what it
does add costs KL while pushing toward a uniform half-max fluence field.

That is worth stating plainly: the separable term's fixed point is `q = 0.5` for
*every* beamlet (`dH/dx_i = ln((1-q)/q) * dSigmoid`), i.e. a flat fluence across
all beamlets. For IMRT, where most beamlets should be off, that is close to the
opposite of what is wanted. The monotone KL degradation once the term engages is
the term making progress toward a target we do not want, not overshooting a good
one. Use the parameterization, not the prior.

### Binary caveat

Everything above the height sweep was measured on the Jul-17 build; the height
sweep and after are on the build that added `SigmoidParams.h`. Cross-binary
regression at 7 beams / W=3e-4: KL +0.096%, H +0.068%. The likely cause is loss
of constant folding -- `SIGMOID_SCALE` was a compile-time literal and is now
runtime-initialized, changing FP association at every site, which CG amplifies.
Plausible, not verified: the same-binary repeat sample is n=1, which is no basis
for a noise estimate. **Do not compare numbers across the two builds.**

New-binary 7-beam W=1e-12 baseline: `kl=0.004966579  entropy=52.86549`
(Jul-17 equivalent: `0.004960316 / 52.49837`).

## Raw data

`free_energy`/`kl`/`entropy` as written by the `BRIMSTONE_OBJECTIVE_FILE` hook
(`Brimstone/BrimstoneView.cpp:644-670`).

```
# 5 beams
1e-12  free_energy=0.005598310686  kl=0.005598310729  entropy=43.33448849
1e-6   free_energy=0.005823161038  kl=0.005866630588  entropy=43.46954959
3e-6   free_energy=0.005608300952  kl=0.00574573777   entropy=45.81227269
1e-5   free_energy=0.005342213916  kl=0.005768593829  entropy=42.63799134
3e-5   free_energy=0.004573008584  kl=0.005881489181  entropy=43.61601991
1e-4   free_energy=0.001712933584  kl=0.00608699239   entropy=43.74058806
3e-4   free_energy=-0.01332093534  kl=0.006815459049  entropy=67.12131463
1e-3   free_energy=-0.07764590368  kl=0.01505793695   entropy=92.70384063
3e-3   free_energy=-0.2891472055   kl=0.03907985142   entropy=109.409019

# 7 beams
1e-12  free_energy=0.004960315875  kl=0.004960315927  entropy=52.49837375
3e-4   free_energy=-0.01863942873  kl=0.005558337481  entropy=80.6592207
```

Superseded (100x dose bug, retained only to show W does not transfer between
entropy forms):

```
softmax    W=0.005  kl=0.004715949201  entropy=1.354871251e-09   (w*H ~ 1e-9 of KL: inert)
separable  W=0.005  kl=0.05348999864   entropy=120.0335158       (w*H ~ 11x KL: dominant)
```

```
# sigmoid height sweep, 7 beams, W=1e-12, separable, new binary
0.05  free_energy=0.04859692301  kl=0.04859692302  entropy=3.574994619
0.1   free_energy=0.0178015622   kl=0.01780156222  entropy=14.04449446
0.2   free_energy=0.004966578774 kl=0.004966578827 entropy=52.86548505
0.4   free_energy=0.02323116425  kl=0.02323116426  entropy=16.28754371

# cross-binary regression, 7 beams W=3e-4
Jul-17 build   kl=0.005558337481  entropy=80.6592207
Jul-17 repeat  kl=0.00555910284   entropy=80.63928308
new build      kl=0.005563666058  entropy=80.71388731
```

```
# 1e-4 -> 3e-4 gap fill, 5 beams, separable, deterministic
# fresh Release|x64 built 2026-07-23 17:05. Interior points n=2.
1e-4    free_energy=0.001717390482  kl=0.00609759155   entropy=43.80201068
1.5e-4  free_energy=-0.0006254924138 kl=0.006297439718 entropy=46.15288088
1.5e-4  free_energy=-0.000542399992  kl=0.006287694143 entropy=45.5339609
2e-4    free_energy=-0.006741011888  kl=0.006058116058 entropy=63.99563973
2e-4    free_energy=-0.006732931791  kl=0.006069261618 entropy=64.01096705
2.5e-4  free_energy=-0.008325029464  kl=0.00655886576  entropy=59.53558089
2.5e-4  free_energy=-0.008394737065  kl=0.006583913855 entropy=59.91460368
3e-4    free_energy=-0.01332425812   kl=0.00681311422  entropy=67.12457446

# dead-zone same-binary KL scatter control, 5 beams, W=1e-12
1e-12   free_energy=0.005926613247  kl=0.00592661329  entropy=43.58245032
1e-12   free_energy=0.005529839676  kl=0.00552983972  entropy=43.48875725
```

Sweep driven by an orchestrator (per-W detached launch + `BRIMSTONE_ATTACH_PID`
attach + wait on `BRIMSTONE_OBJECTIVE_FILE`) wrapping `automate_brimstone_ui.py`;
the loop itself was run out of tree and is not committed.
