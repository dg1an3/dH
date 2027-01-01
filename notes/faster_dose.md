# A faster dose for planning

Date: 2027-01-01

With predicted weights to start from (`warm_start.md`), most of a plan's time was that of the
beamlets' dose. For the finest level of the 19 cases of that test, on an RTX 3090 with 7.5 mm beamlets:

| | Lowest | Median | Highest |
|---|---|---|---|
| Before, s | 7.9 | 23.6 | 47.7 |
| Now, s | 1.8 | 5.8 | 11.4 |

- **Planning follows the energy in 48 directions instead of 192**: 4 around each of 12 cones, and not 8
  around 24 (`azimuths` and `cones` of `beam_dose`). This gives most of the gain.
- **Which beamlets a beam needs is found on the GPU.** It took nearly 3 s of 9 for the largest case. They are
  the same as in 52 of 52 plans of the library.
- **The loop along the rays** does not wait for the GPU, and only looks for voxels outside the grid where
  there can be any.
- 64 beamlets at a time instead of 128 take nearly half the memory, and 5 to 10% more time.

## Accuracy

Two beams of a plan, with the library's weights, against a reference with a 2 mm grid, 16 directions
around each of the 24 cones, and a reach of 300 mm. The errors are where the dose is more than 10% of the
highest, in % of that:

| Case | Before, rms | Now, rms | Before, highest | Now, highest |
|---|---|---|---|---|
| LUNG1-334 | 0.89 | 0.92 | 13.4 | 13.2 |
| LUNG1-163 | 0.76 | 0.82 | 11.5 | 11.6 |
| LUNG1-386 | 1.18 | 1.22 | 19.3 | 18.8 |

Most of the error is that of the 3 mm grid: with 6 mm it is 2.7% rms (LUNG1-334), which is too
much, although it would take a seventh of the time.

4 cases were planned with each (25 steps from predicted weights) and judged by the dose of before:
the scores differ by less than 0.001, and the coverage is the same, the highest dose within 0.2 Gy, and the cord's
within 0.2 Gy.

**`beam_dose` keeps all directions by default.** With fewer, two of its tests fail: a comparison with a
random simulation in lung is off by 3.5% at one point, where 3% is allowed, and the faint dose far from a single beam
is off by up to half. Only `dose_matrix`, for plans, uses fewer.
