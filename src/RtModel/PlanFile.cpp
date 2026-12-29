// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
//
// PlanFile.cpp: implementation of plan save / load
//
// Layout (all values little-endian, as written by x64 and ARM64 Windows):
//
//	magic "BRIMPLAN", uint32 version
//	density volume
//	uint32 structure count, then for each structure:
//		string name; int32 type, priority; uint32 visible, color, has-histogram
//		uint32 contour count, then for each contour:
//			double slice position; uint32 vertex count; double x, y per vertex
//	double dose resolution
//	uint32 beam count, then for each beam:
//		double gantry angle; double isocenter[3]
//		uint32 beamlet count, then a volume for each beamlet
//		uint32 weight count; float weights
//	uint32 term count, then for each prescription term:
//		uint32 structure index; double weight; uint32 point count;
//		double dose, volume per point
//	magic "PLANDONE"
//	uint64 checksum of everything before it, so that a damaged file isn't mistaken
//		for a slightly different plan
//
// Dose, structure regions, and coarse pyramid levels are not stored, because
//	they are all recomputed from the above.
//
#include "stdafx.h"

#include <cstdint>
#include <cstring>
#include <istream>
#include <limits>
#include <ostream>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

#include <PlanFile.h>

namespace dH
{

namespace
{

const char MAGIC_START[8] = {'B', 'R', 'I', 'M', 'P', 'L', 'A', 'N'};
const char MAGIC_END[8] = {'P', 'L', 'A', 'N', 'D', 'O', 'N', 'E'};

// TODO: reconcile this with nBeamletCount used in PlanPyramid and PlanSetupDlg
const uint32_t BEAMLETS_PER_BEAM = 2 * 19 + 1;

///////////////////////////////////////////////////////////////////////////////
class Checksum
	// 64-bit FNV-1a
{
public:
	void Add(const void *pData, size_t nBytes)
	{
		const unsigned char *pBytes = static_cast<const unsigned char *>(pData);
		for (size_t nAt = 0; nAt < nBytes; nAt++)
			m_value = (m_value ^ pBytes[nAt]) * 1099511628211ULL;
	}

	uint64_t Get() const { return m_value; }

private:
	uint64_t m_value = 14695981039346656037ULL;
};

///////////////////////////////////////////////////////////////////////////////
class Writer
{
public:
	explicit Writer(std::ostream& os) : m_os(os) { }

	void Bytes(const void *pData, size_t nBytes)
	{
		m_os.write(static_cast<const char *>(pData), (std::streamsize) nBytes);
		if (!m_os)
			throw std::runtime_error("The plan could not be written. The disk may be full.");
		m_checksum.Add(pData, nBytes);
	}

	void Finish()
	{
		Bytes(MAGIC_END, sizeof(MAGIC_END));
		Value((uint64_t) m_checksum.Get());
	}

	template<class TYPE> void Value(TYPE value)
	{
		static_assert(std::is_arithmetic<TYPE>::value, "only for plain numbers");
		Bytes(&value, sizeof(value));
	}

	void Count(size_t nCount)
	{
		if (nCount > (std::numeric_limits<uint32_t>::max)())
			throw std::runtime_error("The plan is too large to save.");
		Value((uint32_t) nCount);
	}

	void String(const std::string& str)
	{
		Count(str.size());
		Bytes(str.data(), str.size());
	}

	void Volume(const VolumeReal *pVolume)
	{
		const VolumeReal::SizeType size = pVolume->GetBufferedRegion().GetSize();
		for (int nD = 0; nD < 3; nD++)
			Count(size[nD]);
		for (int nD = 0; nD < 3; nD++)
			Value((double) pVolume->GetOrigin()[nD]);
		for (int nD = 0; nD < 3; nD++)
			Value((double) pVolume->GetSpacing()[nD]);
		for (int nRow = 0; nRow < 3; nRow++)
			for (int nCol = 0; nCol < 3; nCol++)
				Value((double) pVolume->GetDirection()[nRow][nCol]);

		// CEnergyDepKernel::CalcSphereConvolve calculates the isocenter slice of
		//	a beamlet and copies it to all of the others, so storing just the one
		//	makes the file smaller by the number of slices
		const size_t nSlicePixels = (size_t) size[0] * size[1];
		const VOXEL_REAL *pVoxels = pVolume->GetBufferPointer();
		bool bRepeats = nSlicePixels > 0 && size[2] > 1;
		for (size_t nZ = 1; bRepeats && nZ < size[2]; nZ++)
		{
			bRepeats = memcmp(pVoxels, pVoxels + nZ * nSlicePixels,
				nSlicePixels * sizeof(VOXEL_REAL)) == 0;
		}
		Value((uint32_t) (bRepeats ? 1 : 0));
		Bytes(pVoxels, nSlicePixels * (bRepeats ? 1 : size[2]) * sizeof(VOXEL_REAL));
	}

private:
	std::ostream& m_os;
	Checksum m_checksum;
};

///////////////////////////////////////////////////////////////////////////////
class Reader
{
public:
	explicit Reader(std::istream& is) : m_is(is), m_nRemaining(0)
	{
		const std::streampos posStart = is.tellg();
		is.seekg(0, std::ios::end);
		const std::streampos posEnd = is.tellg();
		is.seekg(posStart);
		if (!is)
			throw std::runtime_error("The file could not be read.");
		m_nRemaining = (uint64_t) (posEnd - posStart);
	}

	static void Check(bool bOk)
	{
		if (!bOk)
			throw std::runtime_error("The plan file is damaged or incomplete.");
	}

	// verifies that the elements can actually be present, so that a damaged
	//	count fails here instead of asking for a huge allocation
	void CheckAvailable(uint64_t nCount, uint64_t nElementBytes) const
	{
		Check(nCount <= m_nRemaining / nElementBytes);
	}

	void Bytes(void *pData, size_t nBytes)
	{
		CheckAvailable(nBytes, 1);
		m_is.read(static_cast<char *>(pData), (std::streamsize) nBytes);
		if (!m_is)
			throw std::runtime_error("The file could not be read.");
		m_nRemaining -= nBytes;
		m_checksum.Add(pData, nBytes);
	}

	void Finish()
	{
		char magicEnd[sizeof(MAGIC_END)] = {0};
		Bytes(magicEnd, sizeof(magicEnd));
		Check(memcmp(magicEnd, MAGIC_END, sizeof(magicEnd)) == 0);

		const uint64_t checksum = m_checksum.Get();
		Check(Value<uint64_t>() == checksum);
	}

	template<class TYPE> TYPE Value()
	{
		static_assert(std::is_arithmetic<TYPE>::value, "only for plain numbers");
		TYPE value;
		Bytes(&value, sizeof(value));
		return value;
	}

	double Real()
	{
		const double value = Value<double>();
		Check(value - value == 0.0);		// neither infinite nor NaN
		return value;
	}

	// reads a count of elements that take up at least the given size
	uint32_t Count(uint64_t nElementBytes)
	{
		const uint32_t nCount = Value<uint32_t>();
		CheckAvailable(nCount, nElementBytes);
		return nCount;
	}

	std::string String()
	{
		std::string str(Count(1), '\0');
		if (!str.empty())
			Bytes(&str[0], str.size());
		return str;
	}

	VolumeReal::Pointer Volume()
	{
		VolumeReal::SizeType size;
		VolumeReal::PointType origin;
		VolumeReal::SpacingType spacing;
		VolumeReal::DirectionType direction;
		for (int nD = 0; nD < 3; nD++)
			size[nD] = Value<uint32_t>();
		for (int nD = 0; nD < 3; nD++)
			origin[nD] = Real();
		for (int nD = 0; nD < 3; nD++)
		{
			spacing[nD] = Real();
			Check(spacing[nD] > 0.0);
		}
		for (int nRow = 0; nRow < 3; nRow++)
			for (int nCol = 0; nCol < 3; nCol++)
				direction[nRow][nCol] = Real();
		const uint32_t nRepeats = Value<uint32_t>();
		Check(nRepeats <= 1);

		// (each check keeps the following product from overflowing)
		CheckAvailable(size[0], sizeof(VOXEL_REAL));
		if (size[0] > 0)
			CheckAvailable(size[1], size[0] * sizeof(VOXEL_REAL));
		const uint64_t nSlicePixels = (uint64_t) size[0] * size[1];
		const uint64_t nStoredSlices = nRepeats ? 1 : size[2];
		if (nSlicePixels > 0)
			CheckAvailable(nStoredSlices, nSlicePixels * sizeof(VOXEL_REAL));

		// a repeated slice isn't limited by the file's length, so needs its own
		//	limit (the rest of RtModel counts voxels with an int)
		if (nSlicePixels > 0)
			Check(size[2] <= (uint64_t) (std::numeric_limits<int>::max)() / nSlicePixels);

		VolumeReal::Pointer pVolume = VolumeReal::New();
		pVolume->SetRegions(size);
		pVolume->SetOrigin(origin);
		pVolume->SetSpacing(spacing);
		pVolume->SetDirection(direction);
		pVolume->Allocate();

		VOXEL_REAL *pVoxels = pVolume->GetBufferPointer();
		const size_t nSliceBytes = (size_t) nSlicePixels * sizeof(VOXEL_REAL);
		if (nSlicePixels > 0 && size[2] > 0)
		{
			Bytes(pVoxels, (size_t) nStoredSlices * nSliceBytes);
			for (size_t nZ = (size_t) nStoredSlices; nZ < size[2]; nZ++)
				memcpy(pVoxels + nZ * nSlicePixels, pVoxels, nSliceBytes);
		}
		return pVolume;
	}

private:
	std::istream& m_is;
	uint64_t m_nRemaining;
	Checksum m_checksum;
};

///////////////////////////////////////////////////////////////////////////////
void
	SaveStructure(Writer& writer, Plan *pPlan, Structure *pStruct)
{
	writer.String(pStruct->GetName());
	writer.Value((int32_t) pStruct->GetType());
	writer.Value((int32_t) pStruct->GetPriority());
	writer.Value((uint32_t) (pStruct->GetVisible() ? 1 : 0));
	writer.Value((uint32_t) pStruct->GetColor());
	writer.Value((uint32_t) (pPlan->HasHistogram(pStruct) ? 1 : 0));

	writer.Count(pStruct->GetContourCount());
	for (int nAt = 0; nAt < pStruct->GetContourCount(); nAt++)
	{
		Structure::PolygonType *pPoly = pStruct->GetContour(nAt);
		writer.Value((double) pStruct->GetContourRefDist(nAt));
		writer.Count(pPoly->GetNumberOfPoints());
		for (unsigned int nVert = 0; nVert < pPoly->GetNumberOfPoints(); nVert++)
		{
			const Structure::PolygonType::PointType vert =
				pPoly->GetPoint(nVert)->GetPositionInObjectSpace();
			writer.Value((double) vert[0]);
			writer.Value((double) vert[1]);
		}
	}
}

///////////////////////////////////////////////////////////////////////////////
bool
	LoadStructure(Reader& reader, Series *pSeries)
	// returns true if the structure's histogram was being shown
{
	Structure::Pointer pStruct = Structure::New();
	pStruct->SetName(reader.String());

	// NOTE: has to belong to the series before the priority can be set
	pSeries->AddStructure(pStruct);

	const int32_t nType = reader.Value<int32_t>();
	Reader::Check(nType >= Structure::eNONE && nType <= Structure::eOAR);
	pStruct->SetType((Structure::StructType) nType);
	pStruct->SetPriority(reader.Value<int32_t>());
	pStruct->SetVisible(reader.Value<uint32_t>() != 0);
	pStruct->SetColor((COLORREF) reader.Value<uint32_t>());
	const bool bHistogram = reader.Value<uint32_t>() != 0;

	const uint32_t nContours = reader.Count(sizeof(double) + sizeof(uint32_t));
	for (uint32_t nAt = 0; nAt < nContours; nAt++)
	{
		const REAL refDist = (REAL) reader.Real();
		const uint32_t nVerts = reader.Count(2 * sizeof(double));

		Structure::PolygonType::Pointer pPoly = Structure::PolygonType::New();
		for (uint32_t nVert = 0; nVert < nVerts; nVert++)
		{
			Structure::PolygonType::PointType vert;
			vert[0] = reader.Real();
			vert[1] = reader.Real();

			itk::SpatialObjectPoint<2> sopVert;
			sopVert.SetPositionInObjectSpace(vert);
			pPoly->AddPoint(sopVert);
		}
		pStruct->AddContour(pPoly, refDist);
	}

	return bHistogram;
}

///////////////////////////////////////////////////////////////////////////////
void
	SaveBeam(Writer& writer, Beam *pBeam)
{
	writer.Value((double) pBeam->GetGantryAngle());
	for (int nD = 0; nD < 3; nD++)
		writer.Value((double) pBeam->GetIsocenter()[nD]);

	// a partial set can't be used, and LoadBeam wouldn't accept it
	const uint32_t nBeamlets = (uint32_t) pBeam->GetBeamletCount();
	if (nBeamlets != 0 && nBeamlets != BEAMLETS_PER_BEAM)
		throw std::runtime_error("The plan can't be saved until all of its beamlets are calculated.");
	writer.Count(nBeamlets);
	for (const auto& pBeamlet : pBeam->m_arrBeamlets)
		writer.Volume(pBeamlet);

	const Beam::IntensityMap *pIntensityMap = pBeam->GetIntensityMap();
	const size_t nWeights = (nBeamlets == 0) ? 0 : pIntensityMap->GetBufferedRegion().GetSize()[0];
	writer.Count(nWeights);
	for (size_t nAt = 0; nAt < nWeights; nAt++)
		writer.Value((float) pIntensityMap->GetBufferPointer()[nAt]);
}

///////////////////////////////////////////////////////////////////////////////
bool
	LoadBeam(Reader& reader, Plan *pPlan)
	// returns true if the beam has beamlets
{
	// NOTE: has to belong to the plan before the gantry angle can be set
	Beam::Pointer pBeam = Beam::New();
	pPlan->AddBeam(pBeam);

	pBeam->SetGantryAngle(reader.Real());
	itk::Vector<REAL> vIsocenter;
	for (int nD = 0; nD < 3; nD++)
		vIsocenter[nD] = reader.Real();
	pBeam->SetIsocenter(vIsocenter);

	const uint32_t nBeamlets = reader.Value<uint32_t>();
	Reader::Check(nBeamlets == 0 || nBeamlets == BEAMLETS_PER_BEAM);
	for (uint32_t nAt = 0; nAt < nBeamlets; nAt++)
	{
		VolumeReal::Pointer pBeamlet = reader.Volume();

		// all of the beamlets are summed voxel-by-voxel in to the beam's dose
		Reader::Check(pBeamlet->GetBufferedRegion() == pBeam->m_dose->GetBufferedRegion());
		pBeam->m_arrBeamlets.push_back(pBeamlet);
	}

	const uint32_t nWeights = reader.Count(sizeof(float));
	Reader::Check(nWeights == 0 || nWeights == nBeamlets);
	if (nWeights > 0)
	{
		CVectorN<> vWeights(nWeights);
		for (uint32_t nAt = 0; nAt < nWeights; nAt++)
			vWeights[nAt] = reader.Value<float>();
		pBeam->SetIntensityMap(vWeights);
	}

	return nBeamlets > 0;
}

///////////////////////////////////////////////////////////////////////////////
void
	SavePrescription(Writer& writer, Series *pSeries, Prescription *pPresc)
{
	std::vector< std::pair<int, KLDivTerm *> > arrTerms;
	for (int nAt = 0; nAt < pSeries->GetStructureCount(); nAt++)
	{
		KLDivTerm *pKLDT = dynamic_cast<KLDivTerm *>(
			pPresc->GetStructureTerm(pSeries->GetStructureAt(nAt)));
		if (pKLDT != NULL)
			arrTerms.push_back(std::make_pair(nAt, pKLDT));
	}

	writer.Count(arrTerms.size());
	for (const auto& term : arrTerms)
	{
		writer.Count(term.first);
		writer.Value((double) term.second->GetWeight());

		const CMatrixNxM<>& mDVPs = term.second->GetDVPs();
		writer.Count(mDVPs.GetCols());
		for (int nPoint = 0; nPoint < mDVPs.GetCols(); nPoint++)
		{
			writer.Value((double) mDVPs[nPoint][0]);
			writer.Value((double) mDVPs[nPoint][1]);
		}
	}
}

///////////////////////////////////////////////////////////////////////////////
void
	LoadPrescription(Reader& reader, Series *pSeries, PlanOptimizer *pOptimizer,
		bool bBeamletsReady)
{
	const uint32_t nTerms = reader.Value<uint32_t>();
	Reader::Check(nTerms == 0 || bBeamletsReady);
	for (uint32_t nAt = 0; nAt < nTerms; nAt++)
	{
		const uint32_t nStruct = reader.Value<uint32_t>();
		Reader::Check(nStruct < (uint32_t) pSeries->GetStructureCount());
		Structure *pStruct = pSeries->GetStructureAt(nStruct);
		Reader::Check(pOptimizer->GetPrescription(0)->GetStructureTerm(pStruct) == NULL);

		KLDivTerm::Pointer pKLDT = KLDivTerm::New();
		pKLDT->SetVOI(pStruct);
		pKLDT->SetWeight((REAL) reader.Real());

		const uint32_t nPoints = reader.Count(2 * sizeof(double));
		Reader::Check(nPoints >= 2);
		CMatrixNxM<> mDVPs(nPoints, 2);
		for (uint32_t nPoint = 0; nPoint < nPoints; nPoint++)
		{
			mDVPs[nPoint][0] = (REAL) reader.Real();
			mDVPs[nPoint][1] = (REAL) reader.Real();
		}

		// NOTE: must be set before adding, because the term is cloned for each level
		pKLDT->SetDVPs(mDVPs);
		pOptimizer->AddStructureTerm(pKLDT);
	}
}

///////////////////////////////////////////////////////////////////////////////
void
	ReadPlan(std::istream& is, LoadedPlan& loaded)
{
	Reader reader(is);

	char magic[8] = {0};
	try
	{
		reader.Bytes(magic, sizeof(magic));
	}
	catch (const std::runtime_error&)
	{
		// too short, so reported as not being a plan
	}
	if (memcmp(magic, MAGIC_START, sizeof(magic)) != 0)
	{
		throw std::runtime_error("This is not a Brimstone plan file. (Files saved by "
			"earlier versions of Brimstone don't contain any plan data.)");
	}
	if (reader.Value<uint32_t>() != PLAN_FILE_VERSION)
		throw std::runtime_error("This plan was saved by a different version of Brimstone.");

	Series::Pointer pSeries = Series::New();
	pSeries->SetDensity(reader.Volume());

	std::vector<int> arrHistograms;
	const uint32_t nStructures = reader.Count(sizeof(uint32_t));
	for (uint32_t nAt = 0; nAt < nStructures; nAt++)
	{
		if (LoadStructure(reader, pSeries))
			arrHistograms.push_back(nAt);
	}

	Plan::Pointer pPlan = Plan::New();
	pPlan->SetSeries(pSeries);
	const REAL doseResolution = (REAL) reader.Real();

	// a damaged spacing or resolution mustn't lead to an enormous dose matrix
	Reader::Check(doseResolution > 0.0);
	double doseVoxels = 1.0;
	for (int nD = 0; nD < 3; nD++)
	{
		doseVoxels *= 1.0 + pSeries->GetDensity()->GetBufferedRegion().GetSize()[nD]
			* pSeries->GetDensity()->GetSpacing()[nD] / doseResolution;
	}
	Reader::Check(doseVoxels < 1e+9);
	pPlan->SetDoseResolution(doseResolution);

	const uint32_t nBeams = reader.Count(sizeof(double));
	bool bBeamletsReady = nBeams > 0;
	for (uint32_t nAt = 0; nAt < nBeams; nAt++)
		bBeamletsReady = LoadBeam(reader, pPlan) && bBeamletsReady;

	// now that the beams are present, this creates the coarser levels to match
	std::unique_ptr<PlanOptimizer> pOptimizer(new PlanOptimizer(pPlan));
	if (bBeamletsReady)
		pOptimizer->GetPyramid()->CalcPencilSubBeamlets();

	LoadPrescription(reader, pSeries, pOptimizer.get(), bBeamletsReady);

	reader.Finish();

	// all of the priorities are known at this point, so regions will be correct
	if (bBeamletsReady)
	{
		for (int nAt : arrHistograms)
			pPlan->GetHistogram(pSeries->GetStructureAt(nAt), true);
	}

	loaded.m_pOptimizer = std::move(pOptimizer);
	loaded.m_pPlan = pPlan;
	loaded.m_pSeries = pSeries;
}

}	// anonymous namespace

///////////////////////////////////////////////////////////////////////////////
void
	SavePlan(std::ostream& os, Plan *pPlan, Prescription *pPresc)
{
	Writer writer(os);
	Series *pSeries = pPlan->GetSeries();

	writer.Bytes(MAGIC_START, sizeof(MAGIC_START));
	writer.Value((uint32_t) PLAN_FILE_VERSION);

	writer.Volume(pSeries->GetDensity());
	writer.Count(pSeries->GetStructureCount());
	for (int nAt = 0; nAt < pSeries->GetStructureCount(); nAt++)
		SaveStructure(writer, pPlan, pSeries->GetStructureAt(nAt));

	writer.Value((double) pPlan->GetDoseResolution());
	writer.Count(pPlan->GetBeamCount());
	for (int nAt = 0; nAt < pPlan->GetBeamCount(); nAt++)
		SaveBeam(writer, pPlan->GetBeamAt(nAt));

	SavePrescription(writer, pSeries, pPresc);

	writer.Finish();
}

///////////////////////////////////////////////////////////////////////////////
void
	LoadPlan(std::istream& is, LoadedPlan& loaded)
{
	try
	{
		ReadPlan(is, loaded);
	}
	catch (const itk::MemoryAllocationError&)
	{
		throw std::runtime_error("There is not enough memory to load the plan.");
	}
	catch (const itk::ExceptionObject&)
	{
		// values that are in range, but that ITK can't use (e.g. a singular direction)
		Reader::Check(false);
	}
}

}	// namespace dH
