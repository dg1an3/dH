// Test for Structure's masks: they have to follow the contours, including the
// coarse pyramid levels that the optimizer uses.
//
// Built by the CMake tree (target structure_region_test); run with ctest.
// Returns 0 on success.

#include "stdafx.h"

#include <cmath>
#include <iostream>
#include <string>

#include <Series.h>

namespace {

int g_failures = 0;

void check(bool bOk, const std::string& what)
{
	std::cout << (bOk ? "ok: " : "FAILED: ") << what << std::endl;
	if (!bOk)
		g_failures++;
}

dH::Structure::PolygonType::Pointer MakeBox(double x0, double y0, double x1, double y1)
{
	const double corners[4][2] = {{x0, y0}, {x1, y0}, {x1, y1}, {x0, y1}};
	dH::Structure::PolygonType::Pointer pPoly = dH::Structure::PolygonType::New();
	for (const auto& corner : corners)
	{
		dH::Structure::PolygonType::PointType vert;
		vert[0] = corner[0];
		vert[1] = corner[1];
		itk::SpatialObjectPoint<2> sopVert;
		sopVert.SetPositionInObjectSpace(vert);
		pPoly->AddPoint(sopVert);
	}
	return pPoly;
}

// enough that none of the pyramid levels falls between the slices
const int SLICES = 16;

void AddBox(dH::Structure *pStruct, double x0, double y0, double x1, double y1)
{
	for (int nSlice = 0; nSlice < SLICES; nSlice++)
		pStruct->AddContour(MakeBox(x0, y0, x1, y1), nSlice);
}

// average area of the mask in mm^2, so that levels can be compared
double Area(dH::Structure *pStruct, int nLevel)
{
	const VolumeReal *pRegion = pStruct->GetRegion(nLevel);
	double sum = 0.0;
	itk::ImageRegionConstIterator<VolumeReal> it(pRegion, pRegion->GetBufferedRegion());
	for (it.GoToBegin(); !it.IsAtEnd(); ++it)
		sum += it.Get();
	return sum * pRegion->GetSpacing()[0] * pRegion->GetSpacing()[1]
		/ pRegion->GetBufferedRegion().GetSize()[2];
}

void CheckArea(dH::Structure *pStruct, double expected, const std::string& what)
{
	for (int nLevel = 0; nLevel < 4; nLevel++)
	{
		const double area = Area(pStruct, nLevel);
		check(fabs(area - expected) < 0.15 * expected, what + ", level " + std::to_string(nLevel)
			+ ": area " + std::to_string(area) + ", expected " + std::to_string(expected));
	}
}

}

int main()
{
	VolumeReal::Pointer pDensity = VolumeReal::New();
	VolumeReal::SizeType size;
	size[0] = size[1] = 128;
	size[2] = SLICES;
	pDensity->SetRegions(size);
	pDensity->Allocate();
	pDensity->FillBuffer(1.0);

	dH::Series::Pointer pSeries = dH::Series::New();
	pSeries->SetDensity(pDensity);

	// adding a contour to a structure that is not in a series yet is allowed
	dH::Structure::Pointer pTarget = dH::Structure::New();
	pTarget->SetName("Target");
	AddBox(pTarget, 20, 20, 60, 60);
	pSeries->AddStructure(pTarget);

	dH::Structure::Pointer pOrgan = dH::Structure::New();
	pOrgan->SetName("Organ");
	pSeries->AddStructure(pOrgan);
	AddBox(pOrgan, 20, 20, 100, 100);

	CheckArea(pTarget, 1600.0, "target as first contoured");
	CheckArea(pOrgan, 6400.0, "organ, overlapping");

	// the organ now gives way to the target
	pOrgan->SetPriority(2);
	CheckArea(pOrgan, 4800.0, "organ after a priority change");

	// move the target's right side, the way that dragging its vertices does
	for (int nContour = 0; nContour < pTarget->GetContourCount(); nContour++)
	{
		for (int nVert = 1; nVert <= 2; nVert++)
		{
			auto *pPoint = const_cast<itk::SpatialObjectPoint<2> *>(
				pTarget->GetContour(nContour)->GetPoint(nVert));
			dH::Structure::PolygonType::PointType vert = pPoint->GetPositionInObjectSpace();
			vert[0] = 100.0;
			pPoint->SetPositionInObjectSpace(vert);
		}
	}
	pTarget->ContoursChanged();
	CheckArea(pTarget, 3200.0, "target after its contour is changed");
	CheckArea(pOrgan, 3200.0, "organ after the target's contour is changed");

	AddBox(pTarget, 20, 70, 100, 110);
	CheckArea(pTarget, 6400.0, "target after another contour is added");

	std::cout << (g_failures == 0 ? "PASSED" : "FAILED") << std::endl;
	return g_failures == 0 ? 0 : 1;
}
