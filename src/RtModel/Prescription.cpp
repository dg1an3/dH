// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: Prescription.cpp 640 2009-06-13 05:06:50Z dglane001 $
#include "stdafx.h"
#include "Prescription.h"

#include <iostream>

#include <ConjGradOptimizer.h>
#include <HistogramGradient.h>
#include <SigmoidParams.h>

namespace dH
{

// was a bare literal 0.2, duplicated in HistogramGradient.cpp. Now sourced from
//	the shared getter so the transform and its variance correction cannot drift
//	apart, and so a sweep can set it via BRIMSTONE_SIGMOID_SCALE. See
//	SigmoidParams.h.
const REAL SIGMOID_SCALE = GetSigmoidScale();

//////////////////////////////////////////////////////////////////////
// Construction/Destruction
//////////////////////////////////////////////////////////////////////

///////////////////////////////////////////////////////////////////////////////
Prescription::Prescription(CPlan *pPlan/*, int nLevel*/)
	: /*CObjectiveFunction(FALSE)
		, */m_pPlan(pPlan)
		// BRIMSTONE_INPUT_SCALE overrides the registry value, so a sweep can set
		//	the steepness without touching HKCU -- and, unlike the registry path,
		//	the override also reaches HistogramGradient's variance correction.
		//	See SigmoidParams.h.
		, m_inputScale(GetInputScale(GetProfileReal("Prescription", "InputScale", 0.5)))
		, m_Slice(0)
		, m_TransformSlopeVariance(true)
{
	m_sumVolume = VolumeReal::New();

	m_volGroupMaxVar = VolumeReal::New();
	m_volGroupMinVar = VolumeReal::New();

	m_volGroupMainMaxVar = VolumeReal::New();
	m_volGroupMainMinVar = VolumeReal::New();

	m_volMainMinVar = VolumeReal::New();
	m_volMainMaxVar = VolumeReal::New();

	m_volTemp = VolumeReal::New();

	m_dLastKL = 0.0;
	m_dLastEntropy = 0.0;

}	// Prescription::Prescription

///////////////////////////////////////////////////////////////////////////////
REAL
	Prescription::GetEntropyWeight() const
	// weight w of the softmax-entropy regularizer in F = KL - w*entropy.
	//	Read once from BRIMSTONE_ENTROPY_WEIGHT (0 => plain KL objective, the
	//	default). Process-global; each sweep point is a fresh process, so the
	//	driver can vary w per run via the environment without a rebuild.
{
	static bool s_init = false;
	static REAL s_w = 0.0;
	if (!s_init)
	{
		s_init = true;
		const char *pEnv = getenv("BRIMSTONE_ENTROPY_WEIGHT");
		if (pEnv != NULL)
			s_w = (REAL) atof(pEnv);
	}
	return s_w;
}	// Prescription::GetEntropyWeight

///////////////////////////////////////////////////////////////////////////////
bool
	Prescription::GetEntropySeparable() const
	// selects the separable per-beamlet binary entropy (BRIMSTONE_ENTROPY_SEPARABLE
	//	!= 0) over the default global softmax entropy. Read once, cached.
{
	static bool s_init = false;
	static bool s_separable = false;
	if (!s_init)
	{
		s_init = true;
		const char *pEnv = getenv("BRIMSTONE_ENTROPY_SEPARABLE");
		if (pEnv != NULL)
			s_separable = (atoi(pEnv) != 0);
	}
	return s_separable;
}	// Prescription::GetEntropySeparable

///////////////////////////////////////////////////////////////////////////////
Prescription::~Prescription()
{
}	// Prescription::~Prescription

///////////////////////////////////////////////////////////////////////////////
VOITerm *
	Prescription::GetStructureTerm(Structure *pStruct)
{
	auto iter = m_mapVOITs.find(pStruct);

	return (iter != m_mapVOITs.end()) ? iter->second.GetPointer() : NULL;

}	// Prescription::GetStructureTerm

//static REAL GetSliceMax(VolumeReal *pVol, int nSlice)
//{
//	typedef itk::ImageRegionConstIterator< VolumeReal > ConstIteratorType;
//	typedef itk::ImageRegionIterator< VolumeReal > IteratorType;
//
//	VolumeReal::RegionType inputRegion;
//	VolumeReal::RegionType::IndexType inputStart = pVol->GetBufferedRegion().GetIndex();
//	inputStart[0] = 0;
//	inputStart[1] = 0;
//	inputStart[2] = nSlice;
//
//	VolumeReal::RegionType::SizeType size = pVol->GetBufferedRegion().GetSize();
//	//size[0] = ;
//	//size[1] = ;
//	size[2] = 1;
//
//	inputRegion.SetSize( size );
//	inputRegion.SetIndex( inputStart );
//
//	ConstIteratorType inputIt( pVol, inputRegion );
//
//	REAL maxVoxel = -1e+6;
//	for ( inputIt.GoToBegin(); !inputIt.IsAtEnd(); ++inputIt)
//	{
//		maxVoxel = __max(inputIt.Get(), maxVoxel);
//	}
//
//	return maxVoxel;
//}

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::AddStructureTerm(VOITerm *pVOIT)
{
	// get any beam (as an exemplar)
	CBeam *pBeam = m_pPlan->GetBeamAt(m_pPlan->GetBeamCount()-1);

	// initialize the sum volume, so as to coincide with the beamlets
	VolumeReal *pBeamlet = pBeam/*m_pPlan->GetBeamAt(m_pPlan->GetBeamCount()-1)*/->GetBeamlet(0);
	ConformTo<VOXEL_REAL,3>(pBeamlet, m_sumVolume);

	// initialize the histogram region
	// TODO: fix this memory leak
	VolumeReal *pResampRegion = pVOIT->GetVOI()->GetConformRegion(m_sumVolume);

	// set histogram options
	CHistogramWithGradient *pHisto = pVOIT->GetHistogram();
	pHisto->SetVolume(m_sumVolume);
	pHisto->SetRegion(pResampRegion);

	// calculate slice number for the isocenter
	REAL sliceZ = pBeam->GetIsocenter()[2];
	int nSlice = Round<int>((sliceZ - m_sumVolume->GetOrigin()[2]) / m_sumVolume->GetSpacing()[2]);
	SetSlice(nSlice);
	pHisto->SetSlice(nSlice);

	// check that slice is non-zero
	REAL sliceMax = GetSliceMax(pResampRegion, nSlice);
	if (sliceMax < 1e-3)
	{
		for (int nOtherSlice = 0; 
			nOtherSlice < pResampRegion->GetBufferedRegion().GetSize()[2];
			nOtherSlice++)
		{
			sliceMax = GetSliceMax(pResampRegion, nOtherSlice);
			RTM_TRACE("sliceMax on slice %i = %lf\n", nOtherSlice, sliceMax);
		}
	}

	// need to do this before initialize target bins
	//	 original = 0.0125	0.006125  // * pow(2.0, (double) m_nLevel));
	REAL binWidth = R(0.01); // R(0.02); // R(0.0030625);  
	pHisto->SetBinning(0.0, binWidth, GBINS_BUFFER);
	pHisto->SetGBinVar(&m_ActualAV, m_varMin, m_varMax);

	// set up dVolumes
	for (int nAtElem = 0; nAtElem < m_pPlan->GetTotalBeamletCount(); nAtElem++)
	{
		int nBeam;
		int nBeamlet;
		GetBeamletFromSVElem(nAtElem, &nBeam, &nBeamlet);

		VolumeReal *pBeamlet = m_pPlan->GetBeamAt(nBeam)->GetBeamlet(nBeamlet);
		pHisto->Add_dVolume(pBeamlet, nBeam);
	}

	// add to the current prescription
	m_mapVOITs[pVOIT->GetVOI()] = pVOIT;

	SetElementInclude();

}	// Prescription::AddStructureTerm

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::RemoveStructureTerm(Structure *pStruct)
{
	auto iter = m_mapVOITs.find(pStruct);
	if (iter != m_mapVOITs.end())
	{
		m_mapVOITs.erase(iter);
	}

}	// Prescription::RemoveStructureTerm

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::UpdateTerms(Prescription *pPresc)
	// updates terms from another prescription object
{
	// now for the terms
	for (auto& entry : pPresc->m_mapVOITs)
	{
		auto iterMine = m_mapVOITs.find(entry.first);
		assert(iterMine != m_mapVOITs.end());

		// assignment operator -- copies all relevent fields
		iterMine->second->UpdateFrom(entry.second);
	}

}	// Prescription::UpdateTerms

//////////////////////////////////////////////////////////////////////////////
void 
	Prescription::SetGBinVar(REAL varMin, REAL varMax)
	// sets up adaptive variance
{
	// NOTE: this is an over-ride that requires that the optimizer's SetGBinVar be called first
	m_varMin = varMin;

	// varMax *= 1.5; // 2.0;
	// if (!IsApproxEqual(m_varMax, varMax))
	//	::AfxMessageBox("Problem!!!");
	m_varMax = varMax;
	if (GetTransformSlopeVariance())
	{
		// compute the maximum slope for the transform function
		REAL varSlope = SIGMOID_SCALE * dSigmoid(0.0, m_inputScale);
		
		// this is equivalent to scaling the level sigma's so that their current
		//	value is the equal to that at optimizer value -4.0
		varSlope /= SIGMOID_SCALE * dSigmoid(0.0, m_inputScale);

		// adjust variance max for the maximum slope
		m_varMax = varMax * varSlope * varSlope;
	}

	// now set up the histogram variances
	for (auto& entry : m_mapVOITs)
	{
		entry.second->GetHistogram()->SetGBinVar(&m_ActualAV/*m_pAV*/, m_varMin, m_varMax);
	}

}	// Prescription::SetGBinVar

///////////////////////////////////////////////////////////////////////////////
REAL 
	Prescription::operator()(const CVectorN<>& vInput, CVectorN<> *pGrad ) const
	// objective function evaluator
{

	// initialize total sum of objective function
	REAL totalSum = 0.0;

	BeginLogSection("Prescription::operator()");

	TraceVector("vInput", vInput);

	// transform input for calc purposes
	CVectorN<> vInputTrans = vInput;
	Transform(&vInputTrans);
	TraceVector("vInputTrans", vInputTrans);

	// partials with respect to the parts of the dose that have the maximum and the
	//	minimum variance, summed over the terms
	std::vector<REAL> arr_dMaxVar;
	std::vector<REAL> arr_dMinVar;
	CHistogramWithGradient *pSumHisto = NULL;

	// initialization for gradient calc
	if (pGrad)
	{
		// initialize gradient vector
		pGrad->SetDim(vInput.GetDim());
		pGrad->SetZero();
	}

	// flag to indicate need to call CalcSumSigmoid
	bool bCalcSum = true;

	// iterate over the VOITerms
	for (const auto& entry : m_mapVOITs)
	{
		VOITerm *pVOIT = entry.second;

		// calculate the summed volume, if this is the first VOIT
		if (bCalcSum)
		{
			CalcSumSigmoid(pVOIT->GetHistogram(), vInput, vInputTrans, m_arrIncludeElement);
			bCalcSum = false;

			if (pGrad)
			{
				// all of the histograms are of the same volume
				pSumHisto = pVOIT->GetHistogram();
				const size_t nVoxels =
					pSumHisto->GetVolume()->GetBufferedRegion().GetNumberOfPixels();
				arr_dMaxVar.assign(nVoxels, 0.0);
				arr_dMinVar.assign(nVoxels, 0.0);
			}
		}

		if (pVOIT->GetWeight() >= DEFAULT_EPSILON)
		{
			RTM_TRACE("VOI = %s\n",
				pVOIT->GetVOI()->GetName().c_str());

			// set fractions to histo
			pVOIT->GetHistogram()->SetVarFracVolumes(m_volMainMinVar, m_volMainMaxVar);

			// trigger change
			pVOIT->GetHistogram()->OnVolumeChange(); //NULL, NULL);
			// TODO: what is updated here?

			if (pGrad)
			{
				// evaluate the VOITerm, and take its partials back to the voxels
				CVectorN<> v_dGBins;
				totalSum += pVOIT->Eval(&v_dGBins);
				pVOIT->GetHistogram()->Accumulate_dVoxels(v_dGBins, arr_dMaxVar, arr_dMinVar);
			}
			else
			{
				totalSum += pVOIT->Eval(NULL);
			}
		}
	}

	// and from the voxels to the beamlets, once for all of the terms
	if (pGrad && pSumHisto != NULL)
	{
		CalcInputGradient(pSumHisto, vInput, vInputTrans, arr_dMaxVar, arr_dMinVar, *pGrad);
	}

	// good to catch an NANs
	assert(_finite(totalSum));

	// NOTE: previously added a fixed +0.1 offset here ("to hold it up off 0.0"),
	//	but that constant leaked into the CG optimizer's relative convergence test
	//	(ConjGradOptimizer.cpp, comparing fabs(m_FinalValue)+fabs(new_fv)) and into
	//	the free-energy display, both of which should reflect the true KL divergence
	//	sum. totalSum is already a sum of non-negative KL divergence terms, so it
	//	doesn't need padding away from 0.0.

	// record the raw KL sum before the entropy regularizer is applied
	m_dLastKL = totalSum;
	m_dLastEntropy = 0.0;

	// -------------------------------------------------------------------------
	// Entropy regularizer:  F = KL - w * H. H is a true function of the
	// optimizer parameters, so -w*grad(H) genuinely steers the CG search. Two
	// forms (BRIMSTONE_ENTROPY_SEPARABLE selects), w=0 recovers plain KL:
	//
	//  softmax (default):  p = softmax(vInput),  H = -sum_i p_i log p_i,
	//		dH/dx_k = -p_k (log p_k + H).  GLOBAL coupling (all beamlets compete
	//		in one simplex) -> dense, ill-conditioned Hessian; CG stalls at w=0.01.
	//
	//  separable:  q_i = Sigmoid(x_i) in [0,1] (the beamlet's fraction of max
	//		weight),  H = sum_i [ -q_i ln q_i - (1-q_i) ln(1-q_i) ] (per-beamlet
	//		binary entropy),  dH/dx_i = ln((1-q_i)/q_i) * dSigmoid(x_i).  DIAGONAL
	//		Hessian -> well-conditioned; no artificial cross-beamlet coupling.
	//		Pushes each beamlet toward q=0.5 (half of max). Both gradients are
	//		finite-difference validated (scratchpad/test_entropy_grad.py + the
	//		in-app BRIMSTONE_GRADCHECK path).
	// -------------------------------------------------------------------------
	const REAL w = GetEntropyWeight();
	if (w != 0.0)
	{
		const int nDim = vInput.GetDim();
		REAL entropy = 0.0;

		if (GetEntropySeparable())
		{
			for (int i = 0; i < nDim; i++)
			{
				const REAL q = Sigmoid(vInput[i], m_inputScale);
				const REAL qc = (REAL) 1.0 - q;
				if (q > 1e-12 && qc > 1e-12)
					entropy -= q * (REAL) log(q) + qc * (REAL) log(qc);

				if (pGrad)
				{
					const REAL ql = __max(q, (REAL) 1e-12);
					const REAL qcl = __max(qc, (REAL) 1e-12);
					const REAL dH = (REAL) log(qcl / ql) * dSigmoid(vInput[i], m_inputScale);
					(*pGrad)[i] -= w * dH;
				}
			}
		}
		else
		{
			// softmax with max-subtraction for numerical stability
			REAL vMax = vInput[0];
			for (int i = 1; i < nDim; i++)
				vMax = __max(vMax, vInput[i]);

			CVectorN<> p;
			p.SetDim(nDim);
			REAL Z = 0.0;
			for (int i = 0; i < nDim; i++)
			{
				p[i] = (REAL) exp(vInput[i] - vMax);
				Z += p[i];
			}
			for (int i = 0; i < nDim; i++)
			{
				p[i] /= Z;
				if (p[i] > 1e-300)
					entropy -= p[i] * (REAL) log(p[i]);
			}

			if (pGrad)
			{
				for (int k = 0; k < nDim; k++)
				{
					const REAL logpk = (REAL) log(__max(p[k], (REAL) 1e-300));
					const REAL dH = -p[k] * (logpk + entropy);
					(*pGrad)[k] -= w * dH;
				}
			}
		}

		// F = KL - w*H
		totalSum -= w * entropy;
		m_dLastEntropy = entropy;

		assert(_finite(totalSum));
	}

	EndLogSection();

	return totalSum;

}	// Prescription::operator()


///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::CalcSumSigmoid(CHistogramWithGradient *pHisto, 
								   const CVectorN<>& vInput,
								   const CVectorN<>& vInputTrans, 
								   const std::vector<BOOL>& arrInclude) const
	// computes the sum of weights from an input vector
{
	BeginLogSection("Prescription::CalcSumSigmoid");

	// get the main volume
	VolumeReal *pVolume = pHisto->GetVolume();
	pVolume->FillBuffer(0.0);

	ConformTo<VOXEL_REAL,3>(pVolume, m_volMainMinVar);
	m_volMainMinVar->FillBuffer(0.0);

	ConformTo<VOXEL_REAL,3>(pVolume, m_volMainMaxVar);
	m_volMainMaxVar->FillBuffer(0.0);

	// iterate over the component volumes, accumulating the weighted volumes
	assert(vInputTrans.GetDim() == pHisto->Get_dVolumeCount());

	int nMaxGroup = pHisto->GetGroupCount();
	for (int nAtGroup = 0; nAtGroup < nMaxGroup; nAtGroup++)
	{
		BOOL bInitVolGroup = TRUE;

		for (int nAt_dVolume = 0; nAt_dVolume < pHisto->Get_dVolumeCount();
			nAt_dVolume++)
		{
			int nGroup = 0;
			VolumeReal *p_dVolume = pHisto->Get_dVolume(nAt_dVolume, &nGroup);

			if (nGroup == nAtGroup)
			{
				if (bInitVolGroup)
				{

					ConformTo<VOXEL_REAL,3>(p_dVolume, m_volGroupMaxVar);
					m_volGroupMaxVar->FillBuffer(0.0); 

					ConformTo<VOXEL_REAL,3>(p_dVolume, m_volGroupMinVar);
					m_volGroupMinVar->FillBuffer(0.0); 

					bInitVolGroup = FALSE;
				}

				// add to weighted sum
				if (arrInclude[nAt_dVolume])
				{
					if (m_ActualAV.GetDim() != m_pAV->GetDim())
					{
						m_ActualAV.SetDim(m_pAV->GetDim());
						m_ActualAV.SetZero();
					}

					// check adaptive variance value
					assert((*m_pAV)[nAt_dVolume] <= (m_varMax + 1e-6));
					assert((*m_pAV)[nAt_dVolume] >= (m_varMin - 1e-6));

					// determine variance using dSigmoid
					REAL varSlope = 1.0;
					REAL varWeight = 1.0;
					if (GetTransformSlopeVariance())
					{
						// calculate variance adjustment due to sigmoid transform
						varSlope = 
							SIGMOID_SCALE * dSigmoid(vInput[nAt_dVolume], m_inputScale);

						// this is equivalent to scaling the level sigma's so that their current
						//	value is the equal to that at optimizer value -4.0
						varSlope /= SIGMOID_SCALE * dSigmoid(0.0, m_inputScale);

						// compute the variance adjustment for the beamlet weight
						varWeight = vInputTrans[nAt_dVolume];

						// normalize so that beamlet weight at scale / 2 is 1.0
						varWeight /= SIGMOID_SCALE / 2.0;
					}
					REAL actVar = (*m_pAV)[nAt_dVolume] * varSlope * varSlope * varWeight * varWeight;
					actVar = __max(actVar, m_varMin);
					actVar = __min(actVar, m_varMax);
					m_ActualAV[nAt_dVolume] = actVar;

					// calculate fractional parts
					const REAL fracMax = // ((*m_pAV)[nAt_dVolume] - m_varMin) / (m_varMax - m_varMin);
						(actVar - m_varMin) / (m_varMax - m_varMin);
					const REAL fracMin = 1.0 - fracMax; 

					// use Transform'd input to calc sigmoid

					// calculate max part
					const REAL weightMaxVar = vInputTrans[nAt_dVolume] * fracMax; 
					ConformTo<VOXEL_REAL,3>(m_volGroupMaxVar, m_volTemp);
					// Accumulate<VOXEL_REAL>(p_dVolume, weightMaxVar, 
					Accumulate3D<VOXEL_REAL>(p_dVolume, weightMaxVar, 
						m_volGroupMaxVar, m_volTemp); 

					// calculate min part
					const REAL weightMinVar = vInputTrans[nAt_dVolume] * fracMin; 
					ConformTo<VOXEL_REAL,3>(m_volGroupMinVar, m_volTemp);
					// Accumulate<VOXEL_REAL>(p_dVolume, weightMinVar,
					Accumulate3D<VOXEL_REAL>(p_dVolume, weightMinVar,
						m_volGroupMinVar, m_volTemp); 
				}
			}
		}

		// now rotate the groups sum to the main sumVolume basis
		ConformTo<VOXEL_REAL,3>(pVolume, m_volGroupMainMaxVar);
		m_volGroupMainMaxVar->FillBuffer(0.0); 
		//Resample(m_volGroupMaxVar, m_volGroupMainMaxVar, TRUE);
		//Resample3D(m_volGroupMaxVar, m_volGroupMainMaxVar, TRUE);
		itk::ResampleImageFilter<VolumeReal, VolumeReal>::Pointer resamplerMax = 
			itk::ResampleImageFilter<VolumeReal, VolumeReal>::New();
		resamplerMax->SetInput(m_volGroupMaxVar);

		typedef itk::AffineTransform<REAL, 3> TransformType;
		TransformType::Pointer transform = TransformType::New();
		transform->SetIdentity();
		resamplerMax->SetTransform(transform);

		typedef itk::LinearInterpolateImageFunction<VolumeReal, REAL> InterpolatorType;
		InterpolatorType::Pointer interpolator = InterpolatorType::New();
		resamplerMax->SetInterpolator( interpolator );

		VolumeReal::Pointer pPointToVolume = static_cast<VolumeReal*>(m_volGroupMainMaxVar);
		resamplerMax->SetOutputParametersFromImage(pPointToVolume);
		resamplerMax->Update();
		CopyImage<VOXEL_REAL, 3>(resamplerMax->GetOutput(), m_volGroupMainMaxVar);




		ConformTo<VOXEL_REAL,3>(pVolume, m_volGroupMainMinVar);
		m_volGroupMainMinVar->FillBuffer(0.0); 
		//Resample(m_volGroupMinVar, m_volGroupMainMinVar, TRUE);
		//Resample3D(m_volGroupMinVar, m_volGroupMainMinVar, TRUE);


		itk::ResampleImageFilter<VolumeReal, VolumeReal>::Pointer resamplerMin = 
			itk::ResampleImageFilter<VolumeReal, VolumeReal>::New();
		resamplerMin->SetInput(m_volGroupMinVar);

		//typedef itk::AffineTransform<REAL, 3> TransformType;
		//TransformType::Pointer transform = TransformType::New();
		//transform->SetIdentity();
		resamplerMin->SetTransform(transform);

		//typedef itk::LinearInterpolateImageFunction<VolumeReal, REAL> InterpolatorType;
		//InterpolatorType::Pointer interpolator = InterpolatorType::New();
		resamplerMin->SetInterpolator( interpolator );

		/*VolumeReal::Pointer*/ pPointToVolume = static_cast<VolumeReal*>(m_volGroupMainMinVar);
		resamplerMin->SetOutputParametersFromImage(pPointToVolume);
		resamplerMin->Update();
		CopyImage<VOXEL_REAL, 3>(resamplerMin->GetOutput(), m_volGroupMainMinVar);



		/// TODO check this
		ConformTo<VOXEL_REAL,3>(m_volMainMinVar, m_volTemp);	
		// Accumulate<VOXEL_REAL>(m_volGroupMainMinVar, 1.0,
		Accumulate3D<VOXEL_REAL>(m_volGroupMainMinVar, 1.0,		
			m_volMainMinVar, m_volTemp);

		ConformTo<VOXEL_REAL,3>(m_volMainMaxVar, m_volTemp);	
		// Accumulate<VOXEL_REAL>(m_volGroupMainMaxVar, 1.0, 
		Accumulate3D<VOXEL_REAL>(m_volGroupMainMaxVar, 1.0, 
			m_volMainMaxVar, m_volTemp); 
	}

	// and sum to histo volume
	ConformTo<VOXEL_REAL,3>(pVolume, m_volTemp);
	//Accumulate<VOXEL_REAL>(m_volMainMaxVar, 1.0,
	Accumulate3D<VOXEL_REAL>(m_volMainMaxVar, 1.0,
		pVolume, m_volTemp); 
	//Accumulate<VOXEL_REAL>(m_volMainMinVar, 1.0, 
	Accumulate3D<VOXEL_REAL>(m_volMainMinVar, 1.0, 
		pVolume, m_volTemp); 

	// now calculate fractions
	/// TODO: make this a normal (i.e. itk::Image parametered) call
	DivVoxels(m_volMainMaxVar->GetBufferPointer(), 
		m_volMainMaxVar->GetBufferedRegion().GetSize()[0],
		pVolume->GetBufferPointer(), 
		pVolume->GetBufferedRegion().GetSize()[0], 
		m_volMainMaxVar->GetBufferedRegion().GetSize()); 

	DivVoxels(m_volMainMinVar->GetBufferPointer(),
		m_volMainMinVar->GetBufferedRegion().GetSize()[0],
		pVolume->GetBufferPointer(), 
		pVolume->GetBufferedRegion().GetSize()[0], 
		m_volMainMinVar->GetBufferedRegion().GetSize());

	// fire change???
	EndLogSection();


}	// Prescription::CalcSumSigmoid

///////////////////////////////////////////////////////////////////////////////
static std::vector<REAL>
	ResampleTranspose(const std::vector<REAL>& arrTo, const VolumeReal *pTo, 
		const VolumeReal *pFrom)
	// CalcSumSigmoid resamples from a beam's grid to that of the sum, with linear
	//	interpolation. Given the partials with respect to the voxels it resampled to, 
	//	returns those with respect to the voxels it resampled from.
{
	if (pFrom->GetBufferedRegion() == pTo->GetBufferedRegion()
		&& pFrom->GetSpacing() == pTo->GetSpacing()
		&& pFrom->GetOrigin() == pTo->GetOrigin()
		&& pFrom->GetDirection() == pTo->GetDirection())
	{
		return arrTo;
	}

	const VolumeReal::RegionType& region = pFrom->GetBufferedRegion();
	std::vector<REAL> arrFrom(region.GetNumberOfPixels(), 0.0);
	const itk::OffsetValueType *pStride = pFrom->GetOffsetTable();

	itk::ImageRegionConstIteratorWithIndex<VolumeReal> it(pTo, pTo->GetBufferedRegion());
	for (size_t nAt = 0; !it.IsAtEnd(); ++it, ++nAt)
	{
		if (arrTo[nAt] == 0.0)
			continue;

		VolumeReal::PointType point;
		pTo->TransformIndexToPhysicalPoint(it.GetIndex(), point);
		itk::ContinuousIndex<double, 3> position;
		pFrom->TransformPhysicalPointToContinuousIndex(point, position);

		// the same treatment of the edges as itk::LinearInterpolateImageFunction
		itk::OffsetValueType nBase = 0;
		double arrUpper[3];
		bool bInside = true;
		for (int nD = 0; nD < 3; nD++)
		{
			const double at = position[nD] - region.GetIndex()[nD];
			const int nSize = (int) region.GetSize()[nD];
			bInside = bInside && at >= -0.5 && at < nSize - 0.5;
			const int nLow = __max((int) floor(at), 0);
			arrUpper[nD] = (nLow + 1 < nSize) ? __max(at - nLow, 0.0) : 0.0;
			nBase += nLow * pStride[nD];
		}
		if (!bInside)
			continue;

		for (int nCorner = 0; nCorner < 8; nCorner++)
		{
			double weight = 1.0;
			itk::OffsetValueType nOffset = nBase;
			for (int nD = 0; nD < 3; nD++)
			{
				const bool bUpper = ((nCorner >> nD) & 1) != 0;
				weight *= bUpper ? arrUpper[nD] : 1.0 - arrUpper[nD];
				nOffset += bUpper ? pStride[nD] : 0;
			}
			if (weight > 0.0)
				arrFrom[nOffset] += weight * arrTo[nAt];
		}
	}

	return arrFrom;

}	// ResampleTranspose

///////////////////////////////////////////////////////////////////////////////
void
	Prescription::CalcInputGradient(const CHistogramWithGradient *pHisto, 
		const CVectorN<>& vInput, const CVectorN<>& vInputTrans,
		const std::vector<REAL>& arr_dMaxVar, const std::vector<REAL>& arr_dMinVar,
		CVectorN<>& vGrad) const
	// the reverse of CalcSumSigmoid
{
	const REAL varRange = m_varMax - m_varMin;

	for (int nAtGroup = 0; nAtGroup < pHisto->GetGroupCount(); nAtGroup++)
	{
		// partials on the grid of this group
		std::vector<REAL> arrGroup_dMaxVar;
		std::vector<REAL> arrGroup_dMinVar;

		for (int nAt = 0; nAt < pHisto->Get_dVolumeCount(); nAt++)
		{
			int nGroup = 0;
			const VolumeReal *p_dVolume = pHisto->Get_dVolume(nAt, &nGroup);
			if (nGroup != nAtGroup || !m_arrIncludeElement[nAt])
				continue;

			if (arrGroup_dMaxVar.empty())
			{
				arrGroup_dMaxVar = ResampleTranspose(arr_dMaxVar, pHisto->GetVolume(), p_dVolume);
				arrGroup_dMinVar = ResampleTranspose(arr_dMinVar, pHisto->GetVolume(), p_dVolume);
			}

			// partials with respect to the weight of each of the beamlet's two parts
			REAL dMax = 0.0;
			REAL dMin = 0.0;
			const VOXEL_REAL *pVoxels = p_dVolume->GetBufferPointer();
			for (size_t nVoxel = 0; nVoxel < arrGroup_dMaxVar.size(); nVoxel++)
			{
				dMax += pVoxels[nVoxel] * arrGroup_dMaxVar[nVoxel];
				dMin += pVoxels[nVoxel] * arrGroup_dMinVar[nVoxel];
			}

			// the input changes the beamlet's weight ...
			const REAL fracMax = (m_ActualAV[nAt] - m_varMin) / varRange;
			vGrad[nAt] = (fracMax * dMax + (1.0 - fracMax) * dMin)
				* SIGMOID_SCALE * dSigmoid(vInput[nAt], m_inputScale);

			// ... and its variance, unless that is at one of the limits. It is
			//	proportional to the square of the transform's slope times its value.
			if (GetTransformSlopeVariance()
				&& m_ActualAV[nAt] > m_varMin && m_ActualAV[nAt] < m_varMax)
			{
				const REAL dLogVar = 2.0 * m_inputScale
					* (2.0 - 3.0 * Sigmoid(vInput[nAt], m_inputScale));
				vGrad[nAt] += (dMax - dMin) * vInputTrans[nAt]
					* m_ActualAV[nAt] * dLogVar / varRange;
			}
		}
	}

}	// Prescription::CalcInputGradient

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::Transform(CVectorN<> *pvInOut) const
	// transform function from linear to sigmoid parameter space
{
	ITERATE_VECTOR((*pvInOut), nAt, (*pvInOut)[nAt] = 
		SIGMOID_SCALE * Sigmoid((*pvInOut)[nAt], m_inputScale));

}	// Prescription::Transform

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::dTransform(CVectorN<> *pvInOut) const
	// derivative transform function from linear to sigmoid parameter space
{
	ITERATE_VECTOR((*pvInOut), nAt, (*pvInOut)[nAt] = 
		SIGMOID_SCALE * dSigmoid((*pvInOut)[nAt], m_inputScale));

}	// Prescription::dTransform

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::InvTransform(CVectorN<> *pvInOut) const
	// inverse transform function from linear to sigmoid parameter space
{
	ITERATE_VECTOR((*pvInOut), nAt, (*pvInOut)[nAt] = 
		InvSigmoid((*pvInOut)[nAt] / SIGMOID_SCALE, m_inputScale));

}	// Prescription::InvTransform

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::GetBeamletFromSVElem(int nElem, int *pnBeam, int *pnBeamlet) const
{
	int nBeamletCount = m_pPlan->GetBeamAt(0)->GetBeamletCount();
	(*pnBeam) = nElem / nBeamletCount;
	(*pnBeamlet) = nElem % nBeamletCount - nBeamletCount / 2;

}	// Prescription::GetBeamletFromSVElem

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::UpdateHistogramRegions()
	// helper to update the histogram regions
{
	// set up the histogram regions
	for (auto& entry : m_mapVOITs)
	{
		VOITerm *pVOIT = entry.second;

		// now reset the conform regions for the VOIT
		VolumeReal *pResampRegion = pVOIT->GetVOI()->GetConformRegion(m_sumVolume);

		// set histogram options
		CHistogram *pHisto = pVOIT->GetHistogram();
		pHisto->SetRegion(pResampRegion);
	}
}

/// TODO: figure out where SetElementInclude is / should be called
/// TODO: figure out where SetElementInclude is / should be called
/// TODO: figure out where SetElementInclude is / should be called

///////////////////////////////////////////////////////////////////////////////
void 
	Prescription::SetElementInclude()
	// determines array of flags of beamlets (elements) to include in optimization
{
	// iterate over terms to find target term
	for (auto& entry : m_mapVOITs)
	{
		VOITerm *pVOIT = entry.second;

		CHistogramWithGradient *pHisto = pVOIT->GetHistogram();

		if ((int) m_arrIncludeElement.size() < pHisto->Get_dVolumeCount())
		{
			m_arrIncludeElement.resize(pHisto->Get_dVolumeCount());

			for (int nAt = 0; nAt < (int) m_arrIncludeElement.size(); nAt++)
			{
				m_arrIncludeElement[nAt] = true;
			}
		}

		// check if its a target
		if (Structure::eTARGET == pVOIT->GetVOI()->GetType()) 
		{
			// iterate over beamlets, seeing which are included in target term
			for (int nAt = 0; nAt < pHisto->Get_dVolumeCount(); nAt++)
			{
				// TODO: fix this for multiple targets
				m_arrIncludeElement[nAt] = 
					m_arrIncludeElement[nAt]
						|| pHisto->IsContributing(nAt);
			}
		}
	}

}	// Prescription::SetElementInclude

}	// namespace dH