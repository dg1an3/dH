// Headless end-to-end check of RtModel: contours -> region masks, kernel file
// -> beamlets -> pyramid -> optimizer -> dose. Follows the call sequence of
// Brimstone's CPlanSetupDlg / CPrescriptionToolbar, without the GUI.
//
// The checks are physical sanity bounds, not reference values: agreement with
// a Windows build still has to be established separately.

#include "stdafx.h"

#include <cmath>
#include <cstdio>

#include "phantom_plan.h"

namespace {

int g_failures = 0;
int g_iterations = 0;

void check(bool ok, const char* what, double value)
{
    std::printf("%s %s: %g\n", ok ? "PASS" : "FAIL", what, value);
    g_failures += ok ? 0 : 1;
}

double meanDose(VolumeReal* dose, dH::Structure* s, int slice)
{
    const VolumeReal* region = s->GetConformRegion(dose);
    const auto size = dose->GetBufferedRegion().GetSize();
    const size_t n = size[0] * size[1];
    double sum = 0.0, weight = 0.0;
    for (size_t i = slice * n; i < (slice + 1) * n; ++i)
    {
        sum += region->GetBufferPointer()[i] * dose->GetBufferPointer()[i];
        weight += region->GetBufferPointer()[i];
    }
    return weight > 0.0 ? sum / weight : -1.0;
}

BOOL onIteration(DynamicCovarianceOptimizer*, void*)
{
    ++g_iterations;
    return TRUE;
}

}  // namespace

int main()
{
    PhantomPlan phantom;
    dH::Structure* target = phantom.target;
    dH::Structure* oar = phantom.oar;
    dH::Plan* plan = phantom.plan;
    dH::PlanOptimizer* optimizer = phantom.optimizer.get();

    // contour rasterization: area should match pi r^2
    double voxels = 0.0;
    const VolumeReal* region = target->GetRegion(0);
    for (int i = 0; i < kSize * kSize; ++i)
        voxels += region->GetBufferPointer()[i];
    const double area = voxels * kSpacing * kSpacing;
    check(std::fabs(area / (3.14159265 * 400.0) - 1.0) < 0.15, "target mask area, mm^2", area);

    check(plan->GetTotalBeamletCount() == kBeams * (2 * kBeamlets + 1), "beamlets",
        plan->GetTotalBeamletCount());
    const double beamletMax = GetMax<VOXEL_REAL>(plan->GetBeamAt(0)->GetBeamlet(0));
    check(std::isfinite(beamletMax) && beamletMax > 0.0, "central beamlet max (0 = kernel not loaded)", beamletMax);

    CVectorN<> state;
    const bool converged = optimizer->Optimize(state, onIteration, NULL);
    check(converged, "optimizer completed, iterations", g_iterations);
    // KLDivTerm adds an epsilon inside its log, so a KL near 0 can be just negative
    dH::Prescription* presc = optimizer->GetPrescription(0);
    const double kl = presc->GetLastKL();
    check(std::isfinite(kl) && kl > -1e-4, "final KL", kl);
    std::printf("     final F = KL - w*H: %g (H %g)\n",
        kl - presc->GetEntropyWeight() * presc->GetLastEntropy(), presc->GetLastEntropy());

    optimizer->SetStateVectorToPlan(state);
    VolumeReal* dose = plan->GetDoseMatrix();
    const int slice = (int) std::lround((kIsoZ - dose->GetOrigin()[2]) / dose->GetSpacing()[2]);
    const double targetMean = meanDose(dose, target, slice);
    const double oarMean = meanDose(dose, oar, slice);
    check(targetMean > 0.55 && targetMean < 0.75, "target mean dose (goal 0.60-0.70)", targetMean);
    check(oarMean >= 0.0 && oarMean < 0.6 * targetMean, "OAR mean dose (goal 0-0.30)", oarMean);

    std::fflush(stdout);
    return g_failures == 0 ? 0 : 1;
}
