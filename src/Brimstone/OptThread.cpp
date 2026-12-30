// Copyright (C) 2nd Messenger Systems - U. S. Patent 7,369,645
// $Id: OptThread.cpp 612 2008-09-14 18:38:53Z dglane001 $
#include "stdafx.h"

#include "OptThread.h"

#ifdef USE_RTOPT
#include <PlanOptimizer.h>
#include <ConjGradOptimizer.h>
#endif

// shortest time between updates of the window, in msec
const ULONGLONG UPDATE_INTERVAL = 200;

// COptThread

IMPLEMENT_DYNCREATE(COptThread, CWinThread)

//////////////////////////////////////////////////////////////////////////////
COptThread::COptThread()
	: m_pPlanOpt(NULL)
	, m_nIterationCount(0)
	, m_nUpdateLevel(-1)
	, m_nUpdateTime(0)
{
}

//////////////////////////////////////////////////////////////////////////////
COptThread::~COptThread()
{
}

//////////////////////////////////////////////////////////////////////////////
BOOL 
	COptThread::InitInstance()
{
	return TRUE;
}

//////////////////////////////////////////////////////////////////////////////
int COptThread::ExitInstance()
{
	return CWinThread::ExitInstance();
}

//////////////////////////////////////////////////////////////////////////////
COptThread::COptIterData::COptIterData(void)
	: m_nLevel(0)
	, m_nIteration(0)
	, m_nTotalIteration(0)
	, m_ofvalue(0.0)
	, m_kl(0.0)
{
}

BEGIN_MESSAGE_MAP(COptThread, CWinThread)
	ON_THREAD_MESSAGE(WM_OPTIMIZER_START, &COptThread::OnOptimizerStart)
	ON_THREAD_MESSAGE(WM_OPTIMIZER_STOP, &COptThread::OnOptimizerStop)
END_MESSAGE_MAP()


// COptThread message handlers

//////////////////////////////////////////////////////////////////////////////
BOOL 
	COptThread::OnIteration(DynamicCovarianceOptimizer *pOpt, void *pParam)
{
#ifdef USE_RTOPT
	COptThread *pThread = static_cast<COptThread*>(pParam);
	dH::PlanOptimizer *pPlanOpt = pThread->GetPlanOpt();

	const int nTotalIteration = pThread->m_nIterationCount++;

	// stores the data from the iteration
	COptIterData *pOID = NULL;
	bool bUpdate = false;

	// now find the level that we are at
	for (int nLevel = dH::PlanPyramid::MAX_SCALES-1; nLevel >= 0; nLevel--)
	{
		DynamicCovarianceOptimizer *pOptLevel = pPlanOpt->GetOptimizer(nLevel);			
		if (pOpt == pOptLevel)
		{
			// updating the window takes longer than an iteration can, so only do so
			//	a few times a second (and always at the start of a level)
			bUpdate = nLevel != pThread->m_nUpdateLevel
				|| GetTickCount64() - pThread->m_nUpdateTime >= UPDATE_INTERVAL;
			if (!bUpdate)
				break;
			pThread->m_nUpdateLevel = nLevel;

			// construct the iteration data object
			pOID = new COptIterData();
			pOID->m_nLevel = nLevel;
			pOID->m_nIteration = pOpt->get_num_iterations/*GetIterations*/();
			pOID->m_nTotalIteration = nTotalIteration;
			pOID->m_ofvalue = pOpt->GetFinalValue();
			// raw KL at the prescription's most recent evaluation -- the line
			//	search's final probe, i.e. the accepted point to within the line
			//	tolerance. The convergence chart plots this (always > 0) rather
			//	than F, which goes negative once the entropy term dominates.
			pOID->m_kl = pPlanOpt->GetPrescription(nLevel)->GetLastKL();
			pOID->m_vParam.SetDim(pOpt->GetFinalParameter().size/*GetDim*/());
			pOID->m_vParam = pOpt->GetFinalParameter();

			// transform the final parameter
			pPlanOpt->GetPrescription(nLevel)->Transform(&pOID->m_vParam);

			// if we are still above G0, then proceed to filter down to G0
			for (; nLevel > 0; nLevel--)
			{
				// now filter to proper level
				CVectorN<> vTemp;
				pPlanOpt->InvFilterStateVector(nLevel, pOID->m_vParam, vTemp); // pOID->m_vParam);
				pOID->m_vParam.SetDim(vTemp.GetDim());
				pOID->m_vParam = vTemp;
			}
		}
	}
	ASSERT(pOID != NULL || !bUpdate);

	// SendMessage, not PostMessage: the UI handler (OnOptimizerThreadUpdate ->
	//	SetStateVectorToPlan -> OnIntensityMapChanged + UpdateAllHisto, then
	//	SendDvhCurvesToDvh) rewrites the SAME Plan / dose / histogram buffers this
	//	worker thread is mid-optimizing. A fire-and-forget PostMessage let both
	//	threads realloc those ITK image / CVectorN buffers at once -> intermittent
	//	STATUS_HEAP_CORRUPTION (0xc0000374) during optimization. Sending
	//	synchronously parks this thread until the UI update completes, so the two
	//	never touch the shared state concurrently. It also lets us own pOID's
	//	lifetime here (the UI side never freed it -> per-iteration leak).
	if (pOID != NULL)
	{
		pThread->GetMsgTarget()->SendMessage(WM_OPTIMIZER_UPDATE, 0, (LPARAM) pOID);
		delete pOID;
		pThread->m_nUpdateTime = GetTickCount64();
	}

	// get current thread state
	_AFX_THREAD_STATE* pState = AfxGetThreadState();

	// Normally the optimizer yields (and stops) whenever any message is pending
	//	on this worker thread, which keeps the UI responsive but makes the number
	//	of iterations -- and hence the final objective -- depend on message
	//	timing. For a reproducible isocenter sweep that must be comparable
	//	point-to-point, BRIMSTONE_DETERMINISTIC forces the optimizer to run purely
	//	to its own CG convergence tolerance instead. Cached on first use. Inert
	//	for normal interactive runs where the env var is unset.
	static int s_deterministic = -1;
	if (s_deterministic < 0)
	{
		char szDet[8] = {0};
		s_deterministic = (GetEnvironmentVariableA("BRIMSTONE_DETERMINISTIC", szDet, sizeof(szDet)) > 0) ? 1 : 0;
	}

	// and determine whether any messages are pending, if so...
	bool bContinueOptimizer = s_deterministic
		? true
		: !PeekMessage(&(pState->m_msgCur), NULL, NULL, NULL, PM_NOREMOVE);
	if (bContinueOptimizer && bUpdate)
	{
		// sleep for 50 msec to allow the UI to update
		Sleep(50);
	}

	// quit optimizer
	return bContinueOptimizer;
#else
	return FALSE;
#endif
}

//////////////////////////////////////////////////////////////////////////////
void 
	COptThread::OnOptimizerStart(WPARAM wParam, LPARAM lParam)
{
#ifdef USE_RTOPT
	m_nIterationCount = 0;
	m_nUpdateLevel = -1;

	COptIterData *pOID = new COptIterData();
	pOID->m_nLevel = 0;
	pOID->m_ofvalue = GetPlanOpt()->Optimize(pOID->m_vParam, &COptThread::OnIteration, this);

	// Optimize() has returned, so the worker is no longer touching the Plan --
	//	but send synchronously anyway for symmetry with the per-iteration update
	//	and so we can free pOID here (the UI side never did -> leak).
	GetMsgTarget()->SendMessage(WM_OPTIMIZER_DONE, 0, (LPARAM) pOID);
	delete pOID;

	// end the thread
	// return 0; // ExitInstance();
#endif
}

//////////////////////////////////////////////////////////////////////////////
void 
	COptThread::OnOptimizerStop(WPARAM wParam, LPARAM lParam)
{
	m_pMsgTarget->PostMessage(WM_OPTIMIZER_STOP, NULL, NULL);
}
