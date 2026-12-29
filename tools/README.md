# tools

- **EGSnrc**: Monte Carlo generation of energy deposition kernels (container)
- **PenBeam_indens**: 1988 Fortran pencil beam convolution (container)
- **PenBeamEdit**: pencil beam editor (MFC)
- **DivFluence**: divergent fluence calculation
- **FieldCOM**: COM field components
- **GenImaging**: ITK imaging filters
- **emacs**: editor setup, including the clangd compile database

The two containers are run from `docker-compose.yml` at the repository root; see
[docs/DOCKER.md](../docs/DOCKER.md). The old Visual Studio projects are kept for
reference and do not build with a current toolset.
