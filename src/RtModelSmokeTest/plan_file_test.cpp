// Test for RtModel/PlanFile.cpp: saves a small synthetic plan, loads it back,
// and checks that everything survives -- including that the optimizer gets the
// same answer from the loaded plan as it does from the original.
//
// Built by the CMake tree (target plan_file_test); run with ctest.
// Returns 0 on success.

#include "stdafx.h"

#include <cstring>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>

#include <PlanFile.h>
#include <Series.h>

namespace {

int g_failures = 0;

void check(bool bOk, const std::string& what)
{
	if (!bOk)
	{
		std::cout << "FAILED: " << what << std::endl;
		g_failures++;
	}
}

dH::Structure::Pointer AddBox(dH::Series *pSeries, const char *pszName,
	dH::Structure::StructType type, int nPriority, double x0, double y0, double x1, double y1)
{
	dH::Structure::Pointer pStruct = dH::Structure::New();
	pStruct->SetName(pszName);
	pSeries->AddStructure(pStruct);
	pStruct->SetType(type);
	pStruct->SetPriority(nPriority);
	pStruct->SetVisible(nPriority == 1);
	pStruct->SetColor(RGB(10 * nPriority, 20, 200));

	const VolumeReal *pDensity = pSeries->GetDensity();
	for (int nSlice = 0; nSlice < (int) pDensity->GetBufferedRegion().GetSize()[2]; nSlice++)
	{
		const double corners[4][2] = {{x0, y0}, {x1, y0}, {x1, y1}, {x0, y1 + 0.125}};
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
		pStruct->AddContour(pPoly,
			pDensity->GetOrigin()[2] + nSlice * pDensity->GetSpacing()[2]);
	}
	return pStruct;
}

// makes a strip of dose, as a stand-in for a calculated beamlet
VolumeReal::Pointer MakeBeamlet(dH::Beam *pBeam, int nShift)
{
	VolumeReal::Pointer pBeamlet = VolumeReal::New();
	ConformTo<VOXEL_REAL, 3>(pBeam->m_dose, pBeamlet);
	const VolumeReal::SizeType size = pBeamlet->GetBufferedRegion().GetSize();
	itk::ImageRegionIteratorWithIndex<VolumeReal> it(pBeamlet, pBeamlet->GetBufferedRegion());
	for (it.GoToBegin(); !it.IsAtEnd(); ++it)
	{
		const double offset = (it.GetIndex()[1] - 0.5 * size[1]) * pBeamlet->GetSpacing()[1]
			- 4.0 * nShift;
		it.Set((VOXEL_REAL) (exp(-offset * offset / 32.0)
			* exp(-0.02 * it.GetIndex()[0])));
	}
	return pBeamlet;
}

void CompareVolumes(const VolumeReal *pA, const VolumeReal *pB, const std::string& what)
{
	check(pA->GetBufferedRegion() == pB->GetBufferedRegion(), what + " size");
	check(pA->GetOrigin() == pB->GetOrigin(), what + " origin");
	check(pA->GetSpacing() == pB->GetSpacing(), what + " spacing");
	check(pA->GetDirection() == pB->GetDirection(), what + " direction");
	if (pA->GetBufferedRegion() == pB->GetBufferedRegion())
	{
		check(memcmp(pA->GetBufferPointer(), pB->GetBufferPointer(),
			pA->GetBufferedRegion().GetNumberOfPixels() * sizeof(VOXEL_REAL)) == 0,
			what + " voxels");
	}
}

// returns the message, or an empty string if the plan was loaded
std::string LoadError(const std::string& strBytes)
{
	std::istringstream is(strBytes, std::ios::in | std::ios::binary);
	dH::LoadedPlan loaded;
	try
	{
		dH::LoadPlan(is, loaded);
	}
	catch (const std::exception& e)
	{
		check(loaded.m_pPlan.IsNull(), "nothing should be returned after an error");
		return e.what();
	}
	return "";
}

std::string Save(dH::Plan *pPlan, dH::PlanOptimizer *pOptimizer)
{
	std::ostringstream os(std::ios::out | std::ios::binary);
	dH::SavePlan(os, pPlan, pOptimizer->GetPrescription(0));
	return os.str();
}

}	// anonymous namespace

int main()
{
#ifdef _MSC_VER
	// structure regions are drawn using MFC's GDI classes
	if (!AfxWinInit(::GetModuleHandle(NULL), NULL, ::GetCommandLine(), 0))
		return 1;
#endif

	// form the original plan
	dH::Series::Pointer pSeries = dH::Series::New();
	VolumeReal::Pointer pDensity = VolumeReal::New();
	VolumeReal::SizeType size = {{50, 50, 5}};
	pDensity->SetRegions(size);
	const double origin[] = {-98.0, -98.0, -6.0};
	const double spacing[] = {4.0, 4.0, 3.0};
	pDensity->SetOrigin(origin);
	pDensity->SetSpacing(spacing);
	pDensity->Allocate();
	for (size_t nAt = 0; nAt < pDensity->GetBufferedRegion().GetNumberOfPixels(); nAt++)
		pDensity->GetBufferPointer()[nAt] = (VOXEL_REAL) (0.9 + 0.001 * (nAt % 200));
	pSeries->SetDensity(pDensity);

	dH::Structure::Pointer pTarget = AddBox(pSeries, "PTV", dH::Structure::eTARGET, 1, -20, -20, 20, 20);
	dH::Structure::Pointer pOAR = AddBox(pSeries, "cord", dH::Structure::eOAR, 2, 10, -20, 50, 20);
	AddBox(pSeries, "unused", dH::Structure::eNONE, 3, -60, -60, -40, -40);

	dH::Plan::Pointer pPlan = dH::Plan::New();
	pPlan->SetSeries(pSeries);
	for (int nBeam = 0; nBeam < 3; nBeam++)
	{
		dH::Beam::Pointer pBeam = dH::Beam::New();
		pPlan->AddBeam(pBeam);
		pBeam->SetGantryAngle((90.0 + nBeam * 120.0) * PI / 180.0);
		pBeam->SetIsocenter(MakeVector<3>(1.0, 2.0, 3.0));
		CVectorN<> vWeights(39);
		for (int nShift = -19; nShift <= 19; nShift++)
		{
			pBeam->m_arrBeamlets.push_back(MakeBeamlet(pBeam, nShift));
			vWeights[nShift + 19] = 0.01 * (nShift + 20) + 0.1 * nBeam;
		}
		pBeam->SetIntensityMap(vWeights);
	}

	std::unique_ptr<dH::PlanOptimizer> pOptimizer(new dH::PlanOptimizer(pPlan));
	pOptimizer->GetPyramid()->CalcPencilSubBeamlets();
	{
		dH::KLDivTerm::Pointer pTerm = dH::KLDivTerm::New();
		pTerm->SetVOI(pTarget);
		pTerm->SetWeight(2.5);
		pTerm->SetInterval(0.6, 0.7, 1.0, TRUE);
		pOptimizer->AddStructureTerm(pTerm);

		pTerm = dH::KLDivTerm::New();
		pTerm->SetVOI(pOAR);
		pTerm->SetWeight(1.25);
		pTerm->SetInterval(0.0, 0.3, 1.0, FALSE);
		pOptimizer->AddStructureTerm(pTerm);
	}
	pPlan->GetHistogram(pTarget, true);

	// round trip
	const std::string strSaved = Save(pPlan, pOptimizer.get());
	std::istringstream is(strSaved, std::ios::in | std::ios::binary);
	dH::LoadedPlan loaded;
	dH::LoadPlan(is, loaded);
	check(Save(loaded.m_pPlan, loaded.m_pOptimizer.get()) == strSaved,
		"saving the loaded plan should give an identical file");

	// 117 beamlets of 5 identical slices each: only one of each should be stored
	const VolumeReal *pBeamlet0 = pPlan->GetBeamAt(0)->GetBeamlet(0);
	const size_t nBeamletBytes = pBeamlet0->GetBufferedRegion().GetNumberOfPixels() * sizeof(VOXEL_REAL);
	check(strSaved.size() < 117 * nBeamletBytes / 2, "repeated slices should be stored once");

	CompareVolumes(pSeries->GetDensity(), loaded.m_pSeries->GetDensity(), "density");
	check(loaded.m_pSeries->GetStructureCount() == 3, "structure count");
	for (int nAt = 0; nAt < pSeries->GetStructureCount(); nAt++)
	{
		dH::Structure *pA = pSeries->GetStructureAt(nAt);
		dH::Structure *pB = loaded.m_pSeries->GetStructureAt(nAt);
		check(pA->GetName() == pB->GetName(), "name");
		check(pA->GetType() == pB->GetType(), "type");
		check(pA->GetPriority() == pB->GetPriority(), "priority");
		check(pA->GetVisible() == pB->GetVisible(), "visible");
		check(pA->GetColor() == pB->GetColor(), "color");
		check(pPlan->HasHistogram(pA) == loaded.m_pPlan->HasHistogram(pB), "histogram shown");
		check(pB->GetContourCount() == 5, "contour count");
		for (int nContour = 0; nContour < pA->GetContourCount(); nContour++)
		{
			check(pA->GetContourRefDist(nContour) == pB->GetContourRefDist(nContour), "contour slice");
			check(pB->GetContour(nContour)->GetNumberOfPoints() == 4, "vertex count");
			for (int nVert = 0; nVert < 4; nVert++)
			{
				check(pA->GetContour(nContour)->GetPoint(nVert)->GetPositionInObjectSpace()
					== pB->GetContour(nContour)->GetPoint(nVert)->GetPositionInObjectSpace(), "vertex");
			}
		}
		CompareVolumes(pA->GetConformRegion(pPlan->GetDoseMatrix()),
			pB->GetConformRegion(loaded.m_pPlan->GetDoseMatrix()), "region");
	}

	check(loaded.m_pPlan->GetBeamCount() == 3, "beam count");
	for (int nBeam = 0; nBeam < pPlan->GetBeamCount(); nBeam++)
	{
		dH::Beam *pA = pPlan->GetBeamAt(nBeam);
		dH::Beam *pB = loaded.m_pPlan->GetBeamAt(nBeam);
		check(pA->GetGantryAngle() == pB->GetGantryAngle(), "gantry angle");
		check(pA->GetIsocenter() == pB->GetIsocenter(), "isocenter");
		for (int nShift = -19; nShift <= 19; nShift++)
			CompareVolumes(pA->GetBeamlet(nShift), pB->GetBeamlet(nShift), "beamlet");
		for (int nAt = 0; nAt < 39; nAt++)
		{
			check(pA->GetIntensityMap()->GetBufferPointer()[nAt]
				== pB->GetIntensityMap()->GetBufferPointer()[nAt], "beamlet weight");
		}
	}
	CompareVolumes(pPlan->GetDoseMatrix(), loaded.m_pPlan->GetDoseMatrix(), "dose");
	check(GetMax<VOXEL_REAL>(pPlan->GetDoseMatrix()) > 0.0, "there should be some dose");

	// optimize both
	CVectorN<> vResult[2];
	dH::PlanOptimizer *arrOptimizers[2] = {pOptimizer.get(), loaded.m_pOptimizer.get()};
	for (int nAt = 0; nAt < 2; nAt++)
	{
		check(arrOptimizers[nAt]->Optimize(vResult[nAt], NULL, NULL), "optimize");
		arrOptimizers[nAt]->SetStateVectorToPlan(vResult[nAt]);
	}
	check(vResult[0].GetDim() == 117 && vResult[1].GetDim() == 117, "optimized weight count");
	for (int nAt = 0; nAt < vResult[0].GetDim() && nAt < vResult[1].GetDim(); nAt++)
		check(vResult[0][nAt] == vResult[1][nAt], "optimized weight");
	CompareVolumes(pPlan->GetDoseMatrix(), loaded.m_pPlan->GetDoseMatrix(), "optimized dose");
	std::cout << "KL " << pOptimizer->GetPrescription(0)->GetLastKL()
		<< ", loaded plan " << loaded.m_pOptimizer->GetPrescription(0)->GetLastKL()
		<< ", file bytes " << strSaved.size() << std::endl;

	// a plan that hasn't got beams yet
	{
		dH::Plan::Pointer pNoBeams = dH::Plan::New();
		pNoBeams->SetSeries(pSeries);
		dH::PlanOptimizer optimizer(pNoBeams);
		check(LoadError(Save(pNoBeams, &optimizer)).empty(), "plan without beams");
	}

	// and one that hasn't got anything
	{
		dH::Series::Pointer pNoData = dH::Series::New();
		dH::Plan::Pointer pEmpty = dH::Plan::New();
		pEmpty->SetSeries(pNoData);
		dH::PlanOptimizer optimizer(pEmpty);
		check(LoadError(Save(pEmpty, &optimizer)).empty(), "empty plan");
	}

	// files that aren't usable
	check(LoadError("").find("not a Brimstone plan") != std::string::npos, "empty file");
	check(LoadError(std::string(2, '\0')).find("not a Brimstone plan") != std::string::npos,
		"file from an earlier version of Brimstone");
	for (size_t nLength = 8; nLength < strSaved.size(); nLength += strSaved.size() / 40)
		check(!LoadError(strSaved.substr(0, nLength)).empty(), "truncated file");
	check(!LoadError(strSaved.substr(0, strSaved.size() - 1)).empty(), "one byte missing");

	std::string strBad = strSaved;
	strBad[8]++;
	check(LoadError(strBad).find("different version") != std::string::npos, "other version");
	strBad = strSaved;
	memset(&strBad[12], 0xff, 12);		// the density's dimensions
	check(!LoadError(strBad).empty(), "impossible dimensions");
	strBad = strSaved;
	strBad[strBad.size() / 2] ^= 1;		// a voxel, which would otherwise look plausible
	check(LoadError(strBad).find("damaged") != std::string::npos, "altered voxel");

	std::cout << (g_failures == 0 ? "all passed" : "there were failures") << std::endl;
	return g_failures == 0 ? 0 : 1;
}
