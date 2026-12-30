// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: HistogramGradient.cpp 619 2009-03-01 17:43:35Z dglane001 $
#include "stdafx.h"
#include "HistogramGradient.h"

//////////////////////////////////////////////////////////////////////
CHistogramWithGradient::CHistogramWithGradient()
{
}

//////////////////////////////////////////////////////////////////////
CHistogramWithGradient::~CHistogramWithGradient(void)
{
}


//////////////////////////////////////////////////////////////////////
int 
	CHistogramWithGradient::Get_dVolumeCount() const
	// returns the count of dVolumes
{
	return (int) m_arr_dVolumes.size();

}	// CHistogramWithGradient::Get_dVolumeCount

//////////////////////////////////////////////////////////////////////
int CHistogramWithGradient::GetGroupCount() const
	// returns the count of groups of dVolumes
{
	int nMaxGroup = -1;
	for (int nAt = 0; nAt < (int) m_arrVolumeGroups.size(); nAt++)
	{
		nMaxGroup = __max(nMaxGroup, m_arrVolumeGroups[nAt]);
	}

	return nMaxGroup+1;

}	// CHistogramWithGradient::GetGroupCount

//////////////////////////////////////////////////////////////////////
VolumeReal *
	CHistogramWithGradient::Get_dVolume(int nAt, int *pnGroup) const
	// returns the dVolume
{
	if (pnGroup)
	{
		(*pnGroup) = m_arrVolumeGroups[nAt];
	}

	return m_arr_dVolumes[nAt];

}	// CHistogramWithGradient::Get_dVolume

//////////////////////////////////////////////////////////////////////
int 
	CHistogramWithGradient::Add_dVolume(VolumeReal *p_dVolume, int nGroup)
	// adds another dVolume
{
	m_arr_dVolumes.push_back(p_dVolume); 
	m_arrVolumeGroups.push_back(nGroup);

	return (int) m_arr_dVolumes.size()-1;

}	// CHistogramWithGradient::Add_dVolume

//////////////////////////////////////////////////////////////////////
void 
	CHistogramWithGradient::Accumulate_dVoxels(const CVectorN<>& v_dGBins,
		std::vector<REAL>& arr_dMaxVar, std::vector<REAL>& arr_dMinVar) const
	// the reverse of GetGBins, one step at a time from the last to the first
{
	// brings the binning volumes up to date
	const int nGBins = GetGBins().GetDim();
	const int nBins = m_arrBins.GetDim();
	assert(v_dGBins.GetDim() == nGBins);

	const size_t nVoxels = GetVolume()->GetBufferedRegion().GetNumberOfPixels();
	assert(arr_dMaxVar.size() == nVoxels && arr_dMinVar.size() == nVoxels);

	// the bins were normalized by the size of the region
	const VOXEL_REAL *pRegion = GetRegion()->GetBufferPointer();
	REAL regionSum = 0.0;
	for (size_t nAt = 0; nAt < nVoxels; nAt++)
		regionSum += pRegion[nAt];
	if (regionSum <= 0.0)
		return;

	// each bin was spread over the GBins by the kernels
	std::vector<REAL> arr_dBinsMax(nBins, 0.0);
	std::vector<REAL> arr_dBinsMin(nBins, 0.0);
	const int nKernel = m_binKernelVarMax.GetDim();
	assert(m_binKernelVarMin.GetDim() == nKernel && nGBins == nBins + nKernel - 1);
	for (int nBin = 0; nBin < nBins; nBin++)
	{
		for (int nK = 0; nK < nKernel; nK++)
		{
			arr_dBinsMax[nBin] += m_binKernelVarMax[nK] * v_dGBins[nBin + nK];
			arr_dBinsMin[nBin] += m_binKernelVarMin[nK] * v_dGBins[nBin + nK];
		}
		arr_dBinsMax[nBin] /= regionSum;
		arr_dBinsMin[nBin] /= regionSum;
	}

	// and each voxel was shared between two bins
	const VOXEL_REAL *pVolume = GetVolume()->GetBufferPointer();
	const VOXEL_REAL *pFracMax = m_volRegion_x_VarFracHi->GetBufferPointer();
	const VOXEL_REAL *pFracMin = m_volRegion_x_VarFracLo->GetBufferPointer();
	const VOXEL_REAL *pBinFracLo = m_volBinFracLo->GetBufferPointer();
	const short *pBinLo = m_volBinLoInt->GetBufferPointer();
	for (size_t nAt = 0; nAt < nVoxels; nAt++)
	{
		// same test as in GetBins; the last is where the variance fractions
		//	are not defined (see DivVoxels)
		const int nLow = pBinLo[nAt];
		if (pRegion[nAt] <= 0.0 || nLow < 0 || nLow + 1 >= nBins || pVolume[nAt] <= 1e-8)
			continue;

		// more dose moves the voxel towards the upper bin ...
		const REAL dDose = (pFracMax[nAt] * (arr_dBinsMax[nLow + 1] - arr_dBinsMax[nLow])
			+ pFracMin[nAt] * (arr_dBinsMin[nLow + 1] - arr_dBinsMin[nLow])) / m_binWidth;

		// ... and changes the fraction of it that has the larger variance
		const REAL fracLo = pBinFracLo[nAt];
		const REAL dFrac = (fracLo * (arr_dBinsMax[nLow] - arr_dBinsMin[nLow])
			+ (1.0 - fracLo) * (arr_dBinsMax[nLow + 1] - arr_dBinsMin[nLow + 1])) / pVolume[nAt];

		arr_dMaxVar[nAt] += dDose + pFracMin[nAt] * dFrac;
		arr_dMinVar[nAt] += dDose - pFracMax[nAt] * dFrac;
	}

}	// CHistogramWithGradient::Accumulate_dVoxels
