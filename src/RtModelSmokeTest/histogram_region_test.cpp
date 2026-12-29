// Test that the plan's histograms follow a change of structure priority
// (issue #26), without having to be looked up one by one.
//
// Built by the CMake tree (target histogram_region_test); run with ctest.
// Returns 0 on success.

#include "stdafx.h"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <string>

#include "phantom_plan.h"

namespace {

int g_failures = 0;

void check(bool bOk, const std::string& what)
{
    std::cout << (bOk ? "ok: " : "FAILED: ") << what << std::endl;
    if (!bOk)
        g_failures++;
}

double RegionSum(CHistogram *pHisto)
{
    return GetSum<VOXEL_REAL>(pHisto->GetRegion());
}

double MaxDiff(const CVectorN<>& a, const CVectorN<>& b)
{
    if (a.GetDim() != b.GetDim())
        return 1e10;
    double diff = 0.0;
    for (int nAt = 0; nAt < a.GetDim(); nAt++)
        diff = std::max(diff, (double) std::fabs(a[nAt] - b[nAt]));
    return diff;
}

// largest difference from the cumulative histogram that a new CHistogram gives
double DiffFromNew(dH::Plan *pPlan, dH::Structure *pStruct, CHistogram *pHisto)
{
    itk::SmartPointer<CHistogram> pNew = new CHistogram();
    pNew->UnRegister();     // the smart pointer has its own reference
    pNew->SetBinning((REAL) 0.0, (REAL) 0.01, GBINS_BUFFER);
    pNew->SetVolume(pPlan->GetDoseMatrix());
    pNew->SetRegion(pStruct->GetConformRegion(pPlan->GetDoseMatrix()));

    return MaxDiff(pNew->GetCumBins(), pHisto->GetCumBins());
}

}

int main()
{
    PhantomPlan phantom;
    dH::Plan *pPlan = phantom.plan;

    // surrounds the target, clear of the organ at risk
    dH::Structure::Pointer pRing = makeDisc(phantom.series, "Ring", dH::Structure::eNONE, 0, 0, 26);

    // the view's curves hold on to these
    CHistogram *pTargetHisto = pPlan->GetHistogram(phantom.target, true);
    CHistogram *pRingHisto = pPlan->GetHistogram(pRing, true);
    const double targetSum = RegionSum(pTargetHisto);
    const double fullSum = RegionSum(pRingHisto);
    const CVectorN<> fullBins = pRingHisto->GetCumBins();
    check(targetSum > 0.0 && fullSum > targetSum, "the ring starts out including the target");

    // the ring now gives way to the target
    pRing->SetPriority(2);
    pPlan->UpdateHistoRegions();
    check(std::fabs(RegionSum(pRingHisto) - (fullSum - targetSum)) < 0.05 * fullSum,
        "the ring's histogram excludes the target");
    check(DiffFromNew(pPlan, pRing, pRingHisto) < 1e-3, "the ring's DVH is the one for its new region");
    check(std::fabs(RegionSum(pTargetHisto) - targetSum) < 1e-3, "the target's histogram is unchanged");

    // changing the target's priority changes the ring's histogram, not its own
    phantom.target->SetPriority(2);
    pPlan->UpdateHistoRegions();
    check(std::fabs(RegionSum(pRingHisto) - fullSum) < 1e-3, "the ring's histogram includes the target again");
    check(DiffFromNew(pPlan, pRing, pRingHisto) < 1e-3, "the ring's DVH is updated again");
    check(MaxDiff(pRingHisto->GetCumBins(), fullBins) < 1e-3, "the ring's DVH is as it started");

    check(!pPlan->HasHistogram(phantom.oar), "no histograms are added");

    // a second target inside the first, as in issue #27
    dH::Structure::Pointer pGtv = makeDisc(phantom.series, "GTV", dH::Structure::eTARGET, 0, 0, 10);
    CHistogram *pGtvHisto = pPlan->GetHistogram(pGtv, true);
    const double gtvSum = RegionSum(pGtvHisto);
    check(gtvSum > 0.0 && !pGtv->IsRegionEmpty(), "the inner target has a region");

    // (the outer target is at 2) the inner one takes precedence
    pPlan->UpdateHistoRegions();
    check(std::fabs(RegionSum(pGtvHisto) - gtvSum) < 1e-3, "the inner target keeps its whole region");
    check(std::fabs(RegionSum(pTargetHisto) - (targetSum - gtvSum)) < 0.05 * targetSum,
        "the outer target excludes the inner one");
    check(pGtvHisto->GetCumBins()[0] > 0.0, "the inner target has a DVH");

    // the other way around, nothing is left of the inner target
    pGtv->SetPriority(3);
    pPlan->UpdateHistoRegions();
    check(pGtv->IsRegionEmpty() && RegionSum(pGtvHisto) == 0.0, "the inner target's region is empty");
    check(!phantom.target->IsRegionEmpty()
        && std::fabs(RegionSum(pTargetHisto) - targetSum) < 1e-3, "the outer target is whole again");

    pGtv->SetPriority(1);
    pPlan->UpdateHistoRegions();
    check(!pGtv->IsRegionEmpty() && std::fabs(RegionSum(pGtvHisto) - gtvSum) < 1e-3,
        "the inner target's region comes back");

    std::cout << (g_failures == 0 ? "PASSED" : "FAILED") << std::endl;
    return g_failures == 0 ? 0 : 1;
}
