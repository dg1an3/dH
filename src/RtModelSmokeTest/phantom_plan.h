// Water-cylinder phantom with a central target and an adjacent organ at risk,
// planned with 5 beams. Shared by the headless RtModel tests; follows the call
// sequence of Brimstone's CPlanSetupDlg / CPrescriptionToolbar.
#pragma once

#include <cmath>
#include <memory>
#include <vector>

#include <Beam.h>
#include <BeamDoseCalc.h>
#include <KLDivTerm.h>
#include <Plan.h>
#include <PlanOptimizer.h>
#include <Series.h>
#include <Structure.h>

const int kBeams = 5, kBeamlets = 19;
const int kSize = 100, kSlices = 5;
const double kSpacing = 2.0, kSliceSpacing = 3.0;
const double kIsoZ = (kSlices / 2) * kSliceSpacing;

// circular contours on every slice
inline dH::Structure::Pointer makeDisc(dH::Series* series, const char* name,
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

struct PhantomPlan
{
    dH::Series::Pointer series;
    dH::Structure::Pointer target, oar;
    dH::Plan::Pointer plan;
    std::unique_ptr<dH::PlanOptimizer> optimizer;

    PhantomPlan()
    {
        // 200 mm water cylinder phantom in air
        series = dH::Series::New();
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

        target = makeDisc(series, "PTV", dH::Structure::eTARGET, 0, 0, 20);
        oar = makeDisc(series, "OAR", dH::Structure::eOAR, 42, 0, 12);

        plan = dH::Plan::New();
        plan->SetSeries(series);
        optimizer.reset(new dH::PlanOptimizer(plan));

        // beams and level 0 beamlets
        std::vector<std::unique_ptr<CBeamDoseCalc>> calcs;
        for (int b = 0; b < kBeams; ++b)
        {
            CBeam::Pointer beam = dH::Beam::New();
            plan->AddBeam(beam);
            beam->SetGantryAngle((90.0 + b * 360.0 / kBeams) * PI / 180.0);
            beam->SetIsocenter(MakeVector<3>(0.0, 0.0, kIsoZ));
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
    }
};
