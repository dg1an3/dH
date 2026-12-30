// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: ConjGradOptimizer.h 605 2008-09-14 18:06:23Z dglane001 $
#if !defined(CONJGRADOPTIMIZER_H)
#define CONJGRADOPTIMIZER_H

// base class includes
//#include "Optimizer.h"
#include <vnl/vnl_nonlinear_minimizer.h>
#include "ObjectiveFunction.h"

// subordinate brent optimizer
// #include "BrentOptimizer.h"

// the line function for the Brent optimizer
//#include "LineFunction.h"

//#include "MatrixNxM.h"


class DynamicCovarianceOptimizer;

typedef BOOL OptimizerCallback(DynamicCovarianceOptimizer *pOpt, void *pParam);


//////////////////////////////////////////////////////////////////////
class DynamicCovarianceOptimizer : public vnl_nonlinear_minimizer
{
public:
	// construct a gradient optimizer for an objective function
	DynamicCovarianceOptimizer(DynamicCovarianceCostFunction *pFunc);

	DeclareMember(LineOptimizerTolerance, REAL);

	// number of steps to take with Adam. If zero, uses conjugate gradient instead.
	DeclareMember(AdamSteps, int);

	// optimize the objective function
	// virtual const CVectorN<>& 
	vnl_nonlinear_minimizer::ReturnCodes minimize(vnl_vector<REAL>& vInit);

	// used to set up the variance min / max calculation
	void SetAdaptiveVariance(bool bCalcVar, REAL varMin, REAL varMax);

	// initialize the adaptive-variance state without running the optimization,
	//	so the cost function has a valid AV vector for a standalone evaluation
	//	(used by the gradient-check path; minimize() does this internally). Safe
	//	to call again -- minimize() re-initializes at its start.
	void PrepareAdaptiveVariance(int nDim) { InitializeDynamicCovariance(nDim); }

	// used to enable explicit free energy calculation
	void SetComputeFreeEnergy(bool bComputeFreeEnergy);

	// holds the final value of the optimization
	DeclareMember(FinalValue, REAL);

	// holds the final value of the parameters for the minimum f
	DeclareMember(FinalParameter, vnl_vector<REAL>);

	// holds the computed entropy (if free energy calculation is enabled)
	DeclareMember(Entropy, REAL);

	// holds the computed free energy (if free energy calculation is enabled)
	DeclareMember(FreeEnergy, REAL);

	// sets the callback function
	void SetCallback(OptimizerCallback *pCallback, void *pParam = NULL)
	{
		m_pCallbackFunc = pCallback;
		m_pCallbackParam = pParam;
	}

	// per-parameter adaptive variance (1.0 / column-sum of orthogonalized
	// covariance, ConjGradOptimizer.cpp:348). Exposed for callbacks that
	// need to surface sigma to Python; required by the hierarchical-Bayes
	// outer loop (see HIERARCHICAL_BAYES_DESIGN.md, Step 1).
	const CVectorN<>& GetAdaptiveVariance() const { return m_vAdaptVariance; }

protected:
	// the two optimization methods. These start from, and update, the final parameter.
	vnl_nonlinear_minimizer::ReturnCodes MinimizeConjGrad();
	vnl_nonlinear_minimizer::ReturnCodes MinimizeAdam();

	void InitializeDynamicCovariance(int nDim);
	void UpdateDynamicCovariance();
	REAL ComputeEntropyFromCovariance(const vnl_matrix<REAL>& covar);

private:
	// the objective function over which optimization is to occur
	DynamicCovarianceCostFunction *m_pCostFunction;

	// "statics" for the optimization routine
	vnl_vector<REAL> m_vGrad;
	vnl_vector<REAL> m_vGradPrev;
	vnl_vector<REAL> m_vDir;
	vnl_vector<REAL> m_vLambdaScaled;

	// flag to indicate adaptive variance calculation
	bool m_bCalcVar;

	// flag to indicate explicit free energy calculation
	bool m_bComputeFreeEnergy;

	// AV min and max
	REAL m_varMin;
	REAL m_varMax;

	// stores orthogonal basis for searched directions (used to calculate adaptive variance)
	vnl_matrix<REAL> m_mOrthoBasis;
	vnl_matrix<REAL> m_mSearchedDir;

	// stores the calculated AV
	CVectorN<> m_vAdaptVariance;

	// stores the callback info
	OptimizerCallback *m_pCallbackFunc;
	void *m_pCallbackParam;

};	// class DynamicCovarianceOptimizer


#endif
