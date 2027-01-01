# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**brimstone** is a variational inverse planning algorithm for radiotherapy treatment planning. It implements a simplistic variational Bayes approach where KL divergence minimization between calculated and target dose-volume histograms (DVHs) acts as the core optimization objective.

The system consists of:
- **RtModel**: Core C++ library implementing the optimization algorithm, dose calculation, and data models
- **Brimstone**: MFC-based Windows GUI application for visualization and user interaction
- **Python utilities**: ITK-based scripts for processing CT density volumes

Top-level folders:
- `src/`: the C++ projects (RtModel, Graph, Brimstone, RtModelSmokeTest, WarpTps, and XMLLogging, a header Brimstone uses)
- `python/`, `notebook_zoo/`: Python package, notebooks
- `foundation/`: legacy support libraries (VecMat, GEOM_*, OptimizeN, ...)
- `tools/`: specialized utilities (EGSnrc, PenBeam_indens, DivFluence, ...)
- `archive/`: superseded copies (`*_original`, RT_MODEL, CVSROOT)

The Visual Studio 6/2003/2005 projects in the last three are kept for reference and do not build.

## Building the Project

This is a Visual Studio C++ project using the `.sln` (solution) format.

### Main Solution
```bash
# Open the main solution in Visual Studio
start Brimstone_src.sln
```

The solution contains three projects:
- **RtModel** (library) - Core optimization and modeling
- **Brimstone** (executable) - GUI application
- **Graph** (library) - Visualization components

### macOS and Linux (RtModel only)

RtModel and its headless tests also build with AppleClang and GCC, without MFC,
IPP or the GUI. The first configure builds ITK and VXL from source through vcpkg.
On Linux, use the `linux-x64` preset in place of `macos-arm64`. File names are
case-sensitive there, so `#include` lines have to match them exactly.
```bash
export VCPKG_ROOT=/path/to/vcpkg
cmake --preset macos-arm64
cmake --build --preset macos-arm64
ctest --preset macos-arm64
```
Win32/MSVC names used by RtModel are mapped in `src/RtModel/include/Platform.h`.
Region masks come from `src/RtModel/include/PolygonRaster.h` instead of GDI.
Kernel `.dat` files are read from the executable's directory, or from
`BRIMSTONE_KERNEL_DIR` if set.

### CI

`.github/workflows/build.yml` builds and tests every pull request, and `main`, on
Windows (RtModel, Graph and Brimstone, without IPP) and Linux (RtModel). A run
started by hand (Actions > Build and test > Run workflow) also does macOS. The
dependencies are cached; changing `vcpkg.json` or the workflow's `VCPKG_COMMIT`
builds ITK again, which is slow.

### Build Configurations
- Debug|Win32, Debug|x64
- Release|Win32, Release|x64
- MinSizeRel, RelWithDebInfo variants available

### Dependencies
- **MFC (Microsoft Foundation Classes)** - GUI framework
- **VNL (Vision-something-Numerics Library)** - Numerical optimization
- **ITK (Insight Toolkit)** - Medical image processing (for Python utilities)
- **ATL (Active Template Library)** - Collection classes

The codebase targets Windows XP or later (WINVER 0x0501).

## Architecture

### RtModel Library (Core Algorithm)

The optimization follows a **multi-scale coarse-to-fine** approach:

```
PlanOptimizer
  └─ PlanPyramid (4 levels: 8.0mm → 3.2mm → 1.3mm → 0.5mm voxels)
      └─ DynamicCovarianceOptimizer (Adam, or Conjugate Gradient)
          └─ Prescription (Objective Function)
              └─ VOITerm[] (per-structure constraints)
                  └─ KLDivTerm (KL divergence calculation)
                      └─ HistogramGradient (DVH + derivatives)
```

#### Key Classes

**Data Models:**
- `Series` - CT density volume + anatomical structures
- `Plan` - Treatment plan with beams, dose matrix, histograms
- `Structure` - ROI (region of interest) with multi-scale contours
- `Beam` - Treatment beam with pencil beamlets and intensity map

**Optimization:**
- `DynamicCovarianceOptimizer` (`src/RtModel/ConjGradOptimizer.cpp`) - Adam (`MinimizeAdam`, the default), or conjugate gradient that updates the adaptive variance as it searches (`MinimizeConjGrad`), with optional free energy calculation
- `Prescription` (`src/RtModel/Prescription.cpp`) - Objective function coordinating weighted sum of structure terms
- `KLDivTerm` (`src/RtModel/KLDivTerm.cpp`) - Minimizes `KL(P_calc || P_target)` between calculated and target DVHs
- `VOITerm` - Base class for structure-specific optimization constraints

**Dose Calculation:**
- `BeamDoseCalc` - Pencil beam TERMA calculation via ray-tracing
- `SphereConvolve` - Energy kernel convolution using spherical coordinate LUTs
- `EnergyDepKernel` - Pre-computed energy deposition kernel (see `*.dat` files in src/Brimstone/)

**Histogram Processing:**
- `Histogram` - Dose-volume histogram with adaptive Gaussian convolution
- `HistogramGradient` - Extends histogram with the derivative of the objective with respect to each voxel's dose

#### Variational Bayes Connection

The algorithm implements implicit free energy minimization:
- KL divergence terms approximate expected log-likelihood
- Adaptive variance acts as variational posterior parameters
- Gaussian histogram convolution ≈ mean-field approximation
- Sigmoid parameterization: maps unbounded optimizer variables to bounded beamlet weights [0, max]

**Optional Explicit Free Energy:**
Enable via `optimizer.SetComputeFreeEnergy(true)` to compute:
```
F = KL_divergence - Entropy
Entropy = 0.5 * (n * log(2πe) + log(det(Σ)))
```
where Σ is the covariance matrix built from orthogonalized conjugate gradient search directions.

#### Multi-Scale Pyramid

Four levels provide coarse-to-fine optimization:
1. **Level 3** (coarsest): 8.0mm voxels - quick convergence on overall plan structure
2. **Level 2**: 3.2mm voxels
3. **Level 1**: 1.3mm voxels
4. **Level 0** (finest): 0.5mm voxels - final high-resolution optimization

Optimized weights are transferred between levels using inverse filtering (`InvFiltIntensityMap`).

### Brimstone Application (GUI)

MFC Single Document Interface (SDI) pattern:
- `CBrimstoneApp` (`Brimstone.cpp`) - Application initialization
- `CBrimstoneDoc` (`BrimstoneDoc.cpp`) - Owns Series and Plan objects, handles serialization
- `CBrimstoneView` (`BrimstoneView.cpp`) - Renders CT images, contours, dose overlays
- `CMainFrame` (`MainFrm.cpp`) - Main window frame
- `OptThread` (`OptThread.cpp`) - Asynchronous optimization thread
- `OptimizerDashboard` - Real-time visualization of optimization progress

**Key Operations:**
- DICOM CT import via `SeriesDicomImporter`
- Structure (ROI) definition and management
- Prescription/constraint setup via dialog boxes
- Beamlet generation command
- Multi-threaded optimization launch
- DVH graph display
- Plan save / load (`.brim` files, see `src/RtModel/PlanFile.h`): CT density, contours, beams, beamlets, weights, and prescription

## Important File Locations

**Core Optimization Algorithm:**
- `src/RtModel/ConjGradOptimizer.h/cpp` - Conjugate gradient optimizer (lines 220-254: free energy calculation)
- `src/RtModel/Prescription.h/cpp` - Objective function evaluation
- `src/RtModel/KLDivTerm.h/cpp` - KL divergence computation
- `src/RtModel/include/HistogramGradient.h` - Histogram derivatives

**Dose Calculation:**
- `src/RtModel/BeamDoseCalc.h/cpp` - TERMA ray-tracing
- `src/RtModel/SphereConvolve.h/cpp` - Energy kernel convolution

**Multi-Scale Structure:**
- `src/RtModel/include/PlanPyramid.h` - Pyramid management (4 levels)
- `src/RtModel/PlanOptimizer.h/cpp` - High-level optimization orchestration

**Energy Kernels:**
- `src/Brimstone/6MV_kernel.dat` - 6 MV photon beam kernel
- `src/Brimstone/15MV_kernel.dat` - 15 MV photon beam kernel
- `src/Brimstone/2MV_kernel.dat` - 2 MV photon beam kernel

## Development Guidelines

### Extending the Optimizer

**Adding a new constraint type:**
1. Create a subclass of `VOITerm` in RtModel
2. Implement `Eval()` method to compute the cost, and its derivatives with respect to the blurred histogram bins (GBins)
3. Register with `Prescription::AddTerm()`

**Modifying optimization parameters:**
- Pyramid level sigmas: `DEFAULT_LEVELSIGMA[]` in `src/RtModel/PlanOptimizer.cpp:36` (5-entry array, 4 active — `PlanPyramid::MAX_SCALES = 4`)
- Optimization method: `BRIMSTONE_PRESCRIPTION_ADAMSTEPS` is the number of Adam steps per level (default 200); 0 selects conjugate gradient
- Convergence tolerances (conjugate gradient only): `CG_TOLERANCE[]` per pyramid level
- Histogram kernel width: `GBINS_KERNEL_WIDTH` in Histogram
- Adaptive variance: Controlled by `DynamicCovarianceOptimizer::m_vAdaptVariance`. Only conjugate gradient changes it during the optimization

**Adaptive variance formula:**
```cpp
m_ActualAV = baseVar * dSigmoid(input)² * varWeight²
```

### Working with Dose Calculation

Dose calculation follows this pipeline:
1. **TERMA calculation** - Ray-trace through CT density (`BeamDoseCalc`)
2. **Energy convolution** - Apply spherical kernel (`SphereConvolve`)
3. **Beam accumulation** - Sum weighted beamlet contributions
4. **Histogram formation** - Bin dose values by structure region

To modify dose calculation:
- Adjust attenuation coefficients in `BeamDoseCalc`
- Modify energy kernel loading in `EnergyDepKernel`
- Change convolution strategy in `SphereConvolve`

### Gradient Computation

Gradients flow via chain rule:
```
optimizer_vars → sigmoid → beamlet_weights → dose → histogram_bins → KL_divergence
```

It is calculated in reverse, from the KL divergence back to the optimizer variables, so
it costs about as much as a few evaluations of the objective, however many beamlets there are:
- `KLDivTerm::Eval()` - KL divergence with respect to the blurred histogram bins
- `CHistogramWithGradient::Accumulate_dVoxels()` - with respect to the dose in each voxel
- `Prescription::CalcInputGradient()` - with respect to the optimizer variables, including
  through the adaptive variance, which depends on them

### Python Utilities

The `python/read_process_series.py` script demonstrates:
- CT to mass density conversion (`ct_to_md_values`)
- Beam-specific density rotation (`rotate_density_for_beam`)
- TERMA calculation framework (`terma_from_density`)

Uses ITK for image processing. Run with:
```bash
python python/read_process_series.py
```

### PyTorch Optimizer (prototype)

`python/pybrimstone/torch_opt.py` optimizes a plan with PyTorch, on a GPU if there
is one. It has the same KL objective and takes the same Adam steps as RtModel, but only
calculates dose in the voxels that the objective uses. It needs `torch` and `numpy`,
and reads what the `plan_export` tool (built with the RtModel tests) writes from a
saved plan:
```bash
plan_export plan.brim out/ --optimize               # or --phantom, for a test plan
cd python
python -m pybrimstone.torch_opt ../out/             # compare with the C++ optimizer
python -m pybrimstone.torch_opt ../out/ --benchmark # time larger problems
python -m pytest tests/test_torch_opt.py
```
Use `--device cuda|xpu|mps|cpu` to choose the device.

### 3D Dose (prototype)

RtModel only calculates dose in the isocentre slice, with scatter only in that slice
(`NUM_THETA` is 2), and copies it to the others. `python/pybrimstone/torch_dose.py`
calculates 3D beamlet doses with the same kernels: a 2D grid of beamlets per beam, and
scatter in all directions that depends on the density. `influence_matrix` returns
[voxel, beamlet], as `torch_opt.Level` has. Its 6 MV attenuation is
0.049 cm2/g, to match real beams, and not RtModel's 0.0277: doses differ at depth.
```bash
cd python
python -m pytest tests/test_torch_dose.py
```

`python/pybrimstone/lung_plan.py` makes a 3D plan with it for a LUNG1 case (3 mm grid,
tumour and margin, 7 beams), with the same objective as RtModel, from coarse to fine (12, 6
and 3 mm voxels; `--levels 1` for only the last). It takes 1 to 1.5 minutes and up to
18 GB on a GPU, and writes the dose, its statistics and a figure:
```bash
python -m pybrimstone.lung_plan LUNG1-003.npz out/
python -m pybrimstone.lung_plan LUNG1-003.npz out/ --setup-sigma 4 --breathing 12  # allow for motion, mm
python -m pytest tests/test_lung_plan.py
```
`lung_4d.py` reads the phases of a 4D CT and measures the breathing, for `optimize_plan`.
`tumour_drift.py` infers how the tumour drifts between scans, by its free energy.
`python -m pybrimstone.plan_library CASES LIBRARY --count 20` makes plans for many cases.
`dose_prediction.py` learns from them to predict the dose that the optimizer reaches.
`weight_prediction.py` predicts beamlet weights, from which the optimizer needs few steps.
`replanning.py` decides after each scan whether to keep the plan or make a new one.
`Level.build` in `torch_opt.py` makes the objective from any dose matrix and goals.
Unlike RtModel, these plans do not change the histogram's blur with the beamlet weights
(`slope_variance`): with it, the PTV's dose was less uniform. `--entropy WEIGHT` adds the
separable entropy term (F = KL - WEIGHT * H). It is off by default, as it did not improve
the plans: see `notes/entropy_weight_sweep.md`. `notes/coarse_to_fine_3d.md` compares the
levels with a single resolution.

## Legal

U.S. Patent 7,369,645

Copyright (c) 2007-2021, Derek G. Lane. All rights reserved.

See LICENSE file for full terms.
