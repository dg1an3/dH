// Headless end-to-end check of RtModel: contours -> region masks, kernel file
// -> beamlets -> pyramid -> optimizer -> dose. Follows the call sequence of
// Brimstone's CPlanSetupDlg / CPrescriptionToolbar, without the GUI.
//
// The checks are physical sanity bounds, not reference values: agreement with
// a Windows build still has to be established separately.

#include "stdafx.h"

#include <cmath>
#include <cstdio>
#include <memory>
#include <vector>

#include <Beam.h>
#include <BeamDoseCalc.h>
#include <KLDivTerm.h>
#include <Plan.h>
#include <PlanOptimizer.h>
#include <Series.h>
#include <Structure.h>

namespace {

int g_failures = 0;
int g_iterations = 0;

void check(bool ok, const char* what, double value)
{
    std::printf("%s %s: %g\n", ok ? "PASS" : "FAIL", what, value);
    g_failures += ok ? 0 : 1;
}

const int kSize = 100, kSlices = 5;
const double kSpacing = 2.0, kSliceSpacing = 3.0;

// circular contours on every slice
dH::Structure::Pointer makeDisc(dH::Series* series, const char* name,
    dH::Structure::StructType type, double cx, double cy, double radius)
{
    dH::Structure::Pointer s = dH::Structure::New();
    s->SetName(name);
    s->SetSeries(series);
    s->SetType(type);
    series->AddStructure(s);
    for (int slice = 0; slice < kSlices; ++slice)
    {
        dH::Structure::PolygonType::PolygonPointListType points;
        for (int i = 0; i < 72; ++i)
        {
            const double a = 2.0 * 3.14159265358979 * i / 72;
            dH::Structure::PolygonType::PolygonPointType pt;
            dH::Structure::PolygonType::PointType pos;
            pos[0] = cx + radius * std::cos(a);
            pos[1] = cy + radius * std::sin(a);
            pt.SetPositionInObjectSpace(pos);
            points.push_back(pt);
        }
        dH::Structure::PolygonType::Pointer poly = dH::Structure::PolygonType::New();
        poly->SetPoints(points);
        s->AddContour(poly, slice * kSliceSpacing);
    }
    return s;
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
    // 200 mm water cylinder phantom in air
    dH::Series::Pointer series = dH::Series::New();
    VolumeReal::Pointer ct = VolumeReal::New();
    VolumeReal::SizeType size = {{(itk::SizeValueType) kSize, (itk::SizeValueType) kSize, (itk::SizeValueType) kSlices}};
    ct->SetRegions(size);
    VolumeReal::SpacingType spacing;
    spacing[0] = spacing[1] = kSpacing;
    spacing[2] = kSliceSpacing;
    ct->SetSpacing(spacing);
    VolumeReal::PointType origin;
    origin[0] = origin[1] = -kSpacing * kSize / 2;
    origin[2] = 0.0;
    ct->SetOrigin(origin);
    ct->Allocate();
    for (int z = 0, i = 0; z < kSlices; ++z)
        for (int y = 0; y < kSize; ++y)
            for (int x = 0; x < kSize; ++x, ++i)
                ct->GetBufferPointer()[i] = std::hypot(origin[0] + x * kSpacing,
                    origin[1] + y * kSpacing) < 80.0 ? 0.0f : -1024.0f;
    series->SetDensity(ct);

    dH::Structure::Pointer target = makeDisc(series, "PTV", dH::Structure::eTARGET, 0, 0, 20);
    dH::Structure::Pointer oar = makeDisc(series, "OAR", dH::Structure::eOAR, 42, 0, 12);

    // contour rasterization: area should match pi r^2
    double voxels = 0.0;
    const VolumeReal* region = target->GetRegion(0);
    for (int i = 0; i < kSize * kSize; ++i)
        voxels += region->GetBufferPointer()[i];
    const double area = voxels * kSpacing * kSpacing;
    check(std::fabs(area / (3.14159265 * 400.0) - 1.0) < 0.15, "target mask area, mm^2", area);

    dH::Plan::Pointer plan = dH::Plan::New();
    plan->SetSeries(series);
    std::unique_ptr<dH::PlanOptimizer> optimizer(new dH::PlanOptimizer(plan));

    // beams and level 0 beamlets
    const int kBeams = 5, kBeamlets = 19;
    const double isoZ = (kSlices / 2) * kSliceSpacing;
    std::vector<std::unique_ptr<CBeamDoseCalc>> calcs;
    for (int b = 0; b < kBeams; ++b)
    {
        CBeam::Pointer beam = dH::Beam::New();
        plan->AddBeam(beam);
        beam->SetGantryAngle((90.0 + b * 360.0 / kBeams) * PI / 180.0);
        beam->SetIsocenter(MakeVector<3>(0.0, 0.0, isoZ));
        calcs.emplace_back(new CBeamDoseCalc(beam, plan->m_pKernel));
        calcs.back()->InitCalcBeamlets();
    }
    optimizer->GetPyramid()->SetPlan(plan);
    for (int b = 0; b < kBeams; ++b)
    {
        for (int i = -kBeamlets; i <= kBeamlets; ++i)
            calcs[b]->CalcBeamlet(i);
        optimizer->GetPyramid()->CalcPencilSubBeamlets(b);

        CVectorN<> weights;
        weights.SetDim(plan->GetBeamAt(b)->GetBeamletCount());
        weights[weights.GetDim() / 2] = 0.99;
        plan->GetBeamAt(b)->SetIntensityMap(weights);
    }
    check(plan->GetTotalBeamletCount() == kBeams * (2 * kBeamlets + 1), "beamlets",
        plan->GetTotalBeamletCount());
    const double beamletMax = GetMax<VOXEL_REAL>(plan->GetBeamAt(0)->GetBeamlet(0));
    check(std::isfinite(beamletMax) && beamletMax > 0.0, "central beamlet max (0 = kernel not loaded)", beamletMax);

    // prescription, as the toolbar sets it up. The optimizer's prescriptions
    // delete their terms, so give up the smart pointers' ownership.
    struct { dH::Structure* s; double low, high; } goals[] = {{target, 0.60, 0.70}, {oar, 0.0, 0.30}};
    for (auto& g : goals)
    {
        dH::KLDivTerm::Pointer term = dH::KLDivTerm::New();
        term->Register();
        term->SetVOI(g.s);
        term->SetWeight(2.5);
        optimizer->AddStructureTerm(term);
        term->SetInterval(g.low, g.high, 1.0, TRUE);
    }

    CVectorN<> state;
    const bool converged = optimizer->Optimize(state, onIteration, NULL);
    check(converged, "optimizer completed, iterations", g_iterations);
    const double kl = optimizer->GetPrescription(0)->GetLastKL();
    check(std::isfinite(kl) && kl >= 0.0, "final KL", kl);

    optimizer->SetStateVectorToPlan(state);
    VolumeReal* dose = plan->GetDoseMatrix();
    const int slice = (int) std::lround((isoZ - dose->GetOrigin()[2]) / dose->GetSpacing()[2]);
    const double targetMean = meanDose(dose, target, slice);
    const double oarMean = meanDose(dose, oar, slice);
    check(targetMean > 0.55 && targetMean < 0.75, "target mean dose (goal 0.60-0.70)", targetMean);
    check(oarMean >= 0.0 && oarMean < 0.6 * targetMean, "OAR mean dose (goal 0-0.30)", oarMean);

    std::fflush(stdout);
    return g_failures == 0 ? 0 : 1;
}
