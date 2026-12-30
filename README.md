# brimstone 🜏

**Brimstone**: A variational inverse planning algorithm for [radiotherapy treatment planning](https://en.wikipedia.org/wiki/Radiation_treatment_planning).

It is related to variational Bayes methods, though free energy is implicitly represented.

## Overview

The Brimstone algorithm optimizes radiation beam intensities (beamlet weights) to deliver prescribed doses to tumor targets while minimizing exposure to healthy tissue. It employs:

- **Multi-scale pyramid optimization** for robust convergence
- **KL-divergence minimization** for dose-volume histogram (DVH) matching
- **Adaptive covariance optimization** with Adam or conjugate gradient
- **Implicit free energy representation** related to variational Bayes methods

## Key Features

- **Mathematically principled**: Information-theoretic cost functions (KL-divergence)
- **Robust optimization**: Multi-scale approach avoids local minima
- **Flexible prescriptions**: Arbitrary target DVH shapes supported
- **Python wrapper**: Modern interface via `pybrimstone` package
- **C++ core**: High-performance ITK-based implementation

## Variational Bayes Connection

The dH algorithm implements a simplistic variational Bayes approach for treatment planning optimization. The connection manifests through several key mechanisms:

### Core Variational Elements

1. **KL Divergence Minimization** (`src/RtModel/KLDivTerm.cpp`)
   - Minimizes `KL(P_calc || P_target)` between calculated and target dose-volume histograms (DVHs)
   - This is the fundamental operation in variational inference, seeking the best approximation to a target distribution

2. **Implicit Free Energy**
   - The objective function implicitly minimizes variational free energy: `F = KL(q||p) + Expected log likelihood`
   - Implemented as weighted sum of KL divergence terms across anatomical structures
   - Unlike explicit variational Bayes, free energy is not directly computed but emerges from the optimization

3. **Gaussian Approximation** (`src/RtModel/include/HistogramGradient.h`)
   - Dose histograms are convolved with adaptive Gaussian kernels
   - Similar to mean-field approximation in variational Bayes
   - Variance parameters represent posterior uncertainty in the dose calculation

4. **Adaptive Variance** (`src/RtModel/Prescription.cpp`)
   - Dynamic covariance optimization adjusts uncertainty representation during optimization
   - Acts as variational parameter analogous to posterior variance in Bayesian inference
   - Variance scaling uses sigmoid derivatives: `actVar = baseVar * dSigmoid(input)² * varWeight²`

5. **Hierarchical Structure** (`src/RtModel/include/PlanPyramid.h`)
   - Multi-scale pyramid (4 levels) provides coarse-to-fine optimization
   - Similar to hierarchical variational models without full hierarchical Bayes

### Explicit Free Energy Calculation (Optional)

An optional explicit free energy calculation has been implemented (`src/RtModel/ConjGradOptimizer.cpp:220-254`):

**Enable via:** `optimizer.SetComputeFreeEnergy(true)`

**Calculation Method:**
1. **Entropy from Covariance**: Computes differential entropy from the dynamically-built covariance matrix
   ```
   H = 0.5 * (n * log(2πe) + log(det(Σ)))
   ```
2. **Free Energy**: Combines KL divergence objective with entropy
   ```
   F = KL_divergence - Entropy
   ```

### Mathematical Formulation

```
minimize: Σ_structures [ w_i * KL(P_calc_i || P_target_i) ]
subject to: 0 ≤ beamlet_weight_j ≤ max_weight (via sigmoid transform)
```

## Project Structure

```
dH/
├── src/                # C++ projects
│   ├── Brimstone/      # MFC application
│   ├── RtModel/        # Core radiotherapy models and algorithms
│   ├── Graph/          # Visualization components
│   ├── RtModelSmokeTest/ # RtModel tests (ctest)
│   ├── WarpTps/        # Thin-plate-spline image warping
│   └── XMLLogging/     # XML logging (header used by Brimstone)
├── python/             # Python bindings (pybrimstone)
│   ├── pybrimstone/    # Python package
│   ├── tests/          # Unit tests and reference implementations
│   └── examples/       # Usage examples
├── notebook_zoo/       # Jupyter notebooks for research
├── docs/               # Additional documentation
├── foundation/         # Legacy support libraries (VecMat, GEOM_*, OptimizeN, ...)
├── tools/              # Specialized utilities (EGSnrc, PenBeam_indens, ...)
├── archive/            # Superseded copies, kept for reference
└── CLAUDE.md           # Detailed development guidance
```

## Getting Started

### Python Interface (Recommended)

```bash
cd python
pip install -e .
```

See [python/README.md](python/README.md) for detailed installation and usage instructions.

**Quick example:**
```python
import pybrimstone as pb

# Create treatment plan
plan = pb.Plan()
plan.add_beam(pb.Beam(gantry_angle=0.0))
plan.add_beam(pb.Beam(gantry_angle=180.0))

# Optimize
optimizer = pb.PlanOptimizer(plan)
result = optimizer.optimize()
```

### C++ Implementation

The C++ implementation requires:
- Visual Studio 2010 or later (Windows)
- ITK (Insight Toolkit) library
- MFC (Microsoft Foundation Classes)

Build using `Brimstone_src.sln` in Visual Studio.

## Documentation

- **[CLAUDE.md](CLAUDE.md)** - Development guidance and architecture
- **[python/README.md](python/README.md)** - Python wrapper documentation and examples
- **[docs/CYTHON_WRAPPER_DESIGN.md](docs/CYTHON_WRAPPER_DESIGN.md)** - Python binding architecture
- **[docs/](docs/)** - Additional technical documents and research notes

## Algorithm Details

Brimstone uses a multi-level optimization approach:

1. **Hierarchical pyramid**: Optimization proceeds from coarse to fine resolution
2. **Cost function**: KL-divergence between target and calculated DVHs
3. **Optimizer**: Adam, 200 steps per level. `BRIMSTONE_PRESCRIPTION_ADAMSTEPS` sets the number of steps; 0 selects Polak-Ribiere conjugate gradient with Brent line search
4. **Adaptive variance**: Depends on each beamlet's weight. Conjugate gradient also adjusts it during the search

For complete technical details, see [CLAUDE.md](CLAUDE.md).

## License

**[-MIND THE LICENSE-](LICENSE)**

U.S. Patent 7,369,645

Copyright (c) 2007-2021, Derek G. Lane
All rights reserved.

This software is proprietary. See [LICENSE](LICENSE) file for terms.

## References

- [Radiation Treatment Planning (Wikipedia)](https://en.wikipedia.org/wiki/Radiation_treatment_planning)
- [Variational Bayes Methods](https://en.wikipedia.org/wiki/Variational_Bayesian_methods)
- [ITK - Insight Toolkit](https://itk.org/)
