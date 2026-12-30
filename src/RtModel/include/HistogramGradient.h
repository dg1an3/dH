// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: HistogramGradient.h 603 2008-09-14 16:58:43Z dglane001 $
#pragma once

#include <Histogram.h>

//////////////////////////////////////////////////////////////////////
// class CHistogramWithGradient
//
// a histogram of a sum of volumes (the dVolumes), that can turn partial
//		derivatives with respect to its bins in to partial derivatives with
//		respect to the volume
//////////////////////////////////////////////////////////////////////
class CHistogramWithGradient : public CHistogram
{
public:
	CHistogramWithGradient();
	virtual ~CHistogramWithGradient(void);

	// partial derivative volumes
	int Get_dVolumeCount() const;
	int GetGroupCount() const;
	VolumeReal *Get_dVolume(int nAt, int *pnGroup = NULL) const;
	int Add_dVolume(VolumeReal *p_dVolume, int nGroup);

	// given the partial derivatives of a function of the GBins, adds its partial
	//		derivatives with respect to the two parts of each voxel of the volume:
	//		the part blurred with the maximum variance, and that with the minimum
	void Accumulate_dVoxels(const CVectorN<>& v_dGBins,
		std::vector<REAL>& arr_dMaxVar, std::vector<REAL>& arr_dMinVar) const;

protected:

	// array of partial derivative volumes
	std::vector< VolumeReal::Pointer > m_arr_dVolumes;
	std::vector< int > m_arrVolumeGroups;

};
