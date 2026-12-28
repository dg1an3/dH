# Active inference for radiotherapy QA: session notes

Session dates: 2 to 8 October 2026.
Repositories involved:
- `pymedphys` (working directory; nothing committed)
- `dg1an3/dH` (Brimstone; read only)
- `DLaneAtElekta/PortPy` (read only)
- `sjswerdloff/MCsquare-portable` (read only, built locally)

All code from this session is prototype code in the session scratchpad. None of it has been committed or pushed. The
cloud container is temporary, so anything worth keeping should be copied out or committed (see section 10).

---

## Contents

1. [Summary](#1-summary)
2. [QA tests in pymedphys as active inference](#2-qa-tests-in-pymedphys-as-active-inference)
3. [The treatment course as active inference](#3-the-treatment-course-as-active-inference)
4. [Brimstone (dH) as a plan-quality check](#4-brimstone-dh-as-a-plan-quality-check)
5. [Decision support and replanning recommendations](#5-decision-support-and-replanning-recommendations)
6. [Real geometry: AAPM TG-119 via pyRadPlan](#6-real-geometry-aapm-tg-119-via-pyradplan)
7. [PortPy](#7-portpy)
8. [MCsquare-portable (proton Monte Carlo)](#8-mcsquare-portable-proton-monte-carlo)
9. [Known issues, caveats and open questions](#9-known-issues-caveats-and-open-questions)
10. [Files and how to reproduce](#10-files-and-how-to-reproduce)
11. [Suggested next steps](#11-suggested-next-steps)

---

## 1. Summary

| Step | Outcome |
|---|---|
| Recast pymedphys QA (gamma; plan-versus-record checks) as active inference | Mapping written; prototype agent built on real `pymedphys.gamma` |
| Treat the whole course as active inference, with QA as information-gathering actions | Prototype course model; over 2000 courses sampled from the prior, mean cost 12.4 (active inference) vs 25.9 (fixed protocol) |
| Use the Brimstone variational planner as an InsightRT-style plan-quality check | Check built and calibrated; adding it cuts the cost of a suboptimal plan from 24.0 to 14.2 |
| Replanning recommendations from Brimstone's predicted benefit | Replaces "a replan fixes everything"; produces sensible "replan early, hold late" behaviour |
| Real photon geometry (TG-119) | Brimstone beats pyRadPlan's plan after a convex warm start. The calibrated check has about 10% false positives and catches 90–100% of degraded plans |
| PortPy patients | Loader written but untested: huggingface.co is blocked by the network policy |
| MCsquare-portable | Builds and runs; produces a proton Monte Carlo influence matrix. The rebuilt plan differs systematically from MCsquare's own plan calculation by about 2% (unexplained) |

---

## 2. QA tests in pymedphys as active inference

### 2.1 What pymedphys provides (survey)

- **Gamma.** `pymedphys.gamma` is an alias for `gamma_shell` (`_gamma/implementation/shell.py:34`).
  - It accepts arrays of dose and distance criteria and returns a dict keyed by `(dose %, mm)`.
  - `calculate_pass_rate` uses `< 1`, while the MetersetMap app uses `<= 1`.
- **Plan versus delivery.**
  - `Delivery.from_dicom`, `.from_trf`, `.from_mosaiq` and `.metersetmap` produce fluence maps.
  - The MetersetMap Streamlit app runs gamma between any two of these sources.
- **Plan-versus-record tolerances.** `DeliveryDicom._matches_fraction_group` (`_dicom/delivery/core.py:349`) uses `meterset_tol=0.5` MU and `gantry_tol=3`°.
- **Log file to Mosaiq matching.** `identify_logfile` (`_trf/manage/identify.py:71`).
- **No chart-check module exists.** The closest things are the plan-versus-record functions above and a list of incomplete Mosaiq QCL tasks (`_mosaiq/helpers.py:264`).

### 2.2 The mapping

**Analogy:** a physicist doing QA works like a clinician ordering diagnostic tests. The pass rate is a symptom, the fault is the diagnosis, and you order the test that best separates the likely diagnoses, given its cost.

| Active inference | Gamma QA | Chart / plan-versus-record check |
|---|---|---|
| Hidden states *s* | Fault class (none, output error, shift, MLC error …) | None, wrong field, MU transcription, gantry mismatch |
| What the model predicts | Reference (TPS) dose | DICOM RTPlan |
| Observation *o* | Measured or reconstructed dose, summarised as gamma map / pass rate | Mosaiq record or TRF log |
| Prediction error | Gamma index | Record minus plan |
| How much an error counts (precision) | Dose and distance criteria | `meterset_tol`, `gantry_tol` |
| Likelihood **A** = p(o \| s) | Distribution of pass rates under each fault | How often each check flags under each fault |
| Preferences **C** | "Patient treated correctly". The 95% action level is a preference, not evidence | Same |
| Actions | Gamma at criterion X, local or global, `random_subset`, measure, accept, reject | Compare MU / gantry / ID, log-file MetersetMap gamma, accept, reject |

Key points:
1. **Conventional QA mixes up inference and decision.** Active inference keeps "what is probably wrong" separate from "what should we do".
2. **Each gamma criterion is a choice of experiment.** The pattern of results across criteria separates dose-scale errors from spatial errors.
3. **Plan-versus-record checking is hierarchical.** Control point → beam fluence → fraction group → course QCL.

### 2.3 Prototype: `active_inference_qa.py`

- **Gamma agent.** It learns **A** by simulating faulty deliveries and running `pymedphys.gamma` at four criteria at once.
  - It ran 3%/1mm first, then 1%/3mm, which separates output errors from shifts.
  - A 1.5 mm shift is only narrowly caught (0.54 vs 0.45), which matches gamma's known weakness with small shifts.
- **Chart agent.** It made the right accept/reject call in every case, including once when it mislabelled the fault.

---

## 3. The treatment course as active inference

**The agent is the clinic** (team + linac + software), not the patient.
- Treat, replan and service the linac are *pragmatic* actions.
- Each QA check is an *epistemic* (information-gathering) action.
- Each fraction's delivery produces a log file, so treating also gathers evidence.

Hidden faults (each either present or not):
- **plan:** static.
- **machine:** can drift.
- **anatomy:** can change.
- **quality:** added in section 4; static.

The model also includes:
- **Transitions B:** the daily chance that each fault appears.
- **Preferences C:** a dose-error penalty per fraction for each fault.
- **Actions:** checks first, then treat / replan / service.

**Blind spots are explicit in the likelihood matrix:**
- Log files compare against the plan, so they cannot see a wrong plan.
- CBCT cannot see linac drift.
- No delivery check can see a suboptimal plan.

### Prototype: `treatment_course_ai.py`

Results over 2000 courses sampled from the prior (mean / 95th-percentile cost; lower is better):

| Policy | Mean | 95th pct |
|---|---|---|
| Active inference + Brimstone check | **12.4** | **23.7** |
| Active inference, no Brimstone check | 12.7 | 25.7 |
| Fixed protocol (pre-course chart check and PSQA, daily CBCT, weekly chart check, monthly machine QA) | 25.9 | 47.3 |

Findings:
- **A repeat CBCT before replanning was needed.** Without it, one false-positive CBCT triggered about one needless replan per clean course.
- **Rational skipping of PSQA.** With a 1% plan-error prior and a chart check that catches 80% of errors, the agent skips measured PSQA. That is correct on average but costly in the rare wrong-plan case. This puts numbers on the PSQA-versus-log-file debate.

---

## 4. Brimstone (dH) as a plan-quality check

### 4.1 Context

- **InsightRT** was Siris Medical's AI plan-quality and decision-support platform. TurningPoint Healthcare Solutions acquired Siris Medical on 1 December 2022.
- **Brimstone** ("the phoenixrt algorithm", US Patent 7,369,645) is a multi-resolution beamlet optimiser that matches dose-volume histograms using relative entropy (KL divergence).
  - It lives in `dg1an3/dH`.
  - `pybrimstone` is a pure-Python port with hierarchical Bayes, a bootstrap posterior and DVH uncertainty bands.
- **dH's own calibration experiment** (`HIERARCHICAL_BAYES_DESIGN.md`) concluded that the optimiser's internal `m_vAdaptVariance` is an optimisation trace, not a calibrated posterior.

### 4.2 Why it fills a gap

Every delivery check asks whether the patient got the plan. A Brimstone check asks whether the plan was as good as this anatomy allows. That adds a fourth hidden fault ("plan quality"), and only this check can see it.

### 4.3 Prototype: `brimstone_plan_quality.py` (toy case)

- **Setup.** Brimstone is fitted with a bootstrap posterior, and samples give the achievable organ-at-risk dose.
- **Test plans.** Good versus degraded (organ-at-risk under-weighted) plans are flagged against that range.

| Variance used | False positives | Sensitivity |
|---|---|---|
| Optimiser-internal σ | 0.73 | 1.00 |
| Bootstrap σ, 95th-percentile cutoff | 0.00 | 0.07 |
| Bootstrap σ, median + 0.5σ cutoff (chosen for maximum information) | 0.02 | 0.87 |

The last row is tuned in-sample, so it is optimistic.

**Gotcha:** `PhaseOptimizer` returns weights before the sigmoid transform is applied. Passing that output with the raw dose matrix to `dvh_uncertainty_bands` silently computes the wrong dose. Pass a callable that applies `transform()` first.

### 4.4 Effect on the course model (200 courses per scenario)

| Scenario | With Brimstone | Without | Fixed protocol |
|---|---|---|---|
| Suboptimal plan | **14.2** | 24.0 | 26.5 |
| Wrong plan | 24.9 | 28.0 | 26.1 |
| No faults | 5.4 | 5.2 | 17.6 |

---

## 5. Decision support and replanning recommendations

- **Same model, different output.** The clinician sees the beliefs, the ranked options and why each ranks where it does (risk, information gain, cost), rather than an automatic action.
- **Preferences can come partly from the patient.** That makes the model a natural fit for shared decision-making.
- **Safety needs:**
  - calibrated uncertainty;
  - likelihoods learned from data;
  - escalation when observations are surprising (surprise = −ln p(o));
  - safeguards against automation bias;
  - regulatory review. Image- or signal-analysing software is likely to be a regulated device; this needs specialist confirmation.

### Prototype: `brimstone_replan.py`

Brimstone predicts what a replan would recover:
- the penalty of the current plan recalculated on today's anatomy, versus
- a warm-started re-optimisation, with spread from bootstrap refits centred on the full-data replan.

This is wired into the course model through `G_pragmatic(q, remaining, anatomy_pred=...)`.

Toy-case results:

| Anatomy change | Penalty per fraction: current → after replan | Recommendation |
|---|---|---|
| None | 0.00 → 0.13 | Never replan |
| Weight loss (+4% dose) | 0.52 → 0.10 | Replan with 25 fractions left; treat with 15 or fewer |
| Tumour shrinks, OAR moves in | 22.0 → 1.7 | Always replan |

Two estimation biases were fixed along the way:
1. **Jensen bias.** Sampling posterior weights charges every sample for scatter around the optimum.
2. **Subsample bias.** Bootstrap refits saw only 60% of the voxels, so they score worse than the real replan.

---

## 6. Real geometry: AAPM TG-119 via pyRadPlan

HuggingFace (PortPy), Zenodo, GigaDB, TCIA and Google Drive are all blocked. PyPI is reachable, and the pyRadPlan wheel ships the TG-119 C-shape phantom and a photon pencil-beam dose engine.

### Setup: `export_tg119.py` (runs in its own venv `prp/`; pyRadPlan needs numpy 2)

- **Beams and grid.** 7 beams; 2226 bixels; 5 mm dose grid.
- **Voxels kept.** All target (1334) and core (220) voxels, plus 4000 sampled body voxels.
- **Reference plans.** pyRadPlan's own optimised plan (core priority 10) and degraded versions (core priority 3, 1, 0.3, 0.1).
- **Scaling.** Doses rescaled so the reference target mean = 0.65.

### Brimstone on TG-119: `tg119_brimstone.py`

- **Down-sampling.** Bixels merged into 10 mm cells per beam, giving 616 beamlets.
- **Pure-Python CG port is impractical.** Its covariance update costs O(n³) per iteration in Python loops.
- **Non-convex objective.** From a cold start both CG and L-BFGS stall at cost ~3.2. Warm-started from pyRadPlan's plan, Brimstone reaches 0.43. The C++ multi-scale pyramid probably exists for this, and the Python port doesn't seem to have it.
- **Fix.** A convex quadratic warm start, then L-BFGS on Brimstone's KL objective:

| Plan | Target D95 | Core mean | Core D10 |
|---|---|---|---|
| Brimstone (convex start + KL refine, 14 s) | 0.572 | **0.144** | **0.245** |
| pyRadPlan reference (merged-cell space) | 0.540 | 0.195 | 0.326 |

**Replan prediction on TG-119:**

| Change | Penalty per fraction | Recommendation |
|---|---|---|
| None | 0 → 0.06 | Treat |
| Tumour regression (outer 20% of C) | 1.13 → 0.82 | Replan only with 25 fractions left |
| Core swells into target (inner 10%) | 23.3 → 16.2 | Always replan. Core mean 0.286 → 0.212, at a cost in target D95 (0.597 → 0.534) |

### Calibration: `tg119_calibration.py`

- **Plans.** A second planner (quadratic objectives, randomised settings) produced 30 good and 30 degraded plans in the same beamlet space.
- **Threshold.** The 95th percentile of the gap over training good plans.
- **Evaluation.** 200 held-out splits.

| Metric for the gap | Threshold | False positives | Degraded caught | Subtly degraded caught (core priority 1.5–5) |
|---|---|---|---|---|
| Brimstone objective | +0.57 | 0.11 | 1.00 | 1.00 |
| Core mean dose | +0.032 | 0.10 | 1.00 | 0.90 |

Lessons:
- **Calibrate the threshold on good plans.** Using Brimstone's own (bootstrap) spread would flag 67% of good plans.
- **Brimstone's objective is the fairer metric.** It weighs target coverage against organ-at-risk sparing.

---

## 7. PortPy

- **Origin.** Memorial Sloan Kettering (Zarepisheh group), Apache 2.0. The University of Edinburgh link is a co-author's affiliation.
- **Data.** Real Eclipse exports (CT and contours, dose influence matrix, expert beams), MSK ECHO benchmark plans and clinical criteria.
  - Upstream has 100 lung and 129 prostate patients on HuggingFace.
  - The `DLaneAtElekta/PortPy` fork (August 2024) lists 50 lung patients.
- **Structures.**
  - Lung 2 Gy × 30: PTV, GTV, CORD, ESOPHAGUS, HEART, LUNG_L/R, LUNGS_NOT_GTV, SKIN, plus RIND_0–3.
  - Prostate 2.7 Gy × 26: PTV, RECTUM, BLADDER, URETHRA, femurs, bowel and others.
- **`load_portpy.py`** turns a PortPy patient into a pybrimstone `PlanningCase`. It is written against PortPy's own API but **untested**, because huggingface.co is blocked.

---

## 8. MCsquare-portable (proton Monte Carlo)

**What it is.** Stuart's portable fork of OpenMCsquare (UCLouvain; Apache 2.0, attribution required).
- **Portability.** Free compilers (GCC/OpenMP, clang + libomp, MinGW). PCG replaces MKL's random number generator.
- **Fixes.** Six defects fixed while porting, each with a regression test. The main one is the secondary emission angle bug, worth up to 18% of the dose just outside the field edge, reported upstream.
- **Validation design.** Endpoints and equivalence margins were fixed in advance, with equivalence tests (TOST): 46/52 endpoints equivalent to upstream, plus a descriptive comparison with TOPAS. Nothing has been compared with physical measurements.
- **Uses pymedphys.** The validation tools already use pymedphys gamma.

**What was run here** (clone at `/home/user/sjswerdloff/MCsquare-portable`):
- **Build.** `make MCsquare_portable` builds in about 5 s with gcc 13. The smoke test passes.
- **Compiler warnings.** gcc warns about buffer overflows in `compute_simulation_beamlet.c` (lines 264–405). The strings copied are bounded, so these look like false positives.
- **Beamlet mode.** The sample plan has 3 fields (gantry 0/45/90) and 935 spots, on a water box in air.
  - 2000 primaries per spot took 104 s on 4 threads and produced a 725 MB sparse file.
  - Parsed with `read_mcsquare_sparse.py`, that gives a 6.55M × 935 CSC matrix with 89M non-zeros after a 0.1%-of-peak threshold per beamlet.
- **Sparse format.** Per beamlet: `uint32 nnz, uint32 field, uint32 control point, float32 x, float32 y`, then runs of `[uint32 length, uint32 first index, float32 values...]`.

**Checks** (4 mm voxels unless noted):

| Comparison | Mean \|diff\| | Gamma 3%/3mm | Gamma 2%/2mm |
|---|---|---|---|
| Two forward runs, different seeds (noise floor) | 0.84% | 99.1% | 98.6% |
| One spot, forward vs beamlet (1M primaries each) | integral ratio 1.001; depth-dose within 1.3% | – | – |
| Whole plan, proton-weighted beamlet sum vs forward | 2.9% (−1.5 to −2% offset in high-dose region) | 94.7% | 79.8% |

Interpretation:
- **Both outputs are dose per simulated proton.** Beamlets are not pre-weighted by their MU (a regression of beamlet integral on MU gives a coefficient of 0.04).
- **Physics and units agree** for a single spot.
- **Open question.** The whole-plan superposition has about 3% more total dose but about 1.5% less in the high-dose region. That is beyond Monte Carlo noise and **unexplained**.
  - Ruled out: spot order (matches the plan), MU-versus-proton weighting, and the 0.1% threshold.
  - Plausible but unconfirmed: protons that miss the CT are counted per spot in beamlet mode and across the whole plan in forward mode.
  - It may also be a misuse of beamlet mode on our side, so check with Stuart before treating it as a defect.

**How it fits the framework:**
- **Proton influence matrix for Brimstone.**
- **`Robustness_Mode` scenarios** give a likelihood for setup and range hidden states.
- **Monte Carlo noise is controlled by the number of primaries**, so "simulate more primaries" is an information-gathering action with a cost.
- **The pre-specified-margin validation design** is a model for validating the plan-quality check.

---

## 9. Known issues, caveats and open questions

- **Costs and preferences are invented** (penalties, replan cost 6, delay 1, `PENALTY_SCALE = 10`). Crossover points depend on them, and they need fitting to clinic data.
- **Toy and phantom geometry only.** No real patient has been run (PortPy is blocked by the network policy).
- **The TG-119 second planner** shares the quadratic family with Brimstone's warm start, so the calibration population is only partly independent.
- **Planning looks only one step ahead** and assumes the current state persists.
- **Overly eager replanning.** Both the active-inference and protocol policies could replan on a single flag until a repeat CBCT was added.
- **pybrimstone's CG port** does not scale beyond a few hundred beamlets, and the KL objective is non-convex from a cold start.
- **MCsquare beamlet superposition discrepancy** (section 8) is unresolved.
- **pymedphys observations from the survey:**
  - `gamma_filter_numpy` / `gamma_filter_brute_force` use `np.bool` / `np.float`, which no longer exist in NumPy 1.24+.
  - `gamma_percent_pass(method="filter")` passes its dose and distance thresholds in swapped positions.
  - The MetersetMap app histogram uses `<= 1` and always says "Local Gamma".

---

## 10. Files and how to reproduce

The scratchpad is `/tmp/claude-0/-home-user-pymedphys/0bdb0eb7-fafa-5c63-b4cb-c9856be60172/scratchpad/`.

| File | Purpose | Run with |
|---|---|---|
| `active_inference_qa.py` | Gamma and chart-check agents | `uv run --project /home/user/pymedphys python active_inference_qa.py` |
| `treatment_course_ai.py` | Course model (4 faults, Brimstone check, `anatomy_pred` hook) | same (imports `brimstone_plan_quality` if available) |
| `brimstone_plan_quality.py` | Toy plan-quality check and calibration | same; needs `/home/user/dg1an3/dh/python` |
| `brimstone_replan.py` | Toy replan-benefit prediction plus course hook | same |
| `export_tg119.py` | pyRadPlan TG-119 → `tg119_case.npz` | `prp/bin/python export_tg119.py` |
| `tg119_brimstone.py`, `tg119_results.txt` | Brimstone on TG-119: plan, check, replan | `prp/bin/python tg119_brimstone.py` |
| `tg119_calibration.py`, `tg119_calibration.txt` | Calibration against a second planner | `prp/bin/python tg119_calibration.py` |
| `load_portpy.py` | PortPy → `PlanningCase` (untested) | needs `pip install portpy` and data |
| `read_mcsquare_sparse.py` | MCsquare beamlet sparse → CSC `.npz` | `python -I read_mcsquare_sparse.py <txt> <bin> <out.npz> [rel_threshold]` |
| `mcsq_superposition_check.py`, `mcsq_single_spot_check.py`, `mcsq_noise_floor.py`, `mcsq_beamlet_normalisation.py`, `mcsq_check.py` | MCsquare checks (section 8) | `python -I <script> mcsq_run ...` |
| `mcsq_run/` | MCsquare configs, outputs and parsed matrix `D_mcsquare.npz` (514 MB) | – |
| `prp/`, `dl/` | pyRadPlan venv (910 MB) and wheel | – |

Other checkouts:
- `/home/user/dg1an3/dh`
- `/home/user/DLaneAtElekta/PortPy`
- `/home/user/sjswerdloff/MCsquare-portable`, with `MCsquare_portable` built in place

Environment constraints met:
- **Network.** Outbound access allows GitHub and PyPI only. HuggingFace, Zenodo, GigaDB, TCIA and Google Drive are blocked.
- **numpy versions.** pymedphys pins numpy 1.26 and pyRadPlan needs numpy 2, hence the separate venv.

---

## 11. Suggested next steps

1. **Keep the work.** Move the working pieces into `lib/pymedphys/_experimental/activeinference/` on a branch, with tests.
2. **Plug the TG-119 calibration into the course model.** Use false positives ≈ 0.10 and sensitivity ≈ 0.9–1.0 in `add_brimstone_check`, and re-run the course simulations.
3. **Broaden the degradation types** in the calibration: target under-coverage and hot body, not just core over-dose.
4. **Write a note to Stuart** with the MCsquare single-spot versus whole-plan numbers.
5. **Build a small proton case** (target and core in the water box) from the MCsquare matrix, and run the Brimstone check and replan prediction.
6. **When network access allows, run PortPy:** `load_portpy_case` on a lung patient, then calibrate against the ECHO plans.
7. **Add a decision-support explanation layer**, `recommend()`, with the risk / information / cost split, plus escalation when observations are surprising.
