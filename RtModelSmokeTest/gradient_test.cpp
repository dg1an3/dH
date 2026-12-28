// Compares the analytic gradient of the finest-level objective with central
// differences, away from the optimum. Run once per KLDivTerm mode (see
// CMakeLists.txt: BRIMSTONE_KLDIVTERM_TARGETCROSSENTROPY).
//
// The optimizer cannot be relied on to expose a gradient with the wrong sign:
// its line search looks both ways, so it converges regardless.
//
// The analytic gradient holds the adaptive variance fixed, whereas central
// differences let it move with the beamlet weights. So with the transform slope
// variance on, the two legitimately differ and only the direction is checked.

#include "stdafx.h"

#include <cmath>
#include <cstdio>

#include "phantom_plan.h"

int main()
{
    PhantomPlan phantom;
    dH::Prescription* presc = phantom.optimizer->GetPrescription(0);
    presc->UpdateHistogramRegions();

    int failures = 0;
    for (bool slopeVariance : {false, true})
    {
        presc->SetTransformSlopeVariance(slopeVariance);

        CVectorN<> x;
        x.SetDim(phantom.plan->GetTotalBeamletCount());
        for (int i = 0; i < x.GetDim(); ++i)
            x[i] = -3.0 + 0.5 * std::sin(1.7 * i);
        phantom.optimizer->GetOptimizer(0)->PrepareAdaptiveVariance(x.GetDim());

        CVectorN<> grad;
        (*presc)(x, &grad);

        // every 6th beamlet: samples all the beams, on and off the target
        const double eps = 1e-2;
        double dot = 0.0, analytic2 = 0.0, numeric2 = 0.0;
        for (int i = 3; i < x.GetDim(); i += 6)
        {
            CVectorN<> hi(x), lo(x);
            hi[i] += eps;
            lo[i] -= eps;
            const double numeric = ((*presc)(hi, NULL) - (*presc)(lo, NULL)) / (2.0 * eps);
            dot += numeric * grad[i];
            analytic2 += grad[i] * grad[i];
            numeric2 += numeric * numeric;
        }
        const double cosine = dot / std::sqrt(analytic2 * numeric2);
        const double ratio = std::sqrt(analytic2 / numeric2);
        const bool ok = slopeVariance ? cosine > 0.0
            : cosine > 0.95 && std::fabs(ratio - 1.0) < 0.05;
        std::printf("%s slope variance %s: cosine %.4f, |analytic|/|numeric| %.4f\n",
            ok ? "PASS" : "FAIL", slopeVariance ? "on " : "off", cosine, ratio);
        failures += ok ? 0 : 1;
    }
    std::fflush(stdout);
    return failures == 0 ? 0 : 1;
}
