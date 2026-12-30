// Compares the analytic gradient of the finest-level objective with central
// differences, away from the optimum. Run once per KLDivTerm mode (see
// CMakeLists.txt: BRIMSTONE_KLDIVTERM_TARGETCROSSENTROPY).
//
// The optimizer cannot be relied on to expose a gradient with the wrong sign:
// its line search looks both ways, so it converges regardless.
//
// The analytic gradient holds the adaptive variance fixed, whereas central
// differences let it move with the beamlet weights. So with the transform slope
// variance on, the two legitimately differ and the limits are wider.

#include "stdafx.h"

#include <cmath>
#include <cstdio>

#include "phantom_plan.h"

// returns the number of failures
int checkGradient(PhantomPlan& phantom, const char* when)
{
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
        const bool ok = slopeVariance ? cosine > 0.95 && std::fabs(ratio - 1.0) < 0.15
            : cosine > 0.95 && std::fabs(ratio - 1.0) < 0.05;
        std::printf("%s %s, slope variance %s: cosine %.4f, |analytic|/|numeric| %.4f\n",
            ok ? "PASS" : "FAIL", when, slopeVariance ? "on " : "off", cosine, ratio);
        failures += ok ? 0 : 1;
    }
    std::fflush(stdout);
    return failures;
}

int main()
{
    PhantomPlan phantom;
    int failures = checkGradient(phantom, "as planned");

    // the gradient has to follow the regions when they change after the
    // prescription was set up: move the target 20 mm, over part of the organ ...
    for (int c = 0; c < phantom.target->GetContourCount(); ++c)
    {
        dH::Structure::PolygonType* poly = phantom.target->GetContour(c);
        for (unsigned int v = 0; v < poly->GetNumberOfPoints(); ++v)
        {
            auto* point = const_cast<itk::SpatialObjectPoint<2>*>(poly->GetPoint(v));
            dH::Structure::PolygonType::PointType pos = point->GetPositionInObjectSpace();
            pos[0] += 20.0;
            point->SetPositionInObjectSpace(pos);
        }
    }
    phantom.target->ContoursChanged();
    failures += checkGradient(phantom, "contour moved");

    // ... and exclude the target from the organ
    phantom.oar->SetPriority(2);
    failures += checkGradient(phantom, "priority changed");

    return failures == 0 ? 0 : 1;
}
